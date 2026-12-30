"""A beam in several elements: every inner station twice, some a hair apart; earthquake combo that turns a cantilever's moment."""
import sys; sys.path[:0]=[str(__import__('pathlib').Path(__file__).resolve().parents[1]),str(__import__('pathlib').Path(__file__).resolve().parent)]
import check_etabs_cases as t3
from check_etabs_cases import *
L=t3.L; XS=t3.XS
def split(m,jump=0.0,shift=0.0):
    raw=m.Results.FrameForce
    def ff(n,k):
        r=raw(n,k); cols=[list(c) if isinstance(c,list) else c for c in r]; out=[[] for _ in cols]
        for i in range(r[0]):
            twice=0<cols[2][i]<L-1e-9
            for e in range(2 if twice else 1):
                for j,c in enumerate(cols):
                    if isinstance(c,list):
                        v=c[i]
                        if j==2 and e: v+=shift
                        if j==13: v+=(jump if e else -jump) if twice else 0
                        out[j].append(v)
        n2=len(out[2]); return [n2,*out[1:-1],0]
    m.Results.FrameForce=ff; return m
args=(std,P,{*std,'UDConS1','UDConS2'},W)
one,_=run(model(*args),['UDConS1','UDConS2'])
for j,s in((0,0),(1.2,0),(0,1e-4),(0.5,-6e-5)):
    c,msg=run(split(model(*args),j,s),['UDConS1','UDConS2']); a,b=c.beams[0].service,one.beams[0].service
    assert len(a)==len(b)==11 and all(abs(p-q)<1e-3 for x,y in zip(a,b) for p,q in zip(x,y)),(j,s,a[:3],b[:3])
    da,db=c.results['1'].deflection.long_term_mm,one.results['1'].deflection.long_term_mm; assert abs(da/db-1)<1e-3; assert c.beams[0].demands.vu_kN==one.beams[0].demands.vu_kN
# cantilever: same reading with and without a combination that gives it sagging moment
m=model(*args,shape='cant',combos=('UDConS1','UDConS2','UDConS3'))
raw=m.Results.FrameForce; pick=m.Results.Setup.SetComboSelectedForOutput; sel=[]
def choose(n): sel.append(n); return pick(n)
def ff(n,k):
    r=raw(n,k)
    if 'UDConS3' in sel and 'Dead' not in r[5]:
        for x in XS:
            for col,v in zip(r[1:-1],(n,x,0.,0.,'UDConS3',0.,0.,0.,20.,0.,0.,0.,30.*(1-x/L))): col.append(v)
        r[0]=len(r[2])
    return r
# columns share list objects in the simple model, so give each its own
def own(n,k):
    r=raw2(n,k); return [r[0],*[list(c) for c in r[1:-1]],0]
raw2=raw; raw=own; m.Results.FrameForce=ff; m.Results.Setup.SetComboSelectedForOutput=choose
c1,_=run(m,['UDConS1','UDConS2']); s1=c1.beams[0].support; c2,_=run(m,['UDConS1','UDConS2','UDConS3']); print(s1,'|',c2.beams[0].support,'Mu+',c2.beams[0].demands.mu_pos_kN_m); assert s1==c2.beams[0].support=='Cantilever' and c2.beams[0].demands.mu_pos_kN_m>1
print('split stations OK')
