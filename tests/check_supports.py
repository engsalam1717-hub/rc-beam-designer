"""Support rule on simulated joints."""
import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from types import SimpleNamespace as N
from rc_beam_designer.integrations.etabs_client import *
P={}; F={}; RS=set(); W={}
def beam(n,a,b,o=2,r=(0,0)): F[n]=(a,b,o,r)
def mk():
    def conn(p):
        l=[n for n,f in F.items() if p in f[:2]]; return [len(l),[2]*len(l),l,[1]*len(l),0]
    def rel(n): r=F[n][3]; return [[False]*5+[bool(r[0])],[False]*5+[bool(r[1])],[0]*6,[0]*6,0]
    c=EtabsClient(); c.sap_model=N(FrameObj=N(GetPoints=lambda n:[*F[n][:2],0],GetDesignOrientation=lambda n:[F[n][2],0],GetReleases=rel,GetSupports=lambda n:[*W.get(n,[None,0,None,0]),0],GetLabelFromName=lambda n:['B'+n,'S',0]),
      PointObj=N(GetConnectivity=conn,GetCoordCartesian=lambda p:[*P[p],0],GetRestraint=lambda p:[[False,False,p in RS]+[False]*3,0],GetSpring=lambda p:[(),1])); return c
def st(f): return [StationResult(x,'c',m3_kN_m=f(x)) for x in (0,1,2,3,4)]
sag=st(lambda x:x*(4-x)-2); hog=st(lambda x:-(4-x)**2); hog2=st(lambda x:-x*(4-x)*1.); zero=st(lambda x:-(x>3)*0-(x*(4-x)))
def ask(n,s=sag):
    notes=[]; c=mk(); r=c._support(n,s,notes); return r[0],r[1],notes
def reset():
    P.clear();F.clear();RS.clear();W.clear()
    for i in range(5): P[f'p{i}']=(4.*i,0.,3.); P[f'd{i}']=(4.*i,0.,0.); P[f'q{i}']=(4.*i,3.,3.)
def cols(*k):
    for i in k: beam(f'c{i}',f'd{i}',f'p{i}',1)
reset(); cols(0,1,2,3)
for i in range(3): beam(str(i),f'p{i}',f'p{i+1}')
assert ask('0')[:2]==(ONE_END,[False,True]) and ask('1')[0]==BOTH_ENDS and ask('2')[:2]==(ONE_END,[True,False]); print(ask('1')[2],ask('0')[2])
F['1']=('p1','p2',2,(1,0)); assert ask('1')[:2]==(ONE_END,[False,True]); assert ask('0')[0]==SIMPLE; print(ask('1')[2])   # own release, then the neighbour's release
F['1']=('p1','p2',2,(1,1)); assert ask('1')[0]==SIMPLE and ask('2')[0]==SIMPLE
reset(); cols(0,1); beam('0','p0','p1'); beam('1','p1','p2'); assert ask('1',hog)[0]==CANTILEVER; print(ask('1',hog)[2]); assert ask('0')[0]==ONE_END   # overhang and its back span
reset(); cols(0); beam('0','p1','p0'); r=ask('0',st(lambda x:-x*x)); assert r[0]==CANTILEVER; print(r[2])   # fixed to a column only, free at the start
reset(); cols(0,1); beam('0','p0','p1',2,(1,1)); assert ask('0',hog2)[0]==SIMPLE and ask('0',hog)[0]==SIMPLE   # hogging between two columns is no cantilever
reset(); cols(0,2); beam('0','p0','p1'); beam('1','p1','p2'); r=ask('0'); print(r); assert 'no support' in r[2][0]   # one span in two parts
beam('x','q1','p1'); r=ask('0'); assert r[0]==ONE_END and len(r[2])==1; print(r[2])   # now a beam crosses there
reset(); cols(0); beam('0','p0','p1',2,(0,1)); W['0']=['c0',2,'T',2]; F['T']=('q0','q3',2,(0,0)); r=ask('0'); assert r[0]==SIMPLE; print(r[2])   # rests on a beam that passes over
W['0']=['c0',2,'w1',5]; r=ask('0',hog); assert r[0]==SIMPLE and 'wall' in r[2][0]
reset(); RS.add('p1'); cols(0); beam('0','p0','p1'); assert 'restraint' in ask('0',hog)[2][0]
print('OK')
# joints of the real model: short span between two columns with hogging all along is no cantilever
reset(); cols(0,1,2); beam('7','p0','p1'); beam('8','p1','p2',2,(0,1)); r=ask('8',hog); assert r[0]==ONE_END and r[1]==[True,False]; print(r[2])
reset(); cols(1); beam('140','p0','p1',2,(1,0)); beam('139','p1','p2'); beam('141','q0','p0',2,(1,0)); r=ask('140',st(lambda x:-x*x)); assert r[0]==CANTILEVER; print(r[2])
print('OK real joints')
