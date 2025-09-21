from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QTableWidget, QTableWidgetItem,
    QMenu, QInputDialog, QMessageBox, QFileDialog, QDialog,
    QDialogButtonBox, QFormLayout, QLineEdit, QComboBox, QSpinBox, QPushButton, QHBoxLayout
)
from PySide6.QtGui import QAction
from PySide6.QtCore import Qt, QPoint

STATUSES = [
    ("Đang phát triển", "dev"),
    ("Sẵn sàng SX", "ready"),
    ("Ngừng SX", "stop"),
]

class ProductListWidget(QWidget):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self._ui()
        # BUS.data_changed.connect(self.reload) # Đảm bảo nối BUS ngoài MainWindow nếu cần

    def _ui(self):
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        btn_add = QPushButton("Thêm"); btn_add.clicked.connect(self._act_new)
        btn_edit = QPushButton("Sửa"); btn_edit.clicked.connect(lambda: self._act_edit_inline(self.tbl.currentRow()))
        btn_del  = QPushButton("Xoá"); btn_del.clicked.connect(lambda: self._act_delete(self._row_id(self.tbl.currentRow())))
        bar.addWidget(btn_add); bar.addWidget(btn_edit); bar.addWidget(btn_del)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.tbl = QTableWidget(self)
        lay.addWidget(self.tbl)
        # Cấu hình bảng mẫu
        self.tbl.setColumnCount(8)
        self.tbl.setHorizontalHeaderLabels([
            "ID", "Mã", "Tên", "SKU", "Trạng thái", "Ưu tiên", "Nhà SX", "Loại"
        ])
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionMode(QTableWidget.SingleSelection)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setAlternatingRowColors(True)
        # TODO: load dữ liệu thật từ db

    def _field_for_col(self, col: int) -> str | None:
        return {
            1: "product_code",
            2: "product_name",
            3: "sku",
            4: "status",
            5: "priority",
            6: "manufacturer",
            7: "category",
        }.get(col)

    def _row_id(self, row: int) -> int:
        if row < 0:
            return -1
        it = self.tbl.item(row, 1)
        v = it.data(Qt.UserRole) if it else None
        return int(v) if v is not None else -1

    def _current_id(self) -> int | None:
        row = self.tbl.currentRow()
        if row < 0:
            QMessageBox.information(self, "Chọn sản phẩm", "Hãy chọn một dòng trước.")
            return None
        return self._row_id(row)

    def _add(self):
        dlg = ProductEditDialog(self.db, parent=self)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.data()
            try:
                self.db.create_product(data)
            except Exception as e:
                QMessageBox.critical(self, "Lỗi", f"Tạo mới thất bại: {e}")

    def _edit(self):
        pid = self._current_id()
        if pid is None: return
        row = self.tbl.currentRow()
        cur = {
            "product_code": self.tbl.item(row,1).text() if self.tbl.item(row,1) else "",
            "product_name": self.tbl.item(row,2).text() if self.tbl.item(row,2) else "",
            "sku":          self.tbl.item(row,3).text() if self.tbl.item(row,3) else "",
            "status":       self.tbl.item(row,4).text() if self.tbl.item(row,4) else "",
            "priority":     int(self.tbl.item(row,5).text()) if self.tbl.item(row,5) else 0,
            "manufacturer": self.tbl.item(row,6).text() if self.tbl.item(row,6) else "",
            "category":     self.tbl.item(row,7).text() if self.tbl.item(row,7) else "",
        }
        dlg = ProductEditDialog(self.db, data=cur, parent=self)
        if dlg.exec() == QDialog.Accepted:
            new = dlg.data()
            for k, v in new.items():
                if str(v) != str(cur.get(k, "")):
                    try:
                        self.db.update_product_field(pid, k, v)
                    except Exception as e:
                        QMessageBox.critical(self, "Lỗi", f"Cập nhật {k} thất bại: {e}")

    def _delete(self):
        pid = self._current_id()
        if pid is None: return
        if QMessageBox.question(self, "Xóa sản phẩm", "Bạn chắc chắn xóa?") == QMessageBox.Yes:
            try:
                self.db.delete_product(pid)
            except Exception as e:
                QMessageBox.critical(self, "Lỗi", f"Xóa thất bại: {e}")

class ProductEditDialog(QDialog):
    def __init__(self, db, data=None, parent=None):
        super().__init__(parent)
        self.db = db
        self._data = data or {}
        self.setWindowTitle("Sản phẩm")
        lay = QFormLayout(self)
        self.ed_code = QLineEdit(self._data.get("product_code",""))
        self.ed_name = QLineEdit(self._data.get("product_name",""))
        self.ed_sku  = QLineEdit(self._data.get("sku",""))
        self.cb_status = QComboBox(); self.cb_status.addItems([c for c,_ in STATUSES])
        self.cb_status.setCurrentText(self._data.get("status",""))
        self.sp_pri = QSpinBox(); self.sp_pri.setRange(0,100); self.sp_pri.setValue(int(self._data.get("priority",0)))
        self.ed_manu = QLineEdit(self._data.get("manufacturer",""))
        self.ed_cat  = QLineEdit(self._data.get("category",""))
        lay.addRow("Mã:", self.ed_code)
        lay.addRow("Tên:", self.ed_name)
        lay.addRow("SKU:", self.ed_sku)
        lay.addRow("Trạng thái:", self.cb_status)
        lay.addRow("Ưu tiên:", self.sp_pri)
        lay.addRow("Nhà SX:", self.ed_manu)
        lay.addRow("Loại:", self.ed_cat)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        lay.addRow(btns)

    def data(self) -> dict:
        return {
            "product_code": self.ed_code.text().strip(),
            "product_name": self.ed_name.text().strip(),
            "sku": self.ed_sku.text().strip(),
            "status": self.cb_status.currentText(),
            "priority": self.sp_pri.value(),
            "manufacturer": self.ed_manu.text().strip(),
            "category": self.ed_cat.text().strip(),
        } 