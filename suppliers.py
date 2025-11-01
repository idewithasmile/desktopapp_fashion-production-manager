from __future__ import annotations
from typing import Optional, List
from PySide6.QtCore import Qt, Signal, QMimeData
from PySide6.QtGui import QDrag, QPainter, QPixmap, QPalette
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem,
    QDialog, QFormLayout, QLineEdit, QDialogButtonBox, QMessageBox, QHeaderView, QAbstractItemView, QLabel,
    QListWidget, QListWidgetItem, QScrollArea, QStackedLayout, QMenu, QSizePolicy
)
from db import DatabaseManager
from common import BUS

# ---------------- Dialog thêm/sửa NCC ----------------
class SupplierDialog(QDialog):
    def __init__(self, db: DatabaseManager, row: Optional[dict] = None):
        super().__init__()
        self.db, self.row = db, row
        self.setWindowTitle("Nhà cung cấp")
        lay = QFormLayout(self)

        self.ed_code = QLineEdit(self); self.ed_name = QLineEdit(self)
        self.ed_phone = QLineEdit(self); self.ed_email = QLineEdit(self); self.ed_addr = QLineEdit(self)
        lay.addRow("Mã:", self.ed_code); lay.addRow("Tên:", self.ed_name)
        lay.addRow("Điện thoại:", self.ed_phone); lay.addRow("Email:", self.ed_email)
        lay.addRow("Địa chỉ:", self.ed_addr)

        if row:
            self.ed_code.setText(str(row.get("supplier_code",""))); self.ed_name.setText(str(row.get("supplier_name","")))
            self.ed_phone.setText(str(row.get("phone","") or "")); self.ed_email.setText(str(row.get("email","") or ""))
            self.ed_addr.setText(str(row.get("address","") or ""))

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        lay.addRow(btns)

    def get_data(self) -> dict:
        return {
            "code": self.ed_code.text().strip(),
            "name": self.ed_name.text().strip(),
            "phone": self.ed_phone.text().strip() or None,
            "email": self.ed_email.text().strip() or None,
            "address": self.ed_addr.text().strip() or None,
        }

# ---------------- Widget chính: có 2 chế độ (Danh sách | Bảng vật tư) ----------------
class SuppliersWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._mode = "list"  # "list" | "board"
        self._build_ui()
        self._load()
        try: BUS.data_changed.connect(self._on_bus_changed)
        except Exception: pass

    # UI
    def _build_ui(self):
        root = QVBoxLayout(self)

        # toolbar
        top = QHBoxLayout()
        self.btn_add = QPushButton("Thêm"); self.btn_edit = QPushButton("Sửa"); self.btn_del = QPushButton("Xóa"); self.btn_reload = QPushButton("Làm mới")
        self.btn_toggle = QPushButton("Chế độ bảng vật tư")
        for b in (self.btn_add, self.btn_edit, self.btn_del, self.btn_reload, self.btn_toggle): top.addWidget(b)
        top.addStretch(1)
        root.addLayout(top)

        # stack
        self.stack = QStackedLayout()
        root.addLayout(self.stack, 1)

        # page 0: list/table
        self.page_list = QWidget(self); lay_list = QVBoxLayout(self.page_list)
        self.tbl = QTableWidget(0, 5, self.page_list)
        self.tbl.setHorizontalHeaderLabels(["ID","Mã","Tên","Điện thoại","Email/Địa chỉ"])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._context_menu)
        lay_list.addWidget(self.tbl, 1)
        self.stack.addWidget(self.page_list)

        # page 1: board
        self.page_board = SupplierMaterialsBoard(self.db)
        self.stack.addWidget(self.page_board)

        # events
        self.btn_add.clicked.connect(self._add)
        self.btn_edit.clicked.connect(self._edit)
        self.btn_del.clicked.connect(self._del)
        self.btn_reload.clicked.connect(self._reload_current)
        self.btn_toggle.clicked.connect(self._toggle_mode)

    # data
    def _load(self):
        rows = self.db.list_suppliers()
        self.tbl.setRowCount(0)
        for r in rows:
            ridx = self.tbl.rowCount(); self.tbl.insertRow(ridx)
            self.tbl.setItem(ridx, 0, QTableWidgetItem(str(r.get("id",""))))
            self.tbl.setItem(ridx, 1, QTableWidgetItem(str(r.get("supplier_code",""))))
            self.tbl.setItem(ridx, 2, QTableWidgetItem(str(r.get("supplier_name",""))))
            self.tbl.setItem(ridx, 3, QTableWidgetItem(str(r.get("phone","") or "")))
            self.tbl.setItem(ridx, 4, QTableWidgetItem(self._fmt_contact(r)))
        self.tbl.resizeRowsToContents()

    @staticmethod
    def _fmt_contact(r: dict) -> str:
        parts = []
        if r.get("email"): parts.append(str(r["email"]))
        if r.get("address"): parts.append(str(r["address"]))
        return " · ".join(parts)

    def _selected_id(self) -> Optional[int]:
        items = self.tbl.selectedItems()
        if not items: return None
        row = items[0].row()
        it = self.tbl.item(row, 0)
        try: return int(it.text())
        except Exception: return None

    # CRUD
    def _add(self):
        dlg = SupplierDialog(self.db)
        if dlg.exec() != QDialog.Accepted: return
        d = dlg.get_data()
        if not d["code"] or not d["name"]:
            QMessageBox.warning(self, "Thiếu dữ liệu", "Mã và Tên là bắt buộc"); return
        self.db.supplier_upsert(None, d["code"], d["name"], d["phone"], d["email"], d["address"])
        self._reload_current()

    def _edit(self):
        sid = self._selected_id()
        if not sid: return
        row = self._row_by_id(sid)
        dlg = SupplierDialog(self.db, row)
        if dlg.exec() != QDialog.Accepted: return
        d = dlg.get_data()
        self.db.supplier_upsert(sid, d["code"], d["name"], d["phone"], d["email"], d["address"])
        self._reload_current()

    def _del(self):
        sid = self._selected_id()
        if not sid: return
        if QMessageBox.question(self, "Xóa", "Xóa nhà cung cấp này?") != QMessageBox.Yes: return
        self.db.supplier_delete(sid)
        self._reload_current()

    def _row_by_id(self, sid: int) -> dict:
        for i in range(self.tbl.rowCount()):
            if int(self.tbl.item(i,0).text()) == sid:
                return {
                    "id": sid,
                    "supplier_code": self.tbl.item(i,1).text(),
                    "supplier_name": self.tbl.item(i,2).text(),
                    "phone": self.tbl.item(i,3).text() or None,
                    "email": None if " · " not in self.tbl.item(i,4).text() and "@" not in self.tbl.item(i,4).text() else self.tbl.item(i,4).text().split(" · ")[0],
                    "address": None
                }
        return {}

    # Mode switching
    def _toggle_mode(self):
        if self._mode == "list":
            self._mode = "board"
            self.btn_toggle.setText("Chế độ danh sách")
            self.page_board.reload_all()
            self.stack.setCurrentIndex(1)
        else:
            self._mode = "list"
            self.btn_toggle.setText("Chế độ bảng vật tư")
            self._load()
            self.stack.setCurrentIndex(0)

    def _reload_current(self):
        if self._mode == "list":
            self._load()
        else:
            self.page_board.reload_all()

    def _on_bus_changed(self, *args, **kwargs):
        self._reload_current()

    # context menu
    def _context_menu(self, pos):
        m = QMenu(self)
        a_edit   = m.addAction("Sửa nhà cung cấp")
        a_delete = m.addAction("Xóa nhà cung cấp")
        act = m.exec(self.tbl.viewport().mapToGlobal(pos))
        if act == a_edit:
            self._edit()
        elif act == a_delete:
            self._del()


# ---------------- Bảng kéo-thả vật tư theo NCC ----------------

class MaterialList(QListWidget):
    moved_into = Signal(int, list)  # target_supplier_id_or_minus1, material_ids

    def __init__(self, supplier_id: Optional[int]):
        super().__init__()
        self.supplier_id = supplier_id  # None => backlog
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        # Nền trắng và viền item giống backlog.py
        self.setAutoScroll(True)
        self.setAutoScrollMargin(36)
        self.setStyleSheet("""
        QListWidget { background: #ffffff; border: none; outline: none; }
        QListWidget::item {
            background: white;
            border: 1px solid #dfe1e6;
            border-radius: 3px;
            padding: 8px 12px;
            margin: 4px 6px;
        }
        QListWidget::item:hover    { background: #f4f5f7; border-color: #c1c7d0; }
        QListWidget::item:selected { background: #deebff; border-color: #4c9aff; color: #172b4d; }
        """)
        self.setAutoFillBackground(True)
        pal = self.viewport().palette()
        pal.setColor(QPalette.Base, Qt.white)
        self.viewport().setPalette(pal)

    def startDrag(self, actions):
        sel = [it for it in self.selectedItems() if it.data(Qt.UserRole) is not None]
        if not sel:
            return
        md = QMimeData()
        md.setText(",".join(str(int(it.data(Qt.UserRole))) for it in sel))
        text = f"{len(sel)} vật tư" if len(sel) > 1 else sel[0].text()
        pm = QPixmap(280, 30); pm.fill(Qt.white)
        p = QPainter(pm); p.setPen(Qt.black)
        p.drawText(pm.rect().adjusted(6, 4, -6, -4), Qt.AlignLeft | Qt.AlignVCenter, text); p.end()
        d = QDrag(self); d.setMimeData(md); d.setPixmap(pm); d.exec(Qt.MoveAction)

    def dragEnterEvent(self, e): e.acceptProposedAction()
    def dragMoveEvent(self, e):  e.acceptProposedAction()
    def dropEvent(self, e):
        ids_text = e.mimeData().text() if e.mimeData() else ""
        ids = [int(x) for x in ids_text.split(",") if x.strip().isdigit()]
        if not ids:
            e.ignore(); return
        target = self.supplier_id if self.supplier_id is not None else -1
        self.moved_into.emit(int(target), ids)
        e.acceptProposedAction()


class SupplierSection(QWidget):
    changed = Signal()  # ask board to refresh

    def __init__(self, db: DatabaseManager, supplier: dict):
        super().__init__()
        self.db = db
        self.supplier = supplier  # dict with id, supplier_code, supplier_name
        self._ui()

    def _ui(self):
        lay = QVBoxLayout(self); lay.setContentsMargins(6,6,6,6); lay.setSpacing(6)
        # Khung có viền giống backlog.py
        self.setObjectName("SupplierSection")
        pal = self.palette()
        is_dark = pal.color(QPalette.Window).value() < 128
        border = "#3a3f45" if is_dark else "#d0d7de"
        text = "#e6e6e6" if is_dark else "#222"
        self.setStyleSheet(f"""
        #SupplierSection {{
            background: transparent;
            border: 1px solid {border};
            border-radius: 10px;
            padding: 8px;
        }}
        #SupplierHeader {{
            background: transparent;
            padding: 6px 10px;
        }}
        #SupplierHeader QLabel {{
            font-weight: 600;
            color: {text};
        }}
        """)
        # Header riêng để style tiêu đề
        hdrw = QWidget(self); hdrw.setObjectName("SupplierHeader")
        hdr = QHBoxLayout(hdrw); hdr.setContentsMargins(0,0,0,0); hdr.setSpacing(8)
        self.lbl = QLabel(f"{self.supplier['supplier_code']} · {self.supplier['supplier_name']}")
        hdr.addWidget(self.lbl); hdr.addStretch(1)

        # List vật tư với drag & drop
        self.lst = MaterialList(self.supplier['id'])
        self.lst.moved_into.connect(self._moved_into)

        lay.addWidget(hdrw)
        lay.addWidget(self.lst)
        self.reload()

    def reload(self):
        self.lst.clear()
        if not SupplierMaterialsBoard.has_col(self.db, 'dbo.materials', 'default_supplier_id'):
            return
        rows = self.db.query(
            "SELECT id, material_code, material_name FROM dbo.materials WHERE default_supplier_id=? ORDER BY material_code",
            [int(self.supplier['id'])]
        )
        for r in rows:
            it = QListWidgetItem(f"{r['material_code']} — {r['material_name']}")
            it.setData(Qt.UserRole, int(r['id']))
            self.lst.addItem(it)
        self.lbl.setText(f"{self.supplier['supplier_code']} · {self.supplier['supplier_name']}  ({self.lst.count()})")

    def _moved_into(self, target_supplier_id_or_minus1: int, material_ids: List[int]):
        self.changed.emit()


class SupplierMaterialsBoard(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self.sections: List[SupplierSection] = []
        self._ui()

    @staticmethod
    def has_col(db: DatabaseManager, table: str, col: str) -> bool:
        try:
            sch, obj = table.split('.',1) if '.' in table else ('dbo', table)
            r = db.query("SELECT 1 FROM sys.columns WHERE name=? AND object_id=OBJECT_ID(?+'.'+?)",
                         [col, sch, obj])
            # The above may not work with parameterizing schema/object. Fallback simple:
            if not r:
                r = db.query("SELECT 1 FROM sys.columns WHERE name=? AND object_id=OBJECT_ID(?)",
                             [col, table])
            return bool(r)
        except Exception:
            return False

    def _ui(self):
        root = QVBoxLayout(self)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Kéo thả vải chính theo nhà cung cấp"))
        self.btn_refresh = QPushButton("Làm mới")
        self.btn_refresh.clicked.connect(self.reload_all)
        bar.addStretch(1); bar.addWidget(self.btn_refresh)
        root.addLayout(bar)

        body = QHBoxLayout()

        # Left: backlog (materials without default supplier)
        # Left: backlog (materials without default supplier) — hiển thị toàn bộ trong scroll riêng
        left_wrap = QVBoxLayout()
        # khung viền giống SupplierSection
        self.backlog_box = QWidget(self); self.backlog_box.setObjectName("BacklogSection")
        box_lay = QVBoxLayout(self.backlog_box); box_lay.setContentsMargins(8,8,8,8); box_lay.setSpacing(6)

        self.lbl_backlog = QLabel("Vật tư chưa gán NCC")
        self.lbl_backlog.setObjectName("BacklogHeader")
        box_lay.addWidget(self.lbl_backlog)

        self.lst_backlog = MaterialList(None)
        self.lst_backlog.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.lst_backlog.moved_into.connect(self._backlog_drop)

        # scroll riêng cho backlog
        self.backlog_scroll = QScrollArea(self)
        self.backlog_scroll.setWidgetResizable(True)
        self.backlog_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        _backlog_body = QWidget(self.backlog_scroll)
        _backlog_lay = QVBoxLayout(_backlog_body); _backlog_lay.setContentsMargins(0,0,0,0); _backlog_lay.setSpacing(0)
        _backlog_lay.addWidget(self.lst_backlog)
        self.backlog_scroll.setWidget(_backlog_body)

        box_lay.addWidget(self.backlog_scroll)
        left_wrap.addWidget(self.backlog_box)
        body.addLayout(left_wrap, 4)

        # Right: scrollable suppliers
        self.scroll = QScrollArea(self); self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll_body = QWidget(self.scroll)
        self.scroll_lay = QVBoxLayout(self.scroll_body); self.scroll_lay.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self.scroll_body)
        body.addWidget(self.scroll, 8)

        root.addLayout(body)

        # style viền cho backlog box (đồng bộ dark/light)
        pal = self.palette(); is_dark = pal.color(QPalette.Window).value() < 128
        border = "#3a3f45" if is_dark else "#d0d7de"
        text = "#e6e6e6" if is_dark else "#222"
        self.backlog_box.setStyleSheet(f"""
        #BacklogSection {{
            background: transparent;
            border: 1px solid {border};
            border-radius: 10px;
            padding: 4px;
        }}
        #BacklogHeader {{
            font-weight: 600;
            color: {text};
            padding: 2px 4px;
        }}
        """)

    def _update_backlog_title(self):
        self.lbl_backlog.setText(f"Vật tư chưa gán NCC  ({self.lst_backlog.count()})")

    def _backlog_drop(self, _minus1: int, ids: List[int]):
        self._assign_supplier(None, ids)

    def _assign_supplier(self, supplier_id: Optional[int], ids: List[int]):
        if not SupplierMaterialsBoard.has_col(self.db, 'dbo.materials', 'default_supplier_id'):
            QMessageBox.warning(self, "Thiếu cột", "dbo.materials thiếu cột default_supplier_id"); return
        try:
            for mid in ids:
                if supplier_id is None:
                    self.db.execute("UPDATE dbo.materials SET default_supplier_id=NULL WHERE id=?", [int(mid)])
                else:
                    self.db.execute("UPDATE dbo.materials SET default_supplier_id=? WHERE id=?", [int(supplier_id), int(mid)])
            try: BUS.data_changed.emit("materials", "assign_supplier", ids, {"supplier_id": supplier_id})
            except Exception: pass
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
        self.reload_all()

    def reload_all(self):
        # backlog
        self.lst_backlog.clear()
        if SupplierMaterialsBoard.has_col(self.db, 'dbo.materials', 'default_supplier_id'):
            rows = self.db.query(
                "SELECT id, material_code, material_name FROM dbo.materials WHERE default_supplier_id IS NULL ORDER BY material_code"
            )
            for r in rows:
                it = QListWidgetItem(f"{r['material_code']} — {r['material_name']}")
                it.setData(Qt.UserRole, int(r['id']))
                self.lst_backlog.addItem(it)
        self._update_backlog_title()

        # suppliers
        while self.scroll_lay.count():
            it = self.scroll_lay.takeAt(0)
            if it.widget():
                it.widget().setParent(None); it.widget().deleteLater()
        self.sections = []
        sups = self.db.list_suppliers()
        for s in sups:
            sec = SupplierSection(self.db, s)
            sec.lst.moved_into.connect(self._assign_supplier)
            self.sections.append(sec)
            self.scroll_lay.addWidget(sec)
        self.scroll_lay.addStretch(1)