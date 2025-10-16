from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem,
    QDialog, QFormLayout, QLineEdit, QDialogButtonBox, QMessageBox, QHeaderView, QAbstractItemView, QLabel, QMenu
)
from db import DatabaseManager
from common import BUS

class SupplierDialog(QDialog):
    def __init__(self, db: DatabaseManager, row: Optional[dict] = None):
        super().__init__()
        self.db, self.row = db, row
        self.setWindowTitle("Nhà cung cấp")
        lay = QFormLayout(self)
        self.ed_code = QLineEdit(row["supplier_code"] if row else "")
        self.ed_name = QLineEdit(row["supplier_name"] if row else "")
        self.ed_phone = QLineEdit(row.get("phone", "") if row else "")
        self.ed_email = QLineEdit(row.get("email", "") if row else "")
        self.ed_addr  = QLineEdit(row.get("address", "") if row else "")
        lay.addRow("Mã", self.ed_code)
        lay.addRow("Tên", self.ed_name)
        lay.addRow("Điện thoại", self.ed_phone)
        lay.addRow("Email", self.ed_email)
        lay.addRow("Địa chỉ", self.ed_addr)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def data(self) -> dict:
        return dict(
            id=(self.row.get("id") if self.row else None),
            supplier_code=self.ed_code.text().strip(),
            supplier_name=self.ed_name.text().strip(),
            phone=self.ed_phone.text().strip() or None,
            email=self.ed_email.text().strip() or None,
            address=self.ed_addr.text().strip() or None
        )

class SuppliersWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__(); self.db = db
        self._ui(); self.reload()
        try: BUS.data_changed.connect(self._on_bus)
        except Exception: pass

    def _ui(self):
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Nhà cung cấp")); top.addStretch(1)
        self.btn_add = QPushButton("Thêm"); self.btn_edit = QPushButton("Sửa"); self.btn_del = QPushButton("Xóa"); self.btn_reload = QPushButton("Làm mới")
        for b in (self.btn_add, self.btn_edit, self.btn_del, self.btn_reload): top.addWidget(b)
        lay.addLayout(top)

        self.tbl = QTableWidget(0, 5, self)
        self.tbl.setHorizontalHeaderLabels(["ID","Mã","Tên","Điện thoại","Email/Địa chỉ"])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        lay.addWidget(self.tbl, 1)

        self.btn_add.clicked.connect(self._add)
        self.btn_edit.clicked.connect(self._edit)
        self.btn_del.clicked.connect(self._del)
        self.btn_reload.clicked.connect(self.reload)
        
        # ẩn nút Sửa/Xóa trên thanh trên cùng
        try:
            self.btn_edit.hide();  self.btn_edit.setParent(None);  self.btn_edit.deleteLater()
            self.btn_del.hide(); self.btn_del.setParent(None); self.btn_del.deleteLater()
        except Exception:
            pass
            
        # thêm menu chuột phải cho bảng
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._supplier_menu)

    def _on_bus(self, entity, action, ids, fields):
        if entity == "suppliers":
            self.reload()

    def _row(self, r: int) -> dict:
        id_item = self.tbl.item(r,0)
        return dict(
            id=int(id_item.data(Qt.UserRole)),
            supplier_code=self.tbl.item(r,1).text(),
            supplier_name=self.tbl.item(r,2).text(),
            phone=self.tbl.item(r,3).text(),
            email=id_item.data(Qt.UserRole+1),
            address=id_item.data(Qt.UserRole+2),
        )

    def reload(self):
        rows = self.db.list_suppliers()
        self.tbl.setRowCount(len(rows))
        for i, r in enumerate(rows):
            id_item = QTableWidgetItem(str(r["id"])); id_item.setData(Qt.UserRole, int(r["id"]))
            id_item.setData(Qt.UserRole+1, r.get("email"))
            id_item.setData(Qt.UserRole+2, r.get("address"))
            self.tbl.setItem(i, 0, id_item)
            self.tbl.setItem(i, 1, QTableWidgetItem(r.get("supplier_code","")))
            self.tbl.setItem(i, 2, QTableWidgetItem(r.get("supplier_name","")))
            self.tbl.setItem(i, 3, QTableWidgetItem(r.get("phone","") or ""))
            email_addr = " / ".join([x for x in [r.get("email","") or "", r.get("address","") or ""] if x])
            self.tbl.setItem(i, 4, QTableWidgetItem(email_addr))
        self.tbl.resizeRowsToContents()

    def _add(self):
        dlg = SupplierDialog(self.db)
        if dlg.exec():
            d = dlg.data()
            try:
                self.db.supplier_upsert(None, d["supplier_code"], d["supplier_name"], d["phone"], d["email"], d["address"])
                BUS.data_changed.emit("suppliers","upsert",[],{})
                self.reload()
            except Exception as e:
                QMessageBox.critical(self,"Lỗi",str(e))

    def _edit(self):
        r = self.tbl.currentRow()
        if r < 0: return
        dlg = SupplierDialog(self.db, self._row(r))
        if dlg.exec():
            d = dlg.data()
            try:
                self.db.supplier_upsert(int(d["id"]), d["supplier_code"], d["supplier_name"], d["phone"], d["email"], d["address"])
                BUS.data_changed.emit("suppliers","upsert",[int(d["id"])],{})
                self.reload()
            except Exception as e:
                QMessageBox.critical(self,"Lỗi",str(e))

    def _del(self):
        r = self.tbl.currentRow()
        if r < 0: return
        rid = int(self.tbl.item(r,0).data(Qt.UserRole))
        if QMessageBox.question(self,"Xóa","Xóa nhà cung cấp đã chọn?")==QMessageBox.Yes:
            try:
                self.db.supplier_delete(rid)
                BUS.data_changed.emit("suppliers","delete",[rid],{})
                self.reload()
            except Exception as e:
                QMessageBox.critical(self,"Lỗi",str(e))

    def _supplier_menu(self, pos):
        view = self.tbl
        idx = view.indexAt(pos)
        if not idx.isValid():
            return
        # chọn dòng đang bấm
        try:
            view.selectRow(idx.row())
        except Exception:
            pass

        m = QMenu(view)
        a_edit   = m.addAction("Sửa nhà cung cấp")
        a_delete = m.addAction("Xóa nhà cung cấp")
        act = m.exec(view.viewport().mapToGlobal(pos))

        if act == a_edit:
            # gọi hàm có sẵn để sửa (giữ logic cũ chọn dòng hiện tại)
            if hasattr(self, "_edit"):
                self._edit()
        elif act == a_delete:
            if hasattr(self, "_del"):
                self._del()