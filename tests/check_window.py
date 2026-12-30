import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from simulated_window import *
for b in c.beams: c.assign_type(b.id)
w.refresh(); w.show(); app.processEvents()
seen=set()
for b in c.beams:
    r=c.results[b.id]; txt=reason_text(b,r); print(b.label,b.beam_type,r.status,'|',txt)
    assert (txt=='-')==(r.status=='PASS')
    if r.status=='FAIL':
        assert any(x.fails for x in reasons(b,r)); t=time.time(); print('   fix:',c.fix_advice(b.id),f'{time.time()-t:.2f}s')
# every type on every beam: FAIL always explained, REVIEW never called failure
n=0
for b in c.beams:
    for o in c.type_options([b.id]):
        tb,r=o.trials[0]; rs=reasons(tb,r); n+=1
        assert any(x.fails for x in rs)==(r.status=='FAIL'),(b.label,o.type.name,r.status,rs,r.warnings)
        assert (r.status=='PASS')==(not rs),(r.status,rs)
print('explained',n)
# single click on Type cell
def row_of(i): 
    s=next(r for r,b in enumerate(w.model.beams) if b.id==i); return w.proxy.mapFromSource(w.model.index(s,TYPE_COLUMN))
def pick(name,shot=None):
    def f():
        d=app.activeModalWidget(); assert isinstance(d,ChooseTypeDialog),d
        if shot: d.grab().save(shot)
        d.table.selectRow(d.names.index(name)); d.accept()
    QTimer.singleShot(300,f)
def click(i,mod=Qt.NoModifier): QTest.mouseClick(w.table.viewport(),Qt.LeftButton,mod,w.table.visualRect(row_of(i)).center()); QTest.qWait(700)
pick('B11',OUT+'/choose.png'); click('3')
b=c.get_beam('3'); print(b.beam_type,b.design_mode,c.results['3'].status,'|',reason_text(b,c.results['3'])); assert (b.beam_type,b.design_mode)==('B11','Manual')
assert w.selected_ids()==['3']
w.grab().save(OUT+'/main.png'); w.table.clearSelection(); w._select_ids(['9']); app.processEvents(); w.grab().save(OUT+'/main9.png')
# several beams
w.table.clearSelection(); w._select_ids(['1','2','7']); pick('B15',OUT+'/choose3.png'); click('2')
assert all(c.get_beam(i).beam_type=='B15' and c.get_beam(i).design_mode=='Manual' for i in '127'), [c.get_beam(i).beam_type for i in '127']
# ctrl click only selects
w.table.clearSelection(); w._select_ids(['1']); click('2',Qt.ControlModifier); assert app.activeModalWidget() is None
# automatic assignment asks first and keeps
w.table.clearSelection()
def keep():
    m=app.activeModalWidget(); print('asks:',m.text()); [x for x in m.buttons() if 'Keep' in x.text()][0].click()
QTimer.singleShot(200,keep); w.on_assign_types(); assert c.get_beam('3').beam_type=='B11' and c.get_beam('4').design_mode!='Manual'
QTimer.singleShot(200,keep); w.on_auto_design(); assert c.get_beam('3').beam_type=='B11'
# mixed sizes
w._select_ids(['1','4']); QTimer.singleShot(200,lambda:(print('mixed:',app.activeModalWidget().text()),app.activeModalWidget().accept())); w.on_choose_type()
import tempfile,pathlib
p=pathlib.Path(tempfile.mkdtemp())/'a.rcbeam'; c.save_project(p); c.open_project(p); assert c.get_beam('3').beam_type=='B11' and c.get_beam('3').design_mode=='Manual'
c.export_cad(str(p)+'.dxf'); c.export_summary(str(p)+'.xlsx'); w.refresh(); print(w.log.toPlainText()[-900:]); print('OK')
