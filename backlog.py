from __future__ import annotations
import json
from typing import Optional, Callable

from PySide6.QtCore import Qt, Signal, QMimeData, QPoint, QTimer
from PySide6.QtGui import QAction, QDrag, QPainter, QPixmap, QPalette
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem,
    QAbstractItemView, QScrollArea, QMessageBox, QMenu, QInputDialog, QSizePolicy, QDialog,
    QFormLayout, QLineEdit, QDialogButtonBox
)

from db import DatabaseManager
from products import ProductDialog
from common import BUS


# ---------- Collection Dialog ----------
class CollectionNewDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bộ sưu tập mới")
        f = QFormLayout(self)
        self.ed_name = QLineEdit()
        self.ed_code = QLineEdit()
        f.addRow("Tên bộ sưu tập*", self.ed_name)
        f.addRow("Mã (tùy chọn)", self.ed_code)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addWidget(bb)
    
    def data(self):
        return self.ed_name.text().strip(), self.ed_code.text().strip()


# ---------- Drag & Drop capable list ----------
class ProductList(QListWidget):
    # Signal payloads:
    #  - internal_reordered(collection_id, ordered_ids)
    #  - moved_into(target_collection_id_or_minus1, ids)
    internal_reordered = Signal(int, list)
    moved_into = Signal(int, list)

    def __init__(self, collection_id: Optional[int], title_cb: Callable[[], None]):
        super().__init__()
        self.collection_id = collection_id  # None => backlog
        self.title_cb = title_cb

        # Enable DnD
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.MoveAction)
        # Let Qt detect drag gestures, but we will handle drop ourselves (no super().dropEvent)
        self.setDragDropMode(QAbstractItemView.DragDrop)

        # Style baseline and smoother scrolling
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setAutoScroll(True)
        self.setAutoScrollMargin(36)

        # Solid background to prevent transparency artifacts
        self.setStyleSheet(
            """
            QListWidget {
                background: #ffffff;
                border: none;
                outline: none;
            }
            QListWidget::item {
                background: white;
                border: 1px solid #dfe1e6;
                border-radius: 3px;
                padding: 8px 12px;
                margin: 2px 0px;
            }
            QListWidget::item:hover { background: #f4f5f7; border-color: #c1c7d0; }
            QListWidget::item:selected { background: #deebff; border-color: #4c9aff; color: #172b4d; }
            """
        )
        self.setAutoFillBackground(True)
        pal = self.viewport().palette()
        pal.setColor(QPalette.Base, Qt.white)
        self.viewport().setPalette(pal)

    # No stylesheet toggling during drag to avoid flicker
    def _hl(self, on: bool):
        pass

    def dragEnterEvent(self, e): self._hl(True);  e.acceptProposedAction()
    def dragMoveEvent(self, e):  self._hl(True);  e.acceptProposedAction()
    def dragLeaveEvent(self, e): self._hl(False); e.accept()

    def startDrag(self, actions):
        sel = [it for it in self.selectedItems() if it.data(Qt.UserRole) is not None]
        if not sel:
            return

        # Pack IDs
        md = QMimeData()
        md.setText(",".join(str(int(it.data(Qt.UserRole))) for it in sel))

        # Drag pixmap
        text = f"{len(sel)} mục" if len(sel) > 1 else sel[0].text()
        pm = QPixmap(280, 30); pm.fill(Qt.white)
        p = QPainter(pm); p.setPen(Qt.black)
        p.drawText(pm.rect().adjusted(6, 4, -6, -4), Qt.AlignLeft | Qt.AlignVCenter, text); p.end()

        d = QDrag(self); d.setMimeData(md); d.setPixmap(pm); d.exec(Qt.MoveAction)

    def dropEvent(self, e):
        src = e.source()
        self._hl(False)

        # Reorder inside the SAME collection list
        if src is self and self.collection_id is not None:
            pos: QPoint = e.position().toPoint() if hasattr(e, "position") else e.pos()
            target_row = self.indexAt(pos).row()
            if target_row < 0: target_row = self.count()

            current = [int(self.item(i).data(Qt.UserRole)) for i in range(self.count())]
            sel_ids = [int(it.data(Qt.UserRole)) for it in self.selectedItems() if it.data(Qt.UserRole) is not None]
            if not sel_ids:
                e.ignore(); return

            rest = [x for x in current if x not in sel_ids]
            target_row = max(0, min(len(rest), target_row))
            new_order = rest[:target_row] + sel_ids + rest[target_row:]
            self.internal_reordered.emit(int(self.collection_id), new_order)
            e.acceptProposedAction(); self.title_cb(); return  # do NOT call super()

        # Move ACROSS lists (backlog ↔ collection or collection ↔ collection)
        ids_text = e.mimeData().text() if e.mimeData() else ""
        ids = [int(x) for x in ids_text.split(",") if x.strip().isdigit()]
        if not ids:
            e.ignore(); return

        pos: QPoint = e.position().toPoint() if hasattr(e, "position") else e.pos()
        target_row = self.indexAt(pos).row()
        if target_row < 0: target_row = self.count()

        # 1) cập nhật DB như hiện tại (emit signal) và yêu cầu bỏ qua reload kế tiếp
        target = self.collection_id if self.collection_id is not None else -1
        wnd = self.window()
        if hasattr(wnd, "_skip_next_reload"):
            try:
                wnd._skip_next_reload = True
            except Exception:
                pass
        self.moved_into.emit(target, ids)

        # 2) UI: DI CHUYỂN CHÍNH ITEM, KHÔNG CLONE, KHÔNG NHẢY MÀN HÌNH
        views = [self]
        if isinstance(src, ProductList) and src is not self:
            views.append(src)

        dst_sb = self.verticalScrollBar(); dst_val = dst_sb.value()
        src_sb = src.verticalScrollBar() if isinstance(src, ProductList) else None
        src_val = src_sb.value() if src_sb else None

        for v in views:
            v.blockSignals(True)
            v.viewport().setUpdatesEnabled(False)
            v.setAutoScroll(False)

        try:
            if isinstance(src, ProductList) and src is not self:
                # KHÔNG dùng selectedItems() vì có thể mất chọn khi thả
                order = []
                for i in range(src.count()):
                    it = src.item(i)
                    pid = int(it.data(Qt.UserRole) or 0)
                    if pid in ids:
                        order.append((i, it))
                order.sort()

                # gỡ ở src từ dưới lên
                moving = []
                for _, it in reversed(order):
                    src.takeItem(src.row(it))
                    moving.append(it)
                moving.reverse()

                # chèn vào đích
                insert_at = target_row
                for it in moving:
                    self.insertItem(insert_at, it)
                    insert_at += 1
        finally:
            for v in views:
                v.viewport().setUpdatesEnabled(True)
                v.blockSignals(False)
                v.setAutoScroll(True)
            # khôi phục vị trí cuộn
            dst_sb.setValue(dst_val)
            if src_sb is not None:
                src_sb.setValue(src_val)

        # cập nhật badge tiêu đề cho cả hai cột
        self.title_cb()
        if isinstance(src, ProductList) and hasattr(src, "title_cb"):
            src.title_cb()

        e.acceptProposedAction(); return

    def showEvent(self, e):
        super().showEvent(e)
        # Force repaint to clear any stale imagery when switching tabs
        self.viewport().update()


# ---------- One collection section ----------
class CollectionSection(QWidget):
    changed = Signal()  # ask parent board to reload all

    def __init__(self, db: DatabaseManager, coll: dict):
        super().__init__()
        self.db = db
        self.coll = coll  # {id, code, name}
        self.btn_delete = None
        self._ui()

    def _ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(8, 8, 8, 12); root.setSpacing(8)
        self.setObjectName("CollectionSection")

        # Neutral styling based on palette (no fill color, thin border, bold title)
        pal = self.palette()
        is_dark = pal.color(QPalette.Window).value() < 128
        border = "#3a3f45" if is_dark else "#d0d7de"
        text = "#e6e6e6" if is_dark else "#222"
        self.setStyleSheet(f"""
#CollectionSection {{
    background: transparent;
    border: 1px solid {border};
    border-radius: 10px;
    padding: 8px;
}}
#CollectionHeader {{
    background: transparent;
    padding: 6px 10px;
}}
#CollectionHeader QLabel {{
    font-weight: 600;
    color: {text};
}}
""")

        # Header with bold title and menu (no color chip)
        hdrw = QWidget(self); hdrw.setObjectName("CollectionHeader")
        hdr = QHBoxLayout(hdrw); hdr.setContentsMargins(0, 0, 0, 0); hdr.setSpacing(8)
        self.lbl = QLabel(f"{self.coll.get('code')} · {self.coll.get('name')}"); self.lbl.setStyleSheet("font-weight:600;")
        self.btn_menu = QPushButton("⋯"); self.btn_menu.setFixedWidth(28)
        self.btn_menu.clicked.connect(lambda: self._menu(self.btn_menu))
        hdr.addWidget(self.lbl); hdr.addStretch(1); hdr.addWidget(self.btn_menu)
        root.addWidget(hdrw)

        # List
        self.lst = ProductList(self.coll["id"], self._refresh_title)
        self.lst.internal_reordered.connect(self._reorder)
        self.lst.moved_into.connect(self._moved_into)
        
        # Auto-fit settings for collection lists
        self.lst.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lst.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.lst.setUniformItemSizes(True)
        self.lst.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

        # auto-fit khi dữ liệu thay đổi
        self.lst.model().rowsInserted.connect(lambda *_: self._fit_list_height())
        self.lst.model().rowsRemoved.connect(lambda *_: self._fit_list_height())
        
        root.addWidget(self.lst)

        # Footer
        ftr = QHBoxLayout()
        btn_create = QPushButton("+ Tạo sản phẩm"); btn_create.clicked.connect(self._create_product)
        btn_del = QPushButton("Xóa bộ sưu tập"); btn_del.clicked.connect(self._delete_collection)
        self.btn_delete = btn_del
        ftr.addWidget(btn_create); ftr.addStretch(1)
        # Ẩn nút xóa ở footer, giữ action trong menu
        try:
            self.btn_delete.hide()
            self.btn_delete.setParent(None)
            self.btn_delete.deleteLater()
        finally:
            self.btn_delete = None  # tránh dùng lại sau khi xóa
        root.addLayout(ftr)

        self.reload()

    def _refresh_title(self):
        self.lbl.setText(f"{self.coll['code']} — {self.coll['name']}  ({self.lst.count()} work items)")
        if self.btn_delete is not None:
            self.btn_delete.setEnabled(self.lst.count() == 0)

    def _fit_list_height(self):
        rows = self.lst.count()
        rh = self.lst.sizeHintForRow(0) or (self.lst.fontMetrics().height() + 18)
        sp = self.lst.spacing()
        m = self.lst.contentsMargins().top() + self.lst.contentsMargins().bottom()
        frame = self.lst.frameWidth() * 2
        h = rows * rh + max(rows - 1, 0) * sp + m + frame + 2
        h = max(80, h)  # tối thiểu cho đẹp
        self.lst.setMinimumHeight(h)
        self.lst.setMaximumHeight(h)

    def _menu(self, btn):
        m = QMenu(self)
        m.setStyleSheet(
            "QMenu { background:#ffffff; color:#111; border:1px solid #ccc; }"
            "QMenu::item:selected { background:#e9f2ff; color:#111; }"
        )
        act_rename = QAction("Đổi tên bộ sưu tập", self)
        act_delete = QAction("Xóa bộ sưu tập", self)  # cho phép bấm, sẽ chặn trong hàm xóa
        act_rename.triggered.connect(self._rename_collection)
        act_delete.triggered.connect(self._delete_collection)
        m.addAction(act_rename); m.addAction(act_delete)
        pos = btn.mapToGlobal(btn.rect().bottomLeft())
        m.exec(pos)

    def reload(self):
        self.lst.clear()
        rows = self.db.query(
            "SELECT id, product_code, product_name FROM dbo.products WHERE collection_id=? "
            "ORDER BY COALESCE(collection_order, 999999), product_code",
            [int(self.coll["id"])],
        )
        for r in rows:
            it = QListWidgetItem(f"{r['product_code']} — {r['product_name']}")
            it.setData(Qt.UserRole, int(r["id"]))
            self.lst.addItem(it)
        self._refresh_title()
        self._fit_list_height()

    # ---- DB actions
    def _reorder(self, coll_id: int, ordered_ids: list[int]):
        try:
            self.db.reorder_collection(int(coll_id), ordered_ids)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
        self._refresh_title()
        self._fit_list_height()

    def _moved_into(self, target_coll_id_or_minus1: int, ids: list[int]):
        try:
            if target_coll_id_or_minus1 == -1:
                self.db.remove_products_from_collection(ids)
            else:
                target = int(target_coll_id_or_minus1)
                self.db.assign_products_to_collection(target, ids)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
        self._refresh_title()
        self._fit_list_height()

    def _create_product(self):
        dlg = ProductDialog(self.db)
        if dlg.exec() == QDialog.Accepted:
            code = dlg.ed_code.text().strip()
            pid = self.db.query("SELECT TOP 1 id FROM dbo.products WHERE product_code=?", [code])
            if pid:
                try:
                    self.db.exec_proc("usp_assign_products_to_collection",
                                      [int(self.coll["id"]), json.dumps([int(pid[0]['id'])])])
                except Exception as e:
                    QMessageBox.critical(self, "Error", str(e))
                # thông báo cho tab Sản phẩm
                try: BUS.data_changed.emit("products","upsert",[int(pid[0]['id'])],{"code":code})
                except Exception: pass
            self.changed.emit()

    def _rename_collection(self):
        from PySide6.QtWidgets import QInputDialog
        new_name, ok = QInputDialog.getText(self, "Đổi tên", "Tên mới:", text=self.coll["name"])
        if not ok or not new_name.strip(): return
        try:
            # FIX: thiếu điều kiện WHERE id=?
            self.db.execute("UPDATE dbo.collections SET name=? WHERE id=?",
                            [new_name.strip(), int(self.coll["id"])])
            self.coll["name"] = new_name.strip()
            self._refresh_title()
            self.changed.emit()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _delete_collection(self):
        try:
            n = self.db.query("SELECT COUNT(1) AS n FROM dbo.products WHERE collection_id=?",
                              [int(self.coll["id"])])[0]["n"]
            if int(n) > 0:
                QMessageBox.information(self, "Thông báo",
                                        f"Bộ sưu tập không rỗng. Đang có {int(n)} sản phẩm.")
                return
            ret = QMessageBox.question(self, "Xác nhận xóa",
                                       f"Xóa bộ sưu tập “{self.coll['code']} · {self.coll['name']}”?",
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
            self.db.exec_proc("usp_collection_delete", [int(self.coll["id"])])
            self.changed.emit()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))


# ---------- Backlog + all collections board ----------
class BacklogBoard(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self.sections: list[CollectionSection] = []
        self._reload_pending = False
        self._bus_connected = False
        self._skip_next_reload = False
        self._ui()
        self.reload_all()
        self._bus_connect()

    def _bus_connect(self):
        if getattr(self, "_bus_connected", False):
            try:
                BUS.data_changed.disconnect(self._on_bus)
            except Exception:
                pass
            self._bus_connected = False
        if not self._bus_connected:
            BUS.data_changed.connect(self._on_bus)
            self._bus_connected = True

    def _on_bus(self, entity, action, ids, fields):
        if entity not in ("products", "collections"):
            return
        if getattr(self, "_skip_next_reload", False):
            self._skip_next_reload = False
            return
        if self._reload_pending:
            return
        self._reload_pending = True
        QTimer.singleShot(120, self._do_reload)

    def _do_reload(self):
        self._reload_pending = False
        self.reload_all()

    def _ui(self):
        root = QVBoxLayout(self)

        # Top bar
        bar = QHBoxLayout()
        self.btn_new_coll = QPushButton("Tạo bộ sưu tập"); self.btn_new_coll.clicked.connect(self._new_collection)
        btn_refresh = QPushButton("Làm mới"); btn_refresh.clicked.connect(self.reload_all)
        bar.addWidget(self.btn_new_coll); bar.addStretch(1); bar.addWidget(btn_refresh)
        root.addLayout(bar)

        body = QHBoxLayout()

        # Left: backlog
        left = QVBoxLayout()
        self.lbl_backlog = QLabel("Chưa thuộc bộ sưu tập")
        left.addWidget(self.lbl_backlog)

        self.btn_add_product = QPushButton("+ Thêm sản phẩm")
        self.btn_add_product.clicked.connect(self._create_product_in_backlog)
        left.addWidget(self.btn_add_product)

        self.lst_backlog = ProductList(None, self._update_backlog_title)
        self.lst_backlog.moved_into.connect(self._backlog_drop)  # drop onto backlog => remove from collections
        self.lst_backlog.selectionModel().selectionChanged.connect(self._on_backlog_selection)
        left.addWidget(self.lst_backlog)

        self.btn_new_from_sel = QPushButton("Tạo bộ sưu tập từ lựa chọn")
        self.btn_new_from_sel.setVisible(False)
        self.btn_new_from_sel.clicked.connect(self._create_collection_from_backlog)
        left.addWidget(self.btn_new_from_sel)

        body.addLayout(left, 4)

        # Right: scrollable collections
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._scroll_body = QWidget(objectName="ScrollBody")
        self._scroll_body.setStyleSheet("#ScrollBody { background: #fafbfc; }")
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll_lay = QVBoxLayout(self._scroll_body)
        self.scroll_lay.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self._scroll_body)
        body.addWidget(self.scroll, 8)

        root.addLayout(body)

    def _new_collection(self):
        code, ok = QInputDialog.getText(self, "Tạo bộ sưu tập", "Mã bộ sưu tập:")
        if not ok or not code.strip():
            return
        name, ok2 = QInputDialog.getText(self, "Tạo bộ sưu tập", "Tên bộ sưu tập:")
        if not ok2 or not name.strip():
            return
        try:
            if hasattr(self.db, "collection_create"):
                self.db.collection_create(name.strip(), code.strip())
            else:
                self.db.exec_proc("usp_collection_create", [code.strip(), name.strip()])
            self.reload_all()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Tạo bộ sưu tập thất bại: {e}")

    def _update_backlog_title(self):
        self.lbl_backlog.setText(f"Backlog (chưa thuộc bộ sưu tập)  ({self.lst_backlog.count()} work items)")

    def _on_backlog_selection(self, *_):
        self.btn_new_from_sel.setVisible(len(self.lst_backlog.selectedItems()) >= 2)

    def _create_product_in_backlog(self):
        dlg = ProductDialog(self.db)
        if dlg.exec() == QDialog.Accepted:
            code = dlg.ed_code.text().strip()
            pid = self.db.query("SELECT TOP 1 id FROM dbo.products WHERE product_code=?", [code])
            if pid:
                try: BUS.data_changed.emit("products","upsert",[int(pid[0]['id'])],{"code":code})
                except Exception: pass
            self.reload_all()  # new product stays in backlog

    def _backlog_drop(self, _minus1: int, ids: list[int]):
        try:
            self.db.remove_products_from_collection(ids)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
        self._update_backlog_title()

    def _create_collection_from_backlog(self):
        from PySide6.QtCore import QTimer
        from common import BUS
        
        ids = [int(it.data(Qt.UserRole)) for it in self.lst_backlog.selectedItems() if it.data(Qt.UserRole)]
        if len(ids) < 2: 
            QMessageBox.information(self, "", "Chọn ít nhất 2 sản phẩm")
            return
        
        dlg = CollectionNewDialog(self)
        if dlg.exec() != QDialog.Accepted: 
            return
        name, code = dlg.data()
        if not name: 
            QMessageBox.warning(self, "", "Tên bộ sưu tập là bắt buộc")
            return
        # tự upper, vẫn giữ dấu
        name_up = name.upper()
        code_up = code.upper() if code else None

        try:
            cid = self.db.collection_create(name=name_up, code=code_up)
            self.db.assign_products_to_collection(cid, ids)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))
            return

        BUS.data_changed.emit("collections", "create", [int(cid)], {"name": name_up, "code": code_up or ""})
        BUS.data_changed.emit("products", "collection_set", [int(x) for x in ids], {"collection_id": int(cid)})
        QTimer.singleShot(0, self.reload_all)
        try: 
            QTimer.singleShot(0, self.parent_products_reload)
        except: 
            pass

    # helpers
    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().setParent(None); it.widget().deleteLater()
            elif it.layout():
                self._clear_layout(it.layout())

    def reload_all(self):
        # giữ vị trí cuộn trước khi nạp lại (tránh "mất" bộ sưu tập trên cùng)
        sb = self.scroll.verticalScrollBar()
        old_val = sb.value() if sb else 0

        # reload backlog
        self.lst_backlog.clear()
        rows = self.db.query(
            "SELECT id, product_code, product_name FROM dbo.products WHERE collection_id IS NULL ORDER BY product_code"
        )
        for r in rows:
            it = QListWidgetItem(f"{r['product_code']} — {r['product_name']}")
            it.setData(Qt.UserRole, int(r["id"]))
            self.lst_backlog.addItem(it)
        self._update_backlog_title()

        # reload collections
        self._clear_layout(self.scroll_lay)
        self.sections = []
        cols = self.db.query("SELECT id, code, name FROM dbo.collections WHERE active=1 ORDER BY code")
        for c in cols:
            sec = CollectionSection(self.db, c)
            sec.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            sec.changed.connect(self.reload_all)
            self.sections.append(sec)
            self.scroll_lay.addWidget(sec)
        self.scroll_lay.addStretch(1)

        # khôi phục vị trí cuộn cũ (không ép cuộn xuống đáy)
        QTimer.singleShot(0, lambda: (sb and sb.setValue(old_val)))


# Backward-compatible alias
CollectionBacklogWidget = BacklogBoard
