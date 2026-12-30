"""Keep the results of a project as a reference, and list the beams that another version of the program changes.

    python tests/reference.py save PROJECT.rcbeam FOLDER
    python tests/reference.py compare FOLDER [--program PATH] [--import PROJECT.rcbeam] [--excel FILE.xlsx]

save     writes Reference.rcbeam and Reference.json to a new folder. Every imported beam must be in the project.
compare  designs the beams of the reference again with the program in PATH (this one if it is left out).
         --import: compare with a project imported again from ETABS, to see changes in the model or in the reading.

The exit code of compare is 0 for no difference and 1 for differences. The files hold model data: keep them out of
the repository.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import shutil
import sys
from collections import Counter
from dataclasses import asdict, dataclass, fields, is_dataclass
from pathlib import Path
from typing import Any

PROJECT, RESULTS = "Reference.rcbeam", "Reference.json"
FORMAT = 1
TOLERANCE = 1e-6  # relative: only the noise of the arithmetic
INPUT, BARS, RESULT, OUTPUT = "input", "bars", "result", "output"

WHY = {
    INPUT: "The model, the settings or the reading from ETABS changed",
    "type": "Same calculation, another choice of type or bars",
    "calculation": "The calculation changed",
    "both": "The calculation changed, and with it the choice of type or bars",
    OUTPUT: "Only the CAD mark or the quantities changed",
}


@dataclass
class Change:
    beam: str  # unique name, empty for the whole project
    where: str
    item: str
    before: Any
    after: Any
    why: str


def _plain(value: Any) -> Any:
    """As it comes back from a JSON file."""
    return json.loads(json.dumps(asdict(value) if is_dataclass(value) else value, ensure_ascii=False))


def program_hash() -> str:
    import rc_beam_designer

    root = Path(rc_beam_designer.__file__).parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def _digest(rows: list) -> str:
    """Of rows of numbers and names. Rounded, so that the last bits of a number do not count."""
    text = json.dumps([[f"{x:.6g}" if isinstance(x, float) else x for x in row] for row in rows])
    return f"{len(rows)} rows, {hashlib.sha256(text.encode()).hexdigest()[:12]}"


def _flat(value: Any, name: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        return {k: v for key, item in value.items() for k, v in _flat(item, f"{name} / {key}" if name else str(key)).items()}
    return {name: value}


def record(controller, beam, mark: str) -> dict[str, dict[str, Any]]:
    """Everything about one beam, in four groups: what comes in, the bars, the results, what goes out."""
    from rc_beam_designer.models.beam import check_lines

    result = controller.results[beam.id]
    zones = {}
    for zone in beam.zones:
        r = result.zones[zone.name]
        zones[zone.name] = {
            "status": r.status,
            **{f"{line.name}": {"needed": line.needed, "capacity": line.capacity, "ratio": line.ratio} for line in check_lines(zone, r)},
            "messages": [list(x) for x in r.issues],
            "steps": dict(r.values),
        }
    quantity = controller.quantities(beam)
    groups = {
        INPUT: {
            "section": beam.section_name, "length": beam.length_m, "clear span": beam.clear_span_m, "support": beam.support,
            "geometry": _plain(beam.geometry), "materials": _plain(beam.materials),
            "forces": _digest([[getattr(s, f.name) for f in fields(s)] for s in beam.stations]),
            "service moments": _digest(beam.service),
            "design forces": {z.name: _plain(z.demands) for z in beam.zones},
            "start": list(beam.start_m), "end": list(beam.end_m),
        },
        BARS: {"type": beam.beam_type, "chosen by": beam.design_mode, "note": beam.design_note,
               **{z.name: _plain(z.reinforcement) for z in beam.zones}},
        RESULT: {
            "status": result.status, "max ratio": result.max_utilization, **zones,
            "deflection": _plain(result.deflection) if result.deflection else None,
            "least depth": result.min_depth_mm, "messages": [*result.beam_issues, *result.remarks],
        },
        OUTPUT: {"CAD mark": mark, "concrete m3": quantity.concrete_m3, "steel t": quantity.steel_t},
    }
    return {name: _flat(_plain(group)) for name, group in groups.items()}


def records(controller) -> dict[str, dict]:
    marks = controller.cad_marks()
    return {b.id: {"story": b.story, "label": b.label, **record(controller, b, marks.get(b.id, "-"))} for b in controller.beams}


def _open(path: Path):
    from rc_beam_designer.app.controller import AppController

    controller = AppController(offline_mode=True)
    controller.open_project(path)
    return controller


def _assign_again(controller) -> None:
    """As after an import: a type for every beam except those with bars set by hand."""
    for beam in list(controller.beams):
        if beam.design_mode != "Manual":
            controller.assign_type(beam.id)


def _office_table() -> list:
    from rc_beam_designer.design.office_types import office_types

    return [_plain(t) for t in office_types()]


def save(project: Path, folder: Path) -> dict:
    if (folder / PROJECT).exists() or (folder / RESULTS).exists():
        raise SystemExit(f"There is a reference in {folder} already. Choose a new folder.")
    controller = _open(project)
    beams = records(controller)
    _assign_again(controller)
    moved = [b for b, r in records(controller).items() if _changes(beams[b], r)]
    if moved:
        raise SystemExit(f"{len(moved)} beams get other bars when the types are assigned again: {', '.join(moved[:10])}. Assign Types first.")
    data = controller.data
    content = {
        "format": FORMAT, "saved": dt.datetime.now().isoformat(timespec="seconds"), "program": program_hash(),
        "model": data.model_file, "combinations": data.combos, "loads": _plain(data.loads) if data.loads else None,
        "settings": _plain(data.settings), "office table": _office_table(), "beams": beams,
    }
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(project, folder / PROJECT)
    (folder / RESULTS).write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    return content


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        if isinstance(a, list) and isinstance(b, list):
            return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
        return a == b
    return a == b or math.isclose(a, b, rel_tol=TOLERANCE, abs_tol=1e-9)


def _changes(old: dict, new: dict, groups=(INPUT, BARS, RESULT, OUTPUT)) -> list[tuple[str, str, Any, Any]]:
    """(group, item, before, after) of every item that both have."""
    return [
        (g, item, value, new[g][item]) for g in groups for item, value in old[g].items()
        if item in new[g] and not _same(value, new[g][item])
    ]


def compare(folder: Path, imported: Path | None = None) -> tuple[list[Change], list[str]]:
    """The differences, and remarks that are not a difference in a beam."""
    old = json.loads((folder / RESULTS).read_text(encoding="utf-8"))
    controller = _open(imported or folder / PROJECT)
    kept = records(controller)  # the bars of the reference, checked by this version
    if imported is None:
        _assign_again(controller)
    new = records(controller)
    found: list[Change] = []
    notes = [f"Reference of {old['saved']}, program {old['program']}. Compared with program {program_hash()}."]

    settings = _flat(_plain(controller.settings))
    for item, value in _flat(old["settings"]).items():
        if item in settings and not _same(value, settings[item]):
            found.append(Change("", "Settings", item, value, settings[item], WHY[INPUT]))
    if imported:
        data = controller.data
        for item, value in (("combinations", data.combos), ("loads", _plain(data.loads) if data.loads else None)):
            before, after = _flat({item: old[item]}), _flat({item: value})
            for key in before.keys() | after.keys():
                if not _same(before.get(key), after.get(key)):
                    found.append(Change("", "Model", key, before.get(key), after.get(key), WHY[INPUT]))
    if not _same(old["office table"], _office_table()):
        notes.append("The office table of the program changed. The reference keeps its own table, so its beams do not show it.")

    for beam_id in old["beams"].keys() | new.keys():
        before, after = old["beams"].get(beam_id), new.get(beam_id)
        where = " ".join(((before or after)["story"], (before or after)["label"]))
        if before is None or after is None:
            found.append(Change(beam_id, where, "beam", "-" if before is None else "in the reference", "new" if before is None else "missing", WHY[INPUT]))
            continue
        changed = _changes(before, after)
        if not changed:
            continue
        kinds = {c[0] for c in changed}
        if INPUT in kinds:
            why = WHY[INPUT]
        elif BARS in kinds:
            why = WHY["both" if _changes(before, kept[beam_id], (RESULT,)) else "type"]
        else:
            why = WHY["calculation"] if RESULT in kinds else WHY[OUTPUT]
        found += [Change(beam_id, where, item, a, b, why) for _, item, a, b in changed]

    lost, added = Counter(), Counter()
    for beam_id in old["beams"].keys() & new.keys():
        for g in (INPUT, BARS, RESULT, OUTPUT):
            before, after = old["beams"][beam_id][g].keys(), new[beam_id][g].keys()
            lost.update(before - after)
            added.update(after - before)
    for title, items in (("no longer there", lost), ("new, so not compared", added)):
        if items:
            notes.append(f"Items {title}: " + "; ".join(f"{k} ({n} beams)" for k, n in items.most_common(12)))
            if items is lost:
                found += [Change("", "Results", k, "in the reference", "missing", WHY["calculation"]) for k in items]
    found.sort(key=lambda c: (c.beam != "", c.where))
    return found, notes


def summary(changes: list[Change], count: int) -> list[str]:
    """One line for each beam: its status and largest ratio, then what else changed, and why."""
    if not changes:
        return [f"No difference in {count} beams."]
    beams: dict[str, list[Change]] = {}
    for c in changes:
        beams.setdefault(c.beam, []).append(c)
    lines = [f"Changed: {len(beams.keys() - {''})} of {count} beams."]
    for beam_id, items in beams.items():
        first = [c for c in items if c.item in ("status", "type", "max ratio", "CAD mark", "beam")] if beam_id else items
        first = first or items[:2]  # nothing of the headline changed: show what did
        text = ", ".join(f"{c.item} {_short(c.before)} -> {_short(c.after)}" for c in first[:8])
        rest = len(items) - len(first[:8])
        more = f" and {rest} more items" if rest > 0 else ""
        name = f"{items[0].where} ({beam_id})" if beam_id else "Whole project"
        lines.append(f"{name}: {text}{more}. {items[0].why}.")
    return lines


def _short(value: Any) -> str:
    return f"{value:.4g}" if isinstance(value, float) else json.dumps(value, ensure_ascii=False)[:200] if isinstance(value, (list, dict)) else str(value)


def write_excel(path: Path, changes: list[Change], lines: list[str]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    sheet = book.active
    sheet.title = "Summary"
    for line in lines:
        sheet.append([line])
    sheet.column_dimensions["A"].width = 140
    sheet = book.create_sheet("Changes")
    sheet.append(["Beam", "Unique name", "Item", "Before", "After", "Why"])
    for c in changes:
        sheet.append([c.where, c.beam, c.item, *(v if isinstance(v, (int, float)) else _short(v) for v in (c.before, c.after)), c.why])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column, width in zip("ABCDEF", (22, 13, 40, 28, 28, 62)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    book.save(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("save")
    one.add_argument("project", type=Path)
    one.add_argument("folder", type=Path)
    two = commands.add_parser("compare")
    two.add_argument("folder", type=Path)
    two.add_argument("--import", dest="imported", type=Path)
    two.add_argument("--excel", type=Path)
    for command in (one, two):
        command.add_argument("--program", type=Path, default=Path(__file__).resolve().parents[1], help="folder that holds rc_beam_designer")
    args = parser.parse_args()
    if not (args.program / "rc_beam_designer").is_dir():
        parser.error(f"There is no rc_beam_designer in {args.program}")
    sys.path.insert(0, str(args.program.resolve()))
    if args.command == "save":
        content = save(args.project, args.folder)
        states = Counter(b[RESULT]["status"] for b in content["beams"].values())
        print(f"Saved {len(content['beams'])} beams, program {content['program']}: " + ", ".join(f"{n} {s}" for s, n in states.items()))
        return 0
    changes, notes = compare(args.folder, args.imported)
    count = len(json.loads((args.folder / RESULTS).read_text(encoding="utf-8"))["beams"])
    lines = notes + summary(changes, count)
    print("\n".join(lines))
    if args.excel:
        write_excel(args.excel, changes, lines)
    return 1 if changes else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
