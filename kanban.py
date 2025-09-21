from typing import Dict, List
from PySide6.QtCore import Qt, QMimeData
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame, QPushButton, QMessageBox
)
from PySide6.QtGui import QPixmap, QDrag, QPainter, QColor, QFont
from models import ProductInfo
from common import STATUSES, STATUS_BG, PREFS
from db import DatabaseManager

class ProductCard(QFrame):
    BASE_W, BASE_H = 260, 320
    def __init__(self, product: ProductInfo):
        super().__init__()
        self.product = product
        scale = int(PREFS.get("card_scale") or 90)
        self.setFixedSize(int(280*scale/100), int(350*scale/100))
        self.compact = True
        self.scale_pct = scale
        self.setFrameStyle(QFrame.Box)
        self.setStyleSheet("""
            QFrame { background-color: white; border: 2px solid #e0e0e0; border-radius: 8px; margin: 5px; }
            QFrame:hover { border-color: #4CAF50; }
        """)
        self._ui()

    def _apply_size(self):
        w = int(self.BASE_W * self.scale_pct / 100)
        h = int(self.BASE_H * self.scale_pct / 100)
        self.setFixedSize(w+20, h+30)

    def _ui(self):
        from PySide6.QtWidgets import QVBoxLayout, QLabel, QProgressBar
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(10, 10, 10, 10)
        self.img = QLabel(); self.img.setAlignment(Qt.AlignCenter)
        self.img.setStyleSheet("border: 1px solid #ddd; background:#f5f5f5;")
        self.lay.addWidget(self.img)
        self.info = QVBoxLayout()
        self.lbl_code = QLabel(f"<b>{self.product.product_code}</b>")
        self.lbl_name = QLabel(self.product.product_name); self.lbl_name.setWordWrap(True)
        self.info.addWidget(self.lbl_code)
        self.info.addWidget(self.lbl_name)
        self.lbl_coll = QLabel(f"📁 {self.product.collection_code}") if self.product.collection_code else None
        self.lbl_mf = QLabel(f"🧵 {self.product.main_fabric}") if self.product.main_fabric else None
        self.lbl_fs = QLabel(f"🏭 {self.product.fabric_supplier}") if self.product.fabric_supplier else None
        self.lbl_fx = QLabel(f"🏗️ {self.product.factory_name}") if self.product.factory_name else None
        for w in [self.lbl_coll, self.lbl_mf, self.lbl_fs, self.lbl_fx]:
            if w: self.info.addWidget(w)
        self.lay.addLayout(self.info)
        self.pb = QProgressBar(); self.lay.addWidget(self.pb)
        # fill data
        if self.product.image_data:
            px = QPixmap(); px.loadFromData(self.product.image_data)
            self.img.setPixmap(px.scaledToHeight(118, Qt.SmoothTransformation))
        else:
            self.img.setText("No Image")
        self.pb.setValue(int(self.product.progress_pct or 0))
        self._apply_size()

    def apply_prefs(self, compact: bool, scale_pct: int):
        self.compact = compact
        self.scale_pct = max(70, min(150, int(scale_pct or 90)))
        # compact: ẩn bớt chi tiết để tăng mật độ
        if self.lbl_fs: self.lbl_fs.setVisible(not compact)
        if self.lbl_fx: self.lbl_fx.setVisible(not compact)
        self._apply_size()

class KanbanColumn(QFrame):
    def __init__(self, status_code: str, title: str, on_drop):
        super().__init__()
        self.status_code = status_code; self.on_drop = on_drop
        self.setFrameStyle(QFrame.StyledPanel | QFrame.Raised)
        self.setAcceptDrops(True)
        self.setStyleSheet("QFrame{background:#fafafa;border:1px solid #e0e0e0;border-radius:8px}")
        self._ui(title)

    def _ui(self, title: str):
        self.v = QVBoxLayout(self)
        hdr = QLabel(title); hdr.setAlignment(Qt.AlignCenter)
        hdr.setStyleSheet("QLabel{background:#4CAF50;color:white;padding:6px;border-top-left-radius:8px;border-top-right-radius:8px}")
        self.v.addWidget(hdr)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.inner = QWidget(); self.inner_l = QVBoxLayout(self.inner); self.inner_l.addStretch(1)
        self.scroll.setWidget(self.inner)
        self.v.addWidget(self.scroll)

    def clear_cards(self):
        # remove all cards before the stretch
        for i in reversed(range(self.inner_l.count()-1)):
            w = self.inner_l.itemAt(i).widget()
            if w:
                w.setParent(None)

    def add_card(self, card: QWidget):
        self.inner_l.insertWidget(self.inner_l.count()-1, card)

    # DnD
    def dragEnterEvent(self, e):
        if e.mimeData().hasText() and e.mimeData().text().startswith("product:"):
            e.acceptProposedAction()

    def dropEvent(self, e):
        txt = e.mimeData().text()
        try:
            pid = int(txt.split(":",1)[1])
        except Exception:
            return
        self.on_drop(pid, self.status_code)
        e.acceptProposedAction()

class KanbanBoard(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self.columns: Dict[str, KanbanColumn] = {}
        self.compact = True
        self.scale_pct = int(PREFS.get("card_scale") or 90)
        PREFS.changed.connect(lambda k,v: self.reload() if k in ("card_scale","kanban_compact") else None)
        self._ui(); self._wire(); self.reload()

    def _ui(self):
        root = QVBoxLayout(self)
        tools = QHBoxLayout();
        btn_refresh = QPushButton("Làm mới"); btn_refresh.clicked.connect(self.reload)
        tools.addWidget(btn_refresh); tools.addStretch(1)
        root.addLayout(tools)
        self.row = QHBoxLayout(); root.addLayout(self.row)
        for code, label in STATUSES:
            col = KanbanColumn(code, label, self._handle_drop)
            self.columns[code] = col
            self.row.addWidget(col, 1)

    def _wire(self):
        self.compact = bool(str(PREFS.get("kanban_compact")).lower() in ("1","true","yes","on"))
        try:
            self.scale_pct = int(PREFS.get("card_scale"))
        except Exception:
            self.scale_pct = 90

    def _on_pref(self, key: str, value):
        if key == "kanban_compact":
            self.compact = bool(str(value).lower() in ("1","true","yes","on"))
            self._apply_to_cards()
        elif key == "card_scale":
            try:
                self.scale_pct = int(value)
            except Exception:
                self.scale_pct = 90
            self._apply_to_cards()

    def _apply_to_cards(self):
        for col in self.columns.values():
            for i in range(col.inner_l.count()-1):
                w = col.inner_l.itemAt(i).widget()
                if isinstance(w, ProductCard):
                    w.apply_prefs(self.compact, self.scale_pct)

    def reload(self):
        # clear all columns
        for col in self.columns.values():
            col.clear_cards()
        # fetch
        rows = self.db.kanban_products()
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
            card.apply_prefs(self.compact, self.scale_pct)
            self.columns.get(p.status, self.columns[STATUSES[0][0]]).add_card(card)

    def _handle_drop(self, product_id: int, new_status: str):
        try:
            self.db.set_product_status_by_id(product_id, new_status)
            self.reload()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Cập nhật trạng thái thất bại: {e}")