"""Deflection, minimum depth and development length against closed forms worked out here."""
import sys,math,random; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from rc_beam_designer.design.design_engine import RCBeamDesigner,min_depth
from rc_beam_designer.design.deflection import DeflectionRules,section,refine,curve
from rc_beam_designer.design.development import development_length
from rc_beam_designer.models.beam import *
A=lambda n,d:n*math.pi*d*d/4; R=random.Random(5); w=0; n=0
E=RCBeamDesigner(deflection=DeflectionRules())
def ig_icr(b,h,d,As,dc,Asc,fc):
    m=2e5/(4700*fc**.5); B=m*As+(m-1)*Asc; C=m*As*d+(m-1)*Asc*dc; x=(-B+math.sqrt(B*B+2*b*C))/b
    if x<dc: B,C=m*As,m*As*d; x=(-B+math.sqrt(B*B+2*b*C))/b; Asc=0
    return b*h**3/12, b*x**3/3+m*As*(d-x)**2+(m-1)*Asc*(x-dc)**2
def Ie(M,b,h,I,fc): 
    Mc=.62*fc**.5*b*h*h/6*2/3; return I[0] if abs(M)<=Mc else I[1]/(1-(Mc/M)**2*(1-I[1]/I[0]))
W={}
for _ in range(400):
    b,h=R.choice([(200,600),(500,300),(800,300),(200,700)]); fc=R.choice([28,30,35]); L=R.uniform(2,7); D,Lv=R.uniform(3,40),R.uniform(1,15)
    nt,nb=R.randint(3,6),R.randint(3,6); r=ReinforcementLayout(40,40,40,14,16,nt,nb,stirrup_dia_mm=8,bars_per_layer=6)
    case=R.choice(['simple','fixed','cant'])
    NS=int(sys.argv[1]) if len(sys.argv)>1 else 200; xs=[L*i/NS for i in range(NS+1)]
    m={'simple':lambda q,x:q*x*(L-x)/2,'fixed':lambda q,x:q*x*(L-x)/2-q*L*L/12,'cant':lambda q,x:-q*(L-x)**2/2}[case]
    bm=BeamModel('1','b','s','s','c',L,SectionGeometry(b_mm=b,h_mm=h,bw_mm=b),MaterialProps(fc),zones=[BeamZone(z,reinforcement=r) for z in ZONE_NAMES],support={'simple':SIMPLE,'fixed':BOTH_ENDS,'cant':CANTILEVER}[case],
       service=[[x,m(D,x),m(Lv,x)] for x in xs],stations=[StationResult(x,'c',m3_kN_m=m(D+Lv,x)) for x in xs],continuous=[case!='simple',case=='fixed'])
    x=E.check(bm).deflection; db,dt=h-48-8,h-48-7; Ab,At=A(nb,16),A(nt,14)
    P=ig_icr(b,h,db,Ab,h-dt,At,fc); Ng=ig_icr(b,h,dt,At,h-db,Ab,fc); Ec=4700*fc**.5
    def defl(q,qi):
        if case=='simple': I=Ie(qi*L*L/8*1e6,b,h,P,fc); k=5/384
        elif case=='cant': I=Ie(qi*L*L/2*1e6,b,h,Ng,fc); k=1/8
        else: I=(Ie(qi*L*L/24*1e6,b,h,P,fc)+Ie(qi*L*L/12*1e6,b,h,Ng,fc))/2; k=1/384
        return k*q*(L*1e3)**4/(Ec*I)
    T=defl(D+Lv,D+Lv); dd=defl(D,D); live=T-dd; rho=(Ab/(b*dt) if case=='cant' else At/(b*db)); lam=2/(1+50*rho); lt=lam*defl(D+.25*Lv,D+Lv)+live
    for a,c in((x.total_mm,T),(x.dead_mm,dd),(x.live_mm,live),(x.long_term_mm,lt)):
        e=abs(a-c)/max(T,1e-9); w=max(w,e); n+=1; W[case]=max(W.get(case,(0,)),((c-a)/c if c else 0,L))
    
    dv={'simple':16,'fixed':21,'cant':8}[case]; assert abs(min_depth(bm)-L*1e3/dv)<1e-6
print('deflection cases',n,'worst error',w)
b1=BeamModel('1','b','s','s','c',5,support=ONE_END); print('one end',min_depth(b1),5000/18.5)
b1.materials.fy_mpa=500; print(min_depth(b1),5000/18.5*(.4+500/700))
for d in(14,16,20,25):
    for top in(0,1):
        want=max(300,420*(1.3 if top else 1)*d/((2.1 if d<=20 else 1.7)*30**.5)); got=development_length(d,MaterialProps(30),bool(top)); assert abs(got-want)<1e-6
print('ld OK')
print(W)
assert w<0.01
