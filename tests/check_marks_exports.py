import sys,random,re; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.design.types import schedule
from rc_beam_designer.models.beam import *
import ezdxf,tempfile,os,openpyxl,docx
c=AppController(offline_mode=True); c.data.types=office_types(); T=c.types; random.seed(3); rnd=random
pick=rnd.sample(T,14)
for i in range(60):
    t=pick[i%14]; b=BeamModel(str(i),f'B{i}',f'S{i%3}','s','C',4.3,SectionGeometry(b_mm=t.b_mm,bw_mm=t.b_mm,h_mm=t.h_mm),start_m=(i%8*5,i//8*4,i%3*3),end_m=(i%8*5+4.3,i//8*4,i%3*3),support=CANTILEVER if t.cantilever else BOTH_ENDS)
    b.zones[0].demands=BeamDemands(10,20,30,0); c.beams.append(b); c.choose_type([b.id],t.name)
odd=c.beams[5]; odd.beam_type=''; odd.zones[0].reinforcement.top_bar_count=7
rows,m=schedule(c.beams,T); by={t.name:t for t in rows}
for L in('B','HB','CB'):
    n=[int(re.sub(r'\D','',r.name)) for r in rows if re.sub(r'\d','',r.name)==L]; assert n==list(range(1,len(n)+1)); print(L,n)
sz=[(r.name,r.b_mm,r.h_mm) for r in rows]; print(sz)
orig={t.name:t for t in office_types()}; assert all(orig[t.name]==t for t in T)
from dataclasses import replace
for b in c.beams:
    if b.beam_type: assert replace(by[m[b.id]],name='')==replace(orig[b.beam_type],name='')
    assert c.cad_marks()[b.id]==m[b.id]
d=tempfile.mkdtemp(); f=c.export_cad(d+'/a.dxf',False); tx=[e.dxf.text for e in ezdxf.readfile(f).modelspace().query('TEXT')]
plan=[t.split(' (')[0] for t in tx if re.match(r'(HB|CB|B)\d+ \(',t)]; assert sorted(plan)==sorted(m.values())
tab=[t for t in tx if re.fullmatch(r'(HB|CB|B)\d+',t)]; assert sorted(tab)==sorted([r.name for r in rows]*2)
x=openpyxl.load_workbook(c.export_summary(d+'/a.xlsx')); h=[k.value for k in x['Beams'][1]]
assert {str(r[h.index('Unique Name')]):r[h.index('CAD Mark')] for r in x['Beams'].iter_rows(min_row=2,values_only=True)}==m
print([r for r in x['Types'].iter_rows(max_row=3,values_only=True)])
D=docx.Document(c.generate_report(d,['0','5'],False)); print([p.text for p in D.paragraphs if 'CAD mark' in p.text],[k.text for k in D.tables[1].rows[1].cells]); print('OK')
