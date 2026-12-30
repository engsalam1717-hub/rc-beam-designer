src=open(__import__('pathlib').Path(__file__).with_name('check_window.py'),encoding='utf-8').read().split('for b in c.beams: c.assign_type')[0]
exec(src)
import copy
from types import SimpleNamespace as N
from rc_beam_designer.ui import main_window as mw
boxes=[]; mw.QMessageBox.information=lambda *a,**k: boxes.append(a[2])
beams=[copy.deepcopy(b) for b in c.beams]; c.remove_beams([b.id for b in c.beams]); c.offline_mode=False
c.list_combos=lambda:[]; w._model_check=lambda *a,**k:True; c.gravity_only=lambda *a:False; c.is_other_model=lambda:False
mw.ComboDialog=lambda *a:N(exec=lambda:1,selected=lambda:['U'])
c.etabs=N(import_selected_rc_beams=lambda x:[copy.deepcopy(b) for b in beams],skipped=[],warnings=[],model_file=lambda:'m')
w.on_import(); print(boxes[-1]); first={b.id:b.beam_type for b in c.beams}; print(first)
assert sum(bool(v) for v in first.values())>=7
# manual kept, weaker type replaced, forces changed
opts=c.type_options(['1']); c.choose_type(['1'],opts[-1].type.name); hand=c.get_beam('1').beam_type
c.get_beam('4').beam_type='HB99'
w.on_import(); print('---\n'+boxes[-1])
assert c.get_beam('1').beam_type==hand and c.get_beam('1').design_mode=='Manual' and c.get_beam('4').beam_type==first['4']
assert 'B4' in boxes[-1] and 'kept in 1' in boxes[-1]
# same result as Assign Types
now={b.id:b.beam_type for b in c.beams}; [c.assign_type(i) for i in now if i!='1']; assert now=={b.id:b.beam_type for b in c.beams}
# switched off: old behaviour
c.settings.assign_after_import=False; n=len(boxes); c.get_beam('5').beam_type='X'; w.on_import(); assert len(boxes)==n and c.get_beam('5').beam_type=='X'
# B32 like: top steel along the whole beam
from rc_beam_designer.models.beam import BeamDemands
b=copy.deepcopy(beams[0]); b.id='140'; b.length_m=4.3; b.materials=replace(b.materials,fy_mpa=411.9,fyt_mpa=411.9,fc_mpa=30) if 'replace' in globals() else b.materials
for z,(p,m,v) in zip(b.zones,((62.3,151.7,174.1),(67.4,142.3,166.2),(67.4,148.5,240.1))): z.demands=BeamDemands(mu_pos_kN_m=p,mu_neg_kN_m=m,vu_kN=v)
c.beams.append(b); print(c.assign_type('140'),b.beam_type,c.results['140'].status,round(c.results['140'].max_utilization,3)); assert b.beam_type=='B20'
from rc_beam_designer.ui.dialogs import DesignSettingsDialog
d=DesignSettingsDialog(c.settings,[600]); assert not d.after_import.isChecked(); d.show(); app.processEvents(); d.grab().save(OUT+'/set.png'); assert d.after_import.isVisible()
print('OK')
