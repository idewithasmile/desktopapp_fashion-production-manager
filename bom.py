from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton, QTableWidget, QTableWidgetItem,
    QMessageBox, QInputDialog, QAbstractItemView
)
from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from db import DatabaseManager
from common import PREFS

HEADERS = ["Mã NVL","Tên NVL","Loại","Đơn vị","Định mức x1","% hao hụt","Vải chính"]

class BOMWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._materials = {}  # code -> row dict
        self._edit_mode = False
        self._edit_version = None
        self._ui(); self._load_products(); self._load_material_cache()
        PREFS.changed.connect(self._on_prefs_changed)

    def _ui(self):
        lay = QVBoxLayout(self)

        # thanh công cụ
        row = QHBoxLayout()
        row.addWidget(QLabel("Chọn sản phẩm:"))
        self.cb = QComboBox(); self.cb.currentTextChanged.connect(self._on_pick_product)
        row.addWidget(self.cb, 1)
        btn_new = QPushButton("Thêm BOM mới"); btn_new.clicked.connect(self._start_new_bom)
        btn_copy = QPushButton("Sao chép từ sản phẩm…"); btn_copy.clicked.connect(self._copy_from_product)
        btn_add = QPushButton("Thêm dòng"); btn_add.clicked.connect(self._add_line)
        btn_del = QPushButton("Xóa dòng"); btn_del.clicked.connect(self._del_lines)
        btn_main = QPushButton("Đặt vải chính"); btn_main.clicked.connect(self._set_main_fabric)
        btn_save = QPushButton("Lưu BOM"); btn_save.clicked.connect(self._save_bom)
        row.addWidget(btn_new); row.addWidget(btn_copy); row.addStretch(1)
        row.addWidget(btn_add); row.addWidget(btn_del); row.addWidget(btn_main); row.addWidget(btn_save)
        lay.addLayout(row)

        # bảng BOM
        self.tbl = QTableWidget(); self.tbl.setColumnCount(len(HEADERS))
        self.tbl.setHorizontalHeaderLabels(HEADERS)
        self.tbl.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tbl.itemChanged.connect(self._on_tbl_changed)
        lay.addWidget(self.tbl)
        # context menu for quick add by code
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._ctx)

        # tổng hợp
        lay.addWidget(QLabel("Tổng hợp nhu cầu NVL"))
        self.sum = QTableWidget(); self.sum.setColumnCount(4)
        self.sum.setHorizontalHeaderLabels(["Tên NVL","Đơn vị","Định mức x1","Nhu cầu (1000 sp)"])
        lay.addWidget(self.sum)

    def _ctx(self, pos):
        from PySide6.QtWidgets import QMenu, QInputDialog
        m=QMenu(self)
        act=m.addAction("Thêm dòng (nhập mã NVL)")
        a=m.exec(self.tbl.viewport().mapToGlobal(pos))
        if a==act:
            code,ok=QInputDialog.getText(self,"Nhập mã NVL","Mã:")
            if not ok or not code.strip(): return
            r=self.tbl.rowCount(); self.tbl.insertRow(r)
            self._set_row(r, code.strip(), "", "", "", 1.0, 0.0, False)

    # ===== data loaders

    def _load_products(self):
        self.cb.clear()
        rows = self.db.query("SELECT product_code, product_name FROM dbo.products ORDER BY product_code")
        for r in rows:
            self.cb.addItem(f"{r['product_code']} - {r['product_name']}", r['product_code'])
        if self.cb.count() > 0:
            self.cb.setCurrentIndex(0)
            self._on_pick_product()

    def _load_material_cache(self):
        self._materials.clear()
        for m in self.db.list_materials():
            self._materials[m["material_code"]] = m

    def _on_pick_product(self):
        code = self.cb.currentData()
        if not code: return
        self._edit_mode = False
        self._edit_version = None
        self._load_bom(code)

    def _load_bom(self, code: str):
        rows = self.db.product_bom(code)
        self.tbl.blockSignals(True)
        self.tbl.setRowCount(len(rows))
        for i, it in enumerate(rows):
            self._set_row(i,
                          it['material_code'], it['material_name'], it['material_type'], it['unit'],
                          float(it['per_unit_qty']), float(it['wastage_pct'] or 0.0),
                          bool(it['is_main_fabric']))
        self.tbl.blockSignals(False)
        self.tbl.resizeColumnsToContents()
        self._update_summary()
        self.apply_density()

    # ===== table helpers

    def _set_row(self, i, m_code, m_name, m_type, unit, per_unit, wast_pct, is_main):
        def _item(text, editable=True):
            it = QTableWidgetItem(text)
            if not editable:
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            return it

        self.tbl.setItem(i, 0, _item(m_code))
        self.tbl.setItem(i, 1, _item(m_name, editable=False))
        self.tbl.setItem(i, 2, _item(m_type, editable=False))
        self.tbl.setItem(i, 3, _item(unit, editable=False))
        self.tbl.setItem(i, 4, _item(f"{per_unit:.4f}"))
        self.tbl.setItem(i, 5, _item(f"{wast_pct:.2f}"))
        chk = QTableWidgetItem("✓" if is_main else "")
        chk.setTextAlignment(Qt.AlignCenter)
        self.tbl.setItem(i, 6, chk)
        # tô nền cho vải chính
        self._paint_row(i, is_main)

    def _paint_row(self, i, main):
        col = QColor("#e3f2fd") if main else QColor("white")
        for c in range(self.tbl.columnCount()):
            it = self.tbl.item(i, c)
            if it: it.setBackground(col)

    def _add_line(self):
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        self._set_row(r, "", "", "", "", 0.0, 0.0, False)

    def _del_lines(self):
        sel = sorted({i.row() for i in self.tbl.selectedIndexes()}, reverse=True)
        for r in sel:
            self.tbl.removeRow(r)
        self._update_summary()

    def _set_main_fabric(self):
        if not self.tbl.currentItem(): return
        row = self.tbl.currentRow()
        # reset all
        for r in range(self.tbl.rowCount()):
            self.tbl.item(r, 6).setText("")
            self._paint_row(r, False)
        # set current
        self.tbl.item(row, 6).setText("✓")
        self._paint_row(row, True)

    def _on_tbl_changed(self, it: QTableWidgetItem):
        if it.column() == 0:  # Mã NVL -> cập nhật tên/loại/đơn vị
            code = it.text().strip()
            m = self.db.material_by_code(code)
            if m:
                self.tbl.item(it.row(), 1).setText(m["material_name"])
                self.tbl.item(it.row(), 2).setText(m["material_type"])
                self.tbl.item(it.row(), 3).setText(m["unit"])
        self._update_summary()

    # ===== actions

    def _start_new_bom(self):
        code = self.cb.currentData()
        if not code: return
        self._edit_mode = True
        self._edit_version = self.db.get_max_bom_version(code) + 1
        self.tbl.setRowCount(0)
        self._add_line()
        QMessageBox.information(self, "BOM mới", f"Sẽ lưu dưới phiên bản v{self._edit_version}.")

    def _copy_from_product(self):
        cur_code = self.cb.currentData()
        items = [self.cb.itemText(i) for i in range(self.cb.count()) if self.cb.itemData(i) != cur_code]
        codes = [self.cb.itemData(i) for i in range(self.cb.count()) if self.cb.itemData(i) != cur_code]
        if not items:
            QMessageBox.information(self, "Thông báo", "Không có sản phẩm khác để sao chép."); return
        picked, ok = QInputDialog.getItem(self, "Sao chép BOM", "Chọn sản phẩm nguồn:", items, 0, False)
        if not ok: return
        src_code = codes[items.index(picked)]
        rows = self.db.active_bom_lines_of(src_code)
        if not rows:
            QMessageBox.information(self, "Thông báo", "Sản phẩm nguồn chưa có BOM."); return
        self._edit_mode = True
        self._edit_version = self.db.get_max_bom_version(cur_code) + 1
        self.tbl.blockSignals(True)
        self.tbl.setRowCount(len(rows))
        for i, it in enumerate(rows):
            self._set_row(i,
                          it["material_code"], it.get("material_name",""), it.get("material_type",""), it.get("unit",""),
                          float(it["per_unit_qty"]), float(it.get("wastage_pct") or 0.0),
                          bool(it.get("is_main_fabric")))
        self.tbl.blockSignals(False)
        self._update_summary()
        QMessageBox.information(self, "BOM mới", f"Đã sao chép. Sẽ lưu v{self._edit_version}.")

    def _save_bom(self):
        code = self.cb.currentData()
        if not code: return
        n = self.tbl.rowCount()
        if n == 0:
            QMessageBox.information(self, "Thông báo", "BOM trống."); return

        # gom dữ liệu
        lines = []
        main_count = 0
        seen = set()
        try:
            for r in range(n):
                mat = self.tbl.item(r, 0).text().strip()
                if not mat: continue
                if mat in seen: raise ValueError(f"Trùng NVL '{mat}'")
                seen.add(mat)
                per = float(self.tbl.item(r, 4).text() or "0")
                wast = float(self.tbl.item(r, 5).text() or "0")
                main = (self.tbl.item(r, 6).text().strip() == "✓")
                main_count += 1 if main else 0
                lines.append({
                    "material_code": mat,
                    "per_unit_qty": per,
                    "wastage_pct": wast,
                    "is_main_fabric": main,
                })
            if main_count != 1:
                raise ValueError("Phải chọn đúng 1 dòng vải chính")
        except Exception as e:
            QMessageBox.critical(self, "Dữ liệu không hợp lệ", str(e)); return

        try:
            self.db.bom_upsert(code, self._edit_version or 0, None, lines)
            QMessageBox.information(self, "Thành công", "Đã lưu BOM")
            self._load_bom(code)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _update_summary(self):
        rows = []
        for r in range(self.tbl.rowCount()):
            try:
                code = self.tbl.item(r, 0).text().strip()
                per = float(self.tbl.item(r, 4).text() or "0")
                wast = float(self.tbl.item(r, 5).text() or "0")
                if not code: continue
                m = self.db.material_by_code(code)
                if not m: continue
                rows.append([m.get("material_name",""), m.get("unit",""), per, per * 1000 * (1 + wast/100.0)])
            except Exception:
                continue
        self.sum.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, c in enumerate(r):
                self.sum.setItem(i, j, QTableWidgetItem(str(c)))
        self.sum.resizeColumnsToContents()

    def _on_prefs_changed(self, k, v):
        if k == "density":
            self.apply_density()

    def apply_density(self):
        dens = PREFS.get("density")
        row_h = 68 if dens == "comfortable" else 52
        self.tbl.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(self.tbl.rowCount()):
            self.tbl.setRowHeight(r, row_h)
        self.sum.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(self.sum.rowCount()):
            self.sum.setRowHeight(r, row_h)

    def reload(self):
        code = self.cb.currentData()
        if code: self._load_bom(code)