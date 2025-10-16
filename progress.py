# progress.py
from __future__ import annotations
from datetime import date, datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple

from PySide6.QtCore import Qt, QDate, QSignalBlocker
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QStackedWidget, QTableWidget, QTableWidgetItem, QAbstractItemView,
    QDateEdit, QGraphicsView, QGraphicsScene, QGraphicsRectItem
)
from PySide6.QtGui import QColor, QBrush, QPen, QFont, QPainter

from db import DatabaseManager


# ---- date helpers ----
import datetime as _dt

def _to_qdate(v):
    if v is None or v == "":
        return None
    if isinstance(v, QDate):
        return v if v.isValid() else None
    if isinstance(v, _dt.datetime):
        v = v.date()
    if isinstance(v, _dt.date):
        return QDate(v.year, v.month, v.day)
    if isinstance(v, str):
        s = v.strip().split(" ")[0].replace("/", "-")
        qd = QDate.fromString(s, "yyyy-MM-dd")
        if not qd.isValid():
            qd = QDate.fromString(s, "dd-MM-yyyy")
        return qd if qd.isValid() else None
    return None

def _fmt_date_cell(v):
    qd = _to_qdate(v)
    return qd.toString("yyyy-MM-dd") if qd else ""


# ---------------- main widget ----------------
class ProgressWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._suppress_tbl = 0
        self._id_col = -1
        self._ui()
        self.reload()

    # UI
    def _ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(6,6,6,6); root.setSpacing(6)

        # nút chuyển chế độ
        self.btn_table = QPushButton("Chế độ bảng")
        self.btn_tl = QPushButton("Chế độ timeline")
        self.btn_table.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        self.btn_tl.clicked.connect(lambda: self.stack.setCurrentIndex(1))

        top = QHBoxLayout()
        top.addWidget(self.btn_table); top.addWidget(self.btn_tl); top.addStretch(1)
        # bộ lọc ngày giống Timeline
        self.from_date = QDateEdit(); self.from_date.setCalendarPopup(True)
        self.to_date   = QDateEdit(); self.to_date.setCalendarPopup(True)
        base = QDate.currentDate()
        self.from_date.setDate(base.addDays(-7))
        self.to_date.setDate(base.addDays(21))
        self.from_date.dateChanged.connect(self.reload)
        self.to_date.dateChanged.connect(self.reload)
        top.addWidget(QLabel("Từ:")); top.addWidget(self.from_date)
        top.addWidget(QLabel("Đến:")); top.addWidget(self.to_date)
        
        # thêm combobox lọc xưởng
        self.factory_filter = QComboBox(); self.factory_filter.currentIndexChanged.connect(self.reload)
        top.addWidget(QLabel("Xưởng:")); top.addWidget(self.factory_filter)
        
        root.addLayout(top)

        self.stack = QStackedWidget(self)

        # page 0 = bảng
        page_table = QWidget(); lay_t = QVBoxLayout(page_table)
        
        # thiết lập bảng đúng kiểu
        self.tbl = QTableWidget(self)
        self.tbl.setColumnCount(9)
        self.tbl.setHorizontalHeaderLabels([
            "WO No", "Mã SP", "Tên SP", "Xưởng", "SL KH", "Bắt đầu", "Kết thúc", "Trạng thái", "wo_id"
        ])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.SelectedClicked)
        self.tbl.setSortingEnabled(True)
        self.tbl.hideColumn(8)  # wo_id (will also ensure a stable hidden ID column)
        
        lay_t.addWidget(self.tbl)
        self.stack.addWidget(page_table)

        # page 1 = timeline
        self.view = QGraphicsView(self); self.view.setRenderHints(self.view.renderHints())
        page_tl = QWidget(); lay_g = QVBoxLayout(page_tl); lay_g.addWidget(self.view)
        self.stack.addWidget(page_tl)

        root.addWidget(self.stack)

        # kết nối sự kiện
        self.tbl.itemChanged.connect(self._on_tbl_changed)

    # Data
    def _ensure_id_col(self):
        hdr = "__WO_ID__"
        for c in range(self.tbl.columnCount()):
            h = self.tbl.horizontalHeaderItem(c)
            if h and h.text() == hdr:
                self._id_col = c
                self.tbl.setColumnHidden(c, True)
                return
        c = self.tbl.columnCount()
        self.tbl.insertColumn(c)
        self.tbl.setHorizontalHeaderItem(c, QTableWidgetItem(hdr))
        self.tbl.setColumnHidden(c, True)
        self._id_col = c

    def reload(self):
        rows = self.db.work_orders_for_timeline(factory_id=self._current_factory_id(), 
                                                date_from=self._from_date(), date_to=self._to_date())
        self._suppress_tbl += 1
        try:
            with QSignalBlocker(self.tbl):
                self.tbl.clearContents()
                self.tbl.setRowCount(0)
                # nạp danh sách xưởng lần đầu
                if self.factory_filter.count() == 0:
                    facs = self.db.query("SELECT id, factory_name FROM dbo.factories ORDER BY factory_name")
                    self.factory_filter.addItem("Tất cả", None)
                    for f in facs:
                        self.factory_filter.addItem(f["factory_name"], int(f["id"]))

                self._ensure_id_col()
                for r, row in enumerate(rows):
                    self.tbl.insertRow(r)
                    def _it(txt, editable=True):
                        it = QTableWidgetItem("" if txt is None else str(txt))
                        it.setFlags(it.flags() | Qt.ItemIsEditable if editable else (it.flags() & ~Qt.ItemIsEditable))
                        return it
                    self.tbl.setItem(r, 0, _it(row["wo_no"], False))
                    self.tbl.setItem(r, 1, _it(row["product_code"], False))
                    self.tbl.setItem(r, 2, _it(row["product_name"], False))
                    self.tbl.setItem(r, 3, _it(row["factory_name"], False))
                    self.tbl.setItem(r, 4, _it(row["planned_qty"]))
                    self.tbl.setItem(r, 5, _it(_fmt_date_cell(row["planned_start"])))
                    self.tbl.setItem(r, 6, _it(_fmt_date_cell(row["planned_end"])))
                    self.tbl.setItem(r, 7, _it(row["status"]))
                    # hidden id cell
                    id_item = QTableWidgetItem(str(int(row["wo_id"])) )
                    id_item.setData(Qt.UserRole, int(row["wo_id"]))
                    self.tbl.setItem(r, self._id_col, id_item)
        finally:
            self._suppress_tbl -= 1
        self._draw_timeline(rows)  # vẽ lại timeline

    def _on_tbl_changed(self, it: QTableWidgetItem):
        if self._suppress_tbl or it is None:
            return
        r, c = it.row(), it.column()
        id_item = self.tbl.item(r, self._id_col) if self._id_col >= 0 else None
        if id_item is None:
            return
        wo_id = id_item.data(Qt.UserRole) or id_item.text()
        try:
            wo_id = int(wo_id)
        except Exception:
            return

        try:
            if c == 4:  # SL KH
                qty = float(it.text() or 0)
                self.db.update_work_order_qty(wo_id, qty)
            elif c in (5, 6):  # ngày
                # chuẩn hoá yyyy-MM-dd; rỗng = NULL
                start = _fmt_date_cell(self.tbl.item(r, 5).text())
                end   = _fmt_date_cell(self.tbl.item(r, 6).text())
                start = start or None
                end   = end   or None
                self.db.update_work_order_dates(wo_id, start, end)
            elif c == 7:  # trạng thái
                self.db.set_work_order_status(wo_id, it.text().strip())
        except Exception as e:
            # hoàn tác ô nếu lỗi
            self.reload()
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Lỗi", str(e))
            return

        # cập nhật lại timeline cho mượt
        rows = self.db.work_orders_for_timeline(factory_id=self._current_factory_id(),
                                                date_from=self._from_date(), date_to=self._to_date())
        self._draw_timeline(rows)

    def _draw_timeline(self, rows: list[dict]):
        # Lịch dạng lưới theo ngày, cột trái là nhà cung cấp; tô đỏ ngày hiện tại
        CELL_W  = 28
        ROW_H   = 28
        HEAD_H  = 36
        LEFT_W  = 260

        def _qdate(value):
            if isinstance(value, QDate):
                return value if value.isValid() else None
            if value in (None, ""):
                return None
            y = getattr(value, "year", None)
            m = getattr(value, "month", None)
            d = getattr(value, "day", None)
            if all(isinstance(x, int) for x in (y, m, d)):
                return QDate(int(y), int(m), int(d))
            s = str(value).strip()
            for fmt in ("yyyy-MM-dd", "dd/MM/yyyy", "yyyyMMdd", "MM/dd/yyyy"):
                qd = QDate.fromString(s, fmt)
                if qd.isValid():
                    return qd
            return None

        def _each_date(d1: QDate, d2: QDate):
            days = d1.daysTo(d2) + 1
            for i in range(days):
                yield d1.addDays(i)

        def _safe_supplier_name(r: dict):
            return (
                r.get("supplier_name")
                or r.get("vendor")
                or r.get("factory")
                or r.get("workshop")
                or r.get("assignee")
                or "—"
            )

        scene = QGraphicsScene(self)
        today = QDate.currentDate()

        spans = []
        for rec in rows:
            s = _qdate(rec.get("planned_start"))
            e = _qdate(rec.get("planned_end"))
            if s and not e:
                e = s
            if e and not s:
                s = e
            if s and e:
                if e < s:
                    s, e = e, s
                spans.append((s, e, rec))

        if not spans:
            scene.addRect(0, 0, LEFT_W, HEAD_H, QPen(QColor("#d0d7de")), QBrush(QColor("#f8f9fb")))
            scene.addText("Nhà cung cấp").setPos(8, 6)
            self.view.setScene(scene)
            self.view.setRenderHint(QPainter.Antialiasing, True)
            return

        dmin = min(s for s, _, _ in spans).addDays(-1)
        dmax = max(e for _, e, _ in spans).addDays(+1)
        total_days = dmin.daysTo(dmax) + 1

        # Header trái
        scene.addRect(0, 0, LEFT_W, HEAD_H, QPen(QColor("#d0d7de")), QBrush(QColor("#f8f9fb")))
        htxt = scene.addText("Nhà cung cấp")
        htxt.setPos(8, 6)

        # Header ngày
        for i, d in enumerate(_each_date(dmin, dmax)):
            x = LEFT_W + i * CELL_W
            rect = scene.addRect(x, 0, CELL_W, HEAD_H, QPen(QColor("#d0d7de")))
            t = scene.addText(str(d.day()))
            if d == today:
                rect.setBrush(QBrush(QColor("#ffe6e6")))
                t.setDefaultTextColor(QColor("#d32f2f"))
                f = t.font(); f.setBold(True); t.setFont(f)
                scene.addLine(
                    x + CELL_W / 2, 0,
                    x + CELL_W / 2, HEAD_H + len(spans) * ROW_H,
                    QPen(QColor("#d32f2f"), 1.5, Qt.DashLine)
                )
            t.setPos(x + 6, 6)

        grid_pen = QPen(QColor("#eef0f3"))
        left_pen = QPen(QColor("#e5e7eb"))
        bar_pen  = QPen(QColor("#2ea44f"))
        bar_br   = QBrush(QColor("#b3e6c5"))

        for row_idx, (s, e, rec) in enumerate(spans):
            y = HEAD_H + row_idx * ROW_H
            scene.addRect(0, y, LEFT_W, ROW_H, left_pen, QBrush(Qt.white))
            tname = scene.addText(_safe_supplier_name(rec))
            tname.setPos(8, y + 6)

            for i in range(total_days):
                x = LEFT_W + i * CELL_W
                scene.addRect(x, y, CELL_W, ROW_H, grid_pen)

            xs = LEFT_W + dmin.daysTo(s) * CELL_W
            xe = LEFT_W + dmin.daysTo(e.addDays(1)) * CELL_W
            w  = max(6, xe - xs - 2)
            scene.addRect(xs + 1, y + 6, w, ROW_H - 12, bar_pen, bar_br)

        self.view.setScene(scene)
        self.view.setRenderHint(QPainter.Antialiasing, True)
        self.view.fitInView(scene.itemsBoundingRect().adjusted(-10, -10, 10, 10), Qt.KeepAspectRatio)

    def _current_factory_id(self):
        return self.factory_filter.currentData()
    
    def _from_date(self): 
        d = getattr(self, "from_date", None)
        return d.date().toString("yyyy-MM-dd") if d and d.date().isValid() else None
    
    def _to_date(self):   
        d = getattr(self, "to_date", None)
        return d.date().toString("yyyy-MM-dd") if d and d.date().isValid() else None