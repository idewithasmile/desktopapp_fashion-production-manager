# backlog.py
from typing import Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem,
    QComboBox, QMessageBox, QAbstractItemView
)
from db import DatabaseManager
from common import BUS

class CollectionBacklogWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._ui()
        self.reload_all()
        BUS.data_changed.connect(self._on_changed)

    def _ui(self):
        root = QVBoxLayout(self)

        tools = QHBoxLayout()
        tools.addWidget(QLabel("Bộ sưu tập:"))
        self.cb_coll = QComboBox()
        self.cb_coll.currentIndexChanged.connect(self.reload_lists)
        btn_refresh = QPushButton("Làm mới"); btn_refresh.clicked.connect(self.reload_all)
        tools.addWidget(self.cb_coll); tools.addStretch(1); tools.addWidget(btn_refresh)
        root.addLayout(tools)

        body = QHBoxLayout()
        # backlog
        left = QVBoxLayout()
        left.addWidget(QLabel("Backlog (chưa thuộc bộ sưu tập)"))
        self.lst_backlog = QListWidget()
        self.lst_backlog.setSelectionMode(QAbstractItemView.ExtendedSelection)
        left.addWidget(self.lst_backlog)
        # actions
        mid = QVBoxLayout()
        self.btn_add = QPushButton(">> Thêm >>"); self.btn_add.clicked.connect(self._add_to_collection)
        self.btn_remove = QPushButton("<< Gỡ <<"); self.btn_remove.clicked.connect(self._remove_from_collection)
        mid.addStretch(1); mid.addWidget(self.btn_add); mid.addWidget(self.btn_remove); mid.addStretch(1)
        # collection list
        right = QVBoxLayout()
        self.lbl_coll = QLabel("Trong bộ sưu tập")
        right.addWidget(self.lbl_coll)
        self.lst_coll = QListWidget()
        self.lst_coll.setSelectionMode(QAbstractItemView.ExtendedSelection)
        right.addWidget(self.lst_coll)
        btn_up = QPushButton("Lên"); btn_up.clicked.connect(lambda: self._move( -1))
        btn_dn = QPushButton("Xuống"); btn_dn.clicked.connect(lambda: self._move( +1))
        btn_save = QPushButton("Lưu thứ tự"); btn_save.clicked.connect(self._save_order)
        row = QHBoxLayout(); row.addWidget(btn_up); row.addWidget(btn_dn); row.addStretch(1); row.addWidget(btn_save)
        right.addLayout(row)

        body.addLayout(left, 5); body.addLayout(mid, 1); body.addLayout(right, 5)
        root.addLayout(body)

    def _on_changed(self, entity, action, ids, fields):
        if entity in ("products", "collections"):
            self.reload_all()

    def reload_all(self):
        # load collections
        cur_id = self.cb_coll.currentData()
        self.cb_coll.blockSignals(True)
        self.cb_coll.clear()
        self.cb_coll.addItem("— Chọn bộ sưu tập —", None)
        for c in self.db.get_collections():
            self.cb_coll.addItem(f"{c['code']} — {c['name']}", c["id"])
        self.cb_coll.blockSignals(False)
        # restore selection
        if cur_id is not None:
            for i in range(self.cb_coll.count()):
                if self.cb_coll.itemData(i) == cur_id:
                    self.cb_coll.setCurrentIndex(i); break
        self.reload_lists()

    def reload_lists(self):
        self.lst_backlog.clear()
        for r in self.db.list_unassigned_products():
            it = QListWidgetItem(f"{r['product_code']} — {r['product_name']}")
            it.setData(Qt.UserRole, int(r["id"]))
            self.lst_backlog.addItem(it)

        self.lst_coll.clear()
        cid = self.cb_coll.currentData()
        name = self.cb_coll.currentText() or ""
        self.lbl_coll.setText(f"Trong bộ sưu tập: {name}")
        if cid:
            for r in self.db.list_products_in_collection(int(cid)):
                it = QListWidgetItem(f"{r['product_code']} — {r['product_name']}")
                it.setData(Qt.UserRole, int(r["id"]))
                self.lst_coll.addItem(it)

    def _pick_selected_ids(self, lst: QListWidget) -> list[int]:
        ids = []
        for it in lst.selectedItems():
            v = it.data(Qt.UserRole)
            if v is not None:
                ids.append(int(v))
        return ids

    def _add_to_collection(self):
        cid = self.cb_coll.currentData()
        if not cid:
            QMessageBox.information(self, "Thông báo", "Chọn bộ sưu tập trước."); return
        ids = self._pick_selected_ids(self.lst_backlog)
        if not ids: return
        self.db.assign_products_to_collection(int(cid), ids)
        self.reload_lists()

    def _remove_from_collection(self):
        ids = self._pick_selected_ids(self.lst_coll)
        if not ids: return
        self.db.remove_products_from_collection(ids)
        self.reload_lists()

    def _move(self, delta: int):
        row = self.lst_coll.currentRow()
        if row < 0: return
        new_row = max(0, min(self.lst_coll.count()-1, row + delta))
        if new_row == row: return
        it = self.lst_coll.takeItem(row)
        self.lst_coll.insertItem(new_row, it)
        self.lst_coll.setCurrentRow(new_row)

    def _save_order(self):
        cid = self.cb_coll.currentData()
        if not cid: return
        ids = []
        for i in range(self.lst_coll.count()):
            ids.append(int(self.lst_coll.item(i).data(Qt.UserRole)))
        self.db.reorder_collection(int(cid), ids)
        QMessageBox.information(self, "OK", "Đã lưu thứ tự.") 