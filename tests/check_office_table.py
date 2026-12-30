import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import math,re,ezdxf,random
from collections import Counter,defaultdict
from dataclasses import replace
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.design.types import *
from rc_beam_designer.design.quantities import beam_quantities
from rc_beam_designer.models.beam import *
from rc_beam_designer.design.zones import update_zones
S=DesignSettings()
# grades are in order of weight, so the lightest that passes is the first that passes
for key in {(t.b_mm,t.h_mm,t.cantilever) for t in office_types()}:
  for L in (3.0,4.0,4.0000001,4.01,6.0):
    rows=[t for t in office_types() if t.name!='B20' and (t.b_mm,t.h_mm,t.cantilever)==key and t.suits_length(L)]
    if not key[2]:
        first=rows[0]; assert (first.bot_dia==16)==(L>4.005),(key,L,first)
    for support in (SIMPLE,ONE_END,BOTH_ENDS) if not key[2] else (CANTILEVER,):
        w=[]
        for t in rows:
            b=BeamModel('x','x','x','x','x',L,SectionGeometry(b_mm=key[0],h_mm=key[1],bw_mm=key[0]),support=support,start_m=(0,0,0),end_m=(L,0,0))
            for z,r in zip(b.zones,type_layouts(t,S,b.continuous_ends)): z.reinforcement=r
            w.append(beam_quantities(b,S.ratios).steel_total_kg)
        assert w==sorted(w) and len(set(w))==len(w),(key,L,support,w)
print('grade order = weight order, 4 m rule OK')
c=AppController(offline_mode=True); c.new_project(); c.data.types=office_types()
# project save/open and saved defaults
import json,tempfile,pathlib
from rc_beam_designer.app import project_io
p=pathlib.Path(tempfile.mkdtemp()); c.save_project(p/'a.rcbeam'); c.open_project(p/'a.rcbeam'); assert c.types==office_types()
project_io.save_types(p/'t.json',office_types()); assert project_io.load_types(p/'t.json')==office_types()
j=json.loads((p/'t.json').read_text()); 
def strip(o):
    if isinstance(o,dict): return {k:strip(v) for k,v in o.items() if k not in('over_m','up_to_m')}
    return [strip(x) for x in o] if isinstance(o,list) else o
(p/'old.json').write_text(json.dumps(strip(j))); assert project_io.load_types(p/'old.json')[0].up_to_m==0
print('save/open OK, old files open')
