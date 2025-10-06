from __future__ import annotations
from datetime import date, timedelta, datetime
from typing import Optional, List, Dict, Tuple

from PySide6.QtCore import Qt, QRectF, QDate, Signal, QObject
from PySide6.QtGui import QBrush, QPen, QPainter, QColor, QCursor, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QDateEdit,
    QStackedWidget, QTableWidget, QTableWidgetItem, QAbstractItemView, QMessageBox,
    QGraphicsView, QGraphicsScene, QGraphicsRectItem, QGraphicsItem, QDialog, QFormLayout, QDialogButtonBox, QLabel,
    QMenu, QLineEdit, QDoubleSpinBox, QSizePolicy, QGraphicsTextItem
)

from db import DatabaseManager
from common import BUS

DAY_W = 18
ROW_H = 34
BAR_H = 22
HANDLE_W = 6
LEFT_W = 240
HEAD_H1 = 24
HEAD_H2 = 18
TOP_GAP_ROWS = 1  # chừa 1 hàng trống dưới header

# ---------------- Dialog chỉnh ngày ----------------
class DeadlineDialog(QDialog):
    def __init__(self, start: Optional[str], end: Optional[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thêm/Cập nhật deadline")
        lay = QFormLayout(self)
        self.ed_start = QDateEdit(self); self.ed_start.setCalendarPopup(True)
        self.ed_end   = QDateEdit(self); self.ed_end.setCalendarPopup(True)
        base = QDate.currentDate()
        self.ed_start.setDate(QDate.fromString(start, "yyyy-MM-dd") if start else base)
        self.ed_end.setDate(QDate.fromString(end, "yyyy-MM-dd") if end else base.addDays(7))
        lay.addRow("Bắt đầu:", self.ed_start)
        lay.addRow("Kết thúc:", self.ed_end)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        lay.addRow(btns)
    def values(self) -> Tuple[str,str]:
        return (self.ed_start.date().toString("yyyy-MM-dd"),
                self.ed_end.date().toString("yyyy-MM-dd"))

class AddWorkOrderDialog(QDialog):
    def __init__(self, db: DatabaseManager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thêm công việc")
        lay = QFormLayout(self)

        self.ed_wo  = QLineEdit(self);  self.ed_wo.setPlaceholderText("WO2025...")
        # sản phẩm
        self.cb_prod = QComboBox(self)
        for r in db.list_products_basic():
            self.cb_prod.addItem(f'{r["product_code"]} — {r["product_name"]}', int(r["id"]))
        # nhà SX
        self.cb_fac = QComboBox(self)
        for r in db.query("SELECT id, factory_name FROM dbo.factories ORDER BY factory_name"):
            self.cb_fac.addItem(r["factory_name"], int(r["id"]))

        self.sp_qty = QDoubleSpinBox(self); self.sp_qty.setRange(0, 10_000_000); self.sp_qty.setDecimals(3); self.sp_qty.setValue(100.0)
        self.de_start = QDateEdit(self); self.de_start.setCalendarPopup(True); self.de_start.setDate(QDate.currentDate())
        self.de_end   = QDateEdit(self); self.de_end.setCalendarPopup(True); self.de_end.setDate(QDate.currentDate().addDays(7))
        self.cb_status = QComboBox(self); self.cb_status.addItems(["PLANNED","IN_PROGRESS","DONE"])

        lay.addRow("WO No:", self.ed_wo)
        lay.addRow("Sản phẩm:", self.cb_prod)
        lay.addRow("Nhà SX:", self.cb_fac)
        lay.addRow("Số lượng:", self.sp_qty)
        lay.addRow("Bắt đầu:", self.de_start)
        lay.addRow("Deadline:", self.de_end)
        lay.addRow("Trạng thái:", self.cb_status)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        lay.addRow(btns)

    def values(self) -> dict:
        return dict(
            wo_no=self.ed_wo.text().strip(),
            product_id=self.cb_prod.currentData(),
            factory_id=self.cb_fac.currentData(),
            qty=float(self.sp_qty.value()),
            start=self.de_start.date().toString("yyyy-MM-dd"),
            end=self.de_end.date().toString("yyyy-MM-dd"),
            status=self.cb_status.currentText(),
        )

# ---------------- Item kéo thả ----------------
class BarItem(QObject, QGraphicsRectItem):
    changed = Signal(int, str, str)  # wo_id, start, end

    def __init__(self, wo_id: int, y: float, start: date, end: date,
                 origin: date, color: QColor, day_w: float, left_w: int,
                 edit_enabled: callable, label_text: str):
        QObject.__init__(self)
        QGraphicsRectItem.__init__(self)
        self.setZValue(1)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)

        self.wo_id = wo_id
        self._row_y = y
        self._origin = origin
        self._start = start
        self._end = end
        self._color = color
        # mờ + highlight nhẹ
        base = QColor(color); base.setAlpha(150)
        self._brush = QBrush(base)
        self._pen = QPen(QColor(60,60,60,180))
        self._day_w = float(day_w)
        self._left_w = int(left_w)
        self._drag_mode = None
        self._drag_start_x = 0.0
        self._edit_enabled = edit_enabled

        # nhãn là con của bar
        self._label = QGraphicsTextItem(label_text, self)
        f = self._label.font(); f.setBold(True); self._label.setFont(f)
        self._label.setZValue(2)
        # màu chữ theo độ sáng nền
        r,g,b,_ = color.getRgb()
        lum = 0.299*r + 0.587*g + 0.114*b
        self._label.setDefaultTextColor(QColor(0,0,0) if lum > 150 else QColor(255,255,255))

        # hint items
        self._hS_bg = None; self._hS_tx = None
        self._hE_bg = None; self._hE_tx = None

        self._recalc_rect()

    # ----- geometry -----
    def set_day_w(self, w: float): self._day_w = float(w); self._recalc_rect()
    def set_row_y(self, y: float): self._row_y = y; self._recalc_rect()

    def _recalc_rect(self):
        xs = self._left_w + (self._start - self._origin).days * self._day_w
        xe = self._left_w + (self._end   - self._origin).days * self._day_w + self._day_w
        super().setRect(QRectF(xs, self._row_y + (ROW_H-BAR_H)/2, max(6, xe - xs), BAR_H))
        # căn giữa nhãn
        br = self._label.boundingRect()
        cx = self.rect().center().x() - br.width()/2
        cy = self.rect().center().y() - br.height()/2
        self._label.setPos(cx, cy)

    def _date_at_x(self, x: float) -> date:
        return self._origin + timedelta(days=int(round((x - self._left_w) / self._day_w)))

    # ----- hints -----
    def _ensure_hints(self):
        if self._hS_tx: return
        sc = self.scene()
        if not sc: return
        f = QFont(); f.setPointSizeF(8.5); f.setBold(True)

        self._hS_tx = QGraphicsTextItem(""); self._hS_tx.setFont(f); self._hS_tx.setDefaultTextColor(QColor(20,20,20))
        self._hS_bg = QGraphicsRectItem()
        self._hE_tx = QGraphicsTextItem(""); self._hE_tx.setFont(f); self._hE_tx.setDefaultTextColor(QColor(20,20,20))
        self._hE_bg = QGraphicsRectItem()

        for it in (self._hS_bg, self._hS_tx, self._hE_bg, self._hE_tx):
            it.setZValue(10); sc.addItem(it); it.setVisible(False)

        for bg in (self._hS_bg, self._hE_bg):
            bg.setBrush(QBrush(QColor(255,255,255)))
            bg.setPen(QPen(QColor(120,120,120)))

    def _place_hint(self, tx_item, bg_item, x_center: float, text: str):
        tx_item.setPlainText(text)
        br = tx_item.boundingRect()
        pad = 4
        w = br.width() + 2*pad; h = br.height() + 2*pad
        # đặt lên trên tên công việc: cao hơn ~30px
        y = self.rect().top() - 30.0
        # chặn khỏi vượt biên
        sc = self.scene().sceneRect() if self.scene() else QRectF(0,0,1e6,1e6)
        x = max(sc.left()+2, min(x_center - w/2, sc.right()-w-2))
        bg_item.setRect(QRectF(x, y, w, h)); tx_item.setPos(x+pad, y+pad)
        bg_item.setVisible(True); tx_item.setVisible(True)

    def _hide_hints(self):
        for it in (self._hS_bg, self._hS_tx, self._hE_bg, self._hE_tx):
            if it: it.setVisible(False)

    def _update_drag_hints(self):
        self._ensure_hints()
        r = self.rect()
        s = self._date_at_x(r.left()).strftime("%Y-%m-%d")
        e = self._date_at_x(r.right()-self._day_w).strftime("%Y-%m-%d")
        if self._drag_mode in ('left', 'move'):
            self._place_hint(self._hS_tx, self._hS_bg, r.left(), s)
        else:
            if self._hS_tx: self._hS_tx.setVisible(False)
            if self._hS_bg: self._hS_bg.setVisible(False)
        if self._drag_mode in ('right', 'move'):
            self._place_hint(self._hE_tx, self._hE_bg, r.right(), e)
        else:
            if self._hE_tx: self._hE_tx.setVisible(False)
            if self._hE_bg: self._hE_bg.setVisible(False)

    # ----- events -----
    def hoverMoveEvent(self, e):
        if not self._edit_enabled(): self.setCursor(QCursor(Qt.ArrowCursor)); return
        r = self.rect(); x = e.pos().x()
        self.setCursor(QCursor(Qt.SizeHorCursor if abs(x-r.left())<=HANDLE_W or abs(x-r.right())<=HANDLE_W else Qt.SizeAllCursor))

    def paint(self, p: QPainter, option, widget=None):
        p.setPen(self._pen); p.setBrush(self._brush)
        p.drawRoundedRect(self.rect(), 4, 4)
        # highlight nửa trên
        gloss = QBrush(QColor(255,255,255,60))
        r = self.rect()
        p.fillRect(QRectF(r.left()+2, r.top()+2, r.width()-4, (r.height()-4)/2), gloss)
        # tay nắm
        p.setBrush(QBrush(QColor(40,40,40,180)))
        p.drawRect(QRectF(r.left()-1,  r.top()+5, HANDLE_W, BAR_H-10))
        p.drawRect(QRectF(r.right()-HANDLE_W+1, r.top()+5, HANDLE_W, BAR_H-10))

    def mousePressEvent(self, e):
        if not self._edit_enabled(): return
        r = self.rect(); x = e.pos().x()
        self._drag_mode = 'left' if abs(x-r.left())<=HANDLE_W else ('right' if abs(x-r.right())<=HANDLE_W else 'move')
        self._drag_start_x = e.scenePos().x(); self._orig_rect = QRectF(self.rect())
        self._update_drag_hints()

    def mouseMoveEvent(self, e):
        if not self._edit_enabled() or not self._drag_mode: return
        dx = e.scenePos().x() - self._drag_start_x; r = QRectF(self._orig_rect)
        if self._drag_mode == 'left':
            nl = min(r.right()-self._day_w, r.left()+dx); r.setLeft(max(self._left_w, nl))
        elif self._drag_mode == 'right':
            nr = max(r.left()+self._day_w, r.right()+dx); r.setRight(nr)
        else:
            r.moveLeft(max(self._left_w, r.left()+dx))
        self.setRect(r)
        self._update_drag_hints()

    def mouseReleaseEvent(self, e):
        if not self._edit_enabled() or not self._drag_mode: return
        r = self.rect()
        s = self._date_at_x(r.left()); e_ = self._date_at_x(r.right()-self._day_w)
        if e_ < s: e_ = s
        self._start, self._end = s, e_
        self.changed.emit(self.wo_id, s.strftime("%Y-%m-%d"), e_.strftime("%Y-%m-%d"))
        self._drag_mode = None
        self._hide_hints()

class TimelineView(QGraphicsView):
    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.scale(1.1 if e.angleDelta().y()>0 else 0.9, 1.0); e.accept()
        else:
            super().wheelEvent(e)

# ---------------- Widget chính ----------------
class TimelineWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._rows: List[Dict] = []
        self._factory_map: Dict[int,str] = {}
        self._origin = date.today() - timedelta(days=7)
        self._edit_mode = False
        self._bar_items = []
        self._day_w = 18.0
        self._min_day_w = 12.0
        self._max_day_w = 40.0
        self._build_ui()
        self.reload()

    # UI
    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(8,8,8,8); root.setSpacing(8)

        # --- Thanh điều kiện + nút ---
        bar = QHBoxLayout(); bar.setSpacing(8); root.addLayout(bar)

        filters = QHBoxLayout(); filters.setSpacing(8)
        self.cb_factory = QComboBox(self); self.cb_factory.addItem("Tất cả nhà SX", None)
        self._load_factories()
        self.de_from = QDateEdit(self); self.de_from.setCalendarPopup(True)
        self.de_to   = QDateEdit(self); self.de_to.setCalendarPopup(True)
        self.de_from.setDate(QDate.currentDate().addDays(-14))
        self.de_to.setDate(QDate.currentDate().addDays(56))
        for w in (QLabel("Nhà SX:"), self.cb_factory, QLabel("Từ:"), self.de_from, QLabel("Đến:"), self.de_to):
            filters.addWidget(w)

        buttons = QHBoxLayout(); buttons.setSpacing(8)
        self.btn_toggle = QPushButton("Xem Timeline"); self.btn_toggle.clicked.connect(self._toggle_mode)
        self.btn_edit   = QPushButton("Chỉnh sửa"); self.btn_edit.setCheckable(True); self.btn_edit.clicked.connect(self._on_edit_clicked); self.btn_edit.setVisible(False)
        self.btn_add    = QPushButton("Thêm công việc"); self.btn_add.clicked.connect(self._add_work); self.btn_add.setVisible(True)
        self.btn_clear  = QPushButton("Xóa lọc"); self.btn_clear.setVisible(False); self.btn_clear.clicked.connect(self._clear_filters)
        for w in (self.btn_toggle, self.btn_edit, self.btn_add, self.btn_clear):
            w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed); buttons.addWidget(w)

        bar.addLayout(filters); bar.addStretch(1); bar.addLayout(buttons)

        # lưu trạng thái mặc định để hiển thị nút Xóa lọc
        self._def_factory = self.cb_factory.currentData()
        self._def_from = self.de_from.date()
        self._def_to = self.de_to.date()

        # tự lọc khi thay đổi điều kiện
        self.cb_factory.currentIndexChanged.connect(self._on_filter_changed)
        self.de_from.dateChanged.connect(self._on_filter_changed)
        self.de_to.dateChanged.connect(self._on_filter_changed)

        self.stack = QStackedWidget(self); root.addWidget(self.stack, 1)

        # bảng
        page_tbl = QWidget(); lay_t = QVBoxLayout(page_tbl)
        self.tbl = QTableWidget(self); self.tbl.setColumnCount(9)
        self.tbl.setHorizontalHeaderLabels(["WO No","Mã SP","Tên SP","Nhà SX","SL KH","Bắt đầu","Deadline","Trạng thái","wo_id"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.hideColumn(8)
        self.tbl.doubleClicked.connect(self._table_double_clicked)
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._on_tbl_menu)
        lay_t.addWidget(self.tbl, 1); self.stack.addWidget(page_tbl)

        # timeline
        page_tl = QWidget(); lay_g = QVBoxLayout(page_tl)
        self.view = TimelineView(self); self.view.setRenderHint(QPainter.Antialiasing, True)
        self.view.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.view.setBackgroundBrush(QColor(255,255,255))
        self.view.setDragMode(QGraphicsView.ScrollHandDrag)
        lay_g.addWidget(self.view, 1); self.stack.addWidget(page_tl)

        try: BUS.data_changed.connect(self._on_bus)
        except Exception: pass

    def _toggle_mode(self):
        new_idx = 1 - self.stack.currentIndex()
        self.stack.setCurrentIndex(new_idx)
        self.btn_toggle.setText("Xem Bảng" if new_idx==1 else "Xem Timeline")
        self.btn_edit.setVisible(new_idx==1)
        # rời timeline -> tắt edit
        if new_idx==0 and self._edit_mode:
            self._edit_mode = False
            self.btn_edit.setChecked(False)
        self._apply_edit_style()
        if new_idx==1: self._draw_timeline()

    def _on_edit_clicked(self, checked: bool):
        self._edit_mode = bool(checked)
        self._apply_edit_style()

    def _apply_edit_style(self):
        if self._edit_mode:
            self.btn_edit.setText("Đang chỉnh sửa")
            self.btn_edit.setStyleSheet("background:#d32f2f;color:white;")
            self.btn_add.setVisible(True)   # cho phép thêm khi đang chỉnh sửa timeline
        else:
            self.btn_edit.setText("Chỉnh sửa")
            self.btn_edit.setStyleSheet("")
            self.btn_add.setVisible(self.stack.currentIndex()==0)  # chỉ bảng mới thấy nút thêm
            # ẩn mọi hint khi tắt "Chỉnh sửa"
            for it in getattr(self, "_bar_items", []):
                if hasattr(it, "_hide_hints"):
                    it._hide_hints()

    def _update_bars_edit_mode(self):
        for it in self._bar_items:
            # BarItem đọc trạng thái qua callable, không cần set gì thêm
            pass

    def _add_work(self):
        dlg = AddWorkOrderDialog(self.db, self)
        if not dlg.exec(): return
        v = dlg.values()
        if not v["product_id"] or not v["factory_id"]:
            QMessageBox.warning(self, "Thiếu dữ liệu", "Chọn sản phẩm và nhà sản xuất."); return

        sql = """
            INSERT INTO dbo.work_orders(wo_no, product_id, factory_id, planned_qty, planned_start, planned_end, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """
        self.db.execute(sql, [v["wo_no"] or None, int(v["product_id"]), int(v["factory_id"]), v["qty"], v["start"], v["end"], v["status"]])
        BUS.data_changed.emit("work_orders","insert",[-1],{"planned_start":v["start"],"planned_end":v["end"]})
        self.reload()
        # nếu đang timeline -> vẽ lại
        if self.stack.currentIndex()==1: self._draw_timeline()

    def _on_tbl_menu(self, pos):
        row = self.tbl.indexAt(pos).row()
        if row < 0: return
        m = QMenu(self)
        act_dead = m.addAction("Sửa deadline")
        a = m.exec(self.tbl.viewport().mapToGlobal(pos))
        if a == act_dead:
            self._table_double_clicked()  # tái dùng dialog deadline có sẵn

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "stack", None) and self.stack.currentIndex()==1:
            self._draw_timeline()

    def _on_filter_changed(self, *args):
        self.reload()
        self.btn_clear.setVisible(
            self.cb_factory.currentIndex()!=0 or
            self.de_from.date()!=self._def_from or
            self.de_to.date()!=self._def_to
        )
        if self.stack.currentIndex()==1:
            self._draw_timeline()

    def _clear_filters(self):
        # về trạng thái mặc định
        self.cb_factory.setCurrentIndex(0)
        self.de_from.setDate(self._def_from)
        self.de_to.setDate(self._def_to)
        self.reload()
        self.btn_clear.setVisible(False)

    # Data
    def _load_factories(self):
        try:
            rows = self.db.query("SELECT id, factory_name FROM dbo.factories ORDER BY factory_name")
            for r in rows:
                self.cb_factory.addItem(r["factory_name"], int(r["id"]))
                self._factory_map[int(r["id"])] = r["factory_name"]
        except Exception:
            pass

    def _as_date(self, v):
        if isinstance(v, date): return v
        if isinstance(v, QDate): return v.toPython()
        if isinstance(v, str) and v:
            q = QDate.fromString(v, "yyyy-MM-dd")
            if q.isValid(): return q.toPython()
            try: return datetime.fromisoformat(v).date()
            except Exception: return None
        return None

    def _overlap(self, s, e, f: date, t: date) -> bool:
        sd = self._as_date(s); ed = self._as_date(e)
        if not sd and not ed: return True
        if sd and not ed: ed = sd
        if ed and not sd: sd = ed
        return not (ed < f or sd > t)

    def reload(self):
        fid = self.cb_factory.currentData()
        f = self.de_from.date().toString("yyyy-MM-dd")
        t = self.de_to.date().toString("yyyy-MM-dd")

        try:
            self._rows = self.db.work_orders_for_timeline(factory_id=fid, date_from=f, date_to=t)
        except Exception:
            sql = """
                SELECT
                  w.id AS wo_id, w.wo_no, p.product_code, p.product_name,
                  w.factory_id, f.factory_name, w.planned_qty,
                  CONVERT(varchar(10), w.planned_start, 23) AS planned_start,
                  CONVERT(varchar(10), w.planned_end,   23) AS planned_end,
                  w.status
                FROM dbo.work_orders w
                JOIN dbo.products  p ON p.id = w.product_id
                LEFT JOIN dbo.factories f ON f.id = w.factory_id
                WHERE (? IS NULL OR w.factory_id = ?)
                  AND ISNULL(w.planned_end,   w.planned_start) >= ?
                  AND ISNULL(w.planned_start, w.planned_end)   <= ?
                ORDER BY f.factory_name, ISNULL(w.planned_start, w.planned_end), p.product_code;
            """
            self._rows = self.db.query(sql, [fid, fid, f, t])

        # Lọc lần nữa phía client để chắc
        ff = self.de_from.date().toPython()
        tt = self.de_to.date().toPython()
        self._rows = [
            r for r in self._rows
            if (fid is None or int(r.get("factory_id") or 0) == int(fid))
            and self._overlap(r.get("planned_start"), r.get("planned_end"), ff, tt)
        ]

        self._fill_table()
        if getattr(self, "stack", None) and self.stack.currentIndex() == 1:
            self._draw_timeline()

    def _fill_table(self):
        self.tbl.setRowCount(len(self._rows))
        for i, r in enumerate(self._rows):
            def setc(j, val):
                it = QTableWidgetItem("" if val is None else str(val))
                if j in (5,6): it.setTextAlignment(Qt.AlignCenter)
                self.tbl.setItem(i, j, it)
            setc(0, r.get("wo_no") or r.get("wo_id"))
            setc(1, r.get("product_code")); setc(2, r.get("product_name"))
            fname = self._factory_map.get(int(r.get("factory_id") or 0)) or r.get("factory_name") or ""
            setc(3, fname); setc(4, r.get("planned_qty"))
            setc(5, r.get("planned_start")); setc(6, r.get("planned_end"))
            setc(7, r.get("status")); self.tbl.setItem(i, 8, QTableWidgetItem(str(int(r["wo_id"]))))
        self.tbl.resizeColumnsToContents()

    def _selected_wo_id(self) -> Optional[int]:
        rows = self.tbl.selectionModel().selectedRows()
        if not rows: return None
        return int(self.tbl.item(rows[0].row(), 8).text())

    def _table_double_clicked(self):
        wo_id = self._selected_wo_id()
        if not wo_id: return
        i = self.tbl.currentRow()
        s = self.tbl.item(i,5).text() if self.tbl.item(i,5) else None
        e = self.tbl.item(i,6).text() if self.tbl.item(i,6) else None
        self._edit_deadline(wo_id, s, e)

    def _edit_deadline(self, wo_id: Optional[int]=None, start: Optional[str]=None, end: Optional[str]=None):
        if wo_id is None:
            wo_id = self._selected_wo_id()
            if not wo_id:
                QMessageBox.information(self, "Chọn dòng", "Hãy chọn 1 lệnh sản xuất."); return
            i = self.tbl.currentRow()
            start = self.tbl.item(i,5).text() if self.tbl.item(i,5) else None
            end   = self.tbl.item(i,6).text() if self.tbl.item(i,6) else None
        dlg = DeadlineDialog(start, end, self)
        if not dlg.exec(): return
        s, e = dlg.values()
        try:
            self.db.update_work_order_dates(wo_id, s, e)
            BUS.data_changed.emit("work_orders","upsert",[wo_id],{"planned_start":s,"planned_end":e})
            self.reload()
        except Exception as err:
            QMessageBox.critical(self, "Lỗi", str(err))

    # vẽ header + lưới + today
    def _draw_header(self, scene: QGraphicsScene, fdate: date, total_days: int):
        DW = self._day_w
        pen_grid = QPen(QColor(180,180,180))
        scene.addRect(0, 0, LEFT_W, HEAD_H1+HEAD_H2, QPen(Qt.NoPen), QBrush(QColor(245,245,245)))
        end = fdate + timedelta(days=total_days-1)
        cur = fdate
        bold = QFont(); bold.setBold(True)
        while cur <= end:
            month_start = date(cur.year, cur.month, 1)
            month_end = date(cur.year + (1 if cur.month==12 else 0),
                             1 if cur.month==12 else cur.month+1, 1) - timedelta(days=1)
            s = max(month_start, fdate); e = min(month_end, end)
            t = scene.addText(s.strftime("%B %Y")); t.setFont(bold)
            t.setPos(LEFT_W + (s - fdate).days*DW + 6, 2)
            for d in range((e - s).days + 1):
                x = LEFT_W + ((s - fdate).days + d)*DW
                scene.addLine(x, 0, x, 100000, pen_grid)
                scene.addText(str((s + timedelta(days=d)).day)).setPos(x+3, HEAD_H1+1)
            cur = e + timedelta(days=1)
        today = date.today()
        if fdate <= today <= end:
            x = LEFT_W + (today - fdate).days*DW
            scene.addLine(x, 0, x, 100000, QPen(QColor(0,160,0), 2))
            tt = scene.addText("Hôm nay"); tt.setDefaultTextColor(QColor(0,160,0)); tt.setPos(x+4, 2)

    def _group_by_factory(self) -> Dict[str, List[Dict]]:
        groups: Dict[str,List[Dict]] = {}
        for r in self._rows:
            fname = r.get("factory_name") or self._factory_map.get(int(r.get("factory_id") or 0), "Khác")
            groups.setdefault(fname, []).append(r)
        return groups

    def _draw_timeline(self):
        scene = QGraphicsScene(self)
        fdate = self.de_from.date().toPython()
        tdate = self.de_to.date().toPython()
        if fdate > tdate: fdate, tdate = tdate, fdate
        total = max(1, (tdate - fdate).days + 1)
        self._origin = fdate

        # tính day width để CHUẨN HÓA theo viewport
        vpw = max(1, self.view.viewport().width() - LEFT_W - 40)
        self._day_w = max(self._min_day_w, min(self._max_day_w, vpw / float(total)))

        self._draw_header(scene, fdate, total)

        # thêm nền trống dưới header
        scene.addRect(0, HEAD_H1+HEAD_H2, LEFT_W, TOP_GAP_ROWS*ROW_H,
                      QPen(Qt.NoPen), QBrush(QColor(245,245,245)))

        y = HEAD_H1 + HEAD_H2 + TOP_GAP_ROWS*ROW_H
        groups = self._group_by_factory()
        colors: Dict[str,QColor] = {}
        self._bar_items = []

        for fname, rows in groups.items():
            if fname not in colors:
                base = len(colors) * 70 % 360; colors[fname] = QColor.fromHsv(base, 150, 210)
            scene.addRect(0, y, LEFT_W, max(ROW_H, ROW_H*len(rows)),
                          QPen(Qt.NoPen), QBrush(QColor(245,245,245)))
            scene.addText(fname).setPos(8, y + 6)

            for r in rows:
                s = r.get("planned_start") or r.get("planned_end")
                e = r.get("planned_end")   or r.get("planned_start")
                sd = self._as_date(s) or fdate
                ed = self._as_date(e) or sd
                if ed < sd: ed = sd

                txt = f'{r.get("product_code","")} ({r.get("wo_no") or r.get("wo_id")})'
                bar = BarItem(
                    int(r["wo_id"]), y, sd, ed, self._origin, colors[fname],
                    day_w=self._day_w, left_w=LEFT_W, edit_enabled=lambda: self._edit_mode,
                    label_text=txt
                )
                bar.setAcceptHoverEvents(True)
                bar.changed.connect(self._bar_changed)
                scene.addItem(bar)
                self._bar_items.append(bar)

                scene.addLine(0, y+ROW_H, LEFT_W + total*self._day_w, y+ROW_H, QPen(QColor(230,230,230)))
                y += ROW_H

        width  = LEFT_W + total*self._day_w + 200
        height = max(y + 40, HEAD_H1 + HEAD_H2 + TOP_GAP_ROWS*ROW_H + 200)
        self.view.setScene(scene)
        self.view.resetTransform()
        self.view.setSceneRect(0, 0, width, height)
        # nhìn vào góc trái-trên (header luôn thấy)
        self.view.ensureVisible(QRectF(0, 0, min(width, LEFT_W + 28*self._day_w),
                                      HEAD_H1 + HEAD_H2 + TOP_GAP_ROWS*ROW_H + ROW_H), 20, 20)

    def _bar_changed(self, wo_id: int, s: str, e: str):
        try:
            self.db.update_work_order_dates(wo_id, s, e)
            BUS.data_changed.emit("work_orders","upsert",[wo_id],{"planned_start":s,"planned_end":e})
        except Exception as err:
            QMessageBox.critical(self, "Lỗi", str(err)); self.reload()

    def _on_bus(self, entity: str, action: str, ids: list, fields: dict):
        if entity in ("work_orders","products","factories"): self.reload()
