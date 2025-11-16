import sys, ctypes, os, traceback
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel, QTabWidget, QMessageBox, QHBoxLayout, QPushButton, QDialog, QDialogButtonBox, QFormLayout, QComboBox, QSpinBox, QCheckBox, QInputDialog, QSizePolicy)
from PySide6.QtGui import QFont, QAction, QIcon, QGuiApplication, QPixmap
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
        self._ui(); self._connect_db(); self._tabs();
        # start timer to auto-update WO statuses when the day changes
        try:
            self._setup_wo_status_timer()
        except Exception:
            pass
        PREFS.changed.connect(self._on_pref_changed)
        BUS.data_changed.connect(self._on_data_changed)
        self.windowRescaled.connect(self._on_window_rescaled)

    def _ui(self):
        self.setWindowTitle("NAI n' MUSE Fashion Management System")
        self.setMinimumSize(1024, 640)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setWindowState(self.windowState() | Qt.WindowMaximized)
        cw = QWidget(); self.setCentralWidget(cw)
        cw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay = QVBoxLayout(cw)
        row = QHBoxLayout()

        lay.addLayout(row)
        self.tabs = QTabWidget()
        self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay.addWidget(self.tabs)
        # Allow dragging tabs to reorder and persist order
        try:
            tb = self.tabs.tabBar()
            tb.setMovable(True)
            tb.tabMoved.connect(self._save_tab_order)
        except Exception:
            pass
        self.statusBar().showMessage("Sẵn sàng")

    def _add_settings_menu(self):
        return

    # cấu hình kích thước mong muốn
    LOGO_H = 44   # tăng nữa thì đổi số này, ví dụ 56

    def _add_brand_logo(self):
        box = QWidget(self)
        lay = QHBoxLayout(box); lay.setContentsMargins(0, 0, 10, 0); lay.setSpacing(0)

        lbl = QLabel(box)
        pm = QPixmap(os.path.join(os.path.dirname(__file__), "logo.png"))
        if pm.isNull(): pm = QPixmap("logo.png")
        if not pm.isNull():
            lbl.setPixmap(pm.scaledToHeight(self.LOGO_H, Qt.SmoothTransformation))
            lay.addWidget(lbl)

            # đảm bảo không bị cắt: nâng chiều cao thanh tab theo logo
            tb = self.tabs.tabBar()
            tb.setStyleSheet(f"QTabBar::tab {{ min-height: {self.LOGO_H}px; }}")
            box.setFixedHeight(self.LOGO_H + 4)

            self.tabs.setCornerWidget(box, Qt.TopRightCorner)

    def _open_settings(self):
        dlg = SettingsDialog(self)
        dlg.exec()

    def changeEvent(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.WindowStateChange:
            QTimer.singleShot(0, self.windowRescaled.emit)
        super().changeEvent(e)

    def resizeEvent(self, e):
        self.windowRescaled.emit()
        super().resizeEvent(e)

    def _on_window_rescaled(self):
        # gọi reflow() trên các tab nếu có
        for name in dir(self):
            if not name.startswith("tab_"): continue
            w = getattr(self, name)
            if hasattr(w, "reflow"):
                try:
                    w.reflow()
                except Exception:
                    pass

    def _setup_wo_status_timer(self):
        # Runs every minute and triggers status update when the calendar day changes
        from datetime import date
        self._wo_status_last_day = date.today()
        self._wo_status_timer = QTimer(self)
        self._wo_status_timer.setInterval(60 * 1000)  # 1 minute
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
                # reload backlog and timeline if present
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

    def _pick_collection(self, title="Chọn bộ sưu tập"):
        cols = self.db.get_collections()
        if not cols:
            QMessageBox.information(self, "Thông báo", "Chưa có bộ sưu tập nào."); return None
        items = [f"{c['code']} — {c['name']}" for c in cols]
        idx, ok = QInputDialog.getItem(self, title, "Bộ sưu tập:", items, 0, False)
        if not ok: return None
        picked = cols[items.index(idx)]
        return picked  # dict: id, code, name

    def _coll_add(self):
        code, ok = QInputDialog.getText(self, "Thêm bộ sưu tập", "Mã:")
        if not ok or not code.strip(): return
        name, ok2 = QInputDialog.getText(self, "Thêm bộ sưu tập", "Tên:")
        if not ok2 or not name.strip(): return
        try:
            self.db.collection_create(code.strip(), name.strip())
            self.tab_kanban._load_collections(); self.tab_kanban.reload()
            self.statusBar().showMessage("Đã thêm bộ sưu tập")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _coll_rename(self):
        col = self._pick_collection("Đổi tên bộ sưu tập")
        if not col: return
        new_name, ok = QInputDialog.getText(self, "Đổi tên", "Tên mới:", text=col["name"])
        if not ok or not new_name.strip(): return
        try:
            self.db.collection_rename(col["id"], new_name.strip())
            self.tab_kanban._load_collections(); self.tab_kanban.reload()
            self.statusBar().showMessage("Đã đổi tên bộ sưu tập")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _coll_delete(self):
        col = self._pick_collection("Xóa bộ sưu tập")
        if not col: return
        if QMessageBox.question(self, "Xác nhận", f"Xóa '{col['code']} — {col['name']}'? Sản phẩm trong bộ này sẽ về trạng thái không thuộc bộ sưu tập.") != QMessageBox.Yes:
            return
        try:
            self.db.collection_delete(col["id"])
            self.tab_kanban._load_collections(); self.tab_kanban.reload()
            self.statusBar().showMessage("Đã xóa bộ sưu tập")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _on_pref_changed(self, k, v):
        if k == "theme":
            apply_theme(QApplication.instance(), PREFS.get("theme"))

    def _connect_db(self):
        try:
            cs = build_connection_string()
            import pyodbc
            cn = pyodbc.connect(cs); cn.close()
            self.db = DatabaseManager(cs)
            # ensure WO statuses are up-to-date at startup
            try:
                self.db.auto_update_work_order_statuses()
            except Exception:
                pass
            self.statusBar().showMessage("Đã kết nối cơ sở dữ liệu")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Kết nối CSDL thất bại: {e}")
            sys.exit(1)

    def _tabs(self):
        if not self.db:
            return
        self.tab_kanban = KanbanBoard(self.db)
        self.tab_products = ProductsManagementWidget(self.db)
        self.tab_bom = BOMWidget(self.db)
        self.tab_inventory = InventoryWidget(self.db)
        self.tab_backlog = CollectionBacklogWidget(self.db)
        self.tab_suppliers = SuppliersWidget(self.db)
        self.tab_factories = FactoriesWidget(self.db)
        self.tab_timeline = TimelineWidget(self.db)
        self.tab_timeline.setObjectName("tab_timeline")  # tên ổn định cho lưu thứ tự
        self.tabs.addTab(self.tab_kanban, "📋 Kanban")
        self.tabs.addTab(self.tab_products, "📦 Sản phẩm")
        self.tabs.addTab(self.tab_bom, "BOM")
        self.tabs.addTab(self.tab_inventory, "📊 Tồn kho")
        self.tabs.addTab(self.tab_backlog, "Bộ sưu tập")
        self.tabs.addTab(self.tab_suppliers, "🏢 Nhà cung cấp")
        self.tabs.addTab(self.tab_factories, "🏭 Xưởng sản xuất")
        self.tabs.addTab(self.tab_timeline, "📅 Lệnh sản xuất")
        self.tabs.setTabToolTip(self.tabs.indexOf(self.tab_timeline), "Lệnh sản xuất")
        # Set stable object names for tabs to persist their order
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
    # Global excepthook to print uncaught exceptions instead of letting the app crash silently
    def _excepthook(etype, evalue, etb):
        print("UNCAUGHT:", evalue)
        traceback.print_exception(etype, evalue, etb)
    sys.excepthook = _excepthook
    # DPI + app icon
    try:
        if hasattr(Qt, "AA_UseHighDpiPixmaps"):
            QGuiApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "icon.png")))
    except Exception:
        pass
    # Windows taskbar grouping + proper icon
    if sys.platform.startswith("win"):
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VN.FashionPM")
        except Exception:
            pass
    apply_theme(app, PREFS.get("theme"))  # đã chuẩn hoá tại Prefs.get
    w = MainWindow(); w.show()
    app.aboutToQuit.connect(lambda: w.db.close() if w.db else None)
    sys.exit(app.exec())

# Helper to resolve asset path (supports PyInstaller)
def asset_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)
    return str(Path(base) / name)