from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt, QDate
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QDialog, QFormLayout, QLineEdit, QDateEdit, QDoubleSpinBox, QDialogButtonBox, QMessageBox, QLabel
)
from db import DatabaseManager
from common import BUS

class WorkOrderDialog(QDialog):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self.setWindowTitle("Tạo lệnh sản xuất")
        f = QFormLayout(self)
        self.ed_product = QLineEdit()
        self.ed_factory = QLineEdit()
        self.sp_qty = QDoubleSpinBox(); self.sp_qty.setRange(0, 1_000_000_000); self.sp_qty.setDecimals(0); self.sp_qty.setValue(100)
        self.dt_start = QDateEdit(calendarPopup=True); self.dt_start.setDate(QDate.currentDate())
        self.dt_end = QDateEdit(calendarPopup=True); self.dt_end.setDate(QDate.currentDate().addDays(7))
        self.ed_note = QLineEdit()
        f.addRow("Mã sản phẩm", self.ed_product)
        f.addRow("Mã xưởng", self.ed_factory)
        f.addRow("SL kế hoạch", self.sp_qty)
        f.addRow("Bắt đầu", self.dt_start)
        f.addRow("Kết thúc", self.dt_end)
        f.addRow("Ghi chú", self.ed_note)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        f.addWidget(btns)

    def values(self):
        return dict(
            product_code=self.ed_product.text().strip(),
            factory_code=self.ed_factory.text().strip(),
            planned_qty=float(self.sp_qty.value()),
            planned_start=self.dt_start.date().toString("yyyy-MM-dd"),
            planned_end=self.dt_end.date().toString("yyyy-MM-dd"),
            note=self.ed_note.text().strip() or None
        )

class TimelineWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__(); self.db=db
        self._ui(); self.reload()
        try: BUS.data_changed.connect(self._on_bus)
        except Exception: pass

    def _ui(self):
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Tiến độ sản xuất")); top.addStretch(1)
        self.btn_add = QPushButton("Tạo lệnh SX"); self.btn_reload = QPushButton("Làm mới")
        top.addWidget(self.btn_add); top.addWidget(self.btn_reload)
        lay.addLayout(top)

        self.tbl = QTableWidget(0, 9, self)
        self.tbl.setHorizontalHeaderLabels(["ID","Số WO","Mã SP","Xưởng","SL KH","Bắt đầu","Kết thúc","Trạng thái","Timeline"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(8, QHeaderView.Stretch)
        lay.addWidget(self.tbl, 1)

        self.btn_add.clicked.connect(self._add)
        self.btn_reload.clicked.connect(self.reload)

    def _on_bus(self, entity, action, ids, fields):
        if entity in ("work_orders","products"):
            self.reload()

    def _gantt_text(self, start: Optional[str], end: Optional[str]) -> str:
        if not start or not end: return ""
        return f"{start} → {end}"

    def reload(self):
        sql = """
        SELECT w.id, w.wo_no, p.product_code, f.factory_code, COALESCE(f.factory_name,'') AS factory_name,
               w.planned_qty, CONVERT(varchar(10), w.planned_start, 23) AS planned_start,
               CONVERT(varchar(10), w.planned_end, 23)   AS planned_end, w.status
        FROM dbo.work_orders w
        JOIN dbo.products p ON p.id=w.product_id
        JOIN dbo.factories f ON f.id=w.factory_id
        ORDER BY w.planned_start DESC, w.id DESC
        """
        rows = self.db.query(sql)
        self.tbl.setRowCount(len(rows))
        for i, r in enumerate(rows):
            id_item = QTableWidgetItem(str(r["id"])); id_item.setData(Qt.UserRole, int(r["id"]))
            self.tbl.setItem(i, 0, id_item)
            self.tbl.setItem(i, 1, QTableWidgetItem(r.get("wo_no","")))
            self.tbl.setItem(i, 2, QTableWidgetItem(r.get("product_code","")))
            self.tbl.setItem(i, 3, QTableWidgetItem((r.get("factory_code") or "") + (" - "+r.get("factory_name","") if r.get("factory_name") else "")))
            self.tbl.setItem(i, 4, QTableWidgetItem(str(r.get("planned_qty",""))))
            self.tbl.setItem(i, 5, QTableWidgetItem(r.get("planned_start","") or ""))
            self.tbl.setItem(i, 6, QTableWidgetItem(r.get("planned_end","") or ""))
            self.tbl.setItem(i, 7, QTableWidgetItem(r.get("status","")))
            self.tbl.setItem(i, 8, QTableWidgetItem(self._gantt_text(r.get("planned_start"), r.get("planned_end"))))
        self.tbl.resizeRowsToContents()

    def _add(self):
        dlg = WorkOrderDialog(self.db)
        if not dlg.exec(): return
        v = dlg.values()
        if not v["product_code"] or not v["factory_code"]:
            QMessageBox.warning(self,"Thiếu dữ liệu","Cần nhập Mã sản phẩm và Mã xưởng."); return
        try:
            # dùng stored procedure đã có trong SQL: sp_work_order_create
            self.db.exec_proc("sp_work_order_create", [
                v["product_code"], v["factory_code"], v["planned_qty"], v["planned_start"], v["planned_end"], v["note"], None
            ])
            BUS.data_changed.emit("work_orders","upsert",[],{})
            self.reload()
        except Exception as e:
            QMessageBox.critical(self,"Lỗi",str(e))
