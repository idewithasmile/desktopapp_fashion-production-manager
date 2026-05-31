from typing import Dict, List
from PySide6.QtCore import Qt, QMimeData, QTimer, QPoint, QSize
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame, QPushButton, QMessageBox, QProgressBar, QSizePolicy, QComboBox, QGraphicsOpacityEffect, QStyledItemDelegate, QStyleOptionViewItem, QStyle
)
from PySide6.QtGui import QPixmap, QDrag, QPainter, QColor, QFont, QCursor, QBrush, QStandardItemModel, QStandardItem
from models import ProductInfo
from common import STATUSES, STATUS_COLORS, THEMES, PREFS, BUS, scale_into_box, pm_from_blob_safe
from db import DatabaseManager

MIMETYPE = "application/x-product-id"
EMPTY_ROLE = Qt.UserRole + 50

HOLD_MS = 300  # thời gian nhấn giữ (ms)

class ProductCard(QFrame):
    def __init__(self, product, parent=None):
        super().__init__(parent)
        self.product = product
        self.setObjectName("KanbanCard")
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._pressing = False
        self._press_pos = QPoint()
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self._begin_drag_hold)
        self.setCursor(Qt.OpenHandCursor)
        self._ui()

    def _ui(self):
        from PySide6.QtWidgets import QVBoxLayout, QLabel, QProgressBar
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)

        self.band = QFrame()
        self.band.setObjectName("KanbanCardBand")
        self.band.setFixedWidth(4)
        self.band.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.lay.addWidget(self.band)

        self.body = QWidget()
        self.body.setObjectName("KanbanCardBody")
        self.body_l = QVBoxLayout(self.body)
        self.body_l.setContentsMargins(10, 8, 10, 8)
        self.body_l.setSpacing(6)
        self.lay.addWidget(self.body, 1)

        self.img = QLabel()
        self.img.setObjectName("KanbanCardImage")
        self.img.setAlignment(Qt.AlignCenter)
        self.img.setScaledContents(False)
        self.body_l.addWidget(self.img)

        self.info = QVBoxLayout()
        self.info.setSpacing(2)
        self.lbl_code = QLabel(self.product.product_code)
        self.lbl_code.setProperty("class", "kanban-code")
        self.lbl_name = QLabel(self.product.product_name)
        self.lbl_name.setProperty("class", "kanban-name")
        self.lbl_name.setWordWrap(True)
        self.info.addWidget(self.lbl_code)
        self.lbl_code.setToolTip(self.product.product_code)
        self.info.addWidget(self.lbl_name)
        self.lbl_name.setToolTip(self.product.product_name)
        self.lbl_coll = QLabel(f"\U0001F4C1 {self.product.collection_code}") if self.product.collection_code else None
        self.lbl_mf = QLabel(f"\U0001F9F5 {self.product.main_fabric}") if self.product.main_fabric else None
        self.lbl_fs = QLabel(f"\U0001FFED {self.product.fabric_supplier}") if self.product.fabric_supplier else None
        self.lbl_fx = QLabel(f"\U0001F3D7\uFE0F {self.product.factory_name}") if self.product.factory_name else None
        for w in [self.lbl_coll, self.lbl_mf, self.lbl_fs, self.lbl_fx]:
            if w:
                w.setProperty("class", "kanban-meta")
                self.info.addWidget(w)
        for w in [self.lbl_coll, self.lbl_mf, self.lbl_fs, self.lbl_fx]:
            if w:
                w.setToolTip(w.text())
        self.body_l.addLayout(self.info)

        self.pb = QProgressBar()
        self.pb.setTextVisible(False)
        self.body_l.addWidget(self.pb)
        if self.product.image_data:
            pm = pm_from_blob_safe(self.product.image_data)
            if not pm.isNull():
                self.img._orig_pm = pm
                self._apply_card_image(pm)
            else:
                self.img.hide()
        else:
            self.img.hide()
        self.pb.setValue(int(self.product.progress_pct or 0))
        self._apply_status_color()

    def set_progress(self, percent: int):
        try:
            self.pb.setValue(int(percent))
            self.product.progress_pct = int(percent)
        except Exception:
            pass

    def _apply_card_image(self, pm: QPixmap, h: int = 118):
        if pm and not pm.isNull():
            spm = pm.scaledToHeight(h, Qt.SmoothTransformation)
            self.img.setPixmap(spm)
            self.img.setFixedHeight(spm.height())
            self.img.show()

    def _apply_status_color(self):
        col = STATUS_COLORS.get(self.product.status)
        if not col:
            return
        self.band.setStyleSheet(f"background-color: {col};")

    def set_status(self, status: str):
        try:
            self.product.status = status
        except Exception:
            pass
        self._apply_status_color()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._pressing = True
            self._press_pos = e.pos()
            self.setCursor(Qt.ClosedHandCursor)
            self._hold.start(HOLD_MS)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._pressing = False
        self._hold.stop()
        self.setCursor(Qt.OpenHandCursor)
        super().mouseReleaseEvent(e)

    # KHÔNG cần mouseMoveEvent để đếm khoảng cách nữa
    # def mouseMoveEvent(self, e): pass

    def _begin_drag_hold(self):
        if not self._pressing:
            return
        self._pressing = False; self._hold.stop()
        drag = QDrag(self)
        md = QMimeData(); md.setData(MIMETYPE, str(self.product.id).encode("utf-8"))
        drag.setMimeData(md)
        pm = self.grab()
        p = QPainter(pm); p.fillRect(pm.rect(), QColor(0, 0, 0, 80)); p.end()
        drag.setPixmap(pm)
        drag.setHotSpot(self._press_pos)
        drag.exec(Qt.MoveAction)

    def resizeEvent(self, e):
        pm = getattr(self.img, "_orig_pm", None)
        if isinstance(pm, QPixmap) and not pm.isNull():
            self._apply_card_image(pm, 118)
        super().resizeEvent(e)

class DimIfEmptyDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        is_empty = bool(index.data(EMPTY_ROLE))
        if is_empty or not (index.flags() & Qt.ItemIsEnabled):
            opt = QStyleOptionViewItem(option)
            opt.state &= ~QStyle.State_Enabled
            super().paint(painter, opt, index)
            return
        super().paint(painter, option, index)

class _DropArea(QWidget):
    def __init__(self, on_drop, status_code, parent=None):
        super().__init__(parent)
        self.on_drop = on_drop
        self.status_code = status_code
        self.setAcceptDrops(True)
        # overlay viền drop để tránh thay đổi stylesheet gây flicker
        self._drop_overlay = QFrame(self)
        self._drop_overlay.setObjectName("KanbanDropOverlay")
        self._drop_overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._drop_overlay.hide()

    def _show_overlay(self, on: bool):
        if on:
            r = self.rect().adjusted(2, 2, -2, -2)
            self._drop_overlay.setGeometry(r)
            self._drop_overlay.show(); self._drop_overlay.raise_()
        else:
            self._drop_overlay.hide()

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIMETYPE):
            self._show_overlay(True)
            e.setDropAction(Qt.MoveAction); e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIMETYPE):
            self._show_overlay(True)
            e.setDropAction(Qt.MoveAction); e.accept()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._show_overlay(False)
        e.accept()

    def dropEvent(self, e):
        if not e.mimeData().hasFormat(MIMETYPE): 
            e.ignore(); return
        pid = int(bytes(e.mimeData().data(MIMETYPE)).decode("utf-8"))
        self._show_overlay(False)
        e.setDropAction(Qt.MoveAction); e.accept()
        QTimer.singleShot(0, lambda: self.on_drop(pid, self.status_code))

    def resizeEvent(self, ev):
        if self._drop_overlay.isVisible():
            self._drop_overlay.setGeometry(self.rect().adjusted(2, 2, -2, -2))
        super().resizeEvent(ev)

class KanbanColumn(QFrame):
    def __init__(self, status_code: str, title: str, on_drop):
        super().__init__()
        self.setObjectName("KanbanColumn")
        self.setFrameShape(QFrame.NoFrame)
        self.status_code = status_code; self.on_drop = on_drop
        self.setAcceptDrops(True)
        self._ui(title)
        self.setStyleSheet("")  # để style lấy từ app

    def _ui(self, title: str):
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(0)
        hdr_wrap = QWidget(self)
        hdr_wrap.setObjectName("KanbanHeaderWrap")
        hdr_l = QVBoxLayout(hdr_wrap)
        hdr_l.setContentsMargins(10, 8, 10, 6)
        hdr_l.setSpacing(6)
        hdr = QLabel(title)
        hdr.setObjectName("KanbanHeaderTitle")
        hdr.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        hdr_l.addWidget(hdr)
        bar = QFrame()
        bar.setObjectName("KanbanHeaderBar")
        bar.setFixedHeight(2)
        self._apply_header_style(bar)
        hdr_l.addWidget(bar)
        self.v.addWidget(hdr_wrap)
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("KanbanScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.inner = _DropArea(self.on_drop, self.status_code, self)
        self.inner_l = QVBoxLayout(self.inner)
        self.inner_l.setContentsMargins(6, 6, 6, 6)
        self.inner_l.setSpacing(8)
        self.inner_l.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self.inner)
        self.v.addWidget(self.scroll)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def _apply_header_style(self, bar: QWidget):
        base = STATUS_COLORS.get(self.status_code)
        if not base:
            return
        bar.setStyleSheet(f"background-color: {base};")

    def _fit_card_width(self, w: QWidget):
        vw = self.scroll.viewport().width()
        m = self.inner_l.contentsMargins()
        target = max(120, vw - m.left() - m.right())
        w.setMinimumWidth(target)
        w.setMaximumWidth(target)

    def reflow(self):
        # Fit chiều rộng và scale lại ảnh nếu thẻ có QLabel lưu pixmap gốc
        for i in range(self.inner_l.count()):
            it = self.inner_l.itemAt(i)
            w = it.widget()
            if not w: continue
            self._fit_card_width(w)
        # cập nhật ảnh theo chiều rộng hiện tại
        self.update_item_images()

    def create_item_widget(self, image_path, title, description):
        item_widget = QWidget()
        item_widget.setObjectName("KanbanCard")
        item_layout = QVBoxLayout(item_widget)
        item_layout.setContentsMargins(4, 4, 4, 4)
        item_layout.setSpacing(4)
        image_label = QLabel()
        image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        image_label.setScaledContents(False)
        image_label.setMinimumHeight(200)
        if image_path:
            pixmap = QPixmap(image_path)
            if not pixmap.isNull():
                container_width = self.inner.width() - 12
                scaled_pixmap = self.load_image_with_ratio(pixmap, container_width)
                image_label.setPixmap(scaled_pixmap)
                image_label.setFixedHeight(scaled_pixmap.height())
        title_label = QLabel(title)
        title_label.setWordWrap(True)
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setStyleSheet("font-weight: bold; font-size: 12px; margin: 2px;")
        desc_label = QLabel(description)
        desc_label.setWordWrap(True)
        desc_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        desc_label.setStyleSheet("font-size: 11px; margin: 2px;")
        desc_label.setMaximumHeight(40)
        item_layout.addWidget(image_label)
        item_layout.addWidget(title_label)
        item_layout.addWidget(desc_label)
        return item_widget

    def load_image_with_ratio(self, pixmap, max_width):
        if pixmap.isNull():
            return pixmap
        width = pixmap.width()
        height = pixmap.height()
        if width == 0 or height == 0:
            return pixmap
        ratio = height / width
        if ratio > 1.2:
            scaled_height = int(max_width * ratio)
            return pixmap.scaled(max_width, scaled_height, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        else:
            return pixmap.scaledToWidth(max_width, Qt.TransformationMode.SmoothTransformation)

    def update_item_images(self):
        container_width = self.inner.width() - 12
        for i in range(self.inner_l.count()):
            it = self.inner_l.itemAt(i)
            if not it or not it.widget():
                continue
            for child in it.widget().findChildren(QLabel):
                # If label has original pixmap (Kanban card), rescale from original with fixed height
                orig = getattr(child, "_orig_pm", None)
                if isinstance(orig, QPixmap) and not orig.isNull():
                    spm = orig.scaledToHeight(118, Qt.SmoothTransformation)
                    child.setPixmap(spm)
                    child.setFixedHeight(spm.height())
                    break
                pm = child.pixmap()
                if pm and not pm.isNull():
                    pm_src = getattr(child, "_orig_pm", pm)
                    spm = self.load_image_with_ratio(pm_src, container_width)
                    child.setPixmap(spm)
                    child.setFixedHeight(spm.height())
                    break

    def add_item(self, image_path, title, description):
        item_widget = self.create_item_widget(image_path, title, description)
        item_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.inner_l.insertWidget(self.inner_l.count() - 1, item_widget)
        item_widget.setMinimumWidth(self.inner.width() - 12)

    def add_card(self, card: QWidget):
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.inner_l.addWidget(card, 0, Qt.AlignTop)
        self._fit_card_width(card)

    def resizeEvent(self, e):
        QTimer.singleShot(0, self.reflow)
        super().resizeEvent(e)

    def clear_cards(self):
        for i in reversed(range(self.inner_l.count())):
            w = self.inner_l.itemAt(i).widget()
            if w:
                w.setParent(None)


    # DnD
    def dragEnterEvent(self, e):
        if e.mimeData().hasText() and e.mimeData().text().startswith("product:"):
            e.acceptProposedAction()
    def dragMoveEvent(self, e):
        if e.mimeData().hasText() and e.mimeData().text().startswith("product:"):
            e.acceptProposedAction()
    def dropEvent(self, e):
        pid = int(e.mimeData().text().split(":")[1])
        self.on_drop(pid, self.status_code)
        e.acceptProposedAction()

class KanbanBoard(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._coll_btns: dict[int, QWidget] = {}
        self._coll_counts: dict[int, int] = {}
        self.columns: Dict[str, KanbanColumn] = {}
        self._skip_next_reload = False
        self._ui(); self.reload()
        self._apply_theme_styles()
        PREFS.changed.connect(self._on_pref_changed)
        BUS.data_changed.connect(self._on_products_changed)

    # --- progress helpers ---
    def _fetch_progress(self, ids: list[int]) -> dict[int, int]:
        if not ids:
            return {}
        ph = ",".join("?" for _ in ids)
        rows = self.db.query(
            f"SELECT id, COALESCE(progress_pct,0) AS p FROM dbo.v_products_with_progress WHERE id IN ({ph})",
            ids,
        )
        return {int(r["id"]): int(r.get("p") or 0) for r in rows}

    def _apply_progress_map(self, id2p: dict[int, int]):
        if not id2p:
            return
        for col in self.columns.values():
            lay = col.inner_l
            for i in range(lay.count()):
                w = lay.itemAt(i).widget()
                if isinstance(w, ProductCard) and getattr(w, "product", None):
                    pid = int(getattr(w.product, "id", 0) or 0)
                    if pid in id2p:
                        p = id2p[pid]
                        if hasattr(w, "set_progress"):
                            try:
                                w.set_progress(p)
                            except Exception:
                                pass

    def _ui(self):
        root = QVBoxLayout(self)
        tools = QHBoxLayout()
        self.cb_coll = QComboBox()
        self._coll_model = QStandardItemModel(self.cb_coll)
        self.cb_coll.setModel(self._coll_model)
        self.cb_coll.setModelColumn(0)
        # Delegate to dim empty rows
        self.cb_coll.view().setItemDelegate(DimIfEmptyDelegate(self))
        it_all = QStandardItem("Tất cả bộ sưu tập")
        it_all.setData(None, Qt.UserRole)
        self._coll_model.appendRow(it_all)
        self._last_valid_coll_id = None
        self.cb_coll.currentIndexChanged.connect(self._on_coll_changed)
        btn_refresh = QPushButton("Làm mới"); btn_refresh.clicked.connect(self.reload)
        tools.addWidget(QLabel("Bộ sưu tập:")); tools.addWidget(self.cb_coll)
        tools.addStretch(1); tools.addWidget(btn_refresh)
        root.addLayout(tools)
        self.row = QHBoxLayout()
        self.row.setContentsMargins(8, 0, 8, 8)
        self.row.setSpacing(12)
        root.addLayout(self.row)
        for code, label in STATUSES:
            col = KanbanColumn(code, label, self._handle_drop)
            self.columns[code] = col
            self.row.addWidget(col, 1)
        self._load_collections()
        self._refresh_collection_states()

    def _get_theme(self) -> dict:
        name = str(PREFS.get("theme") or "dark").lower()
        return THEMES.get(name, THEMES["dark"])

    def _apply_theme_styles(self):
        t = self._get_theme()
        self.setStyleSheet(
            f"""
#KanbanColumn {{
    background: {t['bg_elev']};
    border: 1px solid {t['border']};
    border-radius: 4px;
}}
#KanbanHeaderWrap {{
    background: transparent;
    border-bottom: 1px solid {t['border']};
}}
#KanbanHeaderTitle {{
    color: {t['text']};
    font-weight: 600;
    letter-spacing: 0.2px;
}}
#KanbanScroll {{
    background: transparent;
}}
#KanbanCard {{
    background: {t['bg_elev']};
    border: 1px solid {t['border']};
    border-radius: 4px;
}}
#KanbanCardImage {{
    background: {t['bg']};
    border: 1px solid {t['border']};
    border-radius: 2px;
}}
#KanbanCard QLabel[class="kanban-name"] {{
    color: {t['text']};
}}
#KanbanCard QLabel[class="kanban-code"] {{
    color: {t['text']};
    font-weight: 600;
}}
#KanbanCard QLabel[class="kanban-meta"] {{
    color: {t['subtext']};
}}
#KanbanCard QProgressBar {{
    background: {t['border']};
    border: none;
    border-radius: 2px;
    height: 4px;
}}
#KanbanCard QProgressBar::chunk {{
    background: {t['primary']};
    border-radius: 2px;
}}
#KanbanDropOverlay {{
    border: 1px solid {t['border_strong']};
    border-radius: 4px;
    background: transparent;
}}
"""
        )

    def _on_pref_changed(self, k, v):
        if k == "theme":
            self._apply_theme_styles()

    def _load_collections(self):
        cur = self.cb_coll.currentData()
        self.cb_coll.blockSignals(True)
        self._coll_model.clear()
        it_all = QStandardItem("Tất cả bộ sưu tập")
        it_all.setData(None, Qt.UserRole)
        self._coll_model.appendRow(it_all)
        for c in self.db.get_collections():
            it = QStandardItem(f"{c['code']} — {c['name']}")
            it.setData(int(c['id']), Qt.UserRole)
            self._coll_model.appendRow(it)
        # khôi phục lựa chọn cũ nếu có
        if cur is not None:
            for i in range(self.cb_coll.count()):
                if self.cb_coll.itemData(i) == cur:
                    self.cb_coll.setCurrentIndex(i); break
        self.cb_coll.blockSignals(False)
        self._refresh_collection_states()
        # ensure last valid selection is remembered
        sel = self.cb_coll.currentData()
        if sel is not None and self._coll_counts.get(int(sel), 0) > 0:
            self._last_valid_coll_id = int(sel)

    def reload(self):
        for col in self.columns.values():
            col.clear_cards()
        coll_id = self.cb_coll.currentData()
        rows = self.db.kanban_products(coll_id)
        for r in rows:
            p = ProductInfo(
                id=int(r["id"]),
                product_code=r["product_code"],
                product_name=r["product_name"],
                sku=r.get("sku"),
                status=r["status"],
                collection_code=r.get("collection_code"),
                collection_name=r.get("collection_name"),
                main_fabric=r.get("main_fabric"),
                fabric_supplier=r.get("fabric_supplier_name"),
                per_unit_qty=float(r["per_unit_qty"]) if r.get("per_unit_qty") is not None else None,
                production_qty=r.get("production_qty"),
                factory_name=r.get("factory_name"),
                image_data=r.get("image_data"),
                progress_pct=int(r.get("progress_pct") or 0),
            )
            card = ProductCard(p)
            self.columns.get(p.status, self.columns[STATUSES[0][0]]).add_card(card)

    def _on_products_changed(self, entity, action, ids, fields):
        if self._skip_next_reload:
            # Bỏ qua một lần reload do tự ta đã cập nhật UI tại chỗ
            self._skip_next_reload = False
            return
        if entity in ("products", "collections"):
            QTimer.singleShot(50, self._refresh_collection_states)
        self._load_collections()
        self.reload()

    def _on_coll_changed(self, idx: int):
        cid = self.cb_coll.itemData(idx)
        # allow 'All' selection
        if cid is None:
            self._last_valid_coll_id = None
            self.reload(); return
        n = self._coll_counts.get(int(cid), 0)
        if n == 0:
            # revert to last valid or 'All'
            target = None if self._last_valid_coll_id is None else self._last_valid_coll_id
            self.cb_coll.blockSignals(True)
            if target is None:
                self.cb_coll.setCurrentIndex(0)
            else:
                for i in range(self.cb_coll.count()):
                    if self.cb_coll.itemData(i) == target:
                        self.cb_coll.setCurrentIndex(i); break
            self.cb_coll.blockSignals(False)
            return
        # valid selection
        self._last_valid_coll_id = int(cid)
        self.reload()

    def _refresh_collection_states(self):
        # lấy số sản phẩm/collection
        rows = self.db.query(
            """
        SELECT c.id, COUNT(p.id) AS n
        FROM dbo.collections c
        LEFT JOIN dbo.products p ON p.collection_id = c.id
        GROUP BY c.id
            """
        )
        self._coll_counts = {int(r["id"]): int(r["n"]) for r in rows}

        # Disable selection for empty collections and mark EMPTY_ROLE for delegate
        m = self._coll_model
        for i in range(m.rowCount()):
            it = m.item(i, 0)
            if not it:
                continue
            cid = it.data(Qt.UserRole)
            if cid is None:
                # 'All' row
                it.setFlags(it.flags() | (Qt.ItemIsEnabled | Qt.ItemIsSelectable))
                it.setData(False, EMPTY_ROLE)
                continue
            n = self._coll_counts.get(int(cid), 0)
            empty = (n == 0)
            it.setData(empty, EMPTY_ROLE)
            if empty:
                it.setFlags(it.flags() & ~(Qt.ItemIsEnabled | Qt.ItemIsSelectable))
            else:
                it.setFlags(it.flags() | (Qt.ItemIsEnabled | Qt.ItemIsSelectable))

        # force view repaint
        if m.rowCount() > 0:
            tl = m.index(0, 0)
            br = m.index(m.rowCount() - 1, 0)
            m.dataChanged.emit(tl, br, [])

    def _handle_drop(self, product_id: int, new_status: str):
        # 1) Tìm card và cột nguồn
        src_col = None
        card_widget = None
        for code, col in self.columns.items():
            lay = col.inner_l
            for i in range(lay.count()):
                w = lay.itemAt(i).widget()
                if isinstance(w, ProductCard) and getattr(w, "product", None) and int(w.product.id) == int(product_id):
                    src_col = col
                    card_widget = w
                    break
            if card_widget:
                break

        dst_col = self.columns.get(new_status)
        if not dst_col:
            QMessageBox.critical(self, "Lỗi", "Không tìm thấy cột đích cho trạng thái mới")
            return

        if src_col is dst_col:
            # Không cần di chuyển nếu cùng cột
            try:
                self._skip_next_reload = True
                self.db.set_product_status_by_id(product_id, new_status)
            except Exception as e:
                QMessageBox.critical(self, "Lỗi", f"Cập nhật trạng thái thất bại: {e}")
            return

        # 2) DB: đặt cờ bỏ qua reload 1 nhịp, cập nhật trạng thái
        self._skip_next_reload = True
        try:
            self.db.set_product_status_by_id(product_id, new_status)
        except Exception as e:
            self._skip_next_reload = False
            QMessageBox.critical(self, "Lỗi", f"Cập nhật trạng thái thất bại: {e}")
            return

        # 3) UI: di chuyển tại chỗ, tránh chớp (tắt update tạm thời)
        views = []
        if src_col: views.append(src_col)
        if dst_col not in views: views.append(dst_col)
        for v in views:
            v.blockSignals(True)
            v.viewport().setUpdatesEnabled(False) if hasattr(v, "viewport") else None

        try:
            if card_widget is not None:
                card_widget.setParent(None)
                # update model trên card
                try:
                    if hasattr(card_widget, "set_status"):
                        card_widget.set_status(new_status)
                    else:
                        card_widget.product.status = new_status
                except Exception:
                    pass
                dst_col.add_card(card_widget)
                QTimer.singleShot(0, dst_col.reflow)
        finally:
            for v in views:
                if hasattr(v, "viewport"):
                    v.viewport().setUpdatesEnabled(True)
                v.blockSignals(False)

        # 4) Cập nhật badge/đếm bộ sưu tập nhẹ nhàng
        QTimer.singleShot(50, self._refresh_collection_states)

        # 5) Cập nhật tiến độ ngay, không reload
        try:
            id2p = self._fetch_progress([int(product_id)])
            self._apply_progress_map(id2p)
        except Exception:
            pass