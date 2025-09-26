# backlog.py
from typing import Optional, Callable
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem,
    QAbstractItemView, QScrollArea, QMessageBox, QMenu
)
from PySide6.QtGui import QAction, QDrag
from PySide6.QtCore import QMimeData
from db import DatabaseManager
from products import ProductDialog

class ProductList(QListWidget):
    internal_reordered = Signal(int, list)
    moved_into = Signal(int, list)

    def __init__(self, collection_id: Optional[int], title_cb: Callable[[], None]):
        super().__init__()
        self.collection_id = collection_id
        self.title_cb = title_cb
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragDropMode(QAbstractItemView.DragDrop)

    # ---- highlight viền đích
    def _hl(self, on: bool):
        self.setStyleSheet("QListWidget { border: 2px dashed #4a90e2; background:#f8fbff; }" if on else "")

    def dragEnterEvent(self, e):
        self._hl(True); e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self._hl(True); e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._hl(False); e.accept()

    def startDrag(self, actions):
        sel = [it for it in self.selectedItems() if it.data(Qt.UserRole) is not None]
        if not sel: return
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDrag, QPixmap, QPainter
        md = QMimeData(); md.setText(",".join(str(int(it.data(Qt.UserRole))) for it in sel))
        pm = QPixmap(260, 28); pm.fill(Qt.white)
        p = QPainter(pm); p.setPen(Qt.black)
        p.drawText(pm.rect().adjusted(6, 4, -6, -4), Qt.AlignLeft|Qt.AlignVCenter,
                   f"{len(sel)} mục" if len(sel)>1 else sel[0].text())
        p.end()
        d = QDrag(self); d.setMimeData(md); d.setPixmap(pm); d.exec(Qt.MoveAction)

    def dropEvent(self, e):
        src = e.source()
        self._hl(False)

        if src is self and self.collection_id is not None:
            pos = e.position().toPoint() if hasattr(e, "position") else e.pos()
            target_row = self.indexAt(pos).row()
            if target_row < 0: target_row = self.count()
            current = [int(self.item(i).data(Qt.UserRole)) for i in range(self.count())]
            sel_ids = [int(it.data(Qt.UserRole)) for it in self.selectedItems() if it.data(Qt.UserRole) is not None]
            if not sel_ids: e.ignore(); return
            rest = [x for x in current if x not in sel_ids]
            target_row = max(0, min(len(rest), target_row))
            new_order = rest[:target_row] + sel_ids + rest[target_row:]
            self.internal_reordered.emit(int(self.collection_id), new_order)
            e.acceptProposedAction(); self.title_cb(); return

        ids_text = e.mimeData().text()
        ids = [int(x) for x in ids_text.split(",") if x.strip().isdigit()]
        if not ids: e.ignore(); return
        target = self.collection_id if self.collection_id is not None else -1
        self.moved_into.emit(target, ids)
        e.acceptProposedAction(); self.title_cb(); return

class CollectionSection(QWidget):
    changed = Signal()

    def __init__(self, db: DatabaseManager, coll: dict):
        super().__init__()
        self.db = db
        self.coll = coll
        self._ui()

    def _ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(8,8,8,8)

        hdr = QHBoxLayout()
        self.lbl = QLabel()
        btn_menu = QPushButton("⋯"); btn_menu.setFixedWidth(28)
        btn_menu.clicked.connect(lambda: self._menu(btn_menu))
        hdr.addWidget(self.lbl); hdr.addStretch(1); hdr.addWidget(btn_menu)
        root.addLayout(hdr)

        self.lst = ProductList(self.coll["id"], self._refresh_title)
        self.lst.internal_reordered.connect(self._reorder)
        self.lst.moved_into.connect(self._moved_into)
        root.addWidget(self.lst)

        ftr = QHBoxLayout()
        btn_create = QPushButton("+ Tạo sản phẩm"); btn_create.clicked.connect(self._create_product)
        btn_del = QPushButton("Xóa bộ sưu tập"); btn_del.clicked.connect(self._delete_collection)
        self.btn_delete = btn_del
        ftr.addWidget(btn_create); ftr.addStretch(1); ftr.addWidget(btn_del)
        root.addLayout(ftr)

        self.reload()

    def _refresh_title(self):
        self.lbl.setText(f"{self.coll['code']} — {self.coll['name']}  ({self.lst.count()} work items)")
        self.btn_delete.setEnabled(self.lst.count() == 0)

    def _menu(self, btn):
        m = QMenu(self)
        m.setStyleSheet(
            "QMenu { background:#ffffff; color:#111; border:1px solid #ccc; }"
            "QMenu::item:selected { background:#e9f2ff; color:#111; }"
        )
        act_rename = QAction("Đổi tên", self)
        act_delete = QAction("Xóa bộ sưu tập", self); act_delete.setEnabled(self.lst.count()==0)
        act_rename.triggered.connect(self._rename_collection)
        act_delete.triggered.connect(self._delete_collection)
        m.addAction(act_rename); m.addAction(act_delete)
        pos = btn.mapToGlobal(btn.rect().bottomLeft())
        m.exec(pos)

    def reload(self):
        self.lst.clear()
        rows = self.db.list_products_in_collection(int(self.coll["id"]))
        for r in rows:
            it = QListWidgetItem(f"{r['product_code']} — {r['product_name']}")
            it.setData(Qt.UserRole, int(r["id"]))
            self.lst.addItem(it)
        self._refresh_title()

    def _reorder(self, coll_id:int, ordered_ids:list):
        try:
            self.db.reorder_collection(coll_id, ordered_ids)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
        self.changed.emit()

    def _moved_into(self, target_coll_id_or_minus1:int, ids:list[int]):
        try:
            if target_coll_id_or_minus1 == -1:
                self.db.remove_products_from_collection(ids)
            else:
                self.db.assign_products_to_collection(int(target_coll_id_or_minus1), ids)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
        self.changed.emit()

    def _create_product(self):
        dlg = ProductDialog(self.db)
        if dlg.exec() == dlg.Accepted:
            pid = self.db.query("SELECT TOP 1 id FROM dbo.products WHERE product_code=?",
                                [dlg.ed_code.text().strip()])
            if pid:
                try:
                    self.db.assign_products_to_collection(int(self.coll["id"]), [int(pid[0]['id'])])
                except Exception as e:
                    QMessageBox.critical(self, "Lỗi", str(e))
            self.changed.emit()

    def _rename_collection(self):
        from PySide6.QtWidgets import QInputDialog
        new_name, ok = QInputDialog.getText(self, "Đổi tên", "Tên mới:", text=self.coll["name"])
        if not ok or not new_name.strip(): return
        try:
            self.db.collection_rename(int(self.coll["id"]), new_name.strip())
            self.coll["name"] = new_name.strip()
            self._refresh_title()
            self.changed.emit()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _delete_collection(self):
        try:
            self.db.collection_delete_safe(int(self.coll["id"]))
            self.changed.emit()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

class BacklogBoard(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self.sections: list[CollectionSection] = []
        self._ui()
        self.reload_all()

    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                w = it.widget()
                w.setParent(None)
                w.deleteLater()
            elif it.layout():
                self._clear_layout(it.layout())

    def _ui(self):
        root = QVBoxLayout(self)

        bar = QHBoxLayout()
        self.btn_refresh = QPushButton("Làm mới"); self.btn_refresh.clicked.connect(self.reload_all)
        self.btn_new_coll = QPushButton("Thêm bộ sưu tập"); self.btn_new_coll.clicked.connect(self._new_collection)
        bar.addWidget(self.btn_new_coll); bar.addStretch(1); bar.addWidget(self.btn_refresh)
        root.addLayout(bar)

        body = QHBoxLayout()
        left = QVBoxLayout()
        self.lbl_backlog = QLabel("Backlog (chưa thuộc bộ sưu tập)")
        left.addWidget(self.lbl_backlog)
        self.btn_add_product = QPushButton("+ Thêm sản phẩm"); self.btn_add_product.clicked.connect(self._create_product_in_backlog)
        left.addWidget(self.btn_add_product)
        self.lst_backlog = ProductList(None, self._update_backlog_title)
        self.lst_backlog.moved_into.connect(self._backlog_drop)
        self.lst_backlog.selectionModel().selectionChanged.connect(self._on_backlog_selection)
        left.addWidget(self.lst_backlog)
        self.btn_new_from_sel = QPushButton("Tạo bộ sưu tập từ lựa chọn"); self.btn_new_from_sel.setVisible(False)
        self.btn_new_from_sel.clicked.connect(self._create_collection_from_backlog)
        left.addWidget(self.btn_new_from_sel)
        body.addLayout(left, 4)

        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.wrap = QWidget(); self.scroll_lay = QVBoxLayout(self.wrap); self.scroll.setWidget(self.wrap)
        body.addWidget(self.scroll, 8)

        root.addLayout(body)

    def _update_backlog_title(self):
        self.lbl_backlog.setText(f"Backlog (chưa thuộc bộ sưu tập)  ({self.lst_backlog.count()} work items)")

    def _on_backlog_selection(self, *_):
        self.btn_new_from_sel.setVisible(len(self.lst_backlog.selectedItems()) >= 2)

    def _create_collection_from_backlog(self):
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        ids = [int(it.data(Qt.UserRole)) for it in self.lst_backlog.selectedItems() if it.data(Qt.UserRole)]
        if len(ids) < 2:
            return
        code, ok = QInputDialog.getText(self, "Tạo bộ sưu tập", "Mã:")
        if not ok or not code.strip():
            return
        name, ok2 = QInputDialog.getText(self, "Tạo bộ sưu tập", "Tên:")
        if not ok2 or not name.strip():
            return
        try:
            self.db.collection_create(code.strip(), name.strip())
            coll = self.db.query("SELECT TOP 1 id FROM dbo.collections WHERE code=?", [code.strip()])
            if not coll:
                QMessageBox.critical(self, "Lỗi", "Không tìm thấy bộ sưu tập vừa tạo."); return
            self.db.assign_products_to_collection(int(coll[0]["id"]), ids)
            self.reload_all()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _backlog_drop(self, _, ids:list[int]):
        try:
            self.db.remove_products_from_collection(ids)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
        self.reload_all()

    def reload_all(self):
        self.lst_backlog.clear()
        for r in self.db.list_unassigned_products():
            it = QListWidgetItem(f"{r['product_code']} — {r['product_name']}")
            it.setData(Qt.UserRole, int(r["id"]))
            self.lst_backlog.addItem(it)
        self._update_backlog_title()

        # Dọn sạch khu vực collections và dựng lại
        self._clear_layout(self.scroll_lay)
        self.sections = []
        for c in self.db.get_collections():
            sec = CollectionSection(self.db, c)
            sec.changed.connect(self.reload_all)
            self.sections.append(sec)
            self.scroll_lay.addWidget(sec)
        self.scroll_lay.addStretch(1)

    def _new_collection(self):
        from PySide6.QtWidgets import QInputDialog
        code, ok = QInputDialog.getText(self, "Thêm bộ sưu tập", "Mã:")
        if not ok or not code.strip(): return
        name, ok2 = QInputDialog.getText(self, "Thêm bộ sưu tập", "Tên:")
        if not ok2 or not name.strip(): return
        try:
            self.db.collection_create(code.strip(), name.strip())
            self.reload_all()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _create_product_in_backlog(self):
        dlg = ProductDialog(self.db)
        if dlg.exec() == dlg.Accepted:
            self.reload_all()

# alias tương thích cũ
CollectionBacklogWidget = BacklogBoard