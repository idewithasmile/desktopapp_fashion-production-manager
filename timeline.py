from __future__ import annotations
from datetime import date, timedelta, datetime
from typing import Optional, List, Dict, Tuple

from PySide6.QtCore import Qt, QRectF, QDate, Signal
from PySide6.QtGui import QBrush, QPen, QPainter, QColor, QCursor, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QDateEdit,
    QStackedWidget, QTableWidget, QTableWidgetItem, QAbstractItemView, QMessageBox,
    QGraphicsView, QGraphicsScene, QGraphicsRectItem, QGraphicsItem, QDialog, QFormLayout, QDialogButtonBox, QLabel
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

# ---------------- Item kéo thả ----------------
class BarItem(QGraphicsRectItem):
    changed = Signal(int, str, str)
    def __init__(self, wo_id: int, y: float, start: date, end: date, origin: date, color: QColor):
        super().__init__()
        self.setZValue(1); self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.wo_id = wo_id; self._origin = origin
        self._start = start; self._end = end
        self._drag_mode = None; self._drag_start_x = 0
        self._pen = QPen(QColor(60,60,60))
        self._brush = QBrush(color.lighter(108))
        self._recalc_rect(y)
    def _recalc_rect(self, y: float):
        xs = LEFT_W + (self._start - self._origin).days * DAY_W
        xe = LEFT_W + (self._end   - self._origin).days * DAY_W + DAY_W
        self.setRect(QRectF(xs, y + (ROW_H-BAR_H)/2, max(6, xe - xs), BAR_H))
    def _date_at_x(self, x: float) -> date:
        return self._origin + timedelta(days=int(round((x - LEFT_W) / DAY_W)))
    def hoverMoveEvent(self, e):
        r = self.rect(); x = e.pos().x()
        self.setCursor(QCursor(Qt.SizeHorCursor if abs(x-r.left())<=HANDLE_W or abs(x-r.right())<=HANDLE_W else Qt.SizeAllCursor))
        super().hoverMoveEvent(e)
    def paint(self, p: QPainter, option, widget=None):
        p.setPen(self._pen); p.setBrush(self._brush); p.drawRoundedRect(self.rect(), 4, 4)
        p.setBrush(QBrush(QColor(40,40,40)))
        p.drawRect(QRectF(self.rect().left()-1, self.rect().top()+5, HANDLE_W, BAR_H-10))
        p.drawRect(QRectF(self.rect().right()-HANDLE_W+1, self.rect().top()+5, HANDLE_W, BAR_H-10))
    def mousePressEvent(self, e):
        r = self.rect(); x = e.pos().x()
        self._drag_mode = 'left' if abs(x-r.left())<=HANDLE_W else ('right' if abs(x-r.right())<=HANDLE_W else 'move')
        self._drag_start_x = e.scenePos().x(); self._orig_rect = QRectF(self.rect()); super().mousePressEvent(e)
    def mouseMoveEvent(self, e):
        if not self._drag_mode: return super().mouseMoveEvent(e)
        dx = e.scenePos().x() - self._drag_start_x; r = QRectF(self._orig_rect)
        if self._drag_mode == 'left':
            nl = min(r.right()-DAY_W, r.left()+dx); r.setLeft(max(LEFT_W, nl))
        elif self._drag_mode == 'right':
            nr = max(r.left()+DAY_W, r.right()+dx); r.setRight(nr)
        else:
            r.moveLeft(max(LEFT_W, r.left()+dx))
        self.setRect(r); super().mouseMoveEvent(e)
    def mouseReleaseEvent(self, e):
        if self._drag_mode:
            r = self.rect()
            s = self._date_at_x(r.left()); e_ = self._date_at_x(r.right()-DAY_W)
            if e_ < s: e_ = s
            self._start, self._end = s, e_
            self.changed.emit(self.wo_id, s.strftime("%Y-%m-%d"), e_.strftime("%Y-%m-%d"))
        self._drag_mode = None; super().mouseReleaseEvent(e)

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
        self._build_ui()
        self.reload()

    # UI
    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(8,8,8,8); root.setSpacing(6)
        top = QHBoxLayout(); root.addLayout(top)

        self.cb_factory = QComboBox(self); self.cb_factory.addItem("Tất cả nhà SX", None)
        self._load_factories()
        self.de_from = QDateEdit(self); self.de_from.setCalendarPopup(True)
        self.de_to   = QDateEdit(self); self.de_to.setCalendarPopup(True)
        self.de_from.setDate(QDate.currentDate().addDays(-14))
        self.de_to.setDate(QDate.currentDate().addDays(56))

        # lưu trạng thái mặc định để hiển thị nút Xóa lọc
        self._def_factory = self.cb_factory.currentData()
        self._def_from = self.de_from.date()
        self._def_to = self.de_to.date()

        self.btn_toggle = QPushButton("Xem Timeline")
        self.btn_toggle.clicked.connect(self._toggle_mode)
        self.btn_clear = QPushButton("Xóa lọc"); self.btn_clear.setVisible(False)
        self.btn_clear.clicked.connect(self._clear_filters)
        btn_deadline = QPushButton("Thêm/Cập nhật deadline"); btn_deadline.clicked.connect(self._edit_deadline)

        for w in (QLabel("Nhà SX:"), self.cb_factory, QLabel("Từ:"), self.de_from, QLabel("Đến:"), self.de_to,
                  self.btn_toggle, self.btn_clear, btn_deadline):
            top.addWidget(w)
        top.addStretch(1)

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
        self.stack.setCurrentIndex(1 - self.stack.currentIndex())
        self.btn_toggle.setText("Xem Bảng" if self.stack.currentIndex()==1 else "Xem Timeline")
        if self.stack.currentIndex()==1:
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
    def _draw_header(self, scene, fdate: date, total_days: int):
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
            scene.addText(s.strftime("%B %Y")).setFont(bold)
            scene.items()[-1].setPos(LEFT_W + (s - fdate).days*DAY_W + 6, 2)
            for d in range((e - s).days + 1):
                x = LEFT_W + ((s - fdate).days + d)*DAY_W
                scene.addLine(x, 0, x, 100000, pen_grid)
                scene.addText(str((s + timedelta(days=d)).day)).setPos(x+3, HEAD_H1+1)
            cur = e + timedelta(days=1)
        # today
        today = date.today()
        if fdate <= today <= end:
            x = LEFT_W + (today - fdate).days*DAY_W
            scene.addLine(x, 0, x, 100000, QPen(QColor(0,160,0), 2))
            t = scene.addText("Hôm nay"); t.setDefaultTextColor(QColor(0,160,0)); t.setPos(x+4, 2)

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

        # header + khung nền đảm bảo có bounding
        self._draw_header(scene, fdate, total)
        scene.addRect(LEFT_W, HEAD_H1+HEAD_H2, total*DAY_W, ROW_H, QPen(QColor(230,230,230)), QBrush(Qt.NoBrush))

        # nhóm theo nhà SX
        groups = {}
        for r in self._rows:
            fname = r.get("factory_name") or ""
            groups.setdefault(fname, []).append(r)

        y = HEAD_H1 + HEAD_H2
        colors = {}
        for fname, rows in groups.items():
            if fname not in colors:
                base = len(colors)*70 % 360
                colors[fname] = QColor.fromHsv(base, 150, 210)
            # nhãn cột trái
            scene.addRect(0, y, LEFT_W, max(ROW_H, ROW_H*len(rows)), QPen(Qt.NoPen), QBrush(QColor(245,245,245)))
            scene.addText(fname).setPos(8, y+6)
            for r in rows:
                s = r.get("planned_start") or r.get("planned_end")
                e = r.get("planned_end")   or r.get("planned_start")
                sd = self._as_date(s) or fdate
                ed = self._as_date(e) or sd
                if ed < sd: ed = sd
                # thanh
                xs = LEFT_W + (sd - fdate).days*DAY_W
                xe = LEFT_W + (ed - fdate).days*DAY_W + DAY_W
                yb = y + (ROW_H - BAR_H)/2
                scene.addRect(xs, yb, max(6, xe-xs), BAR_H, QPen(QColor(60,60,60)), QBrush(colors[fname].lighter(108)))
                scene.addText(f'{r.get("product_code","")} ({r.get("wo_no") or r.get("wo_id")})').setPos(xs+4, yb-16)
                scene.addLine(0, y+ROW_H, LEFT_W + total*DAY_W, y+ROW_H, QPen(QColor(230,230,230)))
                y += ROW_H

        # nếu rỗng vẫn hiển thị header + thông báo
        if not self._rows:
            scene.addText("Không có dữ liệu trong khoảng ngày đã chọn").setPos(LEFT_W+8, HEAD_H1+HEAD_H2+8)

        # áp scene và đóng khung nhìn
        width  = LEFT_W + total*DAY_W + 200
        height = max(y + 40, HEAD_H1 + HEAD_H2 + 200)
        self.view.setScene(scene)
        self.view.resetTransform()
        self.view.setSceneRect(0, 0, width, height)
        # nhìn vào góc trái-trên (header luôn thấy)
        self.view.ensureVisible(QRectF(0, 0, min(width, LEFT_W + 28*DAY_W), HEAD_H1 + HEAD_H2 + ROW_H), 20, 20)

    def _bar_changed(self, wo_id: int, s: str, e: str):
        try:
            self.db.update_work_order_dates(wo_id, s, e)
            BUS.data_changed.emit("work_orders","upsert",[wo_id],{"planned_start":s,"planned_end":e})
        except Exception as err:
            QMessageBox.critical(self, "Lỗi", str(err)); self.reload()

    def _on_bus(self, entity: str, action: str, ids: list, fields: dict):
        if entity in ("work_orders","products","factories"): self.reload()
