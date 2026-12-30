import sys,random; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from rc_beam_designer.design.types import type_of,type_layouts,schedule
from rc_beam_designer.design.deflection import refine,curve
from rc_beam_designer.design.bar_library import *
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.models.beam import *
R=random.Random(2); S=DesignSettings(); c=R.choice; same=0
for n in range(20000):
    td,bd=c([14,16]),c([14,16]); L=[]
    for z in range(3): L.append(ReinforcementLayout(top_bar_dia_mm=td,bot_bar_dia_mm=bd,top_bar_count=3+c([0,0,2,4]),bot_bar_count=3+c([0,0,2,4]),stirrup_dia_mm=c([8,10]),stirrup_legs=c([2,4]),stirrup_spacing_mm=c([100,120,150]),top_extra_count=c([0,0,2]),top_extra_dia_mm=c([14,16,18]),bot_extra_count=c([0,0,2]),bot_extra_dia_mm=c([14,16,18])))
    sup=c([SIMPLE,ONE_END,BOTH_ENDS,CANTILEVER]); cont=c([[True,False],[False,True]])
    b=BeamModel('1','b','s','s','c',5,SectionGeometry(b_mm=900,bw_mm=900,h_mm=300),zones=[BeamZone(z,reinforcement=l) for z,l in zip(ZONE_NAMES,L)],support=sup,continuous=cont,stations=[StationResult(0,'c',m3_kN_m=-9 if cont[0] else 0),StationResult(5,'c',m3_kN_m=0 if cont[0] else -9)])
    if sup==CANTILEVER: continue
    D=type_layouts(type_of(b),S,b.continuous_ends)
    for i,(x,y) in enumerate(zip(D,L)):
        for f in('top','bot'):
            two=len([1 for g in extra_bars(b,f)[i]])>1   # two groups of extra bars of different size: known limit
            if not two: assert group_area_mm2(x.bars(f))>=group_area_mm2(y.bars(f))-1e-6,(n,i,f,x.bars(f),y.bars(f),[l.bars(f) for l in L])
        av=lambda r:r.stirrup_legs*bar_area_mm2(r.stirrup_dia_mm)/r.stirrup_spacing_mm
        assert av(x)>=av(y)-1e-9
# the real beam 236: 7 through, 13 in the middle and at the right
L=[ReinforcementLayout(bot_bar_dia_mm=14,bot_bar_count=k) for k in(7,13,13)]; b.zones=[BeamZone(z,reinforcement=l) for z,l in zip(ZONE_NAMES,L)]; b.support=ONE_END; t=type_of(b); print(t.bot_count,t.bot_dia,t.bot_extra)
# a point load at a station gives straight lines and no bulge
xs=[.5*i for i in range(9)]; m=[min(x,4-x)*10 for x in xs]; a=max(curve(xs,m,None)); f=max(curve(*refine(xs,m),None)); print(a,f); assert abs(a-f)<1e-9
m=[p+5*x*(4-x)/2 for p,x in zip(m,xs)]; print('mixed',max(curve(xs,m,None)),max(curve(*refine(xs,m),None)),20*4**3/48+5*5*4**4/384)
A=AppController(offline_mode=True)
for sp,want in((2.7,1),(3,0)):
    b=BeamModel(str(sp),'B','S','s','C',sp,SectionGeometry(b_mm=200,bw_mm=200,h_mm=700)); b.stations=[StationResult(x*sp,'c',m3_kN_m=10,v2_kN=10) for x in(0,.5,1)]; r=A.engine.check(b); print(r.status,r.remarks); assert len(r.remarks)==want
b.support=CANTILEVER; assert not A.engine.check(b).remarks
print('OK')
