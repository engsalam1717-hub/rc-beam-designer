# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

project_dir = Path(SPECPATH).resolve()
icon_file = project_dir / "rc_beam_designer" / "assets" / "logo.ico"

a = Analysis(
    [str(project_dir / "rc_beam_designer" / "main.py")],
    pathex=[str(project_dir)],
    binaries=[],
    datas=[(str(f), "rc_beam_designer/assets") for f in (icon_file, icon_file.with_name("beam_details.json"))]
    + copy_metadata("docx2pdf")
    + collect_data_files("ezdxf"),
    hiddenimports=collect_submodules("comtypes", filter=lambda name: ".test" not in name)
    + ["docx2pdf", "win32com.client", "openpyxl", "openpyxl.cell._writer"],
    excludes=["tkinter", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RCBeamDesigner",
    upx=False,
    console=False,
    icon=str(icon_file),
)

coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="RCBeamDesigner")
