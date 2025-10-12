from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem,
    QDialog, QFormLayout, QLineEdit, QDialogButtonBox, QMessageBox, QHeaderView, QAbstractItemView, QLabel, QComboBox, QMenu)
from db import DatabaseManager
from common import BUS

class FactoryDialog(QDialog):
    def __init__(self, db: DatabaseManager, row: Optional[dict] = None):
        super().__init__(); self.db, self.row = db, row
        self.setWindowTitle("Xưởng sản xuất")
        lay = QFormLayout(self)
        self.ed_code = QLineEdit(row["factory_code"] if row else "")
        self.ed_name = QLineEdit(row["factory_name"] if row else "")
        self.ed_phone = QLineEdit(row.get("phone","") if row else "")
        self.ed_email = QLineEdit(row.get("email","") if row else "")
        self.ed_addr = QLineEdit(row.get("address","") if row else "")
        self.ed_contact = QLineEdit(row.get("contact","") if row else "")
        self.cb_supplier = QComboBox()
        self.cb_supplier.addItem("— Không liên kết NCC —", None)
        for s in self.db.list_suppliers():
            self.cb_supplier.addItem(f"{s['supplier_code']} — {s['supplier_name']}", int(s["id"]))
        if row and row.get("supplier_id"):
            for i in range(self.cb_supplier.count()):
                if self.cb_supplier.itemData(i) == int(row["supplier_id"]):
                    self.cb_supplier.setCurrentIndex(i); break
        lay.addRow("Mã", self.ed_code)
        lay.addRow("Tên", self.ed_name)
        lay.addRow("Điện thoại", self.ed_phone)
        lay.addRow("Email", self.ed_email)
        lay.addRow("Địa chỉ", self.ed_addr)
        lay.addRow("Người liên hệ", self.ed_contact)
        lay.addRow("Nhà cung cấp", self.cb_supplier)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject); lay.addWidget(btns)

    def data(self) -> dict:
        return dict(
            id=(self.row.get("id") if self.row else None),
            factory_code=self.ed_code.text().strip(),
            factory_name=self.ed_name.text().strip(),
            phone=self.ed_phone.text().strip(),
            email=self.ed_email.text().strip(),
            address=self.ed_addr.text().strip(),
            contact=self.ed_contact.text().strip(),
            supplier_id=self.cb_supplier.currentData()
        )

class FactoriesWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__(); self.db = db
        self._ui(); self.reload()
        try: BUS.data_changed.connect(self._on_bus)
        except Exception: pass

    def _ui(self):
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Xưởng sản xuất")); top.addStretch(1)
        self.btn_add = QPushButton("Thêm"); self.btn_edit = QPushButton("Sửa"); self.btn_del = QPushButton("Xóa"); self.btn_reload = QPushButton("Làm mới")
        for b in (self.btn_add, self.btn_edit, self.btn_del, self.btn_reload): top.addWidget(b)
        lay.addLayout(top)

        self.tbl = QTableWidget(0, 8, self)
        self.tbl.setHorizontalHeaderLabels(["ID","Mã","Tên","Điện thoại","Email","Địa chỉ","Người liên hệ","Nhà cung cấp"])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        lay.addWidget(self.tbl, 1)

        self.btn_add.clicked.connect(self._add)
        self.btn_edit.clicked.connect(self._edit)
        self.btn_del.clicked.connect(self._del)
        self.btn_reload.clicked.connect(self.reload)

        # menu chuột phải
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._menu)

    def _on_bus(self, entity, action, ids, fields):
        if entity in ("factories","suppliers"):  # đổi NCC cũng cần cập nhật tên hiển thị
            self.reload()

    def _row(self, r:int)->dict:
        return dict(
            id=int(self.tbl.item(r,0).data(Qt.UserRole)),
            factory_code=self.tbl.item(r,1).text(),
            factory_name=self.tbl.item(r,2).text(),
            supplier_id=self.tbl.item(r,0).data(Qt.UserRole+1)
        )

    def reload(self):
        rows = self.db.list_factories()
        self.tbl.setRowCount(len(rows))
        for i, r in enumerate(rows):
            id_item = QTableWidgetItem(str(r["id"]))
            id_item.setData(Qt.UserRole, int(r["id"]))
            id_item.setData(Qt.UserRole+1, int(r["supplier_id"]) if r.get("supplier_id") is not None else None)
            self.tbl.setItem(i, 0, id_item)
            self.tbl.setItem(i, 1, QTableWidgetItem(r.get("factory_code","")))
            self.tbl.setItem(i, 2, QTableWidgetItem(r.get("factory_name","")))
            self.tbl.setItem(i, 3, QTableWidgetItem(r.get("phone","") or ""))
            self.tbl.setItem(i, 4, QTableWidgetItem(r.get("email","") or ""))
            self.tbl.setItem(i, 5, QTableWidgetItem(r.get("address","") or ""))
            self.tbl.setItem(i, 6, QTableWidgetItem(r.get("contact","") or ""))
            self.tbl.setItem(i, 7, QTableWidgetItem(r.get("supplier_name","") or ""))
        self.tbl.resizeRowsToContents()

    def _add(self):
        dlg = FactoryDialog(self.db)
        if dlg.exec():
            d = dlg.data()
            try:
                self.db.factory_upsert(None, d["factory_code"], d["factory_name"], d["phone"], d["email"], d["address"], d["contact"], d["supplier_id"])
                BUS.data_changed.emit("factories","upsert",[],{})
                self.reload()
            except Exception as e:
                QMessageBox.critical(self,"Lỗi",str(e))

    def _edit(self):
        r = self.tbl.currentRow()
        if r < 0: return
        dlg = FactoryDialog(self.db, self._row(r))
        if dlg.exec():
            d = dlg.data()
            try:
                self.db.factory_upsert(int(d["id"]), d["factory_code"], d["factory_name"], d["phone"], d["email"], d["address"], d["contact"], d["supplier_id"])
                BUS.data_changed.emit("factories","upsert",[int(d["id"])],{})
                self.reload()
            except Exception as e:
                QMessageBox.critical(self,"Lỗi",str(e))

    def _del(self):
        r = self.tbl.currentRow()
        if r < 0: return
        rid = int(self.tbl.item(r,0).data(Qt.UserRole))
        if QMessageBox.question(self,"Xóa","Xóa xưởng đã chọn?")==QMessageBox.Yes:
            try:
                self.db.factory_delete(rid)
                BUS.data_changed.emit("factories","delete",[rid],{})
                self.reload()
            except Exception as e:
                QMessageBox.critical(self,"Lỗi",str(e))

    def _menu(self, pos):
        v = self.tbl; idx = v.indexAt(pos)
        if not idx.isValid(): return
        try: v.selectRow(idx.row())
        except Exception: pass
        m = QMenu(v)
        a_edit = m.addAction("Sửa xưởng"); a_del = m.addAction("Xóa xưởng")
        act = m.exec(v.viewport().mapToGlobal(pos))
        if act == a_edit: self._edit()
        elif act == a_del: self._del()
