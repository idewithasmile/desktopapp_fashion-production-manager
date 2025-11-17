from __future__ import annotations
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QLineEdit, QGroupBox, QListWidget, QListWidgetItem, QListView, QScrollArea,
    QStackedLayout, QMenu, QSizePolicy, QDialog, QFormLayout, QMessageBox, QHeaderView
)
from PySide6.QtCore import Qt, QTimer, QSize, QModelIndex
from PySide6.QtGui import QStandardItemModel, QStandardItem, QBrush, QColor, QFont
from db import DatabaseManager
from common import BUS

class FactoryDialog(QDialog):
    def __init__(self, db, row: dict | None = None, parent=None):
        super().__init__(parent)
        self.db = db
        self.row = dict(row or {})  # ensure dict, avoid None
        self.setWindowTitle("Nhà xưởng")
        # fields
        self.ed_name = QLineEdit(self.row.get("factory_name", ""))
        self.ed_code = QLineEdit(self.row.get("factory_code", ""))
        self.ed_contact = QLineEdit(self.row.get("contact_person", "")) if "contact_person" in (self.row or {}) else QLineEdit()
        self.ed_phone = QLineEdit(self.row.get("phone", ""))   if "phone"   in (self.row or {}) else QLineEdit()
        self.ed_email = QLineEdit(self.row.get("email", ""))   if "email"   in (self.row or {}) else QLineEdit()
        self.ed_addr  = QLineEdit(self.row.get("address", "")) if "address" in (self.row or {}) else QLineEdit()
        # suppliers checklist (model-based, checkable)
        self.lst_sup = QListView()
        self.lst_sup.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.lst_sup.setSelectionMode(QAbstractItemView.SingleSelection)  # cho phép click cả hàng
        self.lst_sup.setAlternatingRowColors(True)
        self.lst_sup.setUniformItemSizes(True)
        self.lst_sup.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sup_model = QStandardItemModel(self.lst_sup)
        self.lst_sup.setModel(self.sup_model)
        try: self.lst_sup.clicked.disconnect()
        except Exception: pass
        self.lst_sup.clicked.connect(self._toggle_by_index)
        try: self.sup_model.itemChanged.disconnect()
        except Exception: pass
        self.sup_model.itemChanged.connect(self._on_sup_item_changed)
        self._load_suppliers_checklist()
        # layout
        form = QFormLayout()
        form.addRow("Tên *", self.ed_name)      # bắt buộc
        form.addRow("Mã", self.ed_code)         # không bắt buộc
        form.addRow("Người liên hệ", self.ed_contact)
        form.addRow("Điện thoại", self.ed_phone)
        form.addRow("Email", self.ed_email)
        form.addRow("Địa chỉ", self.ed_addr)
        form.addRow("Nhà cung cấp", self.lst_sup)
        btns = QHBoxLayout()
        self.btn_ok = QPushButton("Lưu"); self.btn_cancel = QPushButton("Hủy")
        self.btn_ok.clicked.connect(self._accept); self.btn_cancel.clicked.connect(self.reject)
        btns.addStretch(); btns.addWidget(self.btn_ok); btns.addWidget(self.btn_cancel)
        lay = QVBoxLayout(self); lay.addLayout(form); lay.addLayout(btns)

    def _load_suppliers_checklist(self):
        sup_rows = self.db.list_suppliers_min() or []
        checked_ids = set()
        if self.row.get("id"):
            try:
                checked_ids = set(self.db.factory_suppliers_get(int(self.row["id"])))
            except Exception:
                checked_ids = set()
        self.sup_model.clear()
        for r in sup_rows:
            sid = int(r["id"])
            base_label = f'{(r.get("supplier_code") or "").strip()} — {(r.get("supplier_name") or "").strip()}'
            it = QStandardItem(base_label)
            it.setCheckable(True)
            it.setCheckState(Qt.Checked if sid in checked_ids else Qt.Unchecked)
            it.setData(sid, Qt.UserRole)
            it.setData(base_label, Qt.UserRole + 1)  # lưu nhãn gốc
            it.setEditable(False)
            it.setSelectable(True)
            self.sup_model.appendRow(it)
        self._refresh_sup_visual_all()

    # ====== UI feedback rõ ràng: tick hiển thị, tô màu hàng được chọn ======
    def _decorate_item(self, it: QStandardItem):
        if not it: return
        base = it.data(Qt.UserRole + 1) or it.text()
        checked = (it.checkState() == Qt.Checked)
        # tiền tố dấu check rõ ràng
        it.setText(("✓ " if checked else "□ ") + base)
        # màu chữ và nền
        if checked:
            it.setForeground(QBrush(QColor("#0f766e")))       # đậm hơn
            it.setBackground(QBrush(QColor(16, 185, 129, 36))) # xanh nhạt
            f = it.font() if isinstance(it.font(), QFont) else QFont()
            f.setBold(True); it.setFont(f)
        else:
            it.setForeground(QBrush())    # reset
            it.setBackground(QBrush())    # reset
            f = it.font() if isinstance(it.font(), QFont) else QFont()
            f.setBold(False); it.setFont(f)

    def _refresh_sup_visual_all(self):
        for i in range(self.sup_model.rowCount()):
            self._decorate_item(self.sup_model.item(i))
        self.lst_sup.viewport().update()

    def _on_sup_item_changed(self, it: QStandardItem):
        # khi người dùng click vào ô nhỏ checkbox hoặc khi ta toggle bằng code
        self._decorate_item(it)

    def _toggle_by_index(self, idx: QModelIndex):
        if not idx.isValid(): return
        it = self.sup_model.itemFromIndex(idx)
        if not it or not it.isCheckable(): return
        it.setCheckState(Qt.Unchecked if it.checkState() == Qt.Checked else Qt.Checked)

    def _accept(self):
        if not self.ed_name.text().strip():
            QMessageBox.warning(self, "Thiếu dữ liệu", "Tên là bắt buộc")
            return
        self.accept()

    def data(self) -> dict:
        supplier_ids = []
        rows = self.sup_model.rowCount()
        for i in range(rows):
            it = self.sup_model.item(i)
            if it and it.isCheckable() and it.checkState() == Qt.Checked:
                supplier_ids.append(int(it.data(Qt.UserRole)))
        return dict(
            id=(self.row.get("id") if self.row else None),
            factory_code=self.ed_code.text().strip(),
            factory_name=self.ed_name.text().strip(),
            contact_person=self.ed_contact.text().strip(),
            phone=self.ed_phone.text().strip(),
            email=self.ed_email.text().strip(),
            address=self.ed_addr.text().strip(),
            supplier_ids=supplier_ids
        )

class FactoriesWidget(QWidget):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.db.ensure_factory_optional_cols()
        self._ui()
        self.reload()
        try: BUS.data_changed.connect(self._on_bus)
        except Exception: pass

    # --- helper sinh mã từ tên (GIỮ DẤU), UPPERCASE, "_" ---
    def _slug_factory_code(self, name: str, maxlen: int = 32) -> str:
        import re
        s = (name or "").strip().upper()
        s = re.sub(r"\s+", "_", s)
        s = re.sub(r"[^\w_]+", "", s, flags=re.UNICODE)
        s = re.sub(r"_+", "_", s).strip("_")
        return (s or "XUONG")[:maxlen]

    def _unique_factory_code(self, base_or_name: str) -> str:
        base = self._slug_factory_code(base_or_name)
        cand = base or "XUONG"
        # thử không hậu tố trước
        if not self.db.query("SELECT 1 FROM dbo.factories WHERE factory_code= ?", [cand]):
            return cand
        for i in range(1, 100):
            suf = f"_{i:02d}"
            cand = (base[: max(1, 32 - len(suf))]).rstrip("_") + suf
            if not self.db.query("SELECT 1 FROM dbo.factories WHERE factory_code= ?", [cand]):
                return cand
        import time
        return (base[:24] + "_" + str(int(time.time()))[-6:])

    def _ui(self):
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.ed_search = QLineEdit(); self.ed_search.setPlaceholderText("Tìm xưởng…")
        self.btn_add = QPushButton("+ Thêm xưởng")
        top.addWidget(self.ed_search, 1); top.addStretch(); top.addWidget(self.btn_add)
        lay.addLayout(top)

        self.tbl = QTableWidget(0, 8)
        self.tbl.setHorizontalHeaderLabels(["ID", "Mã", "Tên", "Người liên hệ", "Điện thoại", "Email", "Địa chỉ", "Nhà cung cấp"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        self._init_header_policy()
        lay.addWidget(self.tbl)

        self.btn_add.clicked.connect(self._add)
        self.ed_search.textChanged.connect(lambda _=None: self.reload())

        # menu chuột phải
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._menu)

    def _init_header_policy(self):
        hh = self.tbl.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)        # ID
        hh.setSectionResizeMode(1, QHeaderView.Interactive)  # Mã
        hh.setSectionResizeMode(2, QHeaderView.Interactive)  # Tên
        hh.setSectionResizeMode(3, QHeaderView.Interactive)  # Người liên hệ
        hh.setSectionResizeMode(4, QHeaderView.Interactive)  # Điện thoại
        hh.setSectionResizeMode(5, QHeaderView.Interactive)  # Email
        hh.setSectionResizeMode(6, QHeaderView.Interactive)  # Địa chỉ
        hh.setSectionResizeMode(7, QHeaderView.Interactive)  # Nhà cung cấp
        self.tbl.setColumnWidth(0, 60)
        self.tbl.setColumnWidth(1, 140)
        self.tbl.setColumnWidth(3, 160)  # liên hệ
        self.tbl.setColumnWidth(4, 90)   # Điện thoại ngắn hơn
        self.tbl.setColumnWidth(5, 180)  # Email ngắn hơn
        self.tbl.setColumnWidth(6, 160)  # Địa chỉ tối thiểu
        self.tbl.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        # Tự co hàng theo nội dung nhiều dòng
        vh = self.tbl.verticalHeader()
        vh.setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tbl.setWordWrap(True)
        # KHÔNG ép lại khi người dùng kéo cột; chỉ cân lại 2 cột (6,7) khi resize bảng
        QTimer.singleShot(0, self._rebalance_cols_addr_sup)

    def _rebalance_cols_addr_sup(self):
        """Giữ NGUYÊN width các cột khác. Chỉ chia phần còn lại cho Địa chỉ:Nhà cung cấp = 2:1.
        Không chạy khi người dùng kéo cột, chỉ chạy khi bảng resize/reload."""
        try:
            vpw = self.tbl.viewport().width()
            if vpw <= 0:
                return
            # tổng width cố định = các cột khác + Tên giữ nguyên
            fixed = (
                self.tbl.columnWidth(0) +  # ID
                self.tbl.columnWidth(1) +  # Mã
                self.tbl.columnWidth(2) +  # Tên (giữ nguyên người dùng kéo)
                self.tbl.columnWidth(3) +  # Người liên hệ
                self.tbl.columnWidth(4) +  # Điện thoại
                self.tbl.columnWidth(5)    # Email
            )
            avail = vpw - fixed
            addr_min, sup_min = 180, 140
            if avail <= addr_min + sup_min:
                # thiếu chỗ: đặt tối thiểu, phần dư thì để scrollbar, KHÔNG đụng cột khác
                self.tbl.setColumnWidth(6, addr_min)
                self.tbl.setColumnWidth(7, sup_min)
                return
            addr_w = int(avail * 2 / 3)
            sup_w  = avail - addr_w
            self.tbl.setColumnWidth(6, max(addr_min, addr_w))
            self.tbl.setColumnWidth(7, max(sup_min, sup_w))
        except Exception:
            pass

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._rebalance_cols_addr_sup)

    def _on_bus(self, entity, action, ids, fields):
        if entity in ("factories","suppliers"):  # đổi NCC cũng cần cập nhật tên hiển thị
            self.reload()

    def _row(self, r:int)->dict:
        return dict(
            id=int(self.tbl.item(r,0).data(Qt.UserRole)),
            factory_code=self.tbl.item(r,1).text(),
            factory_name=self.tbl.item(r,2).text(),
            supplier_id=self.tbl.item(r,0).data(Qt.UserRole+1)
        )

    def _selected_id(self) -> Optional[int]:
        r = self.tbl.currentRow()
        if r < 0: return None
        it = self.tbl.item(r, 0)
        try: return int(it.data(Qt.UserRole)) if it and it.data(Qt.UserRole) is not None else None
        except Exception: return None

    # --- SEARCH: VN accent aware / accent insensitive ---
    @staticmethod
    def _vn_normalize(text: str) -> str:
        import unicodedata
        if not text:
            return ""
        text = unicodedata.normalize("NFD", text)
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
        return text

    @staticmethod
    def _vn_has_accent(text: str) -> bool:
        import unicodedata
        if not text:
            return False
        norm = unicodedata.normalize("NFD", text)
        return any(unicodedata.category(ch) == "Mn" for ch in norm)

    def _filter_rows_vn(self, rows, kw: str):
        """Nếu kw không dấu -> tìm không dấu; nếu kw có dấu -> tìm đúng theo kw."""
        rows = list(rows or [])
        if not kw:
            return rows

        def row_text(row):
            if row is None:
                return ""
            try:
                if hasattr(row, "values"):
                    vals = [str(v or "") for v in row.values()]
                else:
                    vals = [str(v or "") for v in row]
            except Exception:
                vals = []
                for col in ("factory_code", "factory_name", "code", "name"):
                    try:
                        vals.append(str(row[col] or ""))
                    except Exception:
                        continue
            return " ".join(vals)

        if self._vn_has_accent(kw):
            key = kw.lower()
            return [r for r in rows if key in row_text(r).lower()]

        key = self._vn_normalize(kw).lower()
        return [
            r
            for r in rows
            if key in self._vn_normalize(row_text(r)).lower()
        ]

    def reload(self):
        vpos = self.tbl.verticalScrollBar().value() if self.tbl and self.tbl.verticalScrollBar() else 0
        kw = (self.ed_search.text() or "").strip()
        rows = self.db.list_factories_safe_with_suppliers("")
        rows = self._filter_rows_vn(rows, kw)
        self.tbl.setRowCount(0)
        for r in (rows or []):
            rr = self.tbl.rowCount(); self.tbl.insertRow(rr)
            vals = [
                r.get("id"), r.get("factory_code"), r.get("factory_name"),
                r.get("contact_person"), r.get("phone"), r.get("email"),
                r.get("address"), r.get("suppliers")
            ]
            for c, val in enumerate(vals):
                it = QTableWidgetItem("" if val is None else str(val))
                if c == 0:
                    it.setData(Qt.UserRole, r.get("id"))
                self.tbl.setItem(rr, c, it)
        QTimer.singleShot(0, lambda v=vpos: self.tbl.verticalScrollBar().setValue(v))
        QTimer.singleShot(0, self._rebalance_cols_addr_sup)

    def _add(self):
        # đảm bảo DB có cột/tables cần thiết
        try: self.db.ensure_factory_optional_cols()
        except Exception: pass
        dlg = FactoryDialog(self.db, None, self)
        if dlg.exec() == QDialog.Accepted:
            d = dlg.data()
            if not d["factory_name"]:
                QMessageBox.warning(self, "Thiếu dữ liệu", "Tên là bắt buộc"); return
            code = d.get("factory_code", "").strip()
            if not code:
                d["factory_code"] = self._unique_factory_code(d["factory_name"])
            new_id = self.db.factory_upsert(
                None, d["factory_code"], d["factory_name"],
                d.get("phone",""), d.get("email",""), d.get("address",""), d.get("contact_person","")
            )
            # assign suppliers only if insert returned a valid id
            try:
                sids = d.get("supplier_ids") or []
                if new_id is not None:
                    self.db.factory_suppliers_set(int(new_id), [int(x) for x in sids])
            except Exception:
                pass
            try: BUS.data_changed.emit("factories", "upsert", [], {"code": d["factory_code"]})
            except Exception: pass
            self.reload()

    def _edit(self):
        fid = self._selected_id()
        if not fid: return
        # safe column selection
        has_phone  = self.db.has_col("dbo.factories", "phone")
        has_email  = self.db.has_col("dbo.factories", "email")
        has_addr   = self.db.has_col("dbo.factories", "address")
        has_cp     = self.db.has_col("dbo.factories", "contact_person")
        sel = ["id", "factory_code", "factory_name"]
        if has_cp:   sel.append("contact_person")
        if has_phone:sel.append("phone")
        if has_email:sel.append("email")
        if has_addr: sel.append("address")
        rows = self.db.query(f"SELECT TOP 1 {', '.join(sel)} FROM dbo.factories WHERE id=?", [int(fid)])
        if not rows: return
        row = rows[0]
        dlg = FactoryDialog(self.db, row, self)
        if dlg.exec() == QDialog.Accepted:
            d = dlg.data()
            if not d["factory_name"]:
                QMessageBox.warning(self, "Thiếu dữ liệu", "Tên là bắt buộc"); return
            code = d.get("factory_code","" ).strip()
            if not code:
                d["factory_code"] = self._unique_factory_code(d["factory_name"])
            fid2 = self.db.factory_upsert(
                int(d["id"]), d["factory_code"], d["factory_name"],
                d.get("phone",""), d.get("email",""), d.get("address",""), d.get("contact_person","")
            )
            try:
                sids = d.get("supplier_ids") or []
                self.db.factory_suppliers_set(int(fid2 or d["id"]), [int(x) for x in sids])
            except Exception:
                pass
            try: BUS.data_changed.emit("factories", "upsert", [fid], {"code": d["factory_code"]})
            except Exception: pass
            self.reload()

    def _del(self):
        r = self.tbl.currentRow()
        if r < 0: return
        rid = int(self.tbl.item(r,0).data(Qt.UserRole))
        if QMessageBox.question(self,"Xóa","Xóa xưởng đã chọn?")==QMessageBox.Yes:
            try:
                self.db.factory_delete(rid)
                BUS.data_changed.emit("factories","delete",[rid],{})
                self.reload()
            except Exception as e:
                QMessageBox.critical(self,"Lỗi",str(e))

    def _menu(self, pos):
        v = self.tbl; idx = v.indexAt(pos)
        if not idx.isValid(): return
        try: v.selectRow(idx.row())
        except Exception: pass
        m = QMenu(v)
        a_edit = m.addAction("Sửa xưởng"); a_del = m.addAction("Xóa xưởng")
        act = m.exec(v.viewport().mapToGlobal(pos))
        if act == a_edit: self._edit()
        elif act == a_del: self._del()
