from typing import Optional
from PySide6.QtCore import Qt, QSize, QDate, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout, QComboBox, QFileDialog, QMessageBox,
    QDoubleSpinBox, QInputDialog, QMenu, QHeaderView, QTabWidget, QTextEdit, QDateEdit, QStackedLayout,
    QListWidget, QListWidgetItem, QSpinBox
)
from PySide6.QtGui import QAction, QPixmap, QIcon
from db import DatabaseManager
from models import ProductInfo
from common import STATUSES, PREFS, BUS, STATUS_COLORS, scale_into_box
from mimetypes import guess_type

class NewCollectionDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tạo bộ sưu tập")
        form = QFormLayout(self)
        self.ed_code = QLineEdit(); self.ed_name = QLineEdit()
        self.ed_code.setPlaceholderText("Mã (viết hoa, không khoảng trắng)")
        self.ed_name.setPlaceholderText("Tên bộ sưu tập")
        form.addRow("Mã:", self.ed_code)
        form.addRow("Tên:", self.ed_name)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        form.addWidget(btns)
    def data(self):
        return (self.ed_code.text().strip().upper(), self.ed_name.text().strip())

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
        # NEW: NCC vải chính (gợi ý)
        self.cb_main_supplier = QComboBox(); self.cb_main_supplier.setEditable(True)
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
        form.addRow("NCC vải chính (gợi ý):", self.cb_main_supplier)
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
        self._reload_collections_and_select(None)
        # NEW: danh sách gợi ý sao chép + vật tư
        for p in self.db.list_products_basic():
            self.cb_clone.addItem(f"{p['product_code']} - {p['product_name']}", p['product_code'])
        for m in self.db.list_materials():
            self.cb_main_mat.addItem(f"{m['material_code']} - {m['material_name']}", m['material_code'])
        # NEW: NCC
        for s in self.db.list_suppliers():
            self.cb_main_supplier.addItem(f"{s['supplier_code']} — {s['supplier_name']}", s['supplier_code'])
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

    def _reload_collections_and_select(self, pick_id: int | None):
        self.cb_collection.blockSignals(True)
        self.cb_collection.clear()
        self.cb_collection.addItem("— Chưa chọn —", None)
        for c in self.db.get_collections():
            self.cb_collection.addItem(f"{c['code']} — {c['name']}", int(c["id"]))
        if pick_id is not None:
            for i in range(self.cb_collection.count()):
                if self.cb_collection.itemData(i) == pick_id:
                    self.cb_collection.setCurrentIndex(i); break
        self.cb_collection.blockSignals(False)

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
        dlg = NewCollectionDialog(self)
        if dlg.exec() != dlg.Accepted:
            return
        code, name = dlg.data()
        if not code or not name:
            QMessageBox.warning(self, "Thiếu dữ liệu", "Mã và Tên là bắt buộc."); return
        try:
            new_id = self.db.collection_create(code, name)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Tạo bộ sưu tập thất bại: {e}")
            return
        self._reload_collections_and_select(new_id)

    def _new_collection_old(self):
        # kept if referenced elsewhere
        code, ok = QInputDialog.getText(self, "Tạo bộ sưu tập", "Mã:")
        if not ok or not code.strip(): return
        name, ok2 = QInputDialog.getText(self, "Tạo bộ sưu tập", "Tên:")
        if not ok2 or not name.strip(): return
        try:
            self.db.collection_create(code.strip(), name.strip())
            self.cb_collection.clear(); self.cb_collection.addItem("-- Không có --", None)
            for c in self.db.get_collections():
                self.cb_collection.addItem(f"{c['code']} - {c['name']}", c['id'])
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Tạo bộ sưu tập thất bại: {e}")

    def _save(self):
        code = self.ed_code.text().strip().upper()
        name = self.ed_name.text().strip()
        sku  = self.ed_sku.text().strip() or None
        status = self.cb_status.currentData()
        coll_id = self.cb_collection.currentData()

        if not code or not name:
            QMessageBox.warning(self, "Thiếu dữ liệu", "Mã và Tên sản phẩm là bắt buộc."); return

        # NEW: chặn trùng mã
        if self.product_id is None:
            if self.db.product_exists(code):
                QMessageBox.critical(self, "Trùng mã", f"Mã sản phẩm '{code}' đã tồn tại. Hãy dùng mã khác."); return
        else:
            if self.db.product_code_used_by_other(code, int(self.product_id)):
                QMessageBox.critical(self, "Trùng mã", f"Mã '{code}' đã thuộc sản phẩm khác."); return

        # tạo/sửa sản phẩm
        try:
            self.db.upsert_product(code, name, sku, status)
        except Exception as e:
            QMessageBox.critical(self, "Lưu thất bại", str(e)); return

        # lấy id sản phẩm để thao tác bộ sưu tập và ảnh
        pid = self.product_id if self.product_id else self.db.product_id_by_code(code)

        # cập nhật bộ sưu tập: gán hoặc gỡ về NULL
        try:
            if coll_id:
                self.db.assign_products_to_collection(int(coll_id), [int(pid)])
            else:
                self.db.remove_products_from_collection([int(pid)])
        except Exception as e:
            QMessageBox.critical(self, "Lỗi bộ sưu tập", str(e)); return

        # ảnh: chỉ ghi khi có bytes
        try:
            if self.image_bytes and pid:
                self.db.insert_primary_image(int(pid), self.image_bytes, getattr(self, "image_mime", None))
        except Exception as e:
            QMessageBox.critical(self, "Lỗi ảnh", str(e)); return

        self.accept()

class ProductListWidget(QWidget):
    PROGRESS_COL = 9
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
        self.tbl.horizontalHeader().setStretchLastSection(False)
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._ctx_menu)
        lay.addWidget(self.tbl)
        self._apply_column_modes()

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
        self._apply_column_modes()
        self._reentrant = False

    def reload(self):
        self._load()

    def _apply_column_modes(self):
        hdr = self.tbl.horizontalHeader()
        for col in range(self.tbl.columnCount()):
            mode = QHeaderView.ResizeToContents
            if col in (1, 2, 3):  # code, name, sku
                mode = QHeaderView.Interactive
            if col == self.PROGRESS_COL:
                mode = QHeaderView.Stretch
            hdr.setSectionResizeMode(col, mode)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_column_modes()

    def _selected_product_id(self) -> Optional[int]:
        i = self.tbl.currentRow()
        if i < 0:
            return None
        code = self.tbl.item(i,1).text()
        row = self.db.query("SELECT id FROM dbo.products WHERE product_code=?", [code])
        return int(row[0]['id']) if row else None

    def _act_new(self):
        dlg = ProductDialog(self.db)
        if dlg.exec() == QDialog.Accepted:
            self._load()

    def _act_edit_inline(self, row: int):
        pid = self._row_id(row)
        if pid < 0:
            QMessageBox.information(self, "Chú ý", "Chọn 1 dòng để sửa")
            return
        dlg = ProductDialog(self.db, pid)
        if dlg.exec() == QDialog.Accepted:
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
        pid = int(self.tbl.item(row, 1).data(Qt.UserRole))  # ID lưu ở cột “Mã”
        col = item.column()
        field_map = {2: "product_name", 3: "sku"}  # khớp tiêu đề cột hiện có, tránh sửa code/status tại bảng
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
        m.exec(self.tbl.viewport().mapToGlobal(pos))


class ProductsManagementWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._ui()
        self.reload_filters()
        self.search()
        self.stack.currentChanged.connect(lambda _: self.reflow())

    def _ui(self):
        root = QVBoxLayout(self)
        # Filters
        f = QHBoxLayout()
        self.txt_kw = QLineEdit(); self.txt_kw.setPlaceholderText("Tìm mã / tên / SKU")
        self.cmb_status = QComboBox(); self.cmb_status.addItem("Tất cả", "")
        self.cmb_coll = QComboBox(); self.cmb_coll.addItem("Collection: Tất cả", "")
        self.cmb_sprint = QComboBox(); self.cmb_sprint.addItem("Sprint: Tất cả", "")
        self.sp_min = QSpinBox(); self.sp_min.setRange(0,100); self.sp_min.setPrefix("Tiến độ ≥ "); self.sp_min.setValue(0)
        self.sp_max = QSpinBox(); self.sp_max.setRange(0,100); self.sp_max.setPrefix(" ≤ "); self.sp_max.setValue(100)
        self.dt_from = QDateEdit(calendarPopup=True); self.dt_from.setDisplayFormat("yyyy-MM-dd")
        self.dt_to = QDateEdit(calendarPopup=True); self.dt_to.setDisplayFormat("yyyy-MM-dd")
        self.dt_from.setDate(QDate.currentDate().addMonths(-3)); self.dt_to.setDate(QDate.currentDate())
        self.btn_search = QPushButton("Lọc"); self.btn_reset = QPushButton("Xóa lọc")
        self.btn_export_xlsx = QPushButton("Export Excel"); self.btn_export_pdf = QPushButton("Export PDF")
        self.btn_import_xlsx = QPushButton("Import Excel"); self.btn_view_toggle = QPushButton("Grid/List")
        for w in [self.txt_kw, self.cmb_status, self.cmb_coll, self.cmb_sprint,
                  self.sp_min, self.sp_max, self.dt_from, self.dt_to,
                  self.btn_search, self.btn_reset, self.btn_view_toggle,
                  self.btn_export_xlsx, self.btn_export_pdf, self.btn_import_xlsx]:
            f.addWidget(w)
        root.addLayout(f)
        # Views
        self.stack = QStackedLayout()
        # Table
        self.tbl = QTableWidget(0, 11)
        self.tbl.setHorizontalHeaderLabels(["", "Mã", "Tên sản phẩm", "SKU", "Trạng thái", "%", "Collection", "Sprint", "Tạo", "Cập nhật", "Actions"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setIconSize(QSize(40,40))
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        # Grid
        self.grid = QListWidget(); self.grid.setViewMode(QListWidget.IconMode); self.grid.setIconSize(QSize(160,160))
        self.grid.setResizeMode(QListWidget.Adjust); self.grid.setMovement(QListWidget.Static); self.grid.setSpacing(12)
        self.stack.addWidget(self.tbl); self.stack.addWidget(self.grid)
        root.addLayout(self.stack)
        # events
        self.btn_search.clicked.connect(self.search)
        self.btn_reset.clicked.connect(self.reset_filters)
        self.btn_export_xlsx.clicked.connect(self.export_excel)
        self.btn_export_pdf.clicked.connect(self.export_pdf)
        self.btn_import_xlsx.clicked.connect(self.import_excel)
        self.btn_view_toggle.clicked.connect(self.toggle_view)

    def reload_filters(self):
        self.cmb_status.blockSignals(True)
        self.cmb_status.clear(); self.cmb_status.addItem("Tất cả","")
        for r in self.db.list_status():
            self.cmb_status.addItem(r["name"], r["code"])
        self.cmb_status.blockSignals(False)
        self.cmb_coll.blockSignals(True)
        self.cmb_coll.clear(); self.cmb_coll.addItem("Collection: Tất cả","")
        for r in self.db.list_collections():
            self.cmb_coll.addItem(f"{r['name']} ({r['code']})", r["id"])
        self.cmb_coll.blockSignals(False)
        self.cmb_sprint.blockSignals(True)
        self.cmb_sprint.clear(); self.cmb_sprint.addItem("Sprint: Tất cả","")
        for r in self.db.list_sprints():
            self.cmb_sprint.addItem(f"{r['name']} ({r['code']})", r["id"])
        self.cmb_sprint.blockSignals(False)

    def filters(self):
        kw = self.txt_kw.text().strip() or None
        st = self.cmb_status.currentData() or None
        coll = self.cmb_coll.currentData() or None
        spr = self.cmb_sprint.currentData() or None
        f = self.dt_from.date().toString("yyyy-MM-dd")
        t = self.dt_to.date().toString("yyyy-MM-dd")
        return dict(kw=kw, status=st, coll_id=coll, sprint_id=spr,
                    prog_min=self.sp_min.value(), prog_max=self.sp_max.value(),
                    created_from=f, created_to=t)

    def search(self):
        flt = self.filters()
        rows = self.db.search_products(**flt)
        self._fill_table(rows)
        self._fill_grid(rows)

    def reset_filters(self):
        self.txt_kw.clear(); self.cmb_status.setCurrentIndex(0)
        self.cmb_coll.setCurrentIndex(0); self.cmb_sprint.setCurrentIndex(0)
        self.sp_min.setValue(0); self.sp_max.setValue(100)
        self.dt_from.setDate(QDate.currentDate().addMonths(-3)); self.dt_to.setDate(QDate.currentDate())
        self.search()

    def _fill_table(self, rows):
        self.tbl.setRowCount(0)
        for r in rows:
            row = self.tbl.rowCount(); self.tbl.insertRow(row)
            it_thumb = QTableWidgetItem()
            # Prefer bytes from view
            thumb_row = self.db.query("SELECT TOP 1 thumb FROM dbo.v_product_primary_image WHERE product_id=?", [int(r["id"])])
            pm = QPixmap()
            if thumb_row and thumb_row[0].get("thumb"):
                pm.loadFromData(thumb_row[0]["thumb"])
            else:
                # Fallback to any path/url if available
                img_path = r.get("thumb") or self.db.product_primary_image(int(r["id"]))
                pm = scale_into_box(QPixmap(img_path or ""), QSize(40,40))
            it_thumb.setIcon(QIcon(scale_into_box(pm, QSize(40,40))))
            self.tbl.setItem(row, 0, it_thumb)
            it_code = QTableWidgetItem(str(r["product_code"])); it_code.setData(Qt.UserRole, int(r["id"]))
            self.tbl.setItem(row, 1, it_code)
            self.tbl.setItem(row, 2, QTableWidgetItem(r.get("product_name") or ""))
            self.tbl.setItem(row, 3, QTableWidgetItem(r.get("sku") or ""))
            st = r.get("status") or ""
            it_st = QTableWidgetItem(st)
            from PySide6.QtGui import QColor
            it_st.setBackground(QColor(STATUS_COLORS.get(st, "#cccccc")))
            self.tbl.setItem(row, 4, it_st)
            self.tbl.setItem(row, 5, QTableWidgetItem(str(int(r.get("progress") or 0))))
            self.tbl.setItem(row, 6, QTableWidgetItem(r.get("collection_name") or ""))
            self.tbl.setItem(row, 7, QTableWidgetItem(r.get("sprint_name") or ""))
            self.tbl.setItem(row, 8, QTableWidgetItem(str(r.get("created_at"))[:19] if r.get("created_at") else ""))
            self.tbl.setItem(row, 9, QTableWidgetItem(str(r.get("updated_at"))[:19] if r.get("updated_at") else ""))
            btn = QPushButton("⋯"); btn.setProperty("pid", int(r["id"]))
            btn.clicked.connect(self._row_menu)
            self.tbl.setCellWidget(row, 10, btn)
        self.tbl.resizeColumnsToContents(); self.tbl.setColumnWidth(0, 48); self.tbl.setColumnWidth(10, 80)
        QTimer.singleShot(0, self.reflow)

    def _fill_grid(self, rows):
        self.grid.clear()
        for r in rows:
            item = QListWidgetItem()
            # Prefer bytes from view
            thumb_row = self.db.query("SELECT TOP 1 thumb FROM dbo.v_product_primary_image WHERE product_id=?", [int(r["id"])])
            pm = QPixmap()
            if thumb_row and thumb_row[0].get("thumb"):
                pm.loadFromData(thumb_row[0]["thumb"])
            else:
                img_path = r.get("thumb") or self.db.product_primary_image(int(r["id"]))
                pm = scale_into_box(QPixmap(img_path or ""), QSize(160,160))
            item.setIcon(QIcon(scale_into_box(pm, QSize(160,160))))
            item.setText(f"{r['product_code']}\n{r.get('product_name','')}")
            item.setToolTip(f"SKU: {r.get('sku','')} | {r.get('status','')}")
            item.setData(Qt.UserRole, int(r["id"]))
            self.grid.addItem(item)
        QTimer.singleShot(0, self.reflow)

    def toggle_view(self):
        self.stack.setCurrentIndex(1 - self.stack.currentIndex())
        QTimer.singleShot(0, self.reflow)

    def _row_menu(self):
        btn = self.sender(); pid = btn.property("pid")
        m = QMenu(self)
        a_edit = m.addAction("Sửa"); a_del = m.addAction("Xóa"); a_view = m.addAction("Xem chi tiết")
        act = m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))
        if act == a_edit: self._edit_product(int(pid))
        elif act == a_del: self._delete_product(int(pid))
        elif act == a_view: self._view_product(int(pid))

    def _edit_product(self, pid: int):
        dlg = ProductFormDialog(self.db, pid=pid, parent=self)
        if dlg.exec() == dlg.Accepted:
            self.search()

    def _delete_product(self, pid: int):
        if QMessageBox.question(self, "Xóa", "Xóa sản phẩm này?") == QMessageBox.Yes:
            self.db.delete_product_by_id(pid); self.search()

    def _view_product(self, pid: int):
        ProductFormDialog(self.db, pid=pid, read_only=True, parent=self).exec()

    def export_excel(self):
        try:
            import pandas as pd
        except ImportError:
            QMessageBox.warning(self, "", "Cần pandas"); return
        path, _ = QFileDialog.getSaveFileName(self, "Lưu Excel", "", "Excel (*.xlsx)")
        if not path: return
        rows=[]
        for r in range(self.tbl.rowCount()):
            rows.append({
                "product_code": self.tbl.item(r,1).text(),
                "product_name": self.tbl.item(r,2).text(),
                "sku": self.tbl.item(r,3).text(),
                "status": self.tbl.item(r,4).text(),
                "progress": self.tbl.item(r,5).text(),
                "collection": self.tbl.item(r,6).text(),
                "sprint": self.tbl.item(r,7).text(),
                "created_at": self.tbl.item(r,8).text(),
                "updated_at": self.tbl.item(r,9).text(),
            })
        import pandas as pd
        pd.DataFrame(rows).to_excel(path, index=False)

    def export_pdf(self):
        from PySide6.QtPrintSupport import QPrinter
        from PySide6.QtGui import QPageLayout, QPageSize
        path, _ = QFileDialog.getSaveFileName(self, "Lưu PDF", "", "PDF (*.pdf)")
        if not path: return
        pr = QPrinter(QPrinter.HighResolution); pr.setOutputFormat(QPrinter.PdfFormat); pr.setOutputFileName(path)
        pr.setPageOrientation(QPageLayout.Landscape); pr.setPageSize(QPageSize(QPageSize.A4))
        self.tbl.render(pr)

    def import_excel(self):
        try:
            import pandas as pd
        except ImportError:
            QMessageBox.warning(self, "", "Cần pandas"); return
        path, _ = QFileDialog.getOpenFileName(self, "Chọn Excel", "", "Excel (*.xlsx *.xls)")
        if not path: return
        df = pd.read_excel(path)
        need = {"product_code","product_name","sku"}
        cols_lower = set(map(str.lower, df.columns))
        if not need.issubset(cols_lower):
            QMessageBox.warning(self, "", "Thiếu cột: product_code, product_name, sku"); return
        for _, r in df.iterrows():
            self.db.upsert_product(
                str(r.get("product_code","")).strip(),
                str(r.get("product_name","")).strip(),
                str(r.get("sku","")).strip(),
                str(r.get("status") or "") or None,
                None, None,
                int(r.get("progress")) if str(r.get("progress")) != "nan" else None
            )
        self.search()

    def reflow(self):
        # Table
        self.tbl.setIconSize(QSize(40, 40))
        row_h = 44
        self.tbl.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(self.tbl.rowCount()):
            self.tbl.setRowHeight(r, row_h)
        # Grid
        self.grid.setIconSize(QSize(160, 160))
        self.grid.setGridSize(QSize(180, 210))
        self.grid.doItemsLayout()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.reflow)


class ProductFormDialog(QDialog):
    def __init__(self, db: DatabaseManager, pid: int | None = None, read_only: bool = False, parent=None):
        super().__init__(parent); self.db=db; self.pid=pid; self.ro=read_only
        self.setWindowTitle("Sản phẩm"); self.resize(900, 640)
        self._ui(); self._load()

    def _ui(self):
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget(); lay.addWidget(self.tabs)
        # Tab 1
        w1 = QWidget(); f1 = QFormLayout(w1)
        self.ed_code = QLineEdit(); self.ed_name=QLineEdit(); self.ed_sku=QLineEdit()
        self.cmb_status = QComboBox(); [self.cmb_status.addItem(x["name"], x["code"]) for x in self.db.list_status()]
        self.cmb_coll = QComboBox(); self.cmb_coll.addItem("—", None); [self.cmb_coll.addItem(r["name"], r["id"]) for r in self.db.list_collections()]
        self.cmb_sprint = QComboBox(); self.cmb_sprint.addItem("—", None); [self.cmb_sprint.addItem(r["name"], r["id"]) for r in self.db.list_sprints()]
        f1.addRow("Mã", self.ed_code); f1.addRow("Tên", self.ed_name); f1.addRow("SKU", self.ed_sku)
        f1.addRow("Trạng thái", self.cmb_status); f1.addRow("Collection", self.cmb_coll); f1.addRow("Sprint", self.cmb_sprint)
        self.tabs.addTab(w1, "Cơ bản")
        # Tab 2: Hình ảnh
        w2 = QWidget(); v2 = QVBoxLayout(w2)
        self.lst_img = QListWidget(); self.lst_img.setViewMode(QListWidget.IconMode); self.lst_img.setIconSize(QSize(160,160))
        hb = QHBoxLayout(); self.btn_add_img=QPushButton("Thêm ảnh"); self.btn_del_img=QPushButton("Xóa"); self.btn_primary=QPushButton("Đặt ảnh chính")
        hb.addWidget(self.btn_add_img); hb.addWidget(self.btn_del_img); hb.addWidget(self.btn_primary)
        v2.addWidget(self.lst_img); v2.addLayout(hb)
        self.btn_add_img.clicked.connect(self._add_img); self.btn_del_img.clicked.connect(self._del_img); self.btn_primary.clicked.connect(self._primary_img)
        self.tabs.addTab(w2, "Hình ảnh")
        # Tab 3: BOM
        try:
            from bom import BOMWidget
            self.bom = BOMWidget(self.db, parent=self)
        except Exception:
            self.bom = QLabel("BOMWidget chưa khả dụng")
        self.tabs.addTab(self.bom, "BOM")
        # Tab 4: Lịch sử
        self.audit = QTextEdit(); self.audit.setReadOnly(True)
        self.tabs.addTab(self.audit, "Lịch sử")
        # buttons
        hb2 = QHBoxLayout(); self.btn_save = QPushButton("Lưu"); self.btn_close=QPushButton("Đóng")
        if self.ro: self.btn_save.setDisabled(True)
        hb2.addStretch(1); hb2.addWidget(self.btn_save); hb2.addWidget(self.btn_close)
        lay.addLayout(hb2)
        self.btn_close.clicked.connect(self.reject); self.btn_save.clicked.connect(self._save)

    def _load(self):
        if not self.pid: return
        r = self.db.query("SELECT * FROM dbo.products WHERE id=?", [int(self.pid)])[0]
        self.ed_code.setText(r.get("product_code") or ""); self.ed_name.setText(r.get("product_name") or ""); self.ed_sku.setText(r.get("sku") or "")
        ix = self.cmb_status.findData(r.get("status")); self.cmb_status.setCurrentIndex(max(0, ix))
        self._set_combo_by_value(self.cmb_coll, r.get("collection_id"))
        self._set_combo_by_value(self.cmb_sprint, r.get("sprint_id"))
        imgs = self.db.query("SELECT id,image_url,is_primary FROM dbo.product_images WHERE product_id=? ORDER BY is_primary DESC, id DESC", [int(self.pid)])
        self.lst_img.clear()
        for im in imgs:
            it = QListWidgetItem(QIcon(scale_into_box(QPixmap(im.get("image_url") or ""), QSize(160,160))), im.get("image_url") or "")
            it.setData(Qt.UserRole, int(im["id"]))
            if im.get("is_primary"): it.setText(f"★ {it.text()}")
            self.lst_img.addItem(it)
        try:
            aud = self.db.query("SELECT TOP 200 action, at, details FROM dbo.audit_log WHERE entity='products' AND entity_id=? ORDER BY at DESC", [int(self.pid)])
            self.audit.setPlainText("\n".join([f"{a['at']}: {a['action']} {a['details']}" for a in aud]))
        except Exception:
            self.audit.setPlainText("")

    def _set_combo_by_value(self, cmb: QComboBox, val):
        for i in range(cmb.count()):
            if cmb.itemData(i)==val:
                cmb.setCurrentIndex(i); return

    def _save(self):
        code = self.ed_code.text().strip(); name=self.ed_name.text().strip(); sku=self.ed_sku.text().strip()
        st = self.cmb_status.currentData(); coll=self.cmb_coll.currentData(); spr=self.cmb_sprint.currentData()
        self.db.upsert_product(code, name, sku, st, coll, spr, None)  # progress None
        if not self.pid:
            self.pid = self.db.query("SELECT TOP 1 id FROM dbo.products WHERE product_code=?", [code])[0]["id"]
        self.accept()

    def _add_img(self):
        if not self.pid:
            QMessageBox.warning(self,"","Lưu sản phẩm trước khi thêm ảnh"); return
        paths, _ = QFileDialog.getOpenFileNames(self, "Chọn ảnh", "", "Images (*.png *.jpg *.jpeg *.webp)")
        for p in paths:
            self.db.add_product_image(int(self.pid), p, 0)
        self._load()

    def _del_img(self):
        it = self.lst_img.currentItem()
        if not it: return
        self.db.delete_product_image(int(it.data(Qt.UserRole))); self._load()

    def _primary_img(self):
        it = self.lst_img.currentItem()
        if not it or not self.pid: return
        img_id = int(it.data(Qt.UserRole))
        self.db.execute("UPDATE dbo.product_images SET is_primary=CASE WHEN id=? THEN 1 ELSE 0 END WHERE product_id=?", [img_id, int(self.pid)])
        self._load()