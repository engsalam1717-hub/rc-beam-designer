import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import tempfile; OUT=tempfile.mkdtemp()
from PySide6.QtWidgets import QApplication
app=QApplication([])
from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.ui.types_dialog import BeamTypesDialog
from rc_beam_designer.utils.self_test import run
c=AppController(offline_mode=True); c.data.types=office_types()
d=BeamTypesDialog(c); assert d.read()==office_types(); d.show(); d.grab().save(OUT+'/dialog.png')
run(OUT+'/st'); print('self test OK')
