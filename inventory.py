from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QLineEdit,QPushButton,QTableWidget,QTableWidgetItem)
from PySide6.QtGui import QColor
from db import DatabaseManager
from common import PREFS, BUS

class InventoryWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__(); self.db=db
        self._ui()
        PREFS.changed.connect(self._on_prefs_changed)
        self.apply_density()
        BUS.data_changed.connect(self.reload)
        self.reload()

    def _ui(self):
        lay=QVBoxLayout(self)
        # Filters
        row=QHBoxLayout()
        row.addWidget(QLabel("Kho:")); self.cb_wh=QComboBox(); row.addWidget(self.cb_wh)
        self.ed_key=QLineEdit(); self.ed_key.setPlaceholderText("Mã vật tư / Mã sản phẩm")
        btn=QPushButton("Làm mới"); btn.clicked.connect(self.reload)
        row.addWidget(self.ed_key,1); row.addStretch(1); row.addWidget(btn)
        lay.addLayout(row)
        # Material onhand
        lay.addWidget(QLabel("Tồn NVL"))
        self.tbl_mat=QTableWidget()
        lay.addWidget(self.tbl_mat)
        # Product onhand
        lay.addWidget(QLabel("Tồn thành phẩm"))
        self.tbl_prod=QTableWidget()
        lay.addWidget(self.tbl_prod)

    def load(self):
        self.cb_wh.blockSignals(True); self.cb_wh.clear(); self.cb_wh.addItem("Tất cả", None)
        for w in self.db.list_warehouses():
            self.cb_wh.addItem(f"{w['warehouse_code']} — {w['warehouse_name']}", int(w['id']))
        self.cb_wh.blockSignals(False)
        self._load_tables()

    def reload(self): self.load()
    def _load(self):  self.load()  # alias

    def _load_tables(self):
        wid=self.cb_wh.currentData()
        key=self.ed_key.text().strip().upper() or None

        mats = self.db.material_onhand_by_warehouse(wid)
        if key: mats = [r for r in mats if key in str(r.get("material_code","")).upper()]
        cols = ["warehouse_name","material_code","material_name","unit","onhand_qty"]
        self._fill(self.tbl_mat, mats, cols)

        prods = self.db.product_onhand_by_warehouse(wid)
        if key: prods = [r for r in prods if key in str(r.get("product_code","")).upper()]
        cols2 = ["warehouse_name","product_code","product_name","onhand_qty"]
        self._fill(self.tbl_prod, prods, cols2)

    def _fill(self, tbl, rows, cols):
        tbl.setColumnCount(len(cols)); tbl.setHorizontalHeaderLabels([c.replace("_"," ").title() for c in cols])
        tbl.setRowCount(len(rows))
        for i,r in enumerate(rows):
            for j,c in enumerate(cols):
                tbl.setItem(i,j,QTableWidgetItem(str(r.get(c,""))))
        tbl.resizeColumnsToContents()

    def _on_prefs_changed(self, k, v):
        if k == "density":
            self.apply_density()

    def apply_density(self):
        dens = PREFS.get("density")
        row_h = 68 if dens == "comfortable" else 52
        self.tbl_mat.verticalHeader().setDefaultSectionSize(row_h)
        self.tbl_prod.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(self.tbl_mat.rowCount()):
            self.tbl_mat.setRowHeight(r, row_h)
        for r in range(self.tbl_prod.rowCount()):
            self.tbl_prod.setRowHeight(r, row_h)