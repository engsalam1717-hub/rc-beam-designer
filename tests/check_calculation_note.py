import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import tempfile,re,random,json,docx
from pathlib import Path
from types import SimpleNamespace as N
from PySide6.QtWidgets import QApplication; app=QApplication([])
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.integrations import model_check as mc
from rc_beam_designer.integrations.etabs_client import ComboInfo
from rc_beam_designer.integrations.offline_data import _stations,_service
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.design.zones import *
from rc_beam_designer.models.beam import *
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else Path(tempfile.mkdtemp())
c=AppController(offline_mode=True); c.new_project(); c.data.types=office_types(); c.preferences_file=OUT/'pref.json'
R=random.Random(3); n=0
def add(st,z,p,q,b,h,load):
    global n; n+=1
    L=math.dist(p,q); s1=_stations(L,load,2.0); 
    for i,s in enumerate(s1): s.combo=f'UDConS{i%5+1}'
    m=BeamModel(str(n),f'B{n}',st,f'{b}x{h}','C30',L,SectionGeometry(b_mm=b,h_mm=h,bw_mm=b),stations=s1,service=_service(L,load),support=BOTH_ENDS,start_m=(*p,z),end_m=(*q,z))
    m.imported_materials=m.materials; update_zones(m,c.settings.ratios); c.beams.append(m)
import math
for st,z in (('GROUND',0.),('1-G.F.S',4.)):
    for y in (0,4.2,9,13):
        for x0,x1 in ((0,3.6),(3.6,8.2),(8.2,12.1)): add(st,z,(x0,y),(x1,y),*R.choice([(200,600),(500,300)]),R.choice([20,35,50]))
    for x in (0,3.6,8.2,12.1):
        for y0,y1 in ((0,4.2),(4.2,9),(9,13)): add(st,z,(x,y0),(x,y1),200,700,R.choice([25,60,110,170]))
c.beams[5].end_m=(c.beams[5].end_m[0],c.beams[5].end_m[1]+1.5,0)
for b in c.beams: c.assign_type(b.id)
# governing combination has the design value
for b in c.beams:
    g=governing_combos(b,c.settings.ratios)
    for z in b.zones:
        for f,v in (('Mu+',z.demands.mu_pos_kN_m),('Mu-',-z.demands.mu_neg_kN_m),('Vu',z.demands.vu_kN),('Tu',z.demands.tu_kN_m)):
            assert (f in g[z.name])==(v>.05),(f,v,g)
            if v>.05:
                k={'Mu+':lambda s:s.m3_kN_m,'Mu-':lambda s:-s.m3_kN_m,'Vu':lambda s:abs(s.v2_kN),'Tu':lambda s:abs(s.t_kN_m)}[f]
                assert any(abs(k(s)-v)<1e-9 and s.combo==g[z.name][f] for s in b.stations)
# loads
cases={'Dead':mc.LoadCase(1,1,False,True),'Live':mc.LoadCase(1,3,False,True),'EQx':mc.LoadCase(1,5,False,True),'Modal':mc.LoadCase(3,8,False,True),'~P':mc.LoadCase(2,1,True,True),'Wind':mc.LoadCase(1,6,False,True)}
combos=[ComboInfo('U1','1.4 Dead + 1.7 Live',True,['Dead','Live']),ComboInfo('U2','1 Env',True,['EQx','Dead'],[],['Env']),ComboInfo('Env','1.2 EQx + 0.9 Dead',False,['EQx','Dead'],[],[],1),ComboInfo('S','1 Wind',False,['Wind'])]
sx=mc.SeismicDirection('X','EQx','ASCE 7-16',2.5,3,2.5,1,.239,.069,.849,13514,.0324,437.9,'Response X',402.1,4.6015)
sy=mc.SeismicDirection('Y','EQy','ASCE 7-16',2.5,3,2.5,1,.239,.069,.685,13514,.0402,542.7,'Response Y',None,4.4)
info=mc.load_info(cases,combos,['U1','U2'],N(seismic=[sx,sy]))
assert info.combos==[['U1','1.4 Dead + 1.7 Live'],['U2','1 Env'],['Env','Envelope: 1.2 EQx + 0.9 Dead']]
assert [r[0]+r[3] for r in info.cases]==['DeadYes','LiveYes','EQxYes','WindNo'],info.cases
def text(p): D=docx.Document(p); return '\n'.join([x.text for x in D.paragraphs]+[k.text for t in D.tables for r in t.rows for k in r.cells]),D
old,_=text(c.generate_report(str(OUT/'old'),['1','2'],False,False)); assert old.count('Import the beams again')==2
c.data.loads=info
c.save_project(OUT/'p.rcbeam'); c.open_project(OUT/'p.rcbeam'); assert c.data.loads==info
j=json.loads((OUT/'p.rcbeam').read_text()); del j['loads']; (OUT/'q.rcbeam').write_text(json.dumps(j)); from rc_beam_designer.app import project_io; assert project_io.load(OUT/'q.rcbeam').loads is None
s,D=text(c.generate_report(str(OUT/'short'),None,False,True))
full=len(re.findall(r'Calculations, beam',s)); groups={b.beam_type for b in c.beams}; bad=sum(c.results[b.id].status!='PASS' for b in c.beams)
print('beams',len(c.beams),'types',groups,'full',full,'not pass',bad); assert full<len(c.beams) and full>=len(groups)
assert 'NOT OK. Multiply the scale factor of Response X by 1.0890' in s and 'ratio is not available' in s and '1.4 Dead + 1.7 Live' in s
heads=[p.text for p in D.paragraphs if p.style.name.startswith('Heading')]; assert 'Plan of GROUND' in heads and 'Plan of 1-G.F.S' in heads
for b in c.beams: assert re.search(rf'\b{b.label}\b',s)
assert len(D.sections)==3 and [x.orientation for x in D.sections]==[0,1,0]
c.settings.spectrum_limit=.85; s2,_=text(c.generate_report(str(OUT/'detail'),['1','2','3'],False,False)); assert len(re.findall('Calculations, beam',s2))==3 and 'at least 85%: OK' in s2
assert c.short_note is True; c.short_note=False; assert AppController.short_note.fget(c) is False
from rc_beam_designer.ui.report_settings_dialog import ReportSettingsDialog
d=ReportSettingsDialog(c.data.meta,c.short_note); assert d.detailed.isChecked() and not d.short.isChecked(); d.show(); app.processEvents(); d.grab().save(str(OUT/'dlg.png')); print('OK')
