import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import tempfile; OUT=tempfile.mkdtemp()
import math
from types import SimpleNamespace as N
from contextlib import contextmanager
from rc_beam_designer.models.beam import *
from rc_beam_designer.app import project_io
from rc_beam_designer.integrations import model_check as mc
from rc_beam_designer.integrations.etabs_client import EtabsClient, ComboInfo
m=MaterialProps(fc_mpa=30,fy_mpa=420)
near=lambda a,b,t=.2: abs(a-b)<t or sys.exit(f'{a} != {b}')
# ---- model check with the real answers of the model
F="Name IsAuto XDir XDirPlusE XDirMinusE YDir YDirPlusE YDirMinusE R Omega Cd I SDS SD1 TUsed CoeffUsed WeightUsed BaseShear".split()
c0=["2.5","3","2.5","1","0.238933","0.0688"]
rows=[["EQx","No","Yes","Yes","Yes","No","No","No",*c0,None,None,None,None],["EQx(1/3)","Yes","Yes","No","No","No","No","No",*c0,"0.849","0.032402","13514.2025","437.8916"],
["EQy","No","No","No","No","Yes","Yes","Yes",*c0,None,None,None,None],["EQy(1/3)","Yes","No","No","No","Yes","No","No",*c0,"0.685","0.040155","13514.2025","542.6635"]]
sel={'out':['Dead'],'combo':[],'disp':['Dead','Live']}
names=['Dead','Live','EQx','EQy','Response X','Response Y','WindX','~P','Modal']
types={'Dead':[1,0,1,0,0,0],'Live':[1,0,3,0,0,0],'EQx':[1,0,5,0,0,0],'EQy':[1,0,5,0,0,0],'Response X':[4,0,5,0,0,0],'Response Y':[4,0,5,0,0,0],'WindX':[1,0,6,0,0,0],'~P':[2,1,1,0,2,0],'Modal':[3,2,8,0,0,0]}
class Setup:
    def DeselectAllCasesAndCombosForOutput(s): sel['out'],sel['combo']=[],[]; return 0
    def SetCaseSelectedForOutput(s,c):
        sel['out'].append(c); c in sel['disp'] or sel['disp'].append(c); return 0
    def SetComboSelectedForOutput(s,c): sel['combo'].append(c); return 0
    def GetCaseSelectedForOutput(s,c): return [c in sel['out'],0]
    def GetComboSelectedForOutput(s,c): return [c in sel['combo'],0]
B={'EQx':(-437.9,0),'Response X':(402.11,90.28),'Response Y':(86.52,496.3)}
def base():
    o=sel['out']; return [len(o),tuple(o),('Max',)*len(o),(0.,)*len(o),tuple(B[c][0] for c in o),tuple(B[c][1] for c in o),*[(0.,)*len(o)]*7,0]
rs={'Response X':('U1',4.6015),'Response Y':('U2',4.4079)}
mods={'A':.35,'B':.5}; frames={'1':'A','2':'B','3':'A'}
class C: pass
def setd(x): sel['disp']=list(x); return [x,0]
ov=lambda n,i:[3.0,False,0]
model=N(Analyze=N(GetCaseStatus=lambda:[9,names,[4]*6+[1,4,4],0]),
 LoadCases=N(GetTypeOAPI_1=lambda n:types[n],GetNameList=lambda *a:[9,names,0],ResponseSpectrum=N(GetLoads=lambda n:[1,(rs[n][0],),('f',),(rs[n][1],),('Global',),(0.,),0])),
 RespCombo=N(GetNameList=lambda *a:[0,(),0]),Results=N(Setup=Setup(),BaseReact=base),
 DatabaseTables=N(GetAvailableTables=lambda:[1,(mc.SEISMIC_TABLE+'ASCE 7-16','x'),('',''),(0,0),0],GetTableForDisplayArray=lambda k,f,g:[F,1,F,4,[v for r in rows for v in r],0],GetLoadCasesSelectedForDisplay=lambda:[2,sel['disp']+[None],0],SetLoadCasesSelectedForDisplay=setd),
 PropFrame=N(GetModifiers=lambda s:[(1,1,1,1e-5,mods[s],mods[s],1,1),0]),
 FrameObj=N(GetNameList=lambda *a:[3,list(frames),0],GetSection=lambda n:[frames[n],'',0],GetModifiers=lambda n:[(1,)*8,0]),
 DesignConcrete=N(GetCode=lambda:['ACI 318-19',0],ACI318_19=N(GetOverwrite=ov)))
cl=EtabsClient.__new__(EtabsClient); cl.sap_model=model
S=[(2,'1'),(2,'3'),(5,'F1')]; before=list(S)
model.SelectObj=N(GetSelected=lambda:[len(S),tuple(a for a,_ in S),tuple(b for _,b in S),0])
def mk(k): return lambda n,on,i: (S.append((k,n)),0)[1]
model.FrameObj.SetSelected=mk(2); model.AreaObj=N(SetSelected=mk(5)); model.View=N(RefreshView=lambda a,b:0)
_t=model.DatabaseTables.GetTableForDisplayArray
def wipe(*a): S.clear(); return _t(*a)
model.DatabaseTables.GetTableForDisplayArray=wipe
cl._require_concrete_beam=lambda n:None
@contextmanager
def rd(): yield
cl._reading=rd; cl.load_cases=cl._read_cases()
combos=[ComboInfo('U1','x',True,['Dead','Live','EQx','EQy'],[]),ComboInfo('U2','x',True,['Dead','WindX'],['WindX'])]
chk=cl.check_model(combos,1.0)
for i in chk.items: print(i.level,'|',i.title,'|',i.text)
for a,b2 in zip(*[d.rows() for d in chk.seismic]): print(a[0],'|',a[1],'|',b2[1])
assert S==before,S
assert sel=={'out':['Dead'],'combo':[],'disp':['Dead','Live']},sel
x,y=chk.seismic; near(x.scale_needed,5.011,.002); near(y.scale_needed,4.820,.001)
assert cl.check_model(combos,.85).seismic[0].enough
from PySide6.QtWidgets import QApplication; app=QApplication([])
from rc_beam_designer.ui.model_check_dialog import ModelCheckDialog
from rc_beam_designer.ui.dialogs import ComboDialog, DesignSettingsDialog
from rc_beam_designer.models.beam import DesignSettings
w=ModelCheckDialog(chk,'3D-Model.EDB',True); w.show(); app.processEvents(); w.grab().save(OUT+'/mc.png')
ComboDialog(combos,[],None)
s=DesignSettingsDialog(DesignSettings(spectrum_limit=.85),[600]); s.show(); app.processEvents(); s.grab().save(OUT+'/set.png')
print('OK')

from pathlib import Path
from rc_beam_designer.design.design_engine import RCBeamDesigner
o=project_io.load(Path(__file__).parent/'data'/'older_version.rcbeam'); assert o.settings.spectrum_limit==.85 and not hasattr(o.beams[0],'ends')
print(RCBeamDesigner.from_settings(o.settings).check(o.beams[0]).warnings if hasattr(RCBeamDesigner,'from_settings') else ''); print('OK3')
