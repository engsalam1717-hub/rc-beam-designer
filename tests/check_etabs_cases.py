import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from types import SimpleNamespace as N
from rc_beam_designer.integrations.etabs_client import *
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design.office_types import office_types
L=4.3; XS=[L*i/10 for i in range(11)]
def model(cases, pats, results, w, shape='cont', combos=('UDConS1','UDConS2')):
    """cases: name -> {pattern: sf} or None; w: pattern -> kN/m"""
    st=N(sel=[])
    def M(q,x):
        if shape=='simplehog': return -q*x*(L-x)/2
        if shape=='cant': return -q*(L-x)**2/2
        return q*x*(L-x)/2-q*L*L/11
    com={'UDConS1':{c:1.4 for c in cases if c!='Live' and cases[c]},'UDConS2':{**{c:1.4 for c in cases if c!='Live' and cases[c]},'Live':1.7},'UDConS3':{'EQ':1}}
    def q(n): return sum(f*w[p] for p,f in cases[n].items())
    def ff(name,_):
        rows=[(x,n) for n in st.sel if n in results for x in XS]
        val=lambda n,x: M(q(n),x) if n in cases else sum(f*M(q(c),x) for c,f in com[n].items())
        k=len(rows); z=[0.0]*k
        return [k,[name]*k,[r[0] for r in rows],z,z,[r[1] for r in rows],z,z,z,[20.0]*k,z,z,z,[val(n,x) for x,n in rows],0]
    ok=lambda *a:0
    return N(GetPresentUnits=lambda:6,SetPresentUnits=ok,GetModelFilename=lambda:'x.EDB',
     RespCombo=N(GetNameList=lambda:[len(combos),combos,0],GetCaseList=lambda n:[1,[0]*len(com[n]),list(com[n]),list(com[n].values()),0]),
     LoadCases=N(GetNameList=lambda:[1,list(cases),0],StaticLinear=N(GetLoads=lambda n:[len(cases[n]),['Load']*len(cases[n]),list(cases[n]),list(cases[n].values()),0] if cases[n] is not None else [0,None,None,None,1])),
     LoadPatterns=N(GetNameList=lambda:[1,list(pats),0],GetLoadType=lambda n:[pats[n],0]),
     Results=N(Setup=N(DeselectAllCasesAndCombosForOutput=lambda:(st.sel.clear(),0)[1],SetCaseSelectedForOutput=lambda n:(st.sel.append(n),0)[1],SetComboSelectedForOutput=lambda n:(st.sel.append(n),0)[1]),FrameForce=ff),
     SelectObj=N(GetSelected=lambda:[1,[2],['1'],0]),
     FrameObj=N(GetDesignOrientation=lambda n:[2,0],GetDesignProcedure=lambda n:[2,0],GetLabelFromName=lambda n:['B1','S',0],GetSection=lambda n:['HB','',0],GetPoints=lambda n:['a','b',0],GetReleases=lambda n:[[False]*6,[False]*6,[0]*6,[0]*6,0],GetSupports=lambda n:[None,0,None,0,0]),
     PointObj=N(GetCoordCartesian=lambda p:[0.0 if p=='a' else L,0.0,0.0,0],GetConnectivity=lambda p:[0,[],[],[],0],GetRestraint=lambda p:[[False]*6,0],GetSpring=lambda p:[(),1]),
     PropFrame=N(GetRectangle=lambda s:['','C30',.3,.5,0],GetRebarBeam=lambda s:['R','R',0]),
     PropMaterial=N(GetOConcrete=lambda c:[30000.0,False,0],GetORebar=lambda r:[420000.0,0]))
class C(EtabsClient):
    def connect(self): pass
def run(m,combos):
    c=AppController(offline_mode=True); c.offline_mode=False; e=C(); e.sap_model=m; c.etabs=e; c.data.types=office_types()
    ids,msg=c.import_beams(combos); return c,msg
P={'O.W':1,'FC':2,'Wall':2,'LL':3}; W={'O.W':4,'FC':3,'Wall':5,'LL':6}
std={'Dead':{'O.W':1},'FC':{'FC':1},'Wall':{'Wall':1},'Live':{'LL':1},'Modal':None}
def dl(c): r=c.beams[0].service[5]; f=XS[5]*(L-XS[5])/2-L*L/11; return round(r[1]/f,3),round(r[2]/f,3)
c,msg=run(model(std,P,{*std,'UDConS1','UDConS2'},W),['UDConS1','UDConS2']); assert dl(c)==(12,6),dl(c); assert not any('WARN' in m for m in msg); print(c.beams[0].notes)
print([(i.name,i.ultimate) for i in c.etabs.list_combos()]); assert all(i.ultimate for i in c.etabs.list_combos())
# factored case, and one case for several patterns
c,_=run(model({'D':{'O.W':1.2},'SD':{'FC':1,'Wall':1},'Live':{'LL':1}},P,{'D','SD','Live','UDConS1','UDConS2'},W),['UDConS2']); assert dl(c)==(12,6)
# same-named case that holds other patterns must not be counted twice
c,_=run(model({'O.W':{'O.W':1},'All':{'O.W':1,'FC':1,'Wall':1},'FC':{'FC':1},'Wall':{'Wall':1},'Live':{'LL':1}},P,{'O.W','All','FC','Wall','Live','UDConS1','UDConS2'},W),['UDConS2']); assert dl(c)==(12,6)
# pattern without a case: no silent result
c,m=run(model({'FC':{'FC':1},'Wall':{'Wall':1},'Live':{'LL':1}},P,{'FC','Wall','Live','UDConS1','UDConS2'},W),['UDConS2']); assert not c.beams[0].service; print(m)
# case not run, combo not run
c,m=run(model(std,P,{'FC','Wall','Live','UDConS1','UDConS2'},W,combos=('UDConS1','UDConS2','UDConS3')),['UDConS1','UDConS2','UDConS3']); assert not c.beams[0].service; print(m)
for sh,want in (('simplehog','Simply supported'),('cant','Cantilever'),('cont','Simply supported')):
    c,m=run(model(std,P,{*std,'UDConS1','UDConS2'},W,sh),['UDConS2']); assert c.beams[0].support==want,(sh,c.beams[0].support)
names={'UDConS1':1,'DConS4':1,'UDStlS2':1,'UDConD1':0,'DStlD2':0,'SERVICE':0,'ULS':1,'SLS1':0}
for n,u in names.items(): assert EtabsClient._looks_ultimate(n,{n:[(0,'D',1.0)]})==bool(u),n
# Assign Types and deflection
a=AppController(offline_mode=True); from rc_beam_designer.models.beam import *; from rc_beam_designer.integrations.offline_data import _stations,_service; from rc_beam_designer.design.zones import update_zones
a.data.types=office_types(); got=[]
for k in (1,3.5,9):
    b=BeamModel(str(k),'B','S','s','C',4.3,SectionGeometry(b_mm=500,h_mm=300,bw_mm=500),stations=_stations(4.3,38,.5),service=[[x,d*k,l*k] for x,d,l in _service(4.3,38)],support=ONE_END)
    update_zones(b,a.settings.ratios); a.beams.append(b); f=a.assign_type(b.id); got.append((k,b.beam_type,a.results[b.id].status,f,b.design_note))
print(got); assert [g[1:3] for g in got]==[('HB8','PASS'),('HB9','PASS'),('HB8','FAIL')]
print('OK')
