"""The reference tool: no difference for the same version, and the right beams and reasons for each kind of change."""
import sys; sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import copy
import json
import subprocess
import tempfile
from pathlib import Path

import reference as ref
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design import design_engine
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.design.zones import update_zones
from rc_beam_designer.integrations.offline_data import _service, _stations
from rc_beam_designer.models.beam import *

OUT = Path(tempfile.mkdtemp())
c = AppController(offline_mode=True)
c.new_project()
c.data.types = office_types()
CASES = [(200, 700, 3.5, 30, ONE_END), (200, 700, 4.18, 45, BOTH_ENDS), (200, 700, 5.1, 90, ONE_END), (500, 300, 4.3, 40, ONE_END),
         (500, 300, 4.0, 75, SIMPLE), (800, 300, 3.9, 60, SIMPLE), (200, 700, 3.4, 300, ONE_END), (200, 600, 1.2, 40, CANTILEVER)]
for i, (b, h, length, load, support) in enumerate(CASES, 1):
    beam = BeamModel(str(i), f"B{i}", "GROUND", f"{b}x{h}", "C30", length, SectionGeometry(b_mm=b, h_mm=h, bw_mm=b),
                     stations=_stations(length, load, 0.5), service=_service(length, load), support=support, start_m=(0, i, 0), end_m=(length, i, 0))
    beam.imported_materials = copy.copy(beam.materials)
    update_zones(beam, c.settings.ratios)
    c.beams.append(beam)
    c.assign_type(beam.id)
c.choose_type(["1"], c.type_options(["1"])[-1].type.name)  # set by hand: stays as it is
print({b.id: (b.beam_type, c.results[b.id].status) for b in c.beams})
c.save_project(OUT / "p.rcbeam")
folder = OUT / "reference"
content = ref.save(OUT / "p.rcbeam", folder)
assert len(content["beams"]) == len(CASES)

# a second save does not overwrite the reference
try:
    ref.save(OUT / "p.rcbeam", folder)
    raise AssertionError("the reference was overwritten")
except SystemExit:
    pass

# the same version, here and from the command line
changes, notes = ref.compare(folder)
assert not changes, changes
assert ref.compare(folder, OUT / "p.rcbeam")[0] == []
tool = [sys.executable, str(Path(ref.__file__)), "compare", str(folder)]
done = subprocess.run(tool, capture_output=True, text=True, encoding="utf-8")
assert done.returncode == 0 and "No difference in 8 beams" in done.stdout, done.stdout + done.stderr


def why(changes):
    return {x.beam: x.why for x in changes}


# the calculation changes in one beam only
real = design_engine.RCBeamDesigner.check
def weaker(self, beam):
    result = real(self, beam)
    if beam.id == "4":
        for zone in result.zones.values():
            zone.phi_vn_kN *= 0.999
            zone.utilization_shear /= 0.999
    return result
design_engine.RCBeamDesigner.check = weaker
changes, _ = ref.compare(folder)
assert why(changes) == {"4": ref.WHY["calculation"]}, why(changes)
assert any(x.item == "Left / Vu / capacity" and abs(x.after / x.before - 0.999) < 1e-9 for x in changes)
assert "Left / Vu / capacity" in ref.summary(changes, 8)[1], ref.summary(changes, 8)
design_engine.RCBeamDesigner.check = real

# a status change is in the summary, and a stronger demand also changes the type
def failing(self, beam):
    result = real(self, beam)
    if beam.id == "2" and beam.beam_type == content["beams"]["2"]["bars"]["type"]:
        result.zones["Left"].utilization_shear = 1.2
    return result
design_engine.RCBeamDesigner.check = failing
changes, _ = ref.compare(folder)
assert why(changes)["2"] == ref.WHY["both"] and any(x.item == "type" for x in changes), why(changes)
assert set(why(changes)) - {"2"} <= {"1", "3", "4", "5", "6", "7", "8"} and all(v == ref.WHY["output"] for k, v in why(changes).items() if k != "2")
design_engine.RCBeamDesigner.check = real

# another choice with the same calculation
from rc_beam_designer.design.types import TypeDesigner
assign = TypeDesigner.assign
def other(self, beam, types):
    return assign(self, beam, [t for t in types if beam.id != "2" or t.name != content["beams"]["2"]["bars"]["type"]])
TypeDesigner.assign = other
assert why(ref.compare(folder)[0])["2"] == ref.WHY["type"]
TypeDesigner.assign = assign

# another import: more load on one beam, one beam gone, another setting
d = ref._open(OUT / "p.rcbeam")
beam = d.get_beam("5")
for s in beam.stations:
    s.m3_kN_m *= 1.01
update_zones(beam, d.settings.ratios)
d.check("5")
d.remove_beams(["8"])
d.settings.spectrum_limit = 0.85
d.save_project(OUT / "q.rcbeam")
changes, _ = ref.compare(folder, OUT / "q.rcbeam")
assert why(changes)["5"] == why(changes)["8"] == why(changes)[""] == ref.WHY["input"]
assert [(x.item, x.after) for x in changes if x.beam == ""] == [("spectrum_limit", 0.85)]
lines = ref.summary(changes, len(CASES))
print("\n".join(lines))
ref.write_excel(OUT / "changes.xlsx", changes, lines)
done = subprocess.run([*tool, "--import", str(OUT / "q.rcbeam"), "--excel", str(OUT / "c.xlsx")], capture_output=True, text=True, encoding="utf-8")
assert done.returncode == 1 and (OUT / "c.xlsx").exists() and "GROUND B5 (5)" in done.stdout, done.stdout + done.stderr

# a result that disappears is a difference, a new one is only a remark
stored = json.loads((folder / ref.RESULTS).read_text(encoding="utf-8"))
for b in stored["beams"].values():
    b["result"]["old item"] = 1
    del b["result"]["least depth"]
(folder / ref.RESULTS).write_text(json.dumps(stored), encoding="utf-8")
changes, notes = ref.compare(folder)
assert [x.item for x in changes] == ["old item"] and any("least depth" in n and "not compared" in n for n in notes)
print("OK")
