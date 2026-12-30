"""The main window with nine simulated beams, for the checks of the window."""
import sys,time,math; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import tempfile; OUT=tempfile.mkdtemp()
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtCore import Qt,QTimer,QPoint
from PySide6.QtTest import QTest
app=QApplication([])
from rc_beam_designer.ui.theme import apply_theme; apply_theme(app)
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.design.zones import update_zones
from rc_beam_designer.design.reasons import *
from rc_beam_designer.integrations.offline_data import _stations,_service
from rc_beam_designer.models.beam import *
from rc_beam_designer.ui.main_window import MainWindow
from rc_beam_designer.ui.choose_type_dialog import ChooseTypeDialog
from rc_beam_designer.ui.beam_table_model import *
c=AppController(offline_mode=True); w=MainWindow(c); w.resize(1700,900)
c.remove_beams([b.id for b in c.beams]); c.data.types=office_types()
def add(i,b,h,L,q,sup,tor=0.5):
    m=BeamModel(str(i),f'B{i}','G.F',f'{b}x{h}','C30',L,SectionGeometry(b_mm=b,h_mm=h,bw_mm=b),stations=_stations(L,q,tor),service=_service(L,q),support=sup,start_m=(0,i,0),end_m=(L,i,0))
    m.imported_materials=m.materials; update_zones(m,c.settings.ratios); c.beams.append(m); c.check(m.id)
for i,a in enumerate([(200,700,3.5,30,ONE_END),(200,700,4.18,45,BOTH_ENDS),(200,700,5.1,90,ONE_END),(500,300,4.3,40,ONE_END),(500,300,4.0,75,SIMPLE),(800,300,3.9,60,SIMPLE),(200,700,3.4,300,ONE_END),(200,550,3.4,60,SIMPLE,14)],1): add(i,*a)
add(9,500,300,4.3,38,ONE_END); c.beams[-1].service=[[x,d*3.5,l*3.5] for x,d,l in c.beams[-1].service]; c.check('9')
