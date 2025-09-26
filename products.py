from typing import Optional
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout, QComboBox, QFileDialog, QMessageBox,
    QDoubleSpinBox, QInputDialog, QMenu
)
from PySide6.QtGui import QAction, QPixmap
from db import DatabaseManager
from models import ProductInfo
from common import STATUSES, PREFS, BUS
from mimetypes import guess_type

class ProductDialog(QDialog):
    def __init__(self, db: DatabaseManager, product_id: Optional[int] = None):
        super().__init__()
        self.db = db
        self.product_id = product_id
        self.image_bytes: Optional[bytes] = None
        self.image_mime: Optional[str] = None
        self.setWindowTitle("Chỉnh sửa sản phẩm" if product_id else "Thêm sản phẩm")
        self.setMinimumWidth(520)
        self._ui(); self._load()

    def _ui(self):
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.ed_code = QLineEdit(); self.ed_name = QLineEdit(); self.ed_sku = QLineEdit()
        self.cb_status = QComboBox(); [self.cb_status.addItem(lbl, val) for val, lbl in STATUSES]
        self.cb_collection = QComboBox()
        # NEW: gợi ý từ sp khác
        self.cb_clone = QComboBox(); self.cb_clone.setEditable(True); self.cb_clone.setInsertPolicy(QComboBox.NoInsert)
        self.cb_clone.addItem("-- Không sao chép --", None)
        # NEW: vải chính nhanh
        self.cb_main_mat = QComboBox(); self.cb_main_mat.setEditable(True)
        self.sb_qty = QDoubleSpinBox(); self.sb_qty.setDecimals(3); self.sb_qty.setRange(0, 1_000); self.sb_qty.setValue(1.0)
        self.sb_wast = QDoubleSpinBox(); self.sb_wast.setDecimals(1); self.sb_wast.setRange(0, 100); self.sb_wast.setValue(3.0)
        row_mat = QHBoxLayout()
        row_mat.addWidget(self.cb_main_mat); row_mat.addWidget(QLabel("ĐM:")); row_mat.addWidget(self.sb_qty); row_mat.addWidget(QLabel("Hao hụt %:")); row_mat.addWidget(self.sb_wast)
        # NEW: nút tạo collection
        btn_new_coll = QPushButton("➕ Tạo bộ sưu tập"); btn_new_coll.clicked.connect(self._new_collection)
        form.addRow("Mã sản phẩm:", self.ed_code)
        form.addRow("Tên sản phẩm:", self.ed_name)
        form.addRow("SKU:", self.ed_sku)
        form.addRow("Trạng thái:", self.cb_status)
        form.addRow("Bộ sưu tập:", self.cb_collection)
        form.addRow("", btn_new_coll)
        form.addRow("Sao chép BOM từ:", self.cb_clone)
        container = QWidget(self)
        container.setLayout(row_mat)
        form.addRow("Vải chính (tùy chọn):", container)
        lay.addLayout(form)
        self.img = QLabel("Không có hình ảnh")
        self.img.setFixedSize(220,160)
        self.img.setAlignment(Qt.AlignCenter)
        self.img.setStyleSheet("border:1px solid #ddd;background:#f5f5f5")
        row = QHBoxLayout(); up = QPushButton("Chọn hình"); rm = QPushButton("Xoá hình"); up.clicked.connect(self._pick); rm.clicked.connect(self._rm)
        row.addWidget(up); row.addWidget(rm)
        lay.addWidget(self.img)
        lay.addLayout(row)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save); btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _load(self):
        # collections
        self.cb_collection.addItem("-- Không có --", None)
        for c in self.db.get_collections():
            self.cb_collection.addItem(f"{c['code']} - {c['name']}", c['id'])
        # NEW: danh sách gợi ý sao chép + vật tư
        for p in self.db.list_products_basic():
            self.cb_clone.addItem(f"{p['product_code']} - {p['product_name']}", p['product_code'])
        for m in self.db.list_materials():
            self.cb_main_mat.addItem(f"{m['material_code']} - {m['material_name']}", m['material_code'])
        if not self.product_id:
            # mặc định status = IDEATION
            for i in range(self.cb_status.count()):
                if self.cb_status.itemData(i) == 'IDEATION':
                    self.cb_status.setCurrentIndex(i); break
            return
        row = self.db.query("SELECT id, product_code, product_name, sku, status, collection_id FROM dbo.products WHERE id=?", [self.product_id])
        if not row:
            return
        r = row[0]
        self.ed_code.setText(r["product_code"]); self.ed_name.setText(r["product_name"]); self.ed_sku.setText(r.get("sku") or "")
        # status
        for i in range(self.cb_status.count()):
            if self.cb_status.itemData(i) == r["status"]:
                self.cb_status.setCurrentIndex(i); break
        # collection
        for i in range(self.cb_collection.count()):
            if self.cb_collection.itemData(i) == r.get("collection_id"):
                self.cb_collection.setCurrentIndex(i); break
        # image
        img = self.db.query(
            "SELECT TOP 1 mime, thumb FROM dbo.v_product_primary_image WHERE product_id=?",
            [self.product_id]
        )
        if img:
            b = img[0].get("thumb")
            if b:
                self.image_bytes = b
                self.image_mime = (img[0].get("mime") or "image/jpeg")
                px = QPixmap(); px.loadFromData(b); self.img.setPixmap(px.scaled(218,158, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _pick(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Chọn hình", filter="Images (*.png *.jpg *.jpeg)")
        if not fn:
            return
        with open(fn, "rb") as f:
            self.image_bytes = f.read()
        self.image_mime = guess_type(fn)[0] or "image/jpeg"
        px = QPixmap(); px.loadFromData(self.image_bytes)
        self.img.setPixmap(px.scaled(218,158, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _rm(self):
        self.image_bytes = None
        self.image_mime = None
        self.img.setText("Không có hình ảnh")

    def _new_collection(self):
        code, ok = QInputDialog.getText(self, "Tạo bộ sưu tập", "Mã:")
        if not ok or not code.strip(): return
        name, ok2 = QInputDialog.getText(self, "Tạo bộ sưu tập", "Tên:")
        if not ok2 or not name.strip(): return
        try:
            self.db.collection_create(code.strip(), name.strip())
            self.cb_collection.clear(); self.cb_collection.addItem("-- Không có --", None)
            for c in self.db.get_collections():
                self.cb_collection.addItem(f"{c['code']} - {c['name']}", c['id'])
            self.statusBar().showMessage("Đã thêm bộ sưu tập")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Tạo bộ sưu tập thất bại: {e}")

    def _save(self):
        code = self.ed_code.text().strip(); name = self.ed_name.text().strip(); sku = self.ed_sku.text().strip() or None
        status = self.cb_status.currentData(); coll_id = self.cb_collection.currentData()
        if not code or not name:
            QMessageBox.warning(self, "Thiếu dữ liệu", "Mã và tên sản phẩm bắt buộc")
            return
        try:
            # upsert cơ bản (status/sku/name)
            self.db.upsert_product(code, name, sku, status)
            # gán collection nếu có
            if coll_id:
                self.db.execute("UPDATE dbo.products SET collection_id=? WHERE product_code=?", [coll_id, code])
            # ảnh
            pid = self.db.query("SELECT id FROM dbo.products WHERE product_code=?", [code])
            if pid and self.image_bytes:
                self.db.insert_primary_image(int(pid[0]["id"]), self.image_bytes, self.image_mime)
            # 1) nếu chọn sao chép BOM từ sản phẩm khác
            clone_code = self.cb_clone.currentData()
            if clone_code:
                lines = self.db.active_bom_lines_of(clone_code)
                if lines:
                    self.db.bom_upsert(code, 1, f"Copy from {clone_code}", [
                        {
                            "material_code": r["material_code"],
                            "per_unit_qty": float(r["per_unit_qty"]),
                            "wastage_pct": float(r["wastage_pct"] or 0),
                            "is_main_fabric": bool(r["is_main_fabric"])
                        } for r in lines
                    ])
            # 2) nếu có chọn vải chính thủ công thì ghi BOM v1 (nếu đã copy BOM ở trên thì bỏ qua bước này)
            elif self.cb_main_mat.currentData():
                self.db.bom_upsert(code, 1, "BOM v1",
                    [{
                        "material_code": self.cb_main_mat.currentData(),
                        "per_unit_qty": float(self.sb_qty.value()),
                        "wastage_pct": float(self.sb_wast.value()),
                        "is_main_fabric": True
                    }]
                )
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Lưu thất bại: {e}")

class ProductListWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._ui(); self._load()
        PREFS.changed.connect(self._on_prefs_changed)
        self._reentrant = False
        self.tbl.itemChanged.connect(self._on_item_changed)

    def _ui(self):
        lay = QVBoxLayout(self)
        # tools
        tools = QHBoxLayout()
        tools.addWidget(QLabel("Tìm kiếm:"))
        self.ed = QLineEdit(); self.ed.setPlaceholderText("Mã hoặc tên sản phẩm")
        btn_find = QPushButton("Tìm"); btn_find.clicked.connect(self._load)
        btn_add  = QPushButton("Thêm sản phẩm mới"); btn_add.clicked.connect(self._act_new)
        tools.addWidget(self.ed); tools.addWidget(btn_find); tools.addStretch(1)
        tools.addWidget(btn_add)
        lay.addLayout(tools)
        # table
        self.tbl = QTableWidget(); self.tbl.setColumnCount(10)
        self.tbl.setHorizontalHeaderLabels(["Ảnh","Mã","Tên","SKU","Bộ sưu tập","Vải chính","Nhà CC vải","Kế hoạch SX","Xưởng","Tiến độ"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.verticalHeader().setDefaultSectionSize(72)
        self.tbl.setIconSize(QSize(64,64))
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._ctx_menu)
        lay.addWidget(self.tbl)

    def _rows(self):
        term = self.ed.text().strip()
        return self.db.search_products(term)

    def _load(self):
        self._reentrant = True
        rows = self._rows(); self.tbl.setRowCount(len(rows))
        for i, r in enumerate(rows):
            # image
            img = self.db.query("SELECT TOP 1 thumb FROM dbo.v_product_primary_image WHERE product_id=(SELECT id FROM dbo.products WHERE product_code=?)", [r['product_code']])
            lbl = QLabel(); lbl.setFixedSize(64,64); lbl.setAlignment(Qt.AlignCenter); lbl.setStyleSheet("border:1px solid #eee;background:#fafafa")
            if img and img[0].get('thumb'):
                px = QPixmap(); px.loadFromData(img[0]['thumb'])
                lbl.setPixmap(px.scaled(64,64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.tbl.setCellWidget(i,0,lbl)
            self.tbl.setRowHeight(i, 72)
            # text columns
            self.tbl.setItem(i,1,QTableWidgetItem(r['product_code']))
            it_code = self.tbl.item(i, 1)
            if it_code and r.get('id') is not None:
                it_code.setData(Qt.UserRole, int(r['id']))
            self.tbl.setItem(i,2,QTableWidgetItem(r['product_name']))
            self.tbl.setItem(i,3,QTableWidgetItem(r.get('sku') or ''))
            self.tbl.setItem(i,4,QTableWidgetItem(r.get('collection_code') or ''))
            self.tbl.setItem(i,5,QTableWidgetItem(r.get('main_fabric') or ''))
            self.tbl.setItem(i,6,QTableWidgetItem(r.get('fabric_supplier_name') or ''))
            self.tbl.setItem(i,7,QTableWidgetItem(str(r.get('planned_qty') or '')))
            self.tbl.setItem(i,8,QTableWidgetItem(r.get('factory_name') or ''))
            # progress
            from PySide6.QtWidgets import QProgressBar
            pb = QProgressBar(); pb.setValue(int(r.get('progress_pct') or 0))
            self.tbl.setCellWidget(i,9,pb)
        self.tbl.resizeColumnsToContents()
        self._reentrant = False

    def reload(self):
        self._load()

    def _selected_product_id(self) -> Optional[int]:
        i = self.tbl.currentRow()
        if i < 0:
            return None
        code = self.tbl.item(i,1).text()
        row = self.db.query("SELECT id FROM dbo.products WHERE product_code=?", [code])
        return int(row[0]['id']) if row else None

    def _act_new(self):
        dlg = ProductDialog(self.db)
        if dlg.exec_() == QDialog.Accepted:
            self._load()

    def _act_edit_inline(self, row: int):
        pid = self._row_id(row)
        if pid < 0:
            QMessageBox.information(self, "Chú ý", "Chọn 1 dòng để sửa")
            return
        dlg = ProductDialog(self.db, pid)
        if dlg.exec_() == QDialog.Accepted:
            self._load()

    def _act_delete(self, pid: int):
        if pid < 0:
            return
        if QMessageBox.question(self, "Xác nhận", "Xoá sản phẩm này?") != QMessageBox.Yes:
            return
        try:
            self.db.delete_product_by_id(pid)
            self._load()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Không thể xoá: {e}")

    def _on_prefs_changed(self, k, v):
        if k == "density":
            self.apply_density()

    def apply_density(self):
        dens = PREFS.get("density")
        row_h  = 72 if dens == "comfortable" else 56
        icon_s = 64 if dens == "comfortable" else 48
        self.tbl.verticalHeader().setDefaultSectionSize(row_h)
        self.tbl.setIconSize(QSize(icon_s, icon_s))
        for r in range(self.tbl.rowCount()):
            self.tbl.setRowHeight(r, row_h)

    def _on_item_changed(self, item):
        if self._reentrant:
            return
        row = item.row()
        pid = int(self.tbl.item(row, 0).data(Qt.UserRole))  # cột 0 lưu id trong UserRole
        col = item.column()
        field_map = {1: "product_name", 2: "sku", 3: "status", 4: "priority"}  # chỉnh theo bảng của bạn
        if col not in field_map:
            return
        field = field_map[col]
        val = item.text()
        try:
            self.db.update_product_field(pid, field, val)  # sẽ tự notify
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Cập nhật thất bại: {e}")
            self.reload()

    def _row_id(self, row: int) -> int:
        if row < 0:
            return -1
        it = self.tbl.item(row, 1)  # đọc từ cột “Mã”
        v = it.data(Qt.UserRole) if it else None
        return int(v) if v is not None else -1

    def _ctx_menu(self, pos):
        row = self.tbl.indexAt(pos).row()
        if row < 0: return
        m = QMenu(self)
        act_edit = QAction("Sửa", self)
        act_del  = QAction("Xóa", self)
        act_edit.triggered.connect(lambda: self._act_edit_inline(row))
        act_del.triggered.connect(lambda: self._act_delete(self._row_id(row)))
        m.addAction(act_edit); m.addAction(act_del)
        m.exec_(self.tbl.viewport().mapToGlobal(pos))