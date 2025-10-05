from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem, QLineEdit, QLabel,
    QTableWidget, QTableWidgetItem, QTabWidget, QHeaderView, QAbstractItemView, QPushButton, QMessageBox
)
from db import DatabaseManager
from common import BUS

class InventoryWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__(); self.db = db
        self._ui(); self.reload()
        try: BUS.data_changed.connect(self._on_bus)
        except Exception: pass

    def _ui(self):
        root = QHBoxLayout(self)

        # Left: warehouses
        left = QVBoxLayout()
        lh = QHBoxLayout()
        lh.addWidget(QLabel("Kho"))
        self.btn_reload = QPushButton("Làm mới")
        lh.addWidget(self.btn_reload); lh.addStretch(1)
        left.addLayout(lh)

        self.lst_wh = QListWidget()
        try:
            self.lst_wh.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)  # PySide6 mới
        except AttributeError:
            self.lst_wh.setSelectionMode(QAbstractItemView.SingleSelection)               # PySide6 cũ
        left.addWidget(self.lst_wh, 1)

        root.addLayout(left, 2)

        # Right: tabs
        right = QVBoxLayout()
        # filters row
        frow = QHBoxLayout()
        frow.addWidget(QLabel("Lọc mã/tên:"))
        self.ed_filter = QLineEdit(); frow.addWidget(self.ed_filter, 1)
        right.addLayout(frow)

        self.tabs = QTabWidget()
        # materials onhand
        self.tbl_mat = QTableWidget(0, 6); self.tbl_mat.setHorizontalHeaderLabels(["Mã NVL","Tên","ĐVT","SL tồn","Kho","Cập nhật"])
        self._setup_table(self.tbl_mat)
        # products onhand
        self.tbl_prod = QTableWidget(0, 6); self.tbl_prod.setHorizontalHeaderLabels(["Mã SP","Tên","SKU","SL tồn","Kho","Cập nhật"])
        self._setup_table(self.tbl_prod)
        # moves
        self.tbl_moves = QTableWidget(0, 6); self.tbl_moves.setHorizontalHeaderLabels(["Loại","Số chứng từ","Mã","SL","Kho","Thời gian"])
        self._setup_table(self.tbl_moves)

        self.tabs.addTab(self.tbl_mat, "NVL tồn")
        self.tabs.addTab(self.tbl_prod, "SP tồn")
        self.tabs.addTab(self.tbl_moves, "Lịch sử xuất/nhập")
        right.addWidget(self.tabs, 1)

        root.addLayout(right, 8)

        # signals
        self.lst_wh.currentRowChanged.connect(self._load_tables)
        self.btn_reload.clicked.connect(self.reload)
        self.ed_filter.textChanged.connect(self._apply_filter)

    def _setup_table(self, t: QTableWidget):
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.verticalHeader().setVisible(False)

    def _on_bus(self, entity, action, ids, fields):
        if entity in ("inventory","products","materials","work_orders"):
            self._load_tables()

    def reload(self):
        self.lst_wh.clear()
        rows = self.db.list_warehouses() or []
        for w in rows:
            wid = w.get("id") or w.get("warehouse_id")
            if wid is None:
                continue
            name = (
                w.get("name")
                or w.get("warehouse_name")
                or w.get("code")
                or w.get("warehouse_code")
                or f"Kho {wid}"
            )
            it = QListWidgetItem(str(name))
            it.setData(Qt.UserRole, int(wid))
            self.lst_wh.addItem(it)

        if self.lst_wh.count():
            self.lst_wh.setCurrentRow(0)
        self._load_tables()

    def _current_wh_id(self) -> int | None:
        i = self.lst_wh.currentItem()
        return int(i.data(Qt.UserRole)) if i else None

    def _apply_filter(self, *_):
        # rebind visible rows by simple contains on column 0..1
        text = (self.ed_filter.text() or "").lower()
        tbl = self.tabs.currentWidget()
        if not isinstance(tbl, QTableWidget): return
        for r in range(tbl.rowCount()):
            hay = []
            for c in range(min(2, tbl.columnCount())):
                it = tbl.item(r, c)
                hay.append((it.text() if it else "").lower())
            tbl.setRowHidden(r, bool(text) and text not in " ".join(hay))

    def _load_tables(self):
        wid = self._current_wh_id()

        # --- NVL onhand
        if wid is None:
            try:
                mats = self.db.material_onhand()
            except TypeError:
                mats = []
        else:
            try:
                mats = self.db.material_onhand(wid)              # ưu tiên truyền theo vị trí
            except TypeError:
                mats = self.db.material_onhand(warehouse_id=wid) # fallback nếu bản DB mới

        self._fill(self.tbl_mat, mats, ["material_code","material_name","unit","onhand_qty","warehouse_name","updated_at"])

        # --- SP onhand
        if wid is None:
            try:
                prods = self.db.product_onhand()
            except TypeError:
                prods = []
        else:
            try:
                prods = self.db.product_onhand(wid)
            except TypeError:
                prods = self.db.product_onhand(warehouse_id=wid)

        self._fill(self.tbl_prod, prods, ["product_code","product_name","sku","onhand_qty","warehouse_name","updated_at"])

        # --- Moves
        if wid is None:
            try:
                moves_p = self.db.product_moves()
            except TypeError:
                moves_p = []
            try:
                moves_m = self.db.material_moves()
            except TypeError:
                moves_m = []
        else:
            try:
                moves_p = self.db.product_moves(warehouse_id=wid)
            except TypeError:
                moves_p = self.db.product_moves(None, wid)  # (product_code, warehouse_id)
            try:
                moves_m = self.db.material_moves(warehouse_id=wid)
            except TypeError:
                moves_m = self.db.material_moves(None, wid) # (material_code, warehouse_id)

        rows = []
        for x in moves_p:
            rows.append(dict(kind="SP", doc_no=x.get("doc_no"), code=x.get("product_code"),
                             qty=x.get("qty"), warehouse_name=x.get("warehouse_name"), moved_at=x.get("moved_at")))
        for x in moves_m:
            rows.append(dict(kind="NVL", doc_no=x.get("doc_no"), code=x.get("material_code"),
                             qty=x.get("qty"), warehouse_name=x.get("warehouse_name"), moved_at=x.get("moved_at")))
        rows.sort(key=lambda r: str(r.get("moved_at") or ""), reverse=True)
        self._fill(self.tbl_moves, rows, ["kind","doc_no","code","qty","warehouse_name","moved_at"])

        self._apply_filter()

    def _fill(self, tbl: QTableWidget, rows: list[dict], cols: list[str]):
        tbl.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, k in enumerate(cols):
                tbl.setItem(r, c, QTableWidgetItem("" if rows is None else str(row.get(k, ""))))
        tbl.resizeRowsToContents()