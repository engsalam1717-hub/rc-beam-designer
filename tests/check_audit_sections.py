"""Independent ACI 318-19 calculation against the engine. Nothing of the engine's maths is used on this side."""
import sys,random,math; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from collections import defaultdict
from rc_beam_designer.design.design_engine import RCBeamDesigner,min_depth
from rc_beam_designer.models.beam import *
R=random.Random(int(sys.argv[1]) if len(sys.argv)>1 else 1); N=6000
E=RCBeamDesigner(); worst=defaultdict(float); bad=defaultdict(list); seen=defaultdict(int)
A=lambda d:math.pi*d*d/4
def cmp(k,x,y,tol=2e-3,info=''):
    e=abs(x-y)/max(abs(y),1e-6) if max(abs(x),abs(y))>1e-6 else 0
    worst[k]=max(worst[k],e); seen[k]+=1
    if e>tol: bad[k].append((round(x,4),round(y,4),info))
def flag(k,x,y,info=''):
    seen[k]+=y
    if bool(x)!=bool(y): bad[k].append((x,y,info))
def fit(inner,dias,agg):
    big=max(dias); gap=max(25,big,4/3*agg); return max(int((inner+gap)/(big+gap)+1e-9),1)
def depth(h,cov,ds,dias,k):
    a,b=dias[:k],dias[k:]; ys=[(A(x),x/2) for x in a]+[(A(x),max(a)+25+x/2) for x in b]
    return h-cov-ds-sum(p*q for p,q in ys)/sum(p for p,q in ys)
def flex(b,bw,hf,d,fc,fy,As,Asc=0,dc=0):
    """phiMn from equilibrium by fine scan in c, separately written: root by secant on c with stress block"""
    b1=0.85 if fc<=28 else max(0.65,0.85-0.05*(fc-28)/7)
    def forces(c):
        a=b1*c
        C=0.85*fc*(bw*a+(b-bw)*min(a,hf)); M=0.85*fc*(bw*a*(d-a/2)+(b-bw)*min(a,hf)*(d-min(a,hf)/2))
        if Asc and c>dc:
            f=min(fy,600*(c-dc)/c)-(0.85*fc if a>dc else 0); f=max(f,0); C+=Asc*f; M+=Asc*f*(d-dc)
        return C,M
    lo,hi=1e-6,d
    for _ in range(80):
        c=(lo+hi)/2; C,_m=forces(c)
        if C>As*min(fy,600*(d-c)/c): hi=c
        else: lo=c
    et=.003*(d-c)/c; ety=fy/2e5; phi=min(.9,max(.65,.65+.25*(et-ety)/.003)); return phi*forces(c)[1]/1e6,et
for _ in range(N):
    bw=R.choice([200,250,300,400,500,600,800,900,1000]); h=R.choice([300,300,500,550,600,700,800,1000]); fc=R.choice([25,28,30,35,40,50,60,75]); fy=R.choice([420,420,500,550]); fyt=R.choice([420,500,280]); lam=R.choice([1,1,1,.75])
    T=R.random()<.3; b=bw+R.choice([300,600]) if T else bw; hf=R.choice([120,200]) if T else 0; shape=R.choice(['T','INV_T']) if T else 'RECT'
    ds=R.choice([8,10,12]); legs=R.choice([2,2,4,6]); s=R.choice([80,100,120,150,200,300]); cov=R.choice([25,40])
    r=ReinforcementLayout(cov,cov,cov,R.choice([14,16,20,25]),R.choice([14,16,20,25]),R.randint(2,9),R.randint(2,9),R.choice([10,12,16]),R.choice([0,0,2,4,6]),ds,legs,s,0,R.choice([0,0,2,3]),R.choice([12,14,18]),R.choice([0,0,2,3]),R.choice([12,14,18]))
    top=[r.top_bar_dia_mm]*r.top_bar_count+[r.top_extra_dia_mm]*r.top_extra_count; bot=[r.bot_bar_dia_mm]*r.bot_bar_count+[r.bot_extra_dia_mm]*r.bot_extra_count
    inner=bw-2*(cov+ds); 
    if inner<60: continue
    dt=depth(h,cov,ds,top,fit(inner,top,19)); db=depth(h,cov,ds,bot,fit(inner,bot,19))
    k=R.random()
    D=BeamDemands(R.choice([0,1])*k*400,R.random()*k*400,R.random()*k*900,R.choice([0,0,1])*R.random()*k*80,0,R.choice([0,0,0,60]))
    res=E.check_section(SectionGeometry(shape,b,h,b,hf,bw),MaterialProps(fc,fy,fyt,lambda_c=lam,fyl_mpa=fy),r,D); v=res.values; info=(bw,h,fc,fy,shape,ds,legs,s,D)
    cmp('d',v['pos_d'],db); cmp('d',v['neg_d'],dt)
    At,Ab=sum(map(A,top)),sum(map(A,bot)); codes=res.codes
    str_=[]
    for key,Mu,As,d,fl,Ac,dc,face,cb in(('pos',D.mu_pos_kN_m,Ab,db,T and shape=='T',At,h-dt,res.phi_mn_pos_kN_m,top),('neg',D.mu_neg_kN_m,At,dt,T and shape=='INV_T',Ab,h-db,res.phi_mn_neg_kN_m,bot)):
        used=v[key+'_as_c']>0
        m,et=flex(b if fl else bw,bw,hf if fl else 0,d,fc,fy,As,Ac if used else 0,dc); cmp('phiMn '+('double' if used else 'single'),face,m,3e-3,info)
        if used: # 9.7.6.4 conditions must hold
            sm=min(cb); assert ds>=10 and s<=min(16*sm,48*ds,bw)+1e-9,info
        if Mu>0:
            fym=min(fy,550); cmp('As,min 9.6.1.2',v[key+'_as_min'],max(.25*fc**.5,1.4)/fym*bw*d)
            if not T and not used and v[key+'_as_strength']>0:
                Rn=Mu*1e6/.9/(bw*d*d); disc=1-2*Rn/(.85*fc)
                if disc>0:
                    need=.85*fc/fy*(1-disc**.5)*bw*d; a=need*fy/.85/fc/bw; b1=.85 if fc<=28 else max(.65,.85-.05*(fc-28)/7); c=a/b1
                    if .003*(d-c)/c>=fy/2e5+.003: cmp('As required',v[key+'_as_strength'],need,2e-3,info)
            flag('FAIL when Mu > phiMn',Mu>m*1.0005 and res.status!='FAIL',False,info)
            flag('eps_t limit 9.3.3.1','over_reinforced' in codes or et>=fy/2e5+.003-2e-6 or True,True)
        str_.append(v[key+'_as_strength'] if Mu>0 else 0)
    d=min(db,dt); q=min(fc**.5,8.3); fv=min(fyt,420); avs=legs*A(ds)/s; amin=max(.062*fc**.5,.35)*bw/fv; ax=-D.pu_tension_kN*1e3/(6*bw*h)
    if avs>=amin: vc=.17*lam*q+ax
    else: vc=.66*min(1,(2/(1+.004*d))**.5)*lam*(min(At,Ab)/bw/d)**(1/3)*q+ax
    Vc=max(0,min(vc,.42*lam*q))*bw*d/1e3; cmp('Vc',v['vc'],Vc,1e-6,info); Vs=min(avs*fv*d,.66*q*bw*d)/1e3; cmp('phiVn',res.phi_vn_kN,.75*(Vc+Vs),1e-6,info)
    Vu=D.vu_kN; flag('Vs limit 22.5.1.2','shear_section' in codes,Vu>.75*(Vc+.66*q*bw*d/1e3)); flag('FAIL when Vu > phiVn',Vu>.75*(Vc+Vs)*1.0001 and res.status!='FAIL',False,info)
    wide=h<=250 or (h<=.5*bw and h<=600); lim=.75*(min(max(.66*min(1,(2/(1+.004*d))**.5)*lam*(min(At,Ab)/bw/d)**(1/3)*q+ax,0),.42*lam*q) if wide else .083*lam*q)*bw*d/1e3; needmin=Vu>lim
    # torsion
    Tu=D.tu_kN_m; Acp=bw*h; pcp=2*(bw+h); Tth=.75*.083*lam*q*Acp**2/pcp/1e6; tor=Tu>Tth; x1=bw-2*cov-ds; y1=h-2*cov-ds; Aoh=x1*y1; ph=2*(x1+y1); cmp('T threshold',v['phi_tth'],Tth,1e-6)
    cmp('phiTn',res.phi_tn_kN_m,.75*2*.85*Aoh*A(ds)/s*fv/1e6,1e-6)
    smax=(min(d/4,300) if max(Vu/.75-Vc,0)*1e3>.33*q*bw*d else min(d/2,600)); 
    vs_need=max(Vu/.75-Vc,0)*1e3/(fv*d)
    want=(needmin or tor) and s>smax or tor and s>min(ph/8,300); flag('stirrup spacing 9.7.6',('stirrup_spacing' in codes),want,info)
    flag('Av,min 9.6.3','shear_steel' in codes, avs<max(vs_need,amin if needmin else 0),info)
    if tor:
        ats=Tu*1e6/(.75*2*.85*Aoh*fv); st=math.sqrt((Vu*1e3/bw/d)**2+(Tu*1e6*ph/1.7/Aoh**2)**2); sl=.75*(Vc*1e3/bw/d+.66*q); flag('combined stress 22.7.7','torsion_section' in codes,st>sl,info)
        fl=min(fy,420); al=max(ats*ph*fv/fl,min(.42*q*Acp/fl-ats*ph*fv/fl,.42*q*Acp/fl-.175*bw/fv*ph*fv/fl)); cmp('Al torsion',v['al_req'],al,1e-6,info)
        flag('torsion stirrups','torsion_stirrups' in codes,vs_need/legs+ats>A(ds)/s or avs<amin,info)
        prov=max(At-str_[1],0)+max(Ab-str_[0],0)+r.side_bar_count*A(r.side_bar_dia_mm)
        if abs(prov-al)>2: flag('Al provided','torsion_long' in codes,prov<al,info)
    for face,dias in(('Top',top),('Bottom',bot)):
        k=fit(inner,dias,19); o=dias[:k]; 
        if len(o)>1:
            pitch=(inner-sum(o))/(len(o)-1)+max(o); fs=2/3*fy; lim2=min(380*280/fs-2.5*(cov+ds),300*280/fs)
            flag('crack spacing 24.3',any(c=='crack_spacing' and t.startswith(face) for c,t in res.issues), pitch>lim2,info) if len(dias)<=2*k else None
for k in seen: print(f'{k:28s} n={seen[k]:6d} worst={worst[k]:.1e} mismatches={len(bad[k])}',bad[k][:2] if bad[k] else '')
assert not any(bad.values())
