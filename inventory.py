from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QTableWidget, QTableWidgetItem, QPushButton, QTabWidget
from PySide6.QtGui import QColor
from db import DatabaseManager

class InventoryWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._ui(); self.load()

    def _ui(self):
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget(); self.mat = QWidget(); self.prod = QWidget()
        # materials
        from PySide6.QtWidgets import QVBoxLayout as V
        ml = V(self.mat); ml.addWidget(QLabel("Tồn kho nguyên vật liệu"))
        self.tbl_m = QTableWidget(); self.tbl_m.setColumnCount(6)
        self.tbl_m.setHorizontalHeaderLabels(["Mã NVL","Tên NVL","Loại","Đơn vị","Kho","Tồn kho"])
        ml.addWidget(self.tbl_m)
        # products
        pl = V(self.prod); pl.addWidget(QLabel("Tồn kho thành phẩm"))
        self.tbl_p = QTableWidget(); self.tbl_p.setColumnCount(5)
        self.tbl_p.setHorizontalHeaderLabels(["Mã SP","Tên sản phẩm","SKU","Kho","Tồn kho"])
        pl.addWidget(self.tbl_p)
        self.tabs.addTab(self.mat, "Nguyên vật liệu")
        self.tabs.addTab(self.prod, "Thành phẩm")
        lay.addWidget(self.tabs)
        btn = QPushButton("Làm mới"); btn.clicked.connect(self.load)
        lay.addWidget(btn)

    def load(self):
        self._load_materials(); self._load_products()

    def _load_materials(self):
        rows = self.db.material_onhand()
        self.tbl_m.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.tbl_m.setItem(i,0,QTableWidgetItem(r['material_code']))
            self.tbl_m.setItem(i,1,QTableWidgetItem(r['material_name']))
            self.tbl_m.setItem(i,2,QTableWidgetItem(r['material_type']))
            self.tbl_m.setItem(i,3,QTableWidgetItem(r['unit']))
            self.tbl_m.setItem(i,4,QTableWidgetItem(r['warehouse_name']))
            it = QTableWidgetItem(f"{float(r['qty_on_hand']):.2f}")
            it.setBackground(QColor("#e8f5e8") if float(r['qty_on_hand'])>0 else QColor("#fff3e0"))
            self.tbl_m.setItem(i,5,it)
        self.tbl_m.resizeColumnsToContents()

    def _load_products(self):
        rows = self.db.product_onhand()
        self.tbl_p.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.tbl_p.setItem(i,0,QTableWidgetItem(r['product_code']))
            self.tbl_p.setItem(i,1,QTableWidgetItem(r['product_name']))
            self.tbl_p.setItem(i,2,QTableWidgetItem(r.get('sku') or ''))
            self.tbl_p.setItem(i,3,QTableWidgetItem(r['warehouse_name']))
            self.tbl_p.setItem(i,4,QTableWidgetItem(f"{float(r['qty_on_hand']):.2f}"))
        self.tbl_p.resizeColumnsToContents()