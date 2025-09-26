from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem,
                               QDialog, QFormLayout, QLineEdit, QDialogButtonBox, QMessageBox)
from PySide6.QtGui import QAction
from db import DatabaseManager
from common import BUS

class SupplierDialog(QDialog):
    def __init__(self, db: DatabaseManager, row: dict | None = None):
        super().__init__()
        self.db, self.row = db, row
        self.setWindowTitle("Nhà cung cấp")
        form = QFormLayout(self)
        self.ed_code = QLineEdit(row["supplier_code"] if row else "")
        self.ed_name = QLineEdit(row["supplier_name"] if row else "")
        self.ed_phone= QLineEdit(row.get("phone","") if row else "")
        self.ed_email= QLineEdit(row.get("email","") if row else "")
        self.ed_addr = QLineEdit(row.get("address","") if row else "")
        form.addRow("Mã:", self.ed_code); form.addRow("Tên:", self.ed_name)
        form.addRow("Điện thoại:", self.ed_phone); form.addRow("Email:", self.ed_email); form.addRow("Địa chỉ:", self.ed_addr)
        btns = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel); form.addRow(btns)
        btns.accepted.connect(self._save); btns.rejected.connect(self.reject)
    def _save(self):
        code=self.ed_code.text().strip(); name=self.ed_name.text().strip()
        if not code or not name: QMessageBox.warning(self,"Thiếu","Mã/Tên bắt buộc"); return
        self.db.supplier_upsert(self.row["id"] if self.row else None, code, name,
                                self.ed_phone.text().strip() or None,
                                self.ed_email.text().strip() or None,
                                self.ed_addr.text().strip() or None)
        self.accept()

class SupplierManager(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__(); self.db=db
        lay = QVBoxLayout(self)
        bar = QHBoxLayout(); 
        btn_new=QPushButton("+ Thêm"); btn_new.clicked.connect(self._add)
        btn_del=QPushButton("Xóa");    btn_del.clicked.connect(self._del)
        btn_ref=QPushButton("Làm mới");btn_ref.clicked.connect(self.reload)
        bar.addWidget(btn_new); bar.addWidget(btn_del); bar.addStretch(1); bar.addWidget(btn_ref); lay.addLayout(bar)
        self.tbl=QTableWidget(0,5); self.tbl.setHorizontalHeaderLabels(["Mã","Tên","Điện thoại","Email","Địa chỉ"])
        self.tbl.setSelectionBehavior(self.tbl.SelectRows); self.tbl.setEditTriggers(self.tbl.NoEditTriggers)
        self.tbl.doubleClicked.connect(self._edit)
        lay.addWidget(self.tbl)
        BUS.data_changed.connect(lambda *_: self.reload())
        self.reload()
    def _row(self,i): 
        return {"id": int(self.tbl.item(i,0).data(Qt.UserRole)),
                "supplier_code": self.tbl.item(i,0).text(),
                "supplier_name": self.tbl.item(i,1).text(),
                "phone": self.tbl.item(i,2).text(), "email": self.tbl.item(i,3).text(),
                "address": self.tbl.item(i,4).text()}
    def reload(self):
        rows=self.db.list_suppliers()
        self.tbl.setRowCount(len(rows))
        for i,r in enumerate(rows):
            def cell(text):
                it=QTableWidgetItem(text or ""); it.setData(Qt.UserRole,int(r["id"])); return it
            self.tbl.setItem(i,0,cell(r["supplier_code"]))
            self.tbl.setItem(i,1,QTableWidgetItem(r["supplier_name"]))
            self.tbl.setItem(i,2,QTableWidgetItem(r.get("phone","") or ""))
            self.tbl.setItem(i,3,QTableWidgetItem(r.get("email","") or ""))
            self.tbl.setItem(i,4,QTableWidgetItem(r.get("address","") or ""))
        self.tbl.resizeColumnsToContents()
    def _add(self):
        dlg=SupplierDialog(self.db); 
        if dlg.exec(): self.reload()
    def _edit(self):
        i=self.tbl.currentRow(); 
        if i<0: return
        dlg=SupplierDialog(self.db, self._row(i))
        if dlg.exec(): self.reload()
    def _del(self):
        i=self.tbl.currentRow(); 
        if i<0: return
        rid=int(self.tbl.item(i,0).data(Qt.UserRole))
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self,"Xóa","Xóa nhà cung cấp đang chọn?")==QMessageBox.Yes:
            try: self.db.supplier_delete(rid); self.reload()
            except Exception as e: QMessageBox.critical(self,"Lỗi",str(e)) 