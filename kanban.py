from typing import Dict, List
from PySide6.QtCore import Qt, QMimeData
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame, QPushButton, QMessageBox
)
from PySide6.QtGui import QPixmap, QDrag, QPainter, QColor, QFont
from models import ProductInfo
from common import STATUSES, STATUS_BG
from db import DatabaseManager

class ProductCard(QFrame):
    def __init__(self, product: ProductInfo):
        super().__init__()
        self.product = product
        self.setFixedSize(280, 350)
        self.setFrameStyle(QFrame.Box)
        self.setStyleSheet("""
            QFrame { background-color: white; border: 2px solid #e0e0e0; border-radius: 8px; margin: 5px; }
            QFrame:hover { border-color: #4CAF50; }
        """)
        self._ui()

    def _ui(self):
        from PySide6.QtWidgets import QVBoxLayout, QLabel, QProgressBar
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        img = QLabel(); img.setFixedSize(260, 120); img.setAlignment(Qt.AlignCenter)
        img.setStyleSheet("border: 1px solid #ddd; background:#f5f5f5;")
        if self.product.image_data:
            px = QPixmap(); px.loadFromData(self.product.image_data)
            img.setPixmap(px.scaled(258, 118, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            img.setText("No Image")
        lay.addWidget(img)
        info = QVBoxLayout()
        code = QLabel(f"<b>{self.product.product_code}</b>")
        code.setFont(QFont("Arial", 10, QFont.Bold)); info.addWidget(code)
        name = QLabel(self.product.product_name); name.setWordWrap(True); info.addWidget(name)
        if self.product.collection_code:
            info.addWidget(QLabel(f"📁 {self.product.collection_code}"))
        if self.product.main_fabric:
            mf = QLabel(f"🧵 {self.product.main_fabric}"); mf.setWordWrap(True); info.addWidget(mf)
        if self.product.fabric_supplier:
            fs = QLabel(f"🏭 {self.product.fabric_supplier}"); fs.setWordWrap(True); info.addWidget(fs)
        if self.product.factory_name:
            info.addWidget(QLabel(f"🏗️ {self.product.factory_name}"))
        lay.addLayout(info)
        pb = QProgressBar(); pb.setValue(int(self.product.progress_pct or 0)); lay.addWidget(pb)

    # drag support
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_start = e.pos()

    def mouseMoveEvent(self, e):
        if not (e.buttons() & Qt.LeftButton):
            return
        if (e.pos() - getattr(self, "_drag_start", e.pos())).manhattanLength() < 8:
            return
        drag = QDrag(self)
        md = QMimeData(); md.setText(f"product:{self.product.id}")
        drag.setMimeData(md)
        pm = self.grab(); p = QPainter(pm); p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(pm.rect(), QColor(0, 0, 0, 127)); p.end()
        drag.setPixmap(pm); drag.setHotSpot(e.pos()); drag.exec_(Qt.MoveAction)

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
        self._ui(); self.reload()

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
            self.columns.get(p.status, self.columns[STATUSES[0][0]]).add_card(card)

    def _handle_drop(self, product_id: int, new_status: str):
        try:
            self.db.set_product_status_by_id(product_id, new_status)
            self.reload()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Cập nhật trạng thái thất bại: {e}")