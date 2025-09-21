import sys
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel, QTabWidget, QMessageBox, QHBoxLayout, QPushButton, QDialog, QDialogButtonBox, QFormLayout, QComboBox, QSpinBox, QCheckBox)
from PySide6.QtGui import QFont, QAction
from common import PREFS, apply_theme, BUS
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
        self._ui(); self._connect_db(); self._tabs(); self._add_settings_menu()
        PREFS.changed.connect(self._on_pref_changed)
        BUS.data_changed.connect(self._on_data_changed)

    def _ui(self):
        self.setWindowTitle("NAI n' MUSE Fashion Management System")
        self.showMaximized()
        cw = QWidget(); self.setCentralWidget(cw)
        lay = QVBoxLayout(cw)
        row = QHBoxLayout()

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



    def _on_pref_changed(self, k, v):
        if k == "theme":
            apply_theme(QApplication.instance(), PREFS.get("theme"))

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
        self.tab_kanban = KanbanBoard(self.db)
        self.tab_products = ProductListWidget(self.db)
        self.tab_bom = BOMWidget(self.db)
        self.tab_inventory = InventoryWidget(self.db)

        self.tabs.addTab(self.tab_kanban, "📋 Kanban")
        self.tabs.addTab(self.tab_products, "📦 Sản phẩm")
        self.tabs.addTab(self.tab_bom, "🔧 BOM & Định mức")
        self.tabs.addTab(self.tab_inventory, "📊 Tồn kho")
        BUS.data_changed.connect(self._on_data_changed)

    def _on_data_changed(self, entity: str, action: str, ids: list, fields: dict):
        print("RELOAD:", entity, action, ids, fields)
        if entity != "products":
            return
        for w in (self.tab_products, self.tab_bom, self.tab_inventory):
            if hasattr(w, "reload"):
                QTimer.singleShot(0, w.reload)

class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tùy chỉnh giao diện")
        lay = QFormLayout(self)

        self.ck_theme = QCheckBox("Chế độ sáng")
        self.ck_theme.setChecked(PREFS.get("theme") == "light")
        lay.addRow("Theme:", self.ck_theme)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save); btns.rejected.connect(self.reject)
        lay.addRow(btns)

    def _save(self):
        PREFS.set("theme", "light" if self.ck_theme.isChecked() else "dark")
        self.accept()

def _norm_theme(val):
    if isinstance(val, bool):
        return "light" if val else "dark"
    s = str(val).lower()
    if s in ("light", "dark"):
        return s
    return get_theme()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    apply_theme(app, PREFS.get("theme"))  # đã chuẩn hoá tại Prefs.get
    w = MainWindow(); w.show()
    sys.exit(app.exec())