import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel, QTabWidget, QMessageBox, QHBoxLayout, QPushButton, QDialog, QDialogButtonBox, QFormLayout, QComboBox, QSpinBox, QCheckBox)
from PySide6.QtGui import QFont, QAction
from common import PREFS, apply_theme
from settings import build_connection_string, get_theme
from db import DatabaseManager
from kanban import KanbanBoard
from products import ProductListWidget
from bom import BOMWidget
from inventory import InventoryWidget

ORG = "UngDungDesktop"; APP = "FashionApp"

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.db = None
        self._ui()
        self._add_settings_menu()
        self._connect_db()
        self._tabs()
        PREFS.changed.connect(self._on_pref_changed)

    def _ui(self):
        self.setWindowTitle("Fashion Management System")
        self.showMaximized()
        cw = QWidget(); self.setCentralWidget(cw)
        lay = QVBoxLayout(cw)
        hdr = QLabel("🎨 Fashion Management System")
        hdr.setFont(QFont("Arial", 18, QFont.Bold))
        hdr.setStyleSheet("QLabel{background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #4CAF50, stop:1 #2196F3);color:white;padding:15px;border-radius:8px;margin:5px}")
        hdr.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        row = QHBoxLayout()
        row.addWidget(hdr, 1)
        lay.addLayout(row)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        self.statusBar().showMessage("Sẵn sàng")

    def _add_settings_menu(self):
        m = self.menuBar().addMenu("Cài đặt")
        act = QAction("Tùy chỉnh giao diện…", self)
        act.triggered.connect(self._open_settings)
        m.addAction(act)

    def _open_settings(self):
        dlg = SettingsDialog(self)
        dlg.exec()

    def _on_pref_changed(self, key, value):
        if key == "theme":
            apply_theme(QApplication.instance(), value)

    def _connect_db(self):
        try:
            cs = build_connection_string()
            import pyodbc
            cn = pyodbc.connect(cs); cn.close()
            self.db = DatabaseManager(cs)
            self.statusBar().showMessage("Đã kết nối cơ sở dữ liệu")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Kết nối CSDL thất bại: {e}")
            sys.exit(1)

    def _tabs(self):
        if not self.db:
            return
        self.tabs.addTab(KanbanBoard(self.db), "📋 Kanban")
        self.tabs.addTab(ProductListWidget(self.db), "📦 Sản phẩm")
        self.tabs.addTab(BOMWidget(self.db), "🔧 BOM & Định mức")
        self.tabs.addTab(InventoryWidget(self.db), "📊 Tồn kho")

class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tùy chỉnh giao diện")
        lay = QFormLayout(self)
        self.cb_theme = QComboBox(); self.cb_theme.addItems(["dark","light"])
        self.cb_theme.setCurrentText(PREFS.get("theme") or "dark")
        self.cb_density = QComboBox(); self.cb_density.addItems(["compact","comfortable"])
        self.cb_density.setCurrentText(PREFS.get("density") or "compact")
        self.sp_scale = QSpinBox(); self.sp_scale.setRange(70,150); self.sp_scale.setSuffix(" %")
        self.sp_scale.setValue(int(PREFS.get("card_scale") or 90))
        self.ck_compact = QCheckBox(); self.ck_compact.setChecked(bool(PREFS.get("kanban_compact")))
        self.ck_header = QCheckBox(); self.ck_header.setChecked(bool(PREFS.get("show_header")))
        lay.addRow("Theme:", self.cb_theme)
        lay.addRow("Mật độ:", self.cb_density)
        lay.addRow("Kích thước thẻ:", self.sp_scale)
        lay.addRow("Kanban compact:", self.ck_compact)
        lay.addRow("Hiện header:", self.ck_header)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save); btns.rejected.connect(self.reject)
        lay.addRow(btns)
    def _save(self):
        PREFS.set("theme", self.cb_theme.currentText())
        PREFS.set("density", self.cb_density.currentText())
        PREFS.set("card_scale", self.sp_scale.value())
        PREFS.set("kanban_compact", self.ck_compact.isChecked())
        PREFS.set("show_header", self.ck_header.isChecked())
        self.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    apply_theme(app, PREFS.get("theme") or get_theme())
    w = MainWindow(); w.show()
    sys.exit(app.exec())