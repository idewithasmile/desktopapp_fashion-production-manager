import sys, ctypes, os, traceback
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QEasingCurve, QPropertyAnimation, QPoint
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel,
    QTabWidget, QMessageBox, QHBoxLayout, QPushButton, QDialog,
    QDialogButtonBox, QFormLayout, QComboBox, QSpinBox, QCheckBox,
    QInputDialog, QSizePolicy, QGraphicsDropShadowEffect, QStatusBar,
    QFrame,
)
from PySide6.QtGui import (
    QFont, QAction, QIcon, QGuiApplication, QPixmap, QPalette,
    QColor, QLinearGradient, QBrush, QPainter, QFontDatabase,
)
from common import PREFS, apply_theme, BUS
from settings import build_connection_string, get_theme
from db import DatabaseManager
from kanban import KanbanBoard
from products import ProductListWidget, ProductsManagementWidget
from bom import BOMWidget
from inventory import InventoryWidget
from backlog import CollectionBacklogWidget
from suppliers import SuppliersWidget
from factories import FactoriesWidget
from timeline import TimelineWidget

ORG = "UngDungDesktop"; APP = "FashionApp"

# ──────────────────────────────────────────────────────────────────────────────
#  LIQUID GLASS STYLESHEET SYSTEM
# ──────────────────────────────────────────────────────────────────────────────

# Shared design tokens
_RADIUS        = "12px"
_RADIUS_SM     = "8px"
_RADIUS_TAB    = "10px"
_ACCENT        = "#007AFF"          # macOS blue
_ACCENT_HOVER  = "#0063CC"
_ACCENT_ALPHA  = "rgba(0,122,255,0.12)"
_DANGER        = "#FF3B30"
_SUCCESS       = "#34C759"
_WARN          = "#FF9F0A"

LIGHT_QSS = f"""
/* ── Global ── */
QWidget {{
    font-family: "SF Pro Display", ".AppleSystemUIFont", "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
    color: #1d1d1f;
    background-color: transparent;
    outline: none;
}}

QMainWindow {{
    background-color: #f2f2f7;
}}

/* ── Central widget ── */
QMainWindow > QWidget#qt_centralwidget, QMainWindow > QWidget {{
    background-color: #f2f2f7;
}}

/* ── Tab Widget ── */
QTabWidget {{
    background: transparent;
}}

QTabWidget::pane {{
    background: rgba(255,255,255,0.78);
    border: 1.5px solid rgba(0,0,0,0.07);
    border-radius: {_RADIUS};
    margin-top: -1px;
}}

/* ── Tab Bar ── */
QTabBar {{
    background: transparent;
    qproperty-drawBase: 0;
    alignment: left;
}}

QTabBar::tab {{
    background: rgba(255,255,255,0.45);
    border: 1.5px solid rgba(0,0,0,0.06);
    border-bottom: none;
    border-radius: {_RADIUS_TAB};
    border-bottom-left-radius: 0px;
    border-bottom-right-radius: 0px;
    padding: 9px 20px;
    margin-right: 3px;
    color: #3c3c43;
    font-weight: 500;
    letter-spacing: 0.1px;
    min-width: 64px;
}}

QTabBar::tab:selected {{
    background: rgba(255,255,255,0.96);
    color: {_ACCENT};
    border-color: rgba(0,122,255,0.18);
    border-bottom: none;
    font-weight: 600;
}}

QTabBar::tab:hover:!selected {{
    background: rgba(255,255,255,0.70);
    color: #1d1d1f;
    border-color: rgba(0,0,0,0.10);
}}

/* ── Scroll Bars ── */
QScrollBar:vertical {{
    background: rgba(0,0,0,0.03);
    width: 8px;
    border-radius: 4px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: rgba(0,0,0,0.22);
    border-radius: 4px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(0,122,255,0.45);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0; background: none;
}}
QScrollBar:horizontal {{
    background: rgba(0,0,0,0.03);
    height: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal {{
    background: rgba(0,0,0,0.22);
    border-radius: 4px;
    min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{
    background: rgba(0,122,255,0.45);
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0; background: none;
}}

/* ── Buttons ── */
QPushButton {{
    background: rgba(255,255,255,0.72);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 18px;
    color: {_ACCENT};
    font-weight: 500;
    font-size: 13px;
    letter-spacing: 0.1px;
}}
QPushButton:hover {{
    background: rgba(0,122,255,0.09);
    border-color: rgba(0,122,255,0.28);
    color: {_ACCENT_HOVER};
}}
QPushButton:pressed {{
    background: rgba(0,122,255,0.16);
    border-color: rgba(0,122,255,0.40);
}}
QPushButton:disabled {{
    background: rgba(0,0,0,0.04);
    color: rgba(0,0,0,0.28);
    border-color: rgba(0,0,0,0.06);
}}
QPushButton[class="primary"] {{
    background: {_ACCENT};
    color: white;
    border: none;
}}
QPushButton[class="primary"]:hover {{
    background: {_ACCENT_HOVER};
}}
QPushButton[class="danger"] {{
    background: rgba(255,59,48,0.08);
    color: {_DANGER};
    border-color: rgba(255,59,48,0.22);
}}
QPushButton[class="danger"]:hover {{
    background: rgba(255,59,48,0.15);
}}

/* ── Line Edit / Text Inputs ── */
QLineEdit {{
    background: rgba(255,255,255,0.80);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 12px;
    color: #1d1d1f;
    selection-background-color: rgba(0,122,255,0.25);
}}
QLineEdit:focus {{
    background: rgba(255,255,255,0.98);
    border-color: {_ACCENT};
    border-width: 2px;
}}
QLineEdit:disabled {{
    background: rgba(0,0,0,0.04);
    color: rgba(0,0,0,0.35);
}}

QTextEdit, QPlainTextEdit {{
    background: rgba(255,255,255,0.80);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: {_RADIUS_SM};
    padding: 8px 12px;
    color: #1d1d1f;
    selection-background-color: rgba(0,122,255,0.25);
}}
QTextEdit:focus, QPlainTextEdit:focus {{
    background: rgba(255,255,255,0.98);
    border-color: {_ACCENT};
    border-width: 2px;
}}

/* ── ComboBox ── */
QComboBox {{
    background: rgba(255,255,255,0.72);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 12px;
    color: #1d1d1f;
    font-size: 13px;
    min-width: 80px;
}}
QComboBox:hover {{
    background: rgba(255,255,255,0.90);
    border-color: rgba(0,0,0,0.16);
}}
QComboBox:focus {{
    border-color: {_ACCENT};
    border-width: 2px;
}}
QComboBox::drop-down {{
    width: 28px;
    border: none;
    border-left: 1px solid rgba(0,0,0,0.08);
    border-radius: 0 {_RADIUS_SM} {_RADIUS_SM} 0;
}}
QComboBox::down-arrow {{
    image: none;
    width: 12px;
    height: 12px;
    background: rgba(0,0,0,0.35);
    border-radius: 2px;
}}
QComboBox QAbstractItemView {{
    background: rgba(255,255,255,0.97);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: {_RADIUS_SM};
    selection-background-color: rgba(0,122,255,0.12);
    selection-color: {_ACCENT};
    outline: none;
    padding: 4px;
}}

/* ── Spin Box ── */
QSpinBox, QDoubleSpinBox {{
    background: rgba(255,255,255,0.72);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 10px;
    color: #1d1d1f;
}}
QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {_ACCENT};
    border-width: 2px;
}}

/* ── Table & Tree ── */
QTableView, QTableWidget {{
    background: rgba(255,255,255,0.80);
    alternate-background-color: rgba(0,0,0,0.02);
    border: 1.5px solid rgba(0,0,0,0.07);
    border-radius: {_RADIUS_SM};
    gridline-color: rgba(0,0,0,0.06);
    color: #1d1d1f;
    selection-background-color: rgba(0,122,255,0.12);
    selection-color: #1d1d1f;
}}
QTableView::item:hover {{
    background: rgba(0,122,255,0.06);
}}
QHeaderView::section {{
    background: rgba(242,242,247,0.95);
    border: none;
    border-bottom: 1.5px solid rgba(0,0,0,0.08);
    border-right: 1px solid rgba(0,0,0,0.05);
    padding: 8px 12px;
    font-weight: 600;
    font-size: 12px;
    color: #3c3c43;
    letter-spacing: 0.3px;
    text-transform: uppercase;
}}
QHeaderView::section:first {{
    border-top-left-radius: {_RADIUS_SM};
}}
QHeaderView::section:last {{
    border-right: none;
    border-top-right-radius: {_RADIUS_SM};
}}

QTreeView, QTreeWidget {{
    background: rgba(255,255,255,0.80);
    border: 1.5px solid rgba(0,0,0,0.07);
    border-radius: {_RADIUS_SM};
    color: #1d1d1f;
    selection-background-color: rgba(0,122,255,0.12);
    selection-color: {_ACCENT};
}}
QTreeView::item:hover {{
    background: rgba(0,122,255,0.06);
}}

/* ── List ── */
QListView, QListWidget {{
    background: rgba(255,255,255,0.80);
    border: 1.5px solid rgba(0,0,0,0.07);
    border-radius: {_RADIUS_SM};
    color: #1d1d1f;
    selection-background-color: rgba(0,122,255,0.12);
    selection-color: {_ACCENT};
    outline: none;
}}
QListView::item:hover {{
    background: rgba(0,122,255,0.06);
    border-radius: 6px;
}}
QListView::item:selected {{
    background: rgba(0,122,255,0.14);
    border-radius: 6px;
    color: {_ACCENT};
}}

/* ── Labels ── */
QLabel {{
    background: transparent;
    color: #1d1d1f;
}}
QLabel[class="title"] {{
    font-size: 18px;
    font-weight: 700;
    color: #1d1d1f;
    letter-spacing: -0.3px;
}}
QLabel[class="subtitle"] {{
    font-size: 13px;
    color: #636366;
    font-weight: 400;
}}
QLabel[class="badge"] {{
    background: {_ACCENT_ALPHA};
    color: {_ACCENT};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}

/* ── Group Box ── */
QGroupBox {{
    background: rgba(255,255,255,0.55);
    border: 1.5px solid rgba(0,0,0,0.07);
    border-radius: {_RADIUS};
    margin-top: 20px;
    padding: 12px 8px 8px 8px;
    font-weight: 600;
    color: #3c3c43;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 8px;
    left: 12px;
    top: 2px;
    color: #3c3c43;
    font-size: 12px;
    letter-spacing: 0.5px;
    text-transform: uppercase;
}}

/* ── Check Box ── */
QCheckBox {{
    spacing: 8px;
    color: #1d1d1f;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    background: rgba(255,255,255,0.80);
    border: 1.5px solid rgba(0,0,0,0.18);
    border-radius: 5px;
}}
QCheckBox::indicator:checked {{
    background: {_ACCENT};
    border-color: {_ACCENT};
}}
QCheckBox::indicator:hover {{
    border-color: {_ACCENT};
}}

/* ── Radio Button ── */
QRadioButton {{
    spacing: 8px;
    color: #1d1d1f;
}}
QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    background: rgba(255,255,255,0.80);
    border: 1.5px solid rgba(0,0,0,0.18);
    border-radius: 9px;
}}
QRadioButton::indicator:checked {{
    background: {_ACCENT};
    border-color: {_ACCENT};
}}

/* ── Slider ── */
QSlider::groove:horizontal {{
    background: rgba(0,0,0,0.10);
    height: 4px;
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: white;
    border: 2px solid {_ACCENT};
    width: 18px;
    height: 18px;
    border-radius: 9px;
    margin: -7px 0;
}}
QSlider::sub-page:horizontal {{
    background: {_ACCENT};
    border-radius: 2px;
}}

/* ── Progress Bar ── */
QProgressBar {{
    background: rgba(0,0,0,0.07);
    border: none;
    border-radius: 4px;
    height: 6px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {_ACCENT};
    border-radius: 4px;
}}

/* ── Status Bar ── */
QStatusBar {{
    background: rgba(255,255,255,0.65);
    border-top: 1px solid rgba(0,0,0,0.07);
    color: #636366;
    font-size: 12px;
    padding: 0 8px;
}}
QStatusBar::item {{
    border: none;
    padding: 0 4px;
}}

/* ── Menu Bar ── */
QMenuBar {{
    background: rgba(255,255,255,0.82);
    border-bottom: 1px solid rgba(0,0,0,0.07);
    padding: 2px 4px;
    color: #1d1d1f;
}}
QMenuBar::item {{
    padding: 5px 12px;
    border-radius: 6px;
    background: transparent;
}}
QMenuBar::item:selected {{
    background: rgba(0,0,0,0.06);
}}
QMenu {{
    background: rgba(248,248,248,0.96);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: 10px;
    padding: 5px 0;
}}
QMenu::item {{
    padding: 7px 20px 7px 16px;
    color: #1d1d1f;
    border-radius: 6px;
    margin: 1px 4px;
}}
QMenu::item:selected {{
    background: {_ACCENT};
    color: white;
}}
QMenu::separator {{
    height: 1px;
    background: rgba(0,0,0,0.10);
    margin: 4px 12px;
}}

/* ── Tool Bar ── */
QToolBar {{
    background: rgba(255,255,255,0.75);
    border-bottom: 1px solid rgba(0,0,0,0.07);
    spacing: 6px;
    padding: 4px 8px;
}}
QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {_RADIUS_SM};
    padding: 5px 10px;
    color: #3c3c43;
    font-weight: 500;
}}
QToolButton:hover {{
    background: rgba(0,0,0,0.06);
    border-color: rgba(0,0,0,0.08);
}}
QToolButton:pressed {{
    background: rgba(0,0,0,0.10);
}}

/* ── Dialog ── */
QDialog {{
    background: rgba(242,242,247,0.98);
    border-radius: {_RADIUS};
}}

/* ── Splitter ── */
QSplitter::handle {{
    background: rgba(0,0,0,0.08);
    border-radius: 2px;
}}
QSplitter::handle:horizontal {{
    width: 4px;
    margin: 4px 2px;
}}
QSplitter::handle:vertical {{
    height: 4px;
    margin: 2px 4px;
}}

/* ── Tooltip ── */
QToolTip {{
    background: rgba(58,58,60,0.95);
    color: #f5f5f7;
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 12px;
    letter-spacing: 0.1px;
}}

/* ── Frames ── */
QFrame[frameShape="4"], QFrame[frameShape="5"] {{
    color: rgba(0,0,0,0.10);
    background: rgba(0,0,0,0.06);
    border-radius: 1px;
    max-height: 1px;
    max-width: 1px;
}}

/* ── Date/Time Edit ── */
QDateEdit, QTimeEdit, QDateTimeEdit {{
    background: rgba(255,255,255,0.72);
    border: 1.5px solid rgba(0,0,0,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 10px;
    color: #1d1d1f;
}}
QDateEdit:focus, QTimeEdit:focus, QDateTimeEdit:focus {{
    border-color: {_ACCENT};
    border-width: 2px;
}}
"""

DARK_QSS = f"""
/* ── Global ── */
QWidget {{
    font-family: "SF Pro Display", ".AppleSystemUIFont", "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
    color: #f5f5f7;
    background-color: transparent;
    outline: none;
}}

QMainWindow {{
    background-color: #1c1c1e;
}}

QMainWindow > QWidget {{
    background-color: #1c1c1e;
}}

/* ── Tab Widget ── */
QTabWidget {{
    background: transparent;
}}

QTabWidget::pane {{
    background: rgba(44,44,46,0.85);
    border: 1.5px solid rgba(255,255,255,0.08);
    border-radius: {_RADIUS};
    margin-top: -1px;
}}

/* ── Tab Bar ── */
QTabBar {{
    background: transparent;
    qproperty-drawBase: 0;
    alignment: left;
}}

QTabBar::tab {{
    background: rgba(44,44,46,0.55);
    border: 1.5px solid rgba(255,255,255,0.07);
    border-bottom: none;
    border-radius: {_RADIUS_TAB};
    border-bottom-left-radius: 0px;
    border-bottom-right-radius: 0px;
    padding: 9px 20px;
    margin-right: 3px;
    color: rgba(255,255,255,0.70);
    font-weight: 500;
    letter-spacing: 0.1px;
    min-width: 64px;
}}

QTabBar::tab:selected {{
    background: rgba(58,58,60,0.95);
    color: {_ACCENT};
    border-color: rgba(0,122,255,0.30);
    font-weight: 600;
}}

QTabBar::tab:hover:!selected {{
    background: rgba(58,58,60,0.60);
    color: rgba(255,255,255,0.90);
}}

/* ── Scroll Bars ── */
QScrollBar:vertical {{
    background: rgba(255,255,255,0.04);
    width: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical {{
    background: rgba(255,255,255,0.22);
    border-radius: 4px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(0,122,255,0.55);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0; background: none;
}}
QScrollBar:horizontal {{
    background: rgba(255,255,255,0.04);
    height: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal {{
    background: rgba(255,255,255,0.22);
    border-radius: 4px;
    min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{
    background: rgba(0,122,255,0.55);
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0; background: none;
}}

/* ── Buttons ── */
QPushButton {{
    background: rgba(58,58,60,0.80);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 18px;
    color: {_ACCENT};
    font-weight: 500;
    font-size: 13px;
    letter-spacing: 0.1px;
}}
QPushButton:hover {{
    background: rgba(0,122,255,0.18);
    border-color: rgba(0,122,255,0.40);
}}
QPushButton:pressed {{
    background: rgba(0,122,255,0.28);
    border-color: rgba(0,122,255,0.55);
}}
QPushButton:disabled {{
    background: rgba(255,255,255,0.05);
    color: rgba(255,255,255,0.25);
    border-color: rgba(255,255,255,0.06);
}}
QPushButton[class="primary"] {{
    background: {_ACCENT};
    color: white;
    border: none;
}}
QPushButton[class="primary"]:hover {{
    background: {_ACCENT_HOVER};
}}
QPushButton[class="danger"] {{
    background: rgba(255,59,48,0.14);
    color: #ff6961;
    border-color: rgba(255,59,48,0.30);
}}
QPushButton[class="danger"]:hover {{
    background: rgba(255,59,48,0.22);
}}

/* ── Line Edit / Text Inputs ── */
QLineEdit {{
    background: rgba(44,44,46,0.80);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 12px;
    color: #f5f5f7;
    selection-background-color: rgba(0,122,255,0.35);
}}
QLineEdit:focus {{
    background: rgba(58,58,60,0.95);
    border-color: {_ACCENT};
    border-width: 2px;
}}
QLineEdit:disabled {{
    background: rgba(255,255,255,0.04);
    color: rgba(255,255,255,0.30);
}}

QTextEdit, QPlainTextEdit {{
    background: rgba(44,44,46,0.80);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: {_RADIUS_SM};
    padding: 8px 12px;
    color: #f5f5f7;
    selection-background-color: rgba(0,122,255,0.35);
}}
QTextEdit:focus, QPlainTextEdit:focus {{
    background: rgba(58,58,60,0.95);
    border-color: {_ACCENT};
    border-width: 2px;
}}

/* ── ComboBox ── */
QComboBox {{
    background: rgba(58,58,60,0.80);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 12px;
    color: #f5f5f7;
    font-size: 13px;
    min-width: 80px;
}}
QComboBox:hover {{
    background: rgba(72,72,74,0.90);
    border-color: rgba(255,255,255,0.16);
}}
QComboBox:focus {{
    border-color: {_ACCENT};
    border-width: 2px;
}}
QComboBox::drop-down {{
    width: 28px;
    border: none;
    border-left: 1px solid rgba(255,255,255,0.08);
}}
QComboBox QAbstractItemView {{
    background: rgba(44,44,46,0.98);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: {_RADIUS_SM};
    selection-background-color: rgba(0,122,255,0.25);
    selection-color: {_ACCENT};
    color: #f5f5f7;
    outline: none;
    padding: 4px;
}}

/* ── Spin Box ── */
QSpinBox, QDoubleSpinBox {{
    background: rgba(58,58,60,0.80);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 10px;
    color: #f5f5f7;
}}
QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {_ACCENT};
    border-width: 2px;
}}

/* ── Table & Tree ── */
QTableView, QTableWidget {{
    background: rgba(44,44,46,0.80);
    alternate-background-color: rgba(255,255,255,0.02);
    border: 1.5px solid rgba(255,255,255,0.07);
    border-radius: {_RADIUS_SM};
    gridline-color: rgba(255,255,255,0.06);
    color: #f5f5f7;
    selection-background-color: rgba(0,122,255,0.22);
    selection-color: #f5f5f7;
}}
QTableView::item:hover {{
    background: rgba(0,122,255,0.10);
}}
QHeaderView::section {{
    background: rgba(28,28,30,0.90);
    border: none;
    border-bottom: 1.5px solid rgba(255,255,255,0.08);
    border-right: 1px solid rgba(255,255,255,0.05);
    padding: 8px 12px;
    font-weight: 600;
    font-size: 12px;
    color: rgba(255,255,255,0.55);
    letter-spacing: 0.4px;
    text-transform: uppercase;
}}

QTreeView, QTreeWidget {{
    background: rgba(44,44,46,0.80);
    border: 1.5px solid rgba(255,255,255,0.07);
    border-radius: {_RADIUS_SM};
    color: #f5f5f7;
    selection-background-color: rgba(0,122,255,0.22);
    selection-color: {_ACCENT};
}}

/* ── List ── */
QListView, QListWidget {{
    background: rgba(44,44,46,0.80);
    border: 1.5px solid rgba(255,255,255,0.07);
    border-radius: {_RADIUS_SM};
    color: #f5f5f7;
    selection-background-color: rgba(0,122,255,0.22);
    selection-color: {_ACCENT};
    outline: none;
}}
QListView::item:hover {{
    background: rgba(0,122,255,0.10);
    border-radius: 6px;
}}
QListView::item:selected {{
    background: rgba(0,122,255,0.22);
    border-radius: 6px;
    color: {_ACCENT};
}}

/* ── Labels ── */
QLabel {{
    background: transparent;
    color: #f5f5f7;
}}
QLabel[class="title"] {{
    font-size: 18px;
    font-weight: 700;
    color: #f5f5f7;
    letter-spacing: -0.3px;
}}
QLabel[class="subtitle"] {{
    font-size: 13px;
    color: rgba(255,255,255,0.55);
    font-weight: 400;
}}
QLabel[class="badge"] {{
    background: rgba(0,122,255,0.22);
    color: {_ACCENT};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}

/* ── Group Box ── */
QGroupBox {{
    background: rgba(44,44,46,0.55);
    border: 1.5px solid rgba(255,255,255,0.07);
    border-radius: {_RADIUS};
    margin-top: 20px;
    padding: 12px 8px 8px 8px;
    font-weight: 600;
    color: rgba(255,255,255,0.65);
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 8px;
    left: 12px;
    top: 2px;
    color: rgba(255,255,255,0.55);
    font-size: 12px;
    letter-spacing: 0.5px;
    text-transform: uppercase;
}}

/* ── Check Box ── */
QCheckBox {{
    spacing: 8px;
    color: #f5f5f7;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    background: rgba(58,58,60,0.80);
    border: 1.5px solid rgba(255,255,255,0.20);
    border-radius: 5px;
}}
QCheckBox::indicator:checked {{
    background: {_ACCENT};
    border-color: {_ACCENT};
}}
QCheckBox::indicator:hover {{
    border-color: {_ACCENT};
}}

/* ── Radio Button ── */
QRadioButton {{
    spacing: 8px;
    color: #f5f5f7;
}}
QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    background: rgba(58,58,60,0.80);
    border: 1.5px solid rgba(255,255,255,0.20);
    border-radius: 9px;
}}
QRadioButton::indicator:checked {{
    background: {_ACCENT};
    border-color: {_ACCENT};
}}

/* ── Slider ── */
QSlider::groove:horizontal {{
    background: rgba(255,255,255,0.12);
    height: 4px;
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: rgba(58,58,60,0.95);
    border: 2px solid {_ACCENT};
    width: 18px;
    height: 18px;
    border-radius: 9px;
    margin: -7px 0;
}}
QSlider::sub-page:horizontal {{
    background: {_ACCENT};
    border-radius: 2px;
}}

/* ── Progress Bar ── */
QProgressBar {{
    background: rgba(255,255,255,0.10);
    border: none;
    border-radius: 4px;
    height: 6px;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {_ACCENT};
    border-radius: 4px;
}}

/* ── Status Bar ── */
QStatusBar {{
    background: rgba(28,28,30,0.80);
    border-top: 1px solid rgba(255,255,255,0.07);
    color: rgba(255,255,255,0.55);
    font-size: 12px;
    padding: 0 8px;
}}
QStatusBar::item {{
    border: none;
    padding: 0 4px;
}}

/* ── Menu Bar ── */
QMenuBar {{
    background: rgba(28,28,30,0.90);
    border-bottom: 1px solid rgba(255,255,255,0.07);
    padding: 2px 4px;
    color: #f5f5f7;
}}
QMenuBar::item {{
    padding: 5px 12px;
    border-radius: 6px;
    background: transparent;
}}
QMenuBar::item:selected {{
    background: rgba(255,255,255,0.08);
}}
QMenu {{
    background: rgba(44,44,46,0.98);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: 10px;
    padding: 5px 0;
}}
QMenu::item {{
    padding: 7px 20px 7px 16px;
    color: #f5f5f7;
    border-radius: 6px;
    margin: 1px 4px;
}}
QMenu::item:selected {{
    background: {_ACCENT};
    color: white;
}}
QMenu::separator {{
    height: 1px;
    background: rgba(255,255,255,0.10);
    margin: 4px 12px;
}}

/* ── Tool Bar ── */
QToolBar {{
    background: rgba(28,28,30,0.85);
    border-bottom: 1px solid rgba(255,255,255,0.07);
    spacing: 6px;
    padding: 4px 8px;
}}
QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {_RADIUS_SM};
    padding: 5px 10px;
    color: rgba(255,255,255,0.80);
    font-weight: 500;
}}
QToolButton:hover {{
    background: rgba(255,255,255,0.08);
    border-color: rgba(255,255,255,0.10);
}}
QToolButton:pressed {{
    background: rgba(255,255,255,0.13);
}}

/* ── Dialog ── */
QDialog {{
    background: rgba(28,28,30,0.98);
    border-radius: {_RADIUS};
}}

/* ── Splitter ── */
QSplitter::handle {{
    background: rgba(255,255,255,0.08);
    border-radius: 2px;
}}
QSplitter::handle:horizontal {{ width: 4px; margin: 4px 2px; }}
QSplitter::handle:vertical   {{ height: 4px; margin: 2px 4px; }}

/* ── Tooltip ── */
QToolTip {{
    background: rgba(72,72,74,0.97);
    color: #f5f5f7;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 12px;
}}

/* ── Date/Time Edit ── */
QDateEdit, QTimeEdit, QDateTimeEdit {{
    background: rgba(58,58,60,0.80);
    border: 1.5px solid rgba(255,255,255,0.10);
    border-radius: {_RADIUS_SM};
    padding: 6px 10px;
    color: #f5f5f7;
}}
QDateEdit:focus, QTimeEdit:focus, QDateTimeEdit:focus {{
    border-color: {_ACCENT};
    border-width: 2px;
}}
"""


def apply_liquid_glass(app: QApplication, dark: bool = False) -> None:
    """Apply liquid glass macOS theme to the entire application."""
    app.setStyle("Fusion")
    pal = QPalette()
    if dark:
        # Dark palette — macOS dark mode colors
        bg         = QColor("#1c1c1e")
        surface    = QColor("#2c2c2e")
        surface2   = QColor("#3a3a3c")
        text       = QColor("#f5f5f7")
        text_sec   = QColor("#aeaeb2")
        accent     = QColor(_ACCENT)
        border     = QColor(255, 255, 255, 20)

        pal.setColor(QPalette.Window,          bg)
        pal.setColor(QPalette.WindowText,      text)
        pal.setColor(QPalette.Base,            surface)
        pal.setColor(QPalette.AlternateBase,   surface2)
        pal.setColor(QPalette.Text,            text)
        pal.setColor(QPalette.BrightText,      QColor("#ff6961"))
        pal.setColor(QPalette.Button,          surface2)
        pal.setColor(QPalette.ButtonText,      text)
        pal.setColor(QPalette.Highlight,       accent)
        pal.setColor(QPalette.HighlightedText, QColor("white"))
        pal.setColor(QPalette.Link,            accent)
        pal.setColor(QPalette.LinkVisited,     QColor("#bf5af2"))
        pal.setColor(QPalette.ToolTipBase,     surface2)
        pal.setColor(QPalette.ToolTipText,     text)
        pal.setColor(QPalette.PlaceholderText, text_sec)

        app.setPalette(pal)
        app.setStyleSheet(DARK_QSS)
    else:
        # Light palette — macOS light mode colors
        bg         = QColor("#f2f2f7")
        surface    = QColor("#ffffff")
        surface2   = QColor("#f2f2f7")
        text       = QColor("#1d1d1f")
        text_sec   = QColor("#636366")
        accent     = QColor(_ACCENT)

        pal.setColor(QPalette.Window,          bg)
        pal.setColor(QPalette.WindowText,      text)
        pal.setColor(QPalette.Base,            surface)
        pal.setColor(QPalette.AlternateBase,   surface2)
        pal.setColor(QPalette.Text,            text)
        pal.setColor(QPalette.BrightText,      QColor(_DANGER))
        pal.setColor(QPalette.Button,          surface)
        pal.setColor(QPalette.ButtonText,      text)
        pal.setColor(QPalette.Highlight,       accent)
        pal.setColor(QPalette.HighlightedText, QColor("white"))
        pal.setColor(QPalette.Link,            accent)
        pal.setColor(QPalette.LinkVisited,     QColor("#5e5ce6"))
        pal.setColor(QPalette.ToolTipBase,     QColor("#3a3a3c"))
        pal.setColor(QPalette.ToolTipText,     QColor("#f5f5f7"))
        pal.setColor(QPalette.PlaceholderText, text_sec)

        app.setPalette(pal)
        app.setStyleSheet(LIGHT_QSS)


# ──────────────────────────────────────────────────────────────────────────────
#  THEME TOGGLE BUTTON (Pill-style, macOS-inspired)
# ──────────────────────────────────────────────────────────────────────────────

class ThemeToggleButton(QPushButton):
    """Animated pill-shaped toggle for Light ↔ Dark mode."""

    LIGHT_STYLE = (
        "QPushButton {"
        "  background: rgba(255,255,255,0.75);"
        "  border: 1.5px solid rgba(0,0,0,0.10);"
        "  border-radius: 14px;"
        "  padding: 4px 14px 4px 10px;"
        "  color: #3c3c43;"
        "  font-size: 12px;"
        "  font-weight: 500;"
        "  letter-spacing: 0.1px;"
        "}"
        "QPushButton:hover {"
        "  background: rgba(0,0,0,0.06);"
        "  border-color: rgba(0,0,0,0.15);"
        "}"
    )
    DARK_STYLE = (
        "QPushButton {"
        "  background: rgba(58,58,60,0.85);"
        "  border: 1.5px solid rgba(255,255,255,0.12);"
        "  border-radius: 14px;"
        "  padding: 4px 14px 4px 10px;"
        "  color: rgba(255,255,255,0.85);"
        "  font-size: 12px;"
        "  font-weight: 500;"
        "  letter-spacing: 0.1px;"
        "}"
        "QPushButton:hover {"
        "  background: rgba(72,72,74,0.90);"
        "  border-color: rgba(255,255,255,0.18);"
        "}"
    )

    def __init__(self, parent=None):
        super().__init__("☀️  Light", parent)
        self.setStyleSheet(self.LIGHT_STYLE)
        self.setFixedHeight(28)
        self.setCursor(Qt.PointingHandCursor)

    def set_dark(self, is_dark: bool):
        if is_dark:
            self.setText("🌙  Dark")
            self.setStyleSheet(self.DARK_STYLE)
        else:
            self.setText("☀️  Light")
            self.setStyleSheet(self.LIGHT_STYLE)


# ──────────────────────────────────────────────────────────────────────────────
#  MAIN WINDOW
# ──────────────────────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    from PySide6.QtCore import Signal, QEvent
    windowRescaled = Signal()

    def __init__(self):
        super().__init__()
        self.db = None
        try:
            self.setWindowIcon(QIcon(asset_path("icon.png")))
        except Exception:
            pass
        self._ui()
        self._connect_db()
        self._tabs()
        try:
            self._setup_wo_status_timer()
        except Exception:
            pass
        PREFS.changed.connect(self._on_pref_changed)
        BUS.data_changed.connect(self._on_data_changed)
        self.windowRescaled.connect(self._on_window_rescaled)

    # ── Build UI skeleton ──────────────────────────────────────────────────

    def _ui(self):
        self.setWindowTitle("NAI n' MUSE — Fashion Management")
        self.setMinimumSize(1100, 700)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setWindowState(self.windowState() | Qt.WindowMaximized)

        cw = QWidget()
        self.setCentralWidget(cw)
        cw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        lay = QVBoxLayout(cw)
        lay.setContentsMargins(12, 10, 12, 0)
        lay.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay.addWidget(self.tabs)

        # Allow dragging tabs to reorder
        try:
            tb = self.tabs.tabBar()
            tb.setMovable(True)
            tb.tabMoved.connect(self._save_tab_order)
        except Exception:
            pass

        # Status bar
        sb = QStatusBar()
        self.setStatusBar(sb)
        sb.showMessage("Sẵn sàng")

        # Theme toggle in status bar
        self.is_dark_mode = False
        self.btn_theme_toggle = ThemeToggleButton(self)
        self.btn_theme_toggle.clicked.connect(self.toggle_theme)
        sb.addPermanentWidget(self.btn_theme_toggle)

        # Apply initial theme
        apply_liquid_glass(QApplication.instance(), dark=False)

    # ── Theme toggle ───────────────────────────────────────────────────────

    def toggle_theme(self):
        app = QApplication.instance()
        if not app:
            return
        self.is_dark_mode = not self.is_dark_mode
        apply_liquid_glass(app, dark=self.is_dark_mode)
        self.btn_theme_toggle.set_dark(self.is_dark_mode)
        PREFS.set("theme", "dark" if self.is_dark_mode else "light")

    # ── Logo / brand ───────────────────────────────────────────────────────

    LOGO_H = 44

    def _add_brand_logo(self):
        box = QWidget(self)
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(0)

        lbl = QLabel(box)
        pm = QPixmap(os.path.join(os.path.dirname(__file__), "logo.png"))
        if pm.isNull():
            pm = QPixmap("logo.png")
        if not pm.isNull():
            lbl.setPixmap(pm.scaledToHeight(self.LOGO_H, Qt.SmoothTransformation))
            lay.addWidget(lbl)
            tb = self.tabs.tabBar()
            tb.setStyleSheet(
                tb.styleSheet() + f"\nQTabBar::tab {{ min-height: {self.LOGO_H}px; }}"
            )
            box.setFixedHeight(self.LOGO_H + 4)
            self.tabs.setCornerWidget(box, Qt.TopRightCorner)

    # ── Unused menu ────────────────────────────────────────────────────────

    def _add_settings_menu(self):
        return

    def _open_settings(self):
        dlg = SettingsDialog(self)
        dlg.exec()

    # ── Window events ──────────────────────────────────────────────────────

    def changeEvent(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.WindowStateChange:
            QTimer.singleShot(0, self.windowRescaled.emit)
        super().changeEvent(e)

    def resizeEvent(self, e):
        self.windowRescaled.emit()
        super().resizeEvent(e)

    def _on_window_rescaled(self):
        for name in dir(self):
            if not name.startswith("tab_"):
                continue
            w = getattr(self, name)
            if hasattr(w, "reflow"):
                try:
                    w.reflow()
                except Exception:
                    pass

    # ── WO status auto-update timer ────────────────────────────────────────

    def _setup_wo_status_timer(self):
        from datetime import date
        self._wo_status_last_day = date.today()
        self._wo_status_timer = QTimer(self)
        self._wo_status_timer.setInterval(60 * 1000)
        self._wo_status_timer.timeout.connect(self._check_wo_status_day_change)
        self._wo_status_timer.start()

    def _check_wo_status_day_change(self):
        from datetime import date
        today = date.today()
        if today != getattr(self, '_wo_status_last_day', None):
            self._wo_status_last_day = today
            self._tick_wo_status()

    def _tick_wo_status(self):
        try:
            if not getattr(self, 'db', None):
                return
            n = 0
            try:
                n = int(self.db.auto_update_work_order_statuses() or 0)
            except Exception:
                n = 0
            if n:
                for name in ('tab_backlog', 'tab_timeline'):
                    if hasattr(self, name):
                        w = getattr(self, name)
                        try:
                            if hasattr(w, 'reload'):
                                QTimer.singleShot(0, w.reload)
                        except Exception:
                            pass
                try:
                    self.statusBar().showMessage(f"Cập nhật trạng thái WO: {n}")
                except Exception:
                    pass
        except Exception as e:
            print('WO status timer failed:', e)

    # ── Collection helpers ─────────────────────────────────────────────────

    def _pick_collection(self, title="Chọn bộ sưu tập"):
        cols = self.db.get_collections()
        if not cols:
            QMessageBox.information(self, "Thông báo", "Chưa có bộ sưu tập nào.")
            return None
        items = [f"{c['code']} — {c['name']}" for c in cols]
        idx, ok = QInputDialog.getItem(self, title, "Bộ sưu tập:", items, 0, False)
        if not ok:
            return None
        return cols[items.index(idx)]

    def _coll_add(self):
        code, ok = QInputDialog.getText(self, "Thêm bộ sưu tập", "Mã:")
        if not ok or not code.strip():
            return
        name, ok2 = QInputDialog.getText(self, "Thêm bộ sưu tập", "Tên:")
        if not ok2 or not name.strip():
            return
        try:
            self.db.collection_create(code.strip(), name.strip())
            self.tab_kanban._load_collections()
            self.tab_kanban.reload()
            self.statusBar().showMessage("Đã thêm bộ sưu tập")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _coll_rename(self):
        col = self._pick_collection("Đổi tên bộ sưu tập")
        if not col:
            return
        new_name, ok = QInputDialog.getText(self, "Đổi tên", "Tên mới:", text=col["name"])
        if not ok or not new_name.strip():
            return
        try:
            self.db.collection_rename(col["id"], new_name.strip())
            self.tab_kanban._load_collections()
            self.tab_kanban.reload()
            self.statusBar().showMessage("Đã đổi tên bộ sưu tập")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _coll_delete(self):
        col = self._pick_collection("Xóa bộ sưu tập")
        if not col:
            return
        if QMessageBox.question(
            self, "Xác nhận",
            f"Xóa '{col['code']} — {col['name']}'? Sản phẩm sẽ về trạng thái không thuộc bộ sưu tập."
        ) != QMessageBox.Yes:
            return
        try:
            self.db.collection_delete(col["id"])
            self.tab_kanban._load_collections()
            self.tab_kanban.reload()
            self.statusBar().showMessage("Đã xóa bộ sưu tập")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    # ── Prefs / data bus ───────────────────────────────────────────────────

    def _on_pref_changed(self, k, v):
        if k == "theme":
            apply_theme(QApplication.instance(), PREFS.get("theme"))

    # ── DB connection ──────────────────────────────────────────────────────

    def _connect_db(self):
        try:
            cs = build_connection_string()
            import pyodbc
            cn = pyodbc.connect(cs); cn.close()
            self.db = DatabaseManager(cs)
            try:
                self.db.auto_update_work_order_statuses()
            except Exception:
                pass
            self.statusBar().showMessage("Đã kết nối cơ sở dữ liệu")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Kết nối CSDL thất bại: {e}")
            sys.exit(1)

    # ── Tabs ───────────────────────────────────────────────────────────────

    def _tabs(self):
        if not self.db:
            return
        self.tab_kanban    = KanbanBoard(self.db)
        self.tab_products  = ProductsManagementWidget(self.db)
        self.tab_bom       = BOMWidget(self.db)
        self.tab_inventory = InventoryWidget(self.db)
        self.tab_backlog   = CollectionBacklogWidget(self.db)
        self.tab_suppliers = SuppliersWidget(self.db)
        self.tab_factories = FactoriesWidget(self.db)
        self.tab_timeline  = TimelineWidget(self.db)
        self.tab_timeline.setObjectName("tab_timeline")

        self.tabs.addTab(self.tab_kanban,    "📋  Kanban")
        self.tabs.addTab(self.tab_products,  "📦  Sản phẩm")
        self.tabs.addTab(self.tab_bom,       "⚙️  BOM")
        self.tabs.addTab(self.tab_inventory, "📊  Tồn kho")
        self.tabs.addTab(self.tab_backlog,   "🗂  Bộ sưu tập")
        self.tabs.addTab(self.tab_suppliers, "🏢  Nhà cung cấp")
        self.tabs.addTab(self.tab_factories, "🏭  Xưởng")
        self.tabs.addTab(self.tab_timeline,  "📅  Lệnh sản xuất")
        self.tabs.setTabToolTip(self.tabs.indexOf(self.tab_timeline), "Lệnh sản xuất")

        try:
            for i in range(self.tabs.count()):
                w = self.tabs.widget(i)
                if not w.objectName():
                    t = self.tabs.tabText(i).strip().lower().replace(" ", "_")
                    w.setObjectName(f"tab_{t}")
            self._restore_tab_order()
        except Exception:
            pass
        self._add_brand_logo()

    # ── Tab order persistence ──────────────────────────────────────────────

    def _tab_order_key(self):
        return "ui.tab_order.v1"

    def _save_tab_order(self):
        try:
            order = []
            for i in range(self.tabs.count()):
                w = self.tabs.widget(i)
                if not w.objectName():
                    t = self.tabs.tabText(i).strip().lower().replace(" ", "_")
                    w.setObjectName(f"tab_{t}")
                order.append(w.objectName())
            PREFS.set(self._tab_order_key(), order)
        except Exception:
            pass

    def _restore_tab_order(self):
        try:
            order = PREFS.get(self._tab_order_key()) or []
            if not order:
                return
            def idx_of(objname):
                for i in range(self.tabs.count()):
                    if self.tabs.widget(i).objectName() == objname:
                        return i
                return -1
            tb = self.tabs.tabBar()
            for target, name in enumerate(order):
                cur = idx_of(name)
                if cur >= 0 and cur != target:
                    tb.moveTab(cur, target)
        except Exception:
            pass

    # ── Data bus ───────────────────────────────────────────────────────────

    def _on_data_changed(self, entity: str, action: str, ids: list, fields: dict):
        print("RELOAD:", entity, action, ids, fields)
        if entity not in ("products", "materials", "suppliers"):
            return
        for w in (self.tab_products, self.tab_bom, self.tab_inventory):
            try:
                if hasattr(w, "reload"):
                    QTimer.singleShot(0, w.reload)
            except Exception as e:
                print("WARN reload widget failed:", type(w).__name__, e)


# ──────────────────────────────────────────────────────────────────────────────
#  SETTINGS DIALOG  (liquid glass style)
# ──────────────────────────────────────────────────────────────────────────────

class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tùy chỉnh giao diện")
        self.setMinimumWidth(320)
        lay = QFormLayout(self)
        lay.setContentsMargins(20, 20, 20, 16)
        lay.setSpacing(14)
        lay.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.ck_theme = QCheckBox("Chế độ sáng")
        self.ck_theme.setChecked(PREFS.get("theme") == "light")
        lay.addRow("Theme:", self.ck_theme)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        lay.addRow(btns)

    def _save(self):
        PREFS.set("theme", "light" if self.ck_theme.isChecked() else "dark")
        self.accept()


# ──────────────────────────────────────────────────────────────────────────────
#  HELPERS
# ──────────────────────────────────────────────────────────────────────────────

def _norm_theme(val):
    if isinstance(val, bool):
        return "light" if val else "dark"
    s = str(val).lower()
    if s in ("light", "dark"):
        return s
    return get_theme()


def asset_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)
    return str(Path(base) / name)


# ──────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = QApplication(sys.argv)

    # Global uncaught exception handler
    def _excepthook(etype, evalue, etb):
        print("UNCAUGHT:", evalue)
        traceback.print_exception(etype, evalue, etb)
    sys.excepthook = _excepthook

    # HiDPI
    try:
        if hasattr(Qt, "AA_UseHighDpiPixmaps"):
            QGuiApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "icon.png")))
    except Exception:
        pass

    # Windows taskbar grouping
    if sys.platform.startswith("win"):
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VN.FashionPM")
        except Exception:
            pass

    # Apply liquid glass — honour saved preference
    saved = _norm_theme(PREFS.get("theme"))
    apply_liquid_glass(app, dark=(saved == "dark"))

    w = MainWindow()
    # Sync toggle button with saved preference
    w.is_dark_mode = (saved == "dark")
    w.btn_theme_toggle.set_dark(w.is_dark_mode)
    w.show()

    app.aboutToQuit.connect(lambda: w.db.close() if w.db else None)
    sys.exit(app.exec())