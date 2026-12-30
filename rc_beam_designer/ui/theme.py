"""One look on every PC, whatever the Windows theme and language are."""

from __future__ import annotations

from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

ACCENT = "#1F4E9E"

STYLE = f"""
QToolBar {{ background: #FFFFFF; border: 0; border-bottom: 1px solid #D5DAE1; padding: 5px; spacing: 3px; }}
QToolBar::separator {{ background: #D5DAE1; width: 1px; margin: 4px 7px; }}
QToolButton {{ border: 1px solid transparent; border-radius: 4px; padding: 6px 10px; color: #1C2733; }}
QToolButton:hover {{ background: #E8EEF8; border-color: #B9CBE8; }}
QToolButton:pressed {{ background: #D3E0F5; }}
QToolButton:disabled {{ color: #A3ABB5; }}

QTabWidget::pane {{ border: 1px solid #C3CAD4; background: #FFFFFF; top: -1px; }}
QTabBar::tab {{
    background: #DDE2E9; color: #3C4856; border: 1px solid #C3CAD4; border-bottom: 0;
    padding: 8px 20px; margin-right: 3px; border-top-left-radius: 5px; border-top-right-radius: 5px;
}}
QTabBar::tab:hover {{ background: #CBD8EE; }}
QTabBar::tab:selected {{ background: {ACCENT}; color: #FFFFFF; font-weight: bold; border-color: {ACCENT}; }}
QTabBar::tab:!selected {{ margin-top: 3px; }}

QHeaderView::section {{
    background: #EEF1F5; color: #1C2733; border: 0; border-right: 1px solid #D5DAE1;
    border-bottom: 1px solid #C3CAD4; padding: 6px 8px; font-weight: bold;
}}
QTableView {{
    gridline-color: #E3E7EC; alternate-background-color: #F7F9FB; background: #FFFFFF;
    selection-background-color: #CFE0FA; selection-color: #10233F; border: 0;
}}
QTableWidget {{ border: 1px solid #C3CAD4; }}
QGroupBox {{ font-weight: bold; border: 1px solid #C9D0D9; border-radius: 5px; margin-top: 10px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {ACCENT}; }}
QStatusBar {{ background: #FFFFFF; border-top: 1px solid #D5DAE1; }}
"""


def apply_theme(app: QApplication) -> None:
    # English digits and left-to-right order, also on an Arabic Windows.
    english = QLocale(QLocale.Language.English, QLocale.Country.UnitedStates)
    english.setNumberOptions(QLocale.NumberOption.OmitGroupSeparator)
    QLocale.setDefault(english)
    app.setLayoutDirection(Qt.LeftToRight)
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in (
        (QPalette.Window, "#F3F5F8"),
        (QPalette.WindowText, "#1C2733"),
        (QPalette.Base, "#FFFFFF"),
        (QPalette.AlternateBase, "#F7F9FB"),
        (QPalette.Text, "#1C2733"),
        (QPalette.Button, "#F0F2F5"),
        (QPalette.ButtonText, "#1C2733"),
        (QPalette.ToolTipBase, "#FFFFFF"),
        (QPalette.ToolTipText, "#1C2733"),
        (QPalette.Highlight, ACCENT),
        (QPalette.HighlightedText, "#FFFFFF"),
        (QPalette.PlaceholderText, "#7C8794"),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#A3ABB5"))
    app.setPalette(palette)
    app.setFont(QFont("Segoe UI", 9))
    app.setStyleSheet(STYLE)
