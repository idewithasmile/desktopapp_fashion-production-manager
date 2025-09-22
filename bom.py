from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton, QTableWidget, QTableWidgetItem, QMessageBox
from PySide6.QtGui import QColor
from db import DatabaseManager
from common import PREFS

class BOMWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._ui(); self._load_products()
        PREFS.changed.connect(self._on_prefs_changed)

    def _ui(self):
        lay = QVBoxLayout(self)
        row = QHBoxLayout(); row.addWidget(QLabel("Chọn sản phẩm:"))
        self.cb = QComboBox(); self.cb.currentTextChanged.connect(self._load_bom)
        row.addWidget(self.cb)
        add = QPushButton("Thêm BOM mới"); add.clicked.connect(self._todo)
        row.addWidget(add)
        lay.addLayout(row)
        self.tbl = QTableWidget(); self.tbl.setColumnCount(6)
        self.tbl.setHorizontalHeaderLabels(["Mã NVL","Tên NVL","Loại","Đơn vị","Định mức x1","% hao hụt"])
        lay.addWidget(self.tbl)
        self.sum = QTableWidget(); self.sum.setColumnCount(4)
        self.sum.setHorizontalHeaderLabels(["Tên NVL","Đơn vị","Định mức x1","Nhu cầu (1000 sp)"])
        lay.addWidget(QLabel("Tổng hợp nhu cầu NVL")); lay.addWidget(self.sum)

    def _todo(self):
        QMessageBox.information(self, "TODO", "Bổ sung form nhập BOM sau.")

    def _load_products(self):
        self.cb.clear()
        rows = self.db.query("SELECT product_code, product_name FROM dbo.products ORDER BY product_code")
        for r in rows:
            self.cb.addItem(f"{r['product_code']} - {r['product_name']}", r['product_code'])

    def _load_bom(self):
        code = self.cb.currentData()
        if not code:
            return
        rows = self.db.product_bom(code)
        self.tbl.setRowCount(len(rows))
        for i, it in enumerate(rows):
            self.tbl.setItem(i,0,QTableWidgetItem(it['material_code']))
            self.tbl.setItem(i,1,QTableWidgetItem(it['material_name']))
            self.tbl.setItem(i,2,QTableWidgetItem(it['material_type']))
            self.tbl.setItem(i,3,QTableWidgetItem(it['unit']))
            self.tbl.setItem(i,4,QTableWidgetItem(f"{float(it['per_unit_qty']):.4f}"))
            self.tbl.setItem(i,5,QTableWidgetItem(f"{float(it['wastage_pct']):.2f}%"))
            if it['is_main_fabric']:
                for c in range(6):
                    self.tbl.item(i,c).setBackground(QColor("#e3f2fd"))
        self.tbl.resizeColumnsToContents()
        self._update_summary()

    def _update_summary(self):
        n = self.tbl.rowCount(); self.sum.setRowCount(n)
        for r in range(n):
            name = self.tbl.item(r,1).text(); unit = self.tbl.item(r,3).text()
            per_unit = float(self.tbl.item(r,4).text()); wast = float(self.tbl.item(r,5).text().rstrip('%'))
            total = 1000 * per_unit * (1 + wast/100)
            self.sum.setItem(r,0,QTableWidgetItem(name))
            self.sum.setItem(r,1,QTableWidgetItem(unit))
            self.sum.setItem(r,2,QTableWidgetItem(f"{per_unit:.4f}"))
            self.sum.setItem(r,3,QTableWidgetItem(f"{total:.2f}"))
        self.sum.resizeColumnsToContents()

    def _on_prefs_changed(self, k, v):
        if k == "density":
            self.apply_density()

    def apply_density(self):
        dens = PREFS.get("density")
        row_h = 68 if dens == "comfortable" else 52
        self.tbl.verticalHeader().setDefaultSectionSize(row_h)
        self.sum.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(self.tbl.rowCount()):
            self.tbl.setRowHeight(r, row_h)
        for r in range(self.sum.rowCount()):
            self.sum.setRowHeight(r, row_h)

    def reload(self):
        self._load_bom()