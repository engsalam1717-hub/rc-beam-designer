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
assert len(D.sections)==3 and [x.orientation for x in D.sections]==[0,0,0]
c.settings.spectrum_limit=.85; 
body=list(D.element.body); from docx.oxml.ns import qn
for i,e in enumerate(body):  # no empty line between a table and a new page
    if e.tag==qn('w:p') and any(k.get(qn('w:val'),'1') not in ('0','false') for k in e.iter(qn('w:pageBreakBefore'))): assert not(body[i-2].tag==qn('w:tbl') and not ''.join(body[i-1].itertext())), ''.join(e.itertext())
assert 'in the table below' in s and 'at the end of this chapter' in s
# a tall narrow building with many short beams: no text on another text or on a beam
from rc_beam_designer.reporting import story_plan as sp, report_generator as rg
import time
keep=c.beams[:]; seen=[]; real=sp.place_labels
def spy(l,t,o,w,h):
    k=time.time(); out=real(l,t,o,w,h); seen.append((l,o,out,time.time()-k)); return out
sp.place_labels=spy
def bad(l,o,out):
    ok=[x for x in out if x]; return sum(sp.labels_touch(a,b) for i,a in enumerate(ok) for b in ok[:i]), sum(sp.line_crosses(w,x,1) for x in ok for w in l+o)
seg=[]; XS=(0,2.1,3.3,6.4,10.2); YS=(0,1.3,2.6,6.1,7.4,11,12.2,16.4,17.6,21.2,23.9,26)
for y in YS:
    for a,b in zip(XS,XS[1:]):
        if R.random()<.62: seg.append(((a,y),(b,y)))
for x in XS:
    for a,b in zip(YS,YS[1:]):
        if R.random()<.55: seg.append(((x,a),(x,b)))
src=[b for b in keep]
import copy
dense=[]
for i,(p,q) in enumerate(seg):
    b=copy.copy(src[i%len(src)]); b.start_m=(*p,0.); b.end_m=(*q,0.); b.story='DENSE'; dense.append(b)
assert sp.is_upright(dense) and sp.is_upright(keep)
turned=[copy.copy(b) for b in keep]
for b in turned: b.start_m,b.end_m=((p[1]*2,p[0],p[2]) for p in (b.start_m,b.end_m))
assert not sp.is_upright(turned); first=c.beams[:]; c.data.beams[:]=turned
_,D=text(c.generate_report(str(OUT/'wide'),['1','2','30'],False,True)); assert [x.orientation for x in D.sections]==[0,1,0]; c.data.beams[:]=first
mk=rg.schedule(c.data.beams,c.data.types)[1]
sp.story_plan(dense,[],c.results,mk,OUT/'dense.png',True)
l,o,out,sec=seen[-1]; touch=bad(l,o,out); print('dense beams',len(dense),'touch, cross',touch,'leaders',sum(bool(x.leader) for x in out),'least size',min(x.size for x in out),f'{sec:.1f}s')
assert touch==(0,0) and min(x.size for x in out)>=5.8
s2,_=text(c.generate_report(str(OUT/'detail'),['1','2','3'],False,False)); assert len(re.findall('Calculations, beam',s2))==3 and 'at least 85%: OK' in s2
assert c.short_note is True; c.short_note=False; assert AppController.short_note.fget(c) is False
from rc_beam_designer.ui.report_settings_dialog import ReportSettingsDialog
d=ReportSettingsDialog(c.data.meta,c.short_note); assert d.detailed.isChecked() and not d.short.isChecked(); d.show(); app.processEvents(); d.grab().save(str(OUT/'dlg.png')); print('OK')
