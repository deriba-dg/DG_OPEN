"""Look of the app: one palette, one stylesheet, matching plot colours.

Qt's Fusion style is used on every OS so the app looks the same everywhere;
colours come from the palette, and the stylesheet only shapes buttons, cards,
tabs and the progress bar. Change the constants here to re-skin the app.
"""
from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from ..colors import ACCENT, ACCENT_HOVER, BG, BORDER, DANGER, INK, MUTED, OK, SURFACE, WARN  # noqa: F401

QSS = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {INK}; font-size: 13px; }}
QLabel[role="caption"] {{ color: {MUTED}; font-size: 11px; letter-spacing: 0.5px; }}
QLabel[role="value"] {{ font-size: 17px; font-weight: 600; }}
QLabel[role="timer"] {{ font-size: 28px; font-weight: 600; color: {ACCENT}; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="title"] {{ font-size: 12px; font-weight: 600; color: {MUTED}; }}
QLabel[role="instruction"] {{ font-size: 18px; padding: 16px 18px; background: #10151c; color: #f1f3f5;
                             border-radius: 8px; }}
QLabel[role="badge"] {{ font-size: 12px; font-weight: 600; padding: 2px 10px; border-radius: 9px;
                       background: #e9ecef; color: {MUTED}; }}
QLabel[role="badge"][state="ok"] {{ background: #e3f3ea; color: {OK}; }}
QLabel[role="badge"][state="warn"] {{ background: #fbefd9; color: {WARN}; }}

QFrame[role="card"], QGroupBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
QGroupBox {{ margin-top: 22px; padding: 12px 12px 10px 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 4px; top: 2px;
                    font-size: 13px; font-weight: 600; color: {INK}; background: transparent; }}

QPushButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #e9edf2; }}
QPushButton:disabled {{ color: #a8aeb6; background: #f0f1f3; border-color: #e3e5e9; }}
QPushButton[kind="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600;
                              padding: 7px 22px; }}
QPushButton[kind="primary"]:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton[kind="primary"]:disabled {{ background: #b9c6d3; border-color: #b9c6d3; color: #f3f4f6; }}
QPushButton[kind="danger"] {{ color: {DANGER}; }}
QPushButton[kind="danger"]:hover {{ border-color: {DANGER}; }}
QPushButton[kind="danger"]:disabled {{ color: #a8aeb6; }}

QLineEdit {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}

QTabWidget::pane {{ border: none; border-top: 1px solid {BORDER}; }}
QTabBar::tab {{ background: transparent; border: none; border-bottom: 2px solid transparent;
               padding: 9px 18px; margin-right: 4px; color: {MUTED}; font-weight: 600; }}
QTabBar::tab:hover {{ color: {INK}; }}
QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; }}

QProgressBar {{ background: #e3e6ea; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

QListWidget, QTableWidget {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
QListWidget::item {{ padding: 4px 6px; }}
QHeaderView::section {{ background: #f0f2f5; border: none; border-bottom: 1px solid {BORDER}; padding: 5px 8px;
                        font-weight: 600; }}
QStatusBar {{ color: {MUTED}; }}
QSplitter::handle {{ background: transparent; }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, BG), (QPalette.Base, SURFACE), (QPalette.AlternateBase, "#f7f8fa"),
                      (QPalette.Button, SURFACE), (QPalette.WindowText, INK), (QPalette.Text, INK),
                      (QPalette.ButtonText, INK), (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, "#ffffff"),
                      (QPalette.ToolTipBase, SURFACE), (QPalette.ToolTipText, INK), (QPalette.PlaceholderText, "#9aa1ab")):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    pg.setConfigOptions(antialias=True, background=SURFACE, foreground=MUTED)


def set_state(widget, **props) -> None:
    """Set dynamic properties and re-apply the stylesheet to that widget."""
    changed = False
    for k, v in props.items():
        if widget.property(k) != v:
            widget.setProperty(k, v)
            changed = True
    if changed:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
