from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QRadioButton, QVBoxLayout

from rc_beam_designer.models.beam import ProjectMeta
from rc_beam_designer.utils.paths import default_output_dir


class ReportSettingsDialog(QDialog):
    def __init__(self, meta: ProjectMeta, short: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Report Settings")
        self.meta = meta
        self.output_dir = str(default_output_dir())

        f = QFormLayout()
        self.project_title = QLineEdit(meta.project_title)
        self.project_number = QLineEdit(meta.project_number)
        self.client = QLineEdit(meta.client)
        self.consultant = QLineEdit(meta.consultant)
        self.contractor = QLineEdit(meta.contractor)
        self.structure = QLineEdit(meta.structure_title)
        self.engineer = QLineEdit(meta.engineer)
        self.checker = QLineEdit(meta.checker)
        self.company = QLineEdit(meta.company)
        self.out = QLineEdit(self.output_dir)
        self.pdf = QCheckBox("Generate PDF if available")
        self.pdf.setChecked(True)
        self.short = QRadioButton("Short: full calculation of the most stressed beam of each type, a table for the others")
        self.detailed = QRadioButton("Detailed: full calculation of every beam")
        (self.short if short else self.detailed).setChecked(True)

        for k, w in [
            ("Project title", self.project_title),
            ("Project number", self.project_number),
            ("Client", self.client),
            ("Consultant", self.consultant),
            ("Contractor", self.contractor),
            ("Structure", self.structure),
            ("Engineer", self.engineer),
            ("Checker", self.checker),
            ("Company", self.company),
            ("Output folder", self.out),
        ]:
            f.addRow(k, w)

        browse = QPushButton("Browse")
        browse.clicked.connect(self._pick_dir)
        f.addRow("", browse)
        f.addRow("Calculation note", self.short)
        f.addRow("", self.detailed)
        f.addRow("", self.pdf)

        buttons = QHBoxLayout()
        ok = QPushButton("OK")
        cancel = QPushButton("Cancel")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)

        v = QVBoxLayout(self)
        v.addLayout(f)
        v.addLayout(buttons)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select output folder", self.out.text())
        if d:
            self.out.setText(d)

    def values(self) -> tuple[ProjectMeta, str, bool]:
        self.meta.project_title = self.project_title.text()
        self.meta.project_number = self.project_number.text()
        self.meta.client = self.client.text()
        self.meta.consultant = self.consultant.text()
        self.meta.contractor = self.contractor.text()
        self.meta.structure_title = self.structure.text()
        self.meta.engineer = self.engineer.text()
        self.meta.checker = self.checker.text()
        self.meta.company = self.company.text()
        return self.meta, self.out.text(), self.pdf.isChecked()
