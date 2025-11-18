from __future__ import annotations
from datetime import date, timedelta, datetime
from typing import Optional, List, Dict, Tuple

from PySide6.QtCore import Qt, QRectF, QDate, Signal, QObject, QTimer
from PySide6.QtGui import QBrush, QPen, QPainter, QColor, QCursor, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QDateEdit,
    QStackedWidget, QTableWidget, QTableWidgetItem, QAbstractItemView, QMessageBox,
    QGraphicsView, QGraphicsScene, QGraphicsRectItem, QGraphicsItem, QDialog, QFormLayout, QDialogButtonBox, QLabel,
    QMenu, QLineEdit, QListWidget, QListWidgetItem, QDoubleSpinBox, QSizePolicy, QGraphicsTextItem, QToolButton,
    QCheckBox, QWidgetAction
)

from db import DatabaseManager
from common import BUS
# reuse QtySpin defined in backlog (lightweight numeric widget with same API)
from backlog import QtySpin

LEFT_W   = 200
HEAD_H1  = 22   # thanh tháng
HEAD_H2  = 20   # thanh ngày
ROW_H    = 28
BAR_H    = 18
HANDLE_W = 4
TOP_GAP_ROWS = 1  # chừa 1 hàng trống dưới header
DAY_W    = 26  # độ rộng 1 cột ngày (vừa đủ 2 chữ số)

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
    def __init__(self, db: DatabaseManager, parent=None, auto_status_fn=None):
        super().__init__(parent)
        self.db = db
        self._auto_status_fn = auto_status_fn or (lambda *_: "PLANNED")
        self.setWindowTitle("Thêm công việc")
        lay = QFormLayout(self)

        self.ed_wo  = QLineEdit(self);  self.ed_wo.setPlaceholderText("WO2025...")
        # auto-fill hint / auto-generate if left blank
        self.ed_wo.editingFinished.connect(self._on_wo_no_finished)
        # sản phẩm
        self.cb_prod = QComboBox(self)
        for r in db.list_products_basic():
            self.cb_prod.addItem(f'{r["product_code"]} — {r["product_name"]}', int(r["id"]))
        # nhà SX
        self.cb_fac = QComboBox(self)
        for r in db.query("SELECT id, factory_name FROM dbo.factories ORDER BY factory_name"):
            self.cb_fac.addItem(r["factory_name"], int(r["id"]))

        # use QtySpin (proxy wrapper) so we can reuse consistent numeric UI across app
        try:
            self.sp_qty = QtySpin(self)
        except Exception:
            # fallback if import fails
            from PySide6.QtWidgets import QDoubleSpinBox
            self.sp_qty = QDoubleSpinBox(self); self.sp_qty.setRange(0, 10_000_000); self.sp_qty.setDecimals(3); self.sp_qty.setValue(100.0)
        self.de_start = QDateEdit(self); self.de_start.setCalendarPopup(True); self.de_start.setDate(QDate.currentDate())
        self.de_end   = QDateEdit(self); self.de_end.setCalendarPopup(True); self.de_end.setDate(QDate.currentDate().addDays(7))
        self.ed_status = QLineEdit(self)
        self.ed_status.setReadOnly(True)

        lay.addRow("WO No:", self.ed_wo)
        lay.addRow("Sản phẩm:", self.cb_prod)
        lay.addRow("Nhà SX:", self.cb_fac)
        lay.addRow("Số lượng:", self.sp_qty)
        lay.addRow("Bắt đầu:", self.de_start)
        lay.addRow("Deadline:", self.de_end)
        lay.addRow("Trạng thái:", self.ed_status)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        lay.addRow(btns)

        # keep deadline consistent (deadline >= start)
        self.de_start.dateChanged.connect(self._on_start_changed)
        self.de_start.dateChanged.connect(self._refresh_status)
        self.de_end.dateChanged.connect(self._refresh_status)

        # refresh placeholder (suggest next WO no) when dialog is created
        try:
            self._refresh_wo_no_placeholder()
        except Exception:
            pass
        self._refresh_status()

    def values(self) -> dict:
        return dict(
            wo_no=self.ed_wo.text().strip(),
            product_id=self.cb_prod.currentData(),
            factory_id=self.cb_fac.currentData(),
            qty=float(self.sp_qty.value()),
            start=self.de_start.date().toString("yyyy-MM-dd"),
            end=self.de_end.date().toString("yyyy-MM-dd"),
            status=self.ed_status.text(),
        )

    # ----- helper: generate / suggest next WO No -----
    def _date_for_wo(self):
        # today's date - used when generating the WO prefix
        from datetime import date
        return date.today()

    def _generate_next_wo_no(self) -> str:
        # format: WOyyyymmddNNN
        try:
            d = self._date_for_wo()
            prefix = d.strftime("WO%Y%m%d")
            # get last one starting with prefix
            rows = self.db.query("SELECT TOP 1 wo_no FROM dbo.work_orders WHERE wo_no LIKE ? ORDER BY wo_no DESC", [prefix + '%'])
            if rows and rows[0].get('wo_no'):
                last = rows[0]['wo_no']
                import re
                m = re.search(r"(\d+)$", str(last))
                if m:
                    n = int(m.group(1)) + 1
                    return f"{prefix}{n:03d}"
            return f"{prefix}001"
        except Exception:
            return ""

    def _refresh_wo_no_placeholder(self):
        try:
            cand = self._generate_next_wo_no()
            if cand:
                self.ed_wo.setPlaceholderText(cand)
        except Exception:
            pass

    def _on_wo_no_finished(self):
        # if user left WO No empty, auto-fill generated one
        try:
            if not self.ed_wo.text().strip():
                cand = self._generate_next_wo_no()
                if cand:
                    self.ed_wo.setText(cand)
        except Exception:
            pass

    def _on_start_changed(self, qdate):
        # ensure deadline is not earlier than start
        try:
            start_dt = qdate.toPython()
            end_dt = self.de_end.date().toPython()
            if end_dt < start_dt:
                self.de_end.setDate(qdate)
        except Exception:
            pass

    def _refresh_status(self):
        try:
            start = self.de_start.date().toString("yyyy-MM-dd")
            end = self.de_end.date().toString("yyyy-MM-dd")
            status = self._auto_status_fn(start, end)
        except Exception:
            status = "PLANNED"
        self.ed_status.setText(status)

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
    def set_day_w(self, w: float):
        self._day_w = float(w)
        self._recalc_rect()

    def set_row_y(self, y: float):
        self._row_y = y
        self._recalc_rect()

    def _recalc_rect(self):
        xs = (self._start - self._origin).days * self._day_w
        xe = xs + ((self._end - self._start).days + 1) * self._day_w
        super().setRect(QRectF(xs,
                               self._row_y + (ROW_H-BAR_H)/2,
                               max(6, xe - xs),
                               BAR_H))
        # căn giữa nhãn
        br = self._label.boundingRect()
        cx = self.rect().center().x() - br.width()/2
        cy = self.rect().center().y() - br.height()/2
        self._label.setPos(cx, cy)

    def _date_at_x(self, x: float) -> date:
        return self._origin + timedelta(days=int(round(x / self._day_w)))

    # ----- hints -----
    def _ensure_hints(self):
        if self._hS_tx:
            return
        sc = self.scene()
        if not sc:
            return
        f = QFont(); f.setPointSizeF(8.5); f.setBold(True)

        self._hS_tx = QGraphicsTextItem("")
        self._hS_tx.setFont(f)
        self._hS_tx.setDefaultTextColor(QColor(20,20,20))
        self._hS_bg = QGraphicsRectItem()

        self._hE_tx = QGraphicsTextItem("")
        self._hE_tx.setFont(f)
        self._hE_tx.setDefaultTextColor(QColor(20,20,20))
        self._hE_bg = QGraphicsRectItem()

        for it in (self._hS_bg, self._hS_tx, self._hE_bg, self._hE_tx):
            it.setZValue(10)
            sc.addItem(it)
            it.setVisible(False)

        for bg in (self._hS_bg, self._hE_bg):
            bg.setBrush(QBrush(QColor(255,255,255)))
            bg.setPen(QPen(QColor(120,120,120)))

    def _place_hint(self, tx_item, bg_item, x_center: float, text: str):
        tx_item.setPlainText(text)
        br = tx_item.boundingRect()
        pad = 4
        w = br.width() + 2*pad
        h = br.height() + 2*pad
        # đặt lên trên tên công việc: cao hơn ~30px
        y = self.rect().top() - 30.0

        sc = self.scene().sceneRect() if self.scene() else QRectF(0,0,1e6,1e6)
        x = max(sc.left()+2, min(x_center - w/2, sc.right()-w-2))

        bg_item.setRect(QRectF(x, y, w, h))
        tx_item.setPos(x+pad, y+pad)

        bg_item.setVisible(True)
        tx_item.setVisible(True)

    def _hide_hints(self):
        for it in (self._hS_bg, self._hS_tx, self._hE_bg, self._hE_tx):
            if it:
                it.setVisible(False)

    def _timeline_widget(self):
        scene = self.scene()
        if not scene:
            return None
        views = scene.views()
        if not views:
            return None
        view = views[0]
        w = view.parent()
        while w is not None and not hasattr(w, "request_drag_scroll"):
            w = w.parent()
        return w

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
        if not self._edit_enabled():
            self.setCursor(QCursor(Qt.ArrowCursor))
            return
        r = self.rect()
        x = e.pos().x()
        if abs(x-r.left()) <= HANDLE_W or abs(x-r.right()) <= HANDLE_W:
            self.setCursor(QCursor(Qt.SizeHorCursor))
        else:
            self.setCursor(QCursor(Qt.SizeAllCursor))

    def paint(self, p: QPainter, option, widget=None):
        p.setPen(self._pen)
        p.setBrush(self._brush)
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
        if not self._edit_enabled():
            return
        r = self.rect()
        x = e.pos().x()
        if abs(x-r.left()) <= HANDLE_W:
            self._drag_mode = 'left'
        elif abs(x-r.right()) <= HANDLE_W:
            self._drag_mode = 'right'
        else:
            self._drag_mode = 'move'
        self._drag_start_x = e.scenePos().x()
        self._orig_rect = QRectF(self.rect())
        self._update_drag_hints()

    def mouseMoveEvent(self, e):
        if not self._edit_enabled() or not self._drag_mode:
            return
        dx = e.scenePos().x() - self._drag_start_x
        r = QRectF(self._orig_rect)

        if self._drag_mode == 'left':
            nl = min(r.right()-self._day_w, r.left()+dx)
            r.setLeft(max(self._left_w, nl))
        elif self._drag_mode == 'right':
            nr = max(r.left()+self._day_w, r.right()+dx)
            r.setRight(nr)
        else:  # move
            r.moveLeft(max(self._left_w, r.left()+dx))

        self.setRect(r)
        self._update_drag_hints()

        tw = self._timeline_widget()
        if tw:
            direction = 0
            scene = self.scene()
            if scene:
                views = scene.views()
                if views:
                    view = views[0]
                    scene_pos = self.mapToScene(e.pos())
                    view_pos = view.mapFromScene(scene_pos)
                    margin = 40
                    if view_pos.x() < margin:
                        direction = -1
                    elif view_pos.x() > view.viewport().width() - margin:
                        direction = 1
            tw.request_drag_scroll(direction, accel=True)

        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if not self._edit_enabled() or not self._drag_mode:
            return
        r = self.rect()
        s = self._date_at_x(r.left())
        e_ = self._date_at_x(r.right()-self._day_w)
        if e_ < s:
            e_ = s
        self._start, self._end = s, e_
        self.changed.emit(self.wo_id, s.strftime("%Y-%m-%d"), e_.strftime("%Y-%m-%d"))
        self._drag_mode = None
        self._hide_hints()

        tw = self._timeline_widget()
        if tw:
            tw.request_drag_scroll(0, accel=False)

        super().mouseReleaseEvent(e)

    def _auto_scroll_on_drag(self, ev):
        # tắt auto-scroll để tránh treo / crash
        return

class TimelineView(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)

    def _edit_mode(self) -> bool:
        """Lấy cờ _edit_mode từ TimelineWidget cha."""
        p = self.parent()
        return bool(getattr(p, "_edit_mode", False))

    def wheelEvent(self, e):
        # giữ lại zoom ngang bằng Ctrl + lăn chuột nếu bạn cần
        if e.modifiers() & Qt.ControlModifier:
            self.scale(1.1 if e.angleDelta().y() > 0 else 0.9, 1.0)
            e.accept()
        else:
            super().wheelEvent(e)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            item = self.itemAt(ev.pos())
            is_bar = False
            if item is not None:
                it = item
                while it is not None:
                    if hasattr(it, "wo_id"):
                        is_bar = True
                        break
                    it = it.parentItem()
            if is_bar and self._edit_mode():
                self.setDragMode(QGraphicsView.NoDrag)
            else:
                self.setDragMode(QGraphicsView.ScrollHandDrag)
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        if self._edit_mode():
            self.setDragMode(QGraphicsView.NoDrag)
        else:
            self.setDragMode(QGraphicsView.ScrollHandDrag)

# ---------------- Widget chính ----------------
class TimelineWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._rows: List[Dict] = []
        self._factory_map: Dict[int,str] = {}
        self._status_selected = set()
        self._known_statuses: List[str] = []
        self._rebuilding_status_menu = False
        self._year_selected = set()
        self._known_years: List[int] = []
        self._rebuilding_year_menu = False
        self._origin = date.today() - timedelta(days=7)
        self._edit_mode = False
        self._bar_items = []
        self._day_w = 18.0
        self._min_day_w = 12.0
        self._max_day_w = 40.0
        self._build_ui()
        self._is_timeline_page = True
        self._drag_scroll_dir = 0
        self._drag_scroll_ticks = 0
        self._drag_scroll_accel = False
        self._drag_scroll_timer = QTimer(self)
        self._drag_scroll_timer.setInterval(25)
        self._drag_scroll_timer.timeout.connect(self._on_drag_scroll_tick)
        self._initial_today_done = False
        self._last_scroll_value = 0
        self._reloading = False
        self.reload()

    # UI
    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(8,8,8,8); root.setSpacing(8)

        # --- Thanh điều kiện + nút ---
        bar = QHBoxLayout(); bar.setSpacing(8); root.addLayout(bar)

        filters = QHBoxLayout(); filters.setSpacing(8)
        filters.addWidget(QLabel("Tìm kiếm:"))
        self.ed_filter = QLineEdit(self)
        self.ed_filter.setPlaceholderText("Tìm kiếm WO / sản phẩm / xưởng...")
        self.ed_filter.setMinimumWidth(320)
        filters.addWidget(self.ed_filter, 3)

        filters.addWidget(QLabel("Xưởng sản xuất:"))
        self.cb_factory = QComboBox(self)
        self.cb_factory.addItem("Tất cả nhà SX", None)
        self._load_factories()
        filters.addWidget(self.cb_factory)

        self.btn_years = QToolButton(self)
        self.btn_years.setPopupMode(QToolButton.InstantPopup)
        self.btn_years.setAutoRaise(False)
        self.btn_years.setText("Năm: Tất cả")
        self._year_menu = QMenu(self.btn_years)
        self.btn_years.setMenu(self._year_menu)
        filters.addWidget(self.btn_years)

        self.btn_status = QToolButton(self)
        self.btn_status.setPopupMode(QToolButton.InstantPopup)
        self.btn_status.setAutoRaise(False)
        self.btn_status.setText("Trạng thái: Tất cả")
        self._status_menu = QMenu(self.btn_status)
        self.btn_status.setMenu(self._status_menu)
        filters.addWidget(self.btn_status)

        self.btn_clear_filter = QPushButton("Xóa lọc")
        self.btn_clear_filter.setCursor(Qt.PointingHandCursor)
        self.btn_clear_filter.clicked.connect(self._clear_filters)
        filters.addWidget(self.btn_clear_filter)

        buttons = QHBoxLayout(); buttons.setSpacing(8)
        self.btn_toggle = QPushButton("Xem Timeline"); self.btn_toggle.clicked.connect(self._toggle_mode)
        self.btn_add    = QPushButton("Thêm công việc"); self.btn_add.clicked.connect(self._add_work); self.btn_add.setVisible(True)
        self.btn_edit   = QPushButton("Chỉnh sửa"); self.btn_edit.setCheckable(True); self.btn_edit.clicked.connect(self._on_edit_clicked); self.btn_edit.setVisible(False)
        for w in (self.btn_toggle, self.btn_add, self.btn_edit):
            w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed); buttons.addWidget(w)

        bar.addLayout(filters); bar.addStretch(1); bar.addLayout(buttons)

        # lưu trạng thái mặc định để hiển thị nút Xóa lọc
        self._def_factory = self.cb_factory.currentData()

        # tự lọc khi thay đổi điều kiện
        self.ed_filter.textChanged.connect(self._on_filter_changed)
        self.cb_factory.currentIndexChanged.connect(self._on_filter_changed)

        self.stack = QStackedWidget(self); root.addWidget(self.stack, 1)

        # bảng
        page_tbl = QWidget(); lay_t = QVBoxLayout(page_tbl)
        self.tbl = QTableWidget(self); self.tbl.setColumnCount(9)
        self.tbl.setHorizontalHeaderLabels(["WO No","Mã SP","Tên SP","Nhà SX","SL KH","Bắt đầu","Deadline","Trạng thái","wo_id"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.hideColumn(8)
        self.tbl.setSortingEnabled(True)
        hdr = self.tbl.horizontalHeader()
        hdr.setSectionsClickable(True)
        hdr.setSortIndicatorShown(True)
        self.tbl.doubleClicked.connect(self._table_double_clicked)
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._on_tbl_menu)
        lay_t.addWidget(self.tbl, 1); self.stack.addWidget(page_tbl)

        # --- PAGE 2: TIMELINE ---
        page_tl = QWidget()
        lay_g = QVBoxLayout(page_tl)
        lay_g.setContentsMargins(0, 0, 0, 0)

        # view trái: cột tên cố định
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self.view_left = QGraphicsView(self)
        self.view_left.setRenderHint(QPainter.Antialiasing, True)
        self.view_left.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.view_left.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view_left.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.view_left.setBackgroundBrush(QColor(245, 245, 245))
        self.view_left.setFixedWidth(LEFT_W + 1)

        # view phải: timeline (kéo ngang)
        self.view_right = TimelineView(self)
        self.view_right.setRenderHint(QPainter.Antialiasing, True)
        self.view_right.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.view_right.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.view_right.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.view_right.setBackgroundBrush(QColor(255, 255, 255))
        self.view_right.setDragMode(QGraphicsView.ScrollHandDrag)

        # đồng bộ scroll dọc
        self.view_right.verticalScrollBar().valueChanged.connect(
            self.view_left.verticalScrollBar().setValue
        )
        self.view_left.verticalScrollBar().valueChanged.connect(
            self.view_right.verticalScrollBar().setValue
        )

        # cập nhật nút "Hôm nay" khi kéo ngang
        self.view_right.horizontalScrollBar().valueChanged.connect(
            self._update_today_button
        )

        row.addWidget(self.view_left)
        row.addWidget(self.view_right, 1)
        lay_g.addLayout(row, 1)
        self.stack.addWidget(page_tl)
        self.page_timeline = page_tl

        # nút "⟲ Hôm nay" nổi trên header timeline (cùng hàng với tháng/ngày)
        self.btn_today = QPushButton("⟲ Hôm nay", self)
        self.btn_today.setVisible(False)
        self.btn_today.setCursor(Qt.PointingHandCursor)
        self.btn_today.setStyleSheet(
            "QPushButton{background:rgba(248,250,252,230);"
            "border:1px solid #ef4444;color:#ef4444;"
            "padding:2px 6px;border-radius:4px;font-weight:600;}"
        )
        # trong viewport timeline, lệch nhẹ sang phải – nằm dưới hàng tháng/ngày
        self.btn_today.clicked.connect(self._scroll_to_today)

        self._update_clear_filter_button()

        try: BUS.data_changed.connect(self._on_bus)
        except Exception: pass

    def _toggle_mode(self):
        new_idx = 1 - self.stack.currentIndex()
        self.stack.setCurrentIndex(new_idx)
        self._is_timeline_page = new_idx == 1
        self._update_today_button()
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
        dlg = AddWorkOrderDialog(self.db, self, auto_status_fn=self._auto_status_for)
        if not dlg.exec(): return
        v = dlg.values()
        if not v["product_id"] or not v["factory_id"]:
            QMessageBox.warning(self, "Thiếu dữ liệu", "Chọn sản phẩm và nhà sản xuất."); return
        # --- WO No auto nếu user để trống ---
        if not v.get("wo_no"):
            try:
                v["wo_no"] = self._generate_next_wo_no(v.get("start"))
            except Exception:
                v["wo_no"] = ""

        # --- Status auto theo ngày hiện tại + start/end ---
        try:
            v["status"] = self._auto_status_for(v.get("start"), v.get("end"))
        except Exception:
            v["status"] = v.get("status") or "PLANNED"

        sql = """
            INSERT INTO dbo.work_orders(wo_no, product_id, factory_id, planned_qty, planned_start, planned_end, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """
        # WO No must not be NULL anymore
        self.db.execute(sql, [v["wo_no"], int(v["product_id"]), int(v["factory_id"]), v["qty"], v["start"], v["end"], v["status"]])

        # --- cập nhật kế hoạch sản xuất của sản phẩm (an toàn) ---
        try:
            if hasattr(self.db, 'try_update_product_plan_qty'):
                try:
                    self.db.try_update_product_plan_qty(int(v["product_id"]))
                except Exception as e:
                    print("WARN try_update_product_plan_qty:", e)
        except Exception:
            pass

        # thông báo các tab khác
        try:
            BUS.data_changed.emit("work_orders", "insert", [], v)
        except Exception as e:
            print("BUS EMIT ERROR (work_orders):", e)
        try:
            BUS.data_changed.emit("products", "plan_recalc", [int(v.get("product_id") or 0)], {})
        except Exception as e:
            print("BUS EMIT ERROR (products):", e)

        self.reload()
        # nếu đang timeline -> vẽ lại
        if self.stack.currentIndex() == 1:
            self._draw_timeline()

    def _on_tbl_menu(self, pos):
        row = self.tbl.indexAt(pos).row()
        if row < 0: return
        m = QMenu(self)
        act_dead = m.addAction("Sửa deadline")
        a = m.exec(self.tbl.viewport().mapToGlobal(pos))
        if a == act_dead:
            self._table_double_clicked()  # tái dùng dialog deadline có sẵn

    # ========== HELPER: WO NO ==========
    def _generate_next_wo_no(self, start_iso: str | None) -> str:
        """
        WO + yyyy + mm + dd + [01..99] tăng dần, đảm bảo không trùng trong work_orders.
        start_iso: 'YYYY-MM-DD' hoặc None -> dùng hôm nay.
        """
        if start_iso:
            try:
                d = datetime.strptime(start_iso, "%Y-%m-%d").date()
            except Exception:
                d = date.today()
        else:
            d = date.today()

        prefix = f"WO{d.year}{d.month:02d}{d.day:02d}"

        rows = self.db.query(
            "SELECT wo_no FROM dbo.work_orders WHERE wo_no LIKE ?",
            [prefix + "%"],
        )
        used = {r["wo_no"] for r in rows if r.get("wo_no")}

        for i in range(1, 100):
            code = f"{prefix}{i:02d}"
            if code not in used:
                return code
        return prefix + "99"

    # ========== HELPER: STATUS AUTO ==========
    def _auto_status_for(self, start_iso: str | None, end_iso: str | None) -> str:
        """
        PLANNED / IN_PROGRESS / LATE theo hôm nay so với start/end.
        """
        today = date.today()
        try:
            sd = datetime.strptime(start_iso, "%Y-%m-%d").date() if start_iso else today
        except Exception:
            sd = today
        try:
            ed = datetime.strptime(end_iso, "%Y-%m-%d").date() if end_iso else sd
        except Exception:
            ed = sd

        if today < sd:
            status = "PLANNED"
        elif today > ed:
            status = "LATE"
        else:
            status = "IN_PROGRESS"

        return status

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "stack", None) and self.stack.currentIndex()==1:
            self._draw_timeline()

    def _on_filter_changed(self, *args):
        if getattr(self, "_reloading", False):
            return
        self.reload()
        self._update_clear_filter_button()
        if self.stack.currentIndex()==1:
            self._draw_timeline()

    def _clear_filters(self):
        # về trạng thái mặc định
        if hasattr(self, "ed_filter"):
            self.ed_filter.blockSignals(True)
            self.ed_filter.clear()
            self.ed_filter.blockSignals(False)
        self.cb_factory.blockSignals(True)
        self.cb_factory.setCurrentIndex(0)
        self.cb_factory.blockSignals(False)
        self._status_selected.clear()
        self._year_selected.clear()
        self._update_status_button_label()
        self._update_year_button_label()
        self.reload()
        self._update_clear_filter_button()

    def _update_clear_filter_button(self):
        """Xám khi = mặc định, đỏ khi khác mặc định."""
        if not hasattr(self, "btn_clear_filter"):
            return

        has_filter = False

        if hasattr(self, "ed_filter") and self.ed_filter.text().strip():
            has_filter = True

        if getattr(self, "cb_factory", None) is not None:
            current_factory = self.cb_factory.currentData()
            if current_factory != getattr(self, "_def_factory", None):
                has_filter = True

        if getattr(self, "_status_selected", None):
            if len(self._status_selected) > 0:
                has_filter = True

        if getattr(self, "_year_selected", None):
            if len(self._year_selected) > 0:
                has_filter = True

        if has_filter:
            self.btn_clear_filter.setStyleSheet(
                "QPushButton{background:#fee2e2;color:#b91c1c;"
                "border:1px solid #b91c1c;padding:2px 8px;"
                "border-radius:4px;font-weight:600;}"
            )
        else:
            self.btn_clear_filter.setStyleSheet(
                "QPushButton{background:#e5e7eb;color:#6b7280;"
                "border:1px solid #d1d5db;padding:2px 8px;"
                "border-radius:4px;}"
            )

    @staticmethod
    def _vn_normalize(text: str) -> str:
        import unicodedata
        if not text:
            return ""
        text = unicodedata.normalize("NFD", text)
        return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")

    @staticmethod
    def _vn_has_accent(text: str) -> bool:
        import unicodedata
        if not text:
            return False
        norm = unicodedata.normalize("NFD", text)
        return any(unicodedata.category(ch) == "Mn" for ch in norm)

    def _row_search_text(self, r) -> str:
        """Chuỗi dùng để search (WO, mã SP, tên SP, xưởng)."""
        vals = []
        for key in ("wo_no", "product_code", "product_name", "factory_name"):
            try:
                # dict
                vals.append(str(r.get(key) or ""))
            except Exception:
                # pyodbc.Row
                try:
                    vals.append(str(r[key] or ""))
                except Exception:
                    vals.append("")
        return " ".join(vals)

    def _apply_text_and_status_filters(self, rows):
        kw = self.ed_filter.text().strip() if hasattr(self, "ed_filter") else ""
        selected = {str(s).upper() for s in getattr(self, "_status_selected", set())}

        out = list(rows)

        # lưu lại để fallback nếu tìm có dấu ra 0 kết quả
        base_for_text = list(out)

        if kw:
            if self._vn_has_accent(kw):
                key = kw.lower()
                tmp = [
                    r for r in base_for_text
                    if key in self._row_search_text(r).lower()
                ]
                if not tmp:
                    key2 = self._vn_normalize(kw).lower()
                    tmp = [
                        r for r in base_for_text
                        if key2 in self._vn_normalize(self._row_search_text(r)).lower()
                    ]
                out = tmp
            else:
                key = self._vn_normalize(kw).lower()
                out = [
                    r for r in base_for_text
                    if key in self._vn_normalize(self._row_search_text(r)).lower()
                ]

        if selected:
            out = [
                r for r in out
                if str(r.get("status") or "").upper() in selected
            ]

        return out

    def _rebuild_status_menu(self):
        if not hasattr(self, "_status_menu"):
            return

        self._rebuilding_status_menu = True
        self._status_menu.clear()
        self._status_checkboxes = []

        statuses = self._known_statuses or ["PLANNED", "IN_PROGRESS", "LATE", "DONE"]

        container = QWidget(self._status_menu)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(6, 4, 6, 4)

        for st in statuses:
            code = st.upper()
            cb = QCheckBox(st, container)
            cb.setChecked(code in self._status_selected)
            cb.toggled.connect(lambda checked, s=code: self._on_status_toggled(s, checked))
            lay.addWidget(cb)
            self._status_checkboxes.append(cb)

        container.setLayout(lay)
        act = QWidgetAction(self._status_menu)
        act.setDefaultWidget(container)
        self._status_menu.addAction(act)

        self._rebuilding_status_menu = False
        self._update_status_button_label()

    def _on_status_toggled(self, status_code: str, checked: bool):
        if getattr(self, "_rebuilding_status_menu", False):
            return
        if checked:
            self._status_selected.add(status_code)
        else:
            self._status_selected.discard(status_code)
        self._update_status_button_label()
        self._on_filter_changed()

    def _update_status_button_label(self):
        if not hasattr(self, "btn_status"):
            return
        if not self._status_selected:
            self.btn_status.setText("Trạng thái: Tất cả")
        else:
            short = ", ".join(sorted(self._status_selected))
            self.btn_status.setText(f"Trạng thái: {short}")

    def _rebuild_year_menu(self):
        if not hasattr(self, "_year_menu"):
            return

        self._rebuilding_year_menu = True
        self._year_menu.clear()
        self._year_checkboxes = []

        years = self._known_years or []

        container = QWidget(self._year_menu)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(6, 4, 6, 4)

        for y in years:
            cb = QCheckBox(str(y), container)
            cb.setChecked(y in self._year_selected)
            cb.toggled.connect(lambda checked, year=y: self._on_year_toggled(year, checked))
            lay.addWidget(cb)
            self._year_checkboxes.append(cb)

        container.setLayout(lay)
        act = QWidgetAction(self._year_menu)
        act.setDefaultWidget(container)
        self._year_menu.addAction(act)

        self._rebuilding_year_menu = False
        self._update_year_button_label()

    def _on_year_toggled(self, year: int, checked: bool):
        if getattr(self, "_rebuilding_year_menu", False):
            return
        if checked:
            self._year_selected.add(year)
        else:
            self._year_selected.discard(year)
        self._update_year_button_label()
        self._on_filter_changed()

    def _update_year_button_label(self):
        if not hasattr(self, "btn_years"):
            return
        if not self._year_selected:
            self.btn_years.setText("Năm: Tất cả")
        else:
            short = ", ".join(str(y) for y in sorted(self._year_selected))
            self.btn_years.setText(f"Năm: {short}")

    def _extract_years_from_row(self, r: Dict) -> set[int]:
        years = set()
        for key in ("planned_start", "planned_end", "start", "end"):
            val = r.get(key)
            if not val:
                continue
            if isinstance(val, date):
                years.add(val.year)
                continue
            if isinstance(val, str):
                try:
                    years.add(datetime.fromisoformat(val[:10]).year)
                except Exception:
                    try:
                        d = QDate.fromString(val, "yyyy-MM-dd")
                        if d.isValid():
                            years.add(d.year())
                    except Exception:
                        pass
        return years

    def _apply_year_filter(self, rows: List[Dict]) -> List[Dict]:
        if not self._year_selected:
            return rows

        years = set(self._year_selected)
        def row_matches(r: Dict) -> bool:
            for y in self._extract_years_from_row(r):
                if y in years:
                    return True
            return False

        return [r for r in rows if row_matches(r)]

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

    def reload(self):
        if getattr(self, "_reloading", False):
            return
        if not self.db:
            return

        self._reloading = True
        try:
            if hasattr(self, "view_right") and self.view_right.horizontalScrollBar():
                self._last_scroll_value = self.view_right.horizontalScrollBar().value()

            fid = self.cb_factory.currentData()

            try:
                rows = self.db.work_orders_for_timeline(factory_id=fid)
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
                    ORDER BY f.factory_name, ISNULL(w.planned_start, w.planned_end), p.product_code;
                """
                rows = self.db.query(sql, [fid, fid])

            self._known_statuses = sorted(
                {str(r.get("status") or "").upper() for r in rows if r.get("status")}
            )
            years = set()
            for r in rows:
                years.update(self._extract_years_from_row(r))
            self._known_years = sorted(years)

            self._rebuild_status_menu()
            self._rebuild_year_menu()

            rows = self._apply_year_filter(rows)
            rows = self._apply_text_and_status_filters(rows)
            self._rows = rows

            self._fill_table()
            if getattr(self, "stack", None) and self.stack.currentIndex() == 1:
                self._draw_timeline()
            self._update_clear_filter_button()
        finally:
            self._reloading = False

    def _fill_table(self):
        self.tbl.setRowCount(len(self._rows))
        for row_idx, r in enumerate(self._rows):
            def setc(j, val):
                it = QTableWidgetItem("" if val is None else str(val))
                if j in (5, 6):
                    it.setTextAlignment(Qt.AlignCenter)
                self.tbl.setItem(row_idx, j, it)

            setc(0, r.get("wo_no") or r.get("wo_id"))
            setc(1, r.get("product_code"))
            setc(2, r.get("product_name"))
            fname = self._factory_map.get(int(r.get("factory_id") or 0)) or r.get("factory_name") or ""
            setc(3, fname)

            qty_raw = r.get("qty") or r.get("planned_qty") or 0
            try:
                qty_val = int(qty_raw)
            except (TypeError, ValueError):
                qty_val = 0
            item_qty = QTableWidgetItem(str(qty_val))
            item_qty.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(row_idx, 4, item_qty)

            setc(5, r.get("planned_start"))
            setc(6, r.get("planned_end"))

            status_text = str(r.get("status") or "")
            item_status = QTableWidgetItem(status_text)
            self.tbl.setItem(row_idx, 7, item_status)

            cell_widget = QWidget(self.tbl)
            lay = QHBoxLayout(cell_widget)
            lay.setContentsMargins(2, 0, 2, 0)
            lbl = QLabel(status_text, cell_widget)
            lay.addWidget(lbl)
            lay.addStretch()
            if status_text.upper() == "LATE":
                btn = QPushButton("Đã xong", cell_widget)
                wo_id = r.get("id") or r.get("wo_id")
                btn.setProperty("wo_id", wo_id)
                btn.clicked.connect(self._on_mark_done_clicked)
                lay.addWidget(btn)
            cell_widget.setLayout(lay)
            self.tbl.setCellWidget(row_idx, 7, cell_widget)

            wo_id = r.get("id") or r.get("wo_id")
            item_id = QTableWidgetItem(str(wo_id if wo_id is not None else ""))
            self.tbl.setItem(row_idx, 8, item_id)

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

    def _on_mark_done_clicked(self):
        btn = self.sender()
        if not isinstance(btn, QPushButton):
            return
        wo_id = btn.property("wo_id")
        if not wo_id:
            return
        try:
            wo_id_int = int(wo_id)
        except (TypeError, ValueError):
            return

        self.db.execute(
            "UPDATE dbo.work_orders SET status = ? WHERE id = ?",
            ["DONE", wo_id_int],
        )

        self.reload()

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

    def _draw_header_right(self, scene: QGraphicsScene, fdate: date, total_days: int):
        DW = self._day_w
        pen_day = QPen(QColor(203, 213, 225))      # vạch mỏng từng ngày
        pen_month = QPen(QColor(100, 116, 139))    # vạch đậm cuối tháng
        pen_month.setWidth(2)

        end = fdate + timedelta(days=total_days - 1)
        cur = fdate
        bold = QFont()
        bold.setBold(True)

        # tô nền cột "Hôm nay" (nếu nằm trong range) – xanh nhạt, full chiều cao
        today = date.today()
        today_x = None
        if fdate <= today <= end:
            today_x = (today - fdate).days * DW
            rect_today = scene.addRect(
                today_x,
                0,
                DW,
                HEAD_H1 + HEAD_H2 + 100000,
                QPen(Qt.NoPen),
                QBrush(QColor(16, 185, 129, 45))  # xanh nhẹ có alpha
            )
            rect_today.setZValue(2)

        while cur <= end:
            month_start = date(cur.year, cur.month, 1)
            month_end = date(
                cur.year + (1 if cur.month == 12 else 0),
                1 if cur.month == 12 else cur.month + 1,
                1
            ) - timedelta(days=1)

            s = max(month_start, fdate)
            e = min(month_end, end)

            # label tháng – đỏ
            t = scene.addText(s.strftime("%B %Y"))
            t.setFont(bold)
            t.setDefaultTextColor(QColor(192, 0, 0))
            t.setPos((s - fdate).days * DW + 6, 2)

            # vạch dọc cuối tháng (đậm, full chiều cao)
            x_month_end = ((e - fdate).days + 1) * DW
            scene.addLine(
                x_month_end,
                0,
                x_month_end,
                HEAD_H1 + HEAD_H2 + 100000,
                pen_month,
            )

            # vạch ngày (không gạch lên dải tháng)
            for d in range((e - s).days + 1):
                x = ((s - fdate).days + d) * DW
                scene.addLine(
                    x,
                    HEAD_H1,
                    x,
                    HEAD_H1 + HEAD_H2 + 100000,
                    pen_day,
                )
                dd = scene.addText(str((s + timedelta(days=d)).day))
                dd.setDefaultTextColor(QColor(55, 55, 55))
                dd.setPos(x + 3, HEAD_H1 + 1)

            cur = e + timedelta(days=1)

        # line + label "Hôm nay"
        if today_x is not None:
            line_today = scene.addLine(
                today_x,
                0,
                today_x,
                100000,
                QPen(QColor(16, 185, 129), 2),
            )
            line_today.setZValue(3)
            tt = scene.addText("Hôm nay")
            tt.setDefaultTextColor(QColor(16, 185, 129))
            tt.setPos(today_x + 4, 2)
            tt.setZValue(3)

    def _group_by_factory(self) -> Dict[str, List[Dict]]:
        groups: Dict[str,List[Dict]] = {}
        for r in self._rows:
            fname = r.get("factory_name") or self._factory_map.get(int(r.get("factory_id") or 0), "Khác")
            groups.setdefault(fname, []).append(r)
        return groups

    def _draw_timeline(self):
        sceneL = QGraphicsScene(self)   # trái: tên xưởng
        sceneR = QGraphicsScene(self)   # phải: timeline

        groups = self._group_by_factory()

        # gom min/max deadline
        all_starts = []
        all_ends = []
        for rows in groups.values():
            for r in rows:
                s = r.get("planned_start") or r.get("planned_end")
                e = r.get("planned_end") or r.get("planned_start")
                sd = self._as_date(s)
                ed = self._as_date(e) or sd
                if sd:
                    all_starts.append(sd)
                if ed:
                    all_ends.append(ed)

        today = date.today()
        if all_starts and all_ends:
            base_start = min(all_starts)
            base_end = max(all_ends)
        else:
            base_start = base_end = today

        def first_day_of_month(d: date) -> date:
            return date(d.year, d.month, 1)

        def prev_month_first(d: date) -> date:
            if d.month == 1:
                return date(d.year - 1, 12, 1)
            return date(d.year, d.month - 1, 1)

        def next_month_first(d: date) -> date:
            if d.month == 12:
                return date(d.year + 1, 1, 1)
            return date(d.year, d.month + 1, 1)

        def last_day_of_month(d: date) -> date:
            return next_month_first(d) - timedelta(days=1)

        # Giới hạn trái/phải = (min tháng bắt đầu - 1 tháng) .. (max tháng kết thúc + 1 tháng)
        left_limit_date = prev_month_first(first_day_of_month(base_start))
        right_limit_date = last_day_of_month(next_month_first(base_end))

        fdate = left_limit_date
        tdate = right_limit_date
        if fdate > tdate:
            fdate, tdate = tdate, fdate

        total = max(1, (tdate - fdate).days + 1)
        self._origin = fdate

        self._day_w = float(DAY_W)

        # header trái
        sceneL.addRect(
            0,
            0,
            LEFT_W,
            HEAD_H1 + HEAD_H2,
            QPen(Qt.NoPen),
            QBrush(QColor(245, 245, 245)),
        )
        # header phải
        self._draw_header_right(sceneR, fdate, total)

        # khoảng trống trên các dòng
        sceneL.addRect(
            0,
            HEAD_H1 + HEAD_H2,
            LEFT_W,
            TOP_GAP_ROWS * ROW_H,
            QPen(Qt.NoPen),
            QBrush(QColor(245, 245, 245)),
        )

        y = HEAD_H1 + HEAD_H2 + TOP_GAP_ROWS * ROW_H
        colors: Dict[str, QColor] = {}
        self._bar_items = []

        for fname, rows in groups.items():
            if fname not in colors:
                base_h = (len(colors) * 70) % 360
                colors[fname] = QColor.fromHsv(base_h, 150, 210)

            sceneL.addRect(
                0,
                y,
                LEFT_W,
                max(ROW_H, ROW_H * len(rows)),
                QPen(Qt.NoPen),
                QBrush(QColor(245, 245, 245)),
            )
            txt_item = sceneL.addText(fname)
            fnt = txt_item.font()
            fnt.setBold(True)
            txt_item.setFont(fnt)
            txt_item.setDefaultTextColor(QColor(35, 35, 35))
            txt_item.setPos(8, y + 6)

            for r in rows:
                s = r.get("planned_start") or r.get("planned_end")
                e = r.get("planned_end") or r.get("planned_start")
                sd = self._as_date(s) or fdate
                ed = self._as_date(e) or sd
                if ed < sd:
                    ed = sd

                txt = f'{r.get("product_code", "")} ({r.get("wo_no") or r.get("wo_id")})'

                bar = BarItem(
                    int(r["wo_id"]),
                    y,
                    sd,
                    ed,
                    self._origin,
                    colors[fname],
                    day_w=self._day_w,
                    left_w=LEFT_W,
                    edit_enabled=lambda: self._edit_mode,
                    label_text=txt,
                )
                bar.setAcceptHoverEvents(True)
                bar.changed.connect(self._bar_changed)
                sceneR.addItem(bar)
                self._bar_items.append(bar)

                sceneR.addLine(
                    0,
                    y + ROW_H,
                    total * self._day_w,
                    y + ROW_H,
                    QPen(QColor(230, 230, 230)),
                )
                y += ROW_H
            y += ROW_H

        widthR = total * self._day_w + 200
        height = max(
            y + 40,
            HEAD_H1 + HEAD_H2 + TOP_GAP_ROWS * ROW_H + 200,
        )

        self.view_left.setScene(sceneL)
        self.view_right.setScene(sceneR)
        self.view_left.resetTransform()
        self.view_right.resetTransform()
        self.view_left.setSceneRect(0, 0, LEFT_W, height)
        self.view_right.setSceneRect(0, 0, widthR, height)

        sb = self.view_right.horizontalScrollBar()
        if not self._initial_today_done:
            self._scroll_to_today_left_third()
            self._initial_today_done = True
        else:
            target = max(0, min(self._last_scroll_value, sb.maximum()))
            sb.setValue(target)
            self._update_today_button()

        # luôn để drag mode off để BarItem có thể xử lý sự kiện kéo
        self.view_right.setDragMode(QGraphicsView.NoDrag)

        # cập nhật nút "⟲ Hôm nay"
        self._update_today_button()

    # NOTE: removed auto-extend-on-scroll helpers (_maybe_extend_on_scroll/_shift_range)
    # as requested. Implement explicit today-button helpers below.
    def _reposition_today_button(self):
        if not hasattr(self, "btn_today") or not hasattr(self, "view_right"):
            return

        rect = self.view_right.geometry()
        if rect.width() <= 0:
            return

        btn_w = self.btn_today.width() or self.btn_today.sizeHint().width()
        x = rect.left() + max(0, (rect.width() - btn_w) // 2)
        y = rect.top() + 6
        self.btn_today.move(int(x), int(y))
        self.btn_today.raise_()

    def _is_timeline_visible(self) -> bool:
        if hasattr(self, "stack") and hasattr(self, "page_timeline"):
            return self.stack.currentWidget() is self.page_timeline
        if hasattr(self, "page_timeline"):
            return self.page_timeline.isVisible()
        return True

    def _update_today_button(self, _=None):
        if not hasattr(self, "btn_today"):
            return

        if not self._is_timeline_visible():
            self.btn_today.setVisible(False)
            return

        if not hasattr(self, "view_right"):
            self.btn_today.setVisible(False)
            return

        if not hasattr(self, "_origin"):
            return

        today = date.today()
        x = (today - self._origin).days * self._day_w

        sb = self.view_right.horizontalScrollBar()
        v = sb.value()
        self._last_scroll_value = v
        w = self.view_right.viewport().width()

        self._reposition_today_button()
        visible = (v <= x <= v + w)
        self.btn_today.setVisible(not visible)

    def _scroll_to_today(self):
        if not hasattr(self, "_origin"):
            return

        today = date.today()
        x = (today - self._origin).days * self._day_w

        sb = self.view_right.horizontalScrollBar()
        w = self.view_right.viewport().width()
        target = int(max(0, min(x - w / 2, sb.maximum())))
        sb.setValue(target)
        self._update_today_button()

    def request_drag_scroll(self, direction: int, accel: bool = False):
        direction = -1 if direction < 0 else (1 if direction > 0 else 0)

        if direction == self._drag_scroll_dir and accel == self._drag_scroll_accel:
            return

        self._drag_scroll_dir = direction
        self._drag_scroll_accel = accel
        self._drag_scroll_ticks = 0

        if direction == 0:
            self._drag_scroll_timer.stop()
        else:
            if not self._drag_scroll_timer.isActive():
                self._drag_scroll_timer.start()

    def _on_drag_scroll_tick(self):
        if self._drag_scroll_dir == 0:
            self._drag_scroll_timer.stop()
            return
        if not hasattr(self, "view_right"):
            self._drag_scroll_timer.stop()
            return

        view = self.view_right
        sb = view.horizontalScrollBar()
        if sb is None:
            self._drag_scroll_timer.stop()
            return

        if self._drag_scroll_accel:
            self._drag_scroll_ticks += 1
            min_step = 2
            max_step = 18
            t_norm = min(1.0, self._drag_scroll_ticks / 60.0)
            step = int(min_step + (max_step - min_step) * t_norm)
            if step < min_step:
                step = min_step
        else:
            step = 4

        new_val = sb.value() + step * self._drag_scroll_dir
        new_val = max(sb.minimum(), min(sb.maximum(), new_val))
        if new_val == sb.value():
            self._drag_scroll_dir = 0
            self._drag_scroll_timer.stop()
            return

        sb.setValue(new_val)
        self._update_today_button()

    def _scroll_to_today_left_third(self):
        if not hasattr(self, "_origin"):
            return
        today = date.today()
        x = (today - self._origin).days * self._day_w
        sb = self.view_right.horizontalScrollBar()
        w = self.view_right.viewport().width()

        target = int(max(0, min(x - w / 3, sb.maximum())))
        sb.setValue(target)
        self._update_today_button()

    def _bar_changed(self, wo_id: int, start_iso: str, end_iso: str):
        """Gọi sau khi drag/resize xong để đồng bộ DB + bảng/timeline."""
        try:
            status = self._auto_status_for(start_iso, end_iso)

            self.db.execute(
                """
                UPDATE dbo.work_orders
                SET planned_start = ?, planned_end = ?, status = ?
                WHERE id = ?
                """,
                [start_iso, end_iso, status, wo_id],
            )

            try:
                BUS.data_changed.emit(
                    "work_orders",
                    "update",
                    [wo_id],
                    {"planned_start": start_iso, "planned_end": end_iso, "status": status},
                )
            except Exception as e:
                print("BUS work_orders update error:", e)

        except Exception as err:
            QMessageBox.critical(self, "Lỗi", str(err))

    def _on_bus(self, entity: str, action: str, ids: list, fields: dict):
        if entity in ("work_orders","products","factories"): self.reload()
