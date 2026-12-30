"""Checks that a packaged build has everything it needs, without ETABS or Word."""

from __future__ import annotations

import sys
from pathlib import Path


def run(out_dir: str) -> None:
    """Raise if any part of the app does not work. Needs a QApplication."""
    from rc_beam_designer.app.controller import AppController
    from rc_beam_designer.ui.main_window import MainWindow
    from rc_beam_designer.utils.paths import icon_path

    out = Path(out_dir)
    controller = AppController(offline_mode=True)
    window = MainWindow(controller)
    window.show()
    if {b.design_mode for b in controller.beams} != {"Auto"}:
        raise RuntimeError("sample beams were not designed")
    out.mkdir(parents=True, exist_ok=True)
    controller.save_project(out / "sample.rcbeam")
    controller.open_project(out / "sample.rcbeam")
    window.refresh()
    if not icon_path().exists():
        raise RuntimeError("icon is missing")
    controller.set_types(controller.suggest_types(3))
    if sum(controller.assign_type(b.id) for b in controller.beams) < 10:
        raise RuntimeError("beam types were not assigned")
    window.refresh()
    report = controller.generate_report(str(out), pdf=False)
    if not report.exists() or not list((out / "report_images").glob("*.png")):
        raise RuntimeError("report was not created")
    if controller.export_summary(str(out / "summary.xlsx")).suffix != ".xlsx":
        raise RuntimeError("Excel export fell back to CSV")
    if controller.export_cad(str(out / "beams.dxf")).stat().st_size < 100_000:
        raise RuntimeError("CAD export is not complete")
    window.grab().save(str(out / "window.png"))
    if sys.platform == "win32":
        # ETABS uses the same mechanism: a COM object with a generated type library module.
        import comtypes.client
        import docx2pdf  # noqa: F401
        import win32com.client  # noqa: F401

        fso = comtypes.client.CreateObject("Scripting.FileSystemObject")
        fso.QueryInterface(comtypes.gen.Scripting.IFileSystem)
        if not fso.FolderExists(str(out.resolve())):
            raise RuntimeError("COM call failed")
