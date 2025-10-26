from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton, QTableWidget, QTableWidgetItem,
    QMessageBox, QInputDialog, QAbstractItemView, QLineEdit, QStyledItemDelegate, QDoubleSpinBox, QSplitter
)
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QDoubleValidator
from PySide6.QtCore import Qt, QStringListModel, QTimer
from db import DatabaseManager
from common import PREFS, BUS

HEADERS = ["Mã NVL","Tên NVL","Loại","Đơn vị","Định mức x1","% hao hụt","Vải chính"]

class MaterialDelegate(QStyledItemDelegate):
    def __init__(self, parent, codes: list[str]):
        super().__init__(parent)
        self.codes = codes
        self.model = QStringListModel(self.codes)

    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        cb.setEditable(True)
        cb.setInsertPolicy(QComboBox.NoInsert)
        cb.setMaxVisibleItems(20)
        # completer
        comp = cb.completer()
        comp.setModel(self.model)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        # items
        cb.addItems(self.codes)
        return cb

    def setEditorData(self, editor, index):
        val = (index.data() or "").strip()
        i = editor.findText(val)
        editor.setCurrentIndex(i if i >= 0 else 0)
        editor.lineEdit().selectAll()

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText().strip(), Qt.EditRole)

class DoubleSpinDelegate(QStyledItemDelegate):
    def __init__(self, minimum, maximum, step, decimals):
        super().__init__()
        self.minimum = minimum; self.maximum = maximum
        self.step = step; self.decimals = decimals
    def createEditor(self, parent, option, index):
        sp = QDoubleSpinBox(parent)
        sp.setRange(self.minimum, self.maximum)
        sp.setSingleStep(self.step)
        sp.setDecimals(self.decimals)
        sp.setAlignment(Qt.AlignRight)
        return sp
    def setEditorData(self, editor, index):
        try:
            editor.setValue(float(index.data() or 0))
        except Exception:
            editor.setValue(0.0)
    def setModelData(self, editor, model, index):
        model.setData(index, f"{editor.value():.{self.decimals}f}", Qt.EditRole)

class _DecimalDelegate(QStyledItemDelegate):
    def __init__(self, decimals: int, parent=None):
        super().__init__(parent)
        self.decimals = decimals
    def createEditor(self, parent, option, index):
        ed = QLineEdit(parent)
        v = QDoubleValidator(0.0, 10**9, self.decimals, ed)
        v.setNotation(QDoubleValidator.StandardNotation)
        ed.setValidator(v)
        ed.setAlignment(Qt.AlignRight)
        return ed
    def setEditorData(self, editor, index):
        editor.setText(str(index.data() or ""))
    def setModelData(self, editor, model, index):
        txt = editor.text().strip() or "0"
        model.setData(index, txt)

class _MaterialCodeDelegate(QStyledItemDelegate):
    def __init__(self, codes: list[str], parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QCompleter
        self.codes = codes
        self.comp = QCompleter(self.codes); self.comp.setCaseSensitivity(Qt.CaseInsensitive)
    def createEditor(self, parent, option, index):
        ed = QLineEdit(parent); ed.setPlaceholderText("Nhập mã NVL"); ed.setCompleter(self.comp)
        return ed

class BOMWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._materials = {}
        self._edit_mode = False
        self._edit_version = None
        self._ui(); self._load_products(); self._load_material_cache()
        PREFS.changed.connect(self._on_prefs_changed)

    def _ui(self):
        lay = QVBoxLayout(self)

        # thanh công cụ
        row = QHBoxLayout()
        row.addWidget(QLabel("Sản phẩm:"))
        self.cb = QComboBox(); self.cb.currentTextChanged.connect(self._on_pick_product)
        row.addWidget(self.cb, 1)
        self.spn_qty = QDoubleSpinBox(); self.spn_qty.setRange(0, 1_000_000_000); self.spn_qty.setDecimals(0)
        self.spn_qty.setValue(int(PREFS.get("demand_qty_default", default=100, typ=int)))
        self.spn_qty.valueChanged.connect(self._update_summary)
        row.addWidget(QLabel("SL sp:")); row.addWidget(self.spn_qty)

        self.spn_buf = QDoubleSpinBox(); self.spn_buf.setRange(0.0, 100.0); self.spn_buf.setDecimals(1)
        self.spn_buf.setSuffix(" %")
        self.spn_buf.setValue(float(PREFS.get("demand_buffer_pct", default=2.0)))
        self.spn_buf.valueChanged.connect(lambda v: (PREFS.set("demand_buffer_pct", v), self._update_summary()))
        row.addWidget(QLabel("Dư %:")); row.addWidget(self.spn_buf)
        
        self.lbl_ver = QLabel("BOM: –"); self.lbl_ver.setStyleSheet("color:#555;")
        row.addWidget(self.lbl_ver)

        btn_new = QPushButton("Thêm BOM mới"); btn_new.clicked.connect(self._start_new_bom)
        btn_copy = QPushButton("Sao chép từ sản phẩm…"); btn_copy.clicked.connect(self._copy_from_product)
        btn_add = QPushButton("Thêm dòng"); btn_add.clicked.connect(self._add_line)
        btn_del = QPushButton("Xóa dòng"); btn_del.clicked.connect(self._del_lines)
        btn_main = QPushButton("Đặt vải chính"); btn_main.clicked.connect(self._set_main_fabric)
        btn_save = QPushButton("Lưu BOM"); btn_save.clicked.connect(self._save_bom)
        row.addWidget(btn_new); row.addWidget(btn_copy); row.addStretch(1)
        row.addWidget(btn_add); row.addWidget(btn_del); row.addWidget(btn_main); row.addWidget(btn_save)
        lay.addLayout(row)

        # shortcuts
        QShortcut(QKeySequence("Ctrl+N"), self, self._start_new_bom)
        QShortcut(QKeySequence("Ctrl+S"), self, self._save_bom)
        QShortcut(QKeySequence("Delete"), self, self._del_lines)
        QShortcut(QKeySequence("Alt+M"), self, self._set_main_fabric)

        # bảng BOM
        self.tbl = QTableWidget(); self.tbl.setColumnCount(len(HEADERS))
        self.tbl.setHorizontalHeaderLabels(HEADERS)
        self.tbl.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tbl.itemChanged.connect(self._on_tbl_changed)

        # dữ liệu NVL cho combobox mã
        mats = self.db.list_materials()  # SELECT id, material_code, material_name ...
        codes = [m["material_code"] for m in mats]
        self.tbl.setItemDelegateForColumn(0, MaterialDelegate(self.tbl, codes))
        # spinbox cho định mức và % hao hụt
        self.tbl.setItemDelegateForColumn(4, DoubleSpinDelegate(0, 999999, 0.01, 4))
        self.tbl.setItemDelegateForColumn(5, DoubleSpinDelegate(0, 100, 0.1, 2))

        # gợi ý nhập
        self.tbl.setToolTip("Cột 'Mã NVL' bấm đúp để chọn từ danh mục. 'Định mức x1' và '% hao hụt' nhập bằng số.")
        
        # menu ngữ cảnh
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._ctx)

        # tổng hợp
        self.sum = QTableWidget(); self.sum.setColumnCount(4)
        self.sum.setHorizontalHeaderLabels(["Tên NVL","Đơn vị","Định mức x1","Nhu cầu (1000 sp)"])
        self._update_summary_header()
        
        # panel phải: tổng hợp nhu cầu
        self.tbl_summary = QWidget()
        sum_lay = QVBoxLayout(self.tbl_summary)
        sum_lay.addWidget(QLabel("Tổng hợp nhu cầu NVL"))
        sum_lay.addWidget(self.sum)

        # splitter dọc
        sp = QSplitter(Qt.Vertical, self)
        sp.setChildrenCollapsible(False)
        sp.setHandleWidth(6)
        sp.addWidget(self.tbl)   # trên: bảng BOM
        sp.addWidget(self.tbl_summary)  # dưới: Tổng hợp nhu cầu
        sp.setStretchFactor(0, 3)
        sp.setStretchFactor(1, 2)
        lay.addWidget(sp)
        
        # Đặt tỷ lệ splitter theo chiều cao
        QTimer.singleShot(0, lambda: sp.setSizes([int(self.height()*0.62), int(self.height()*0.38)]))

    def _ctx(self, pos):
        from PySide6.QtWidgets import QMenu, QInputDialog
        m=QMenu(self); act=m.addAction("Thêm dòng (nhập mã NVL)")
        a=m.exec(self.tbl.viewport().mapToGlobal(pos))
        if a==act:
            code,ok=QInputDialog.getText(self,"Nhập mã NVL","Mã:")
            if not ok or not code.strip(): return
            r=self.tbl.rowCount(); self.tbl.insertRow(r)
            self._set_row(r, code.strip(), "", "", "", 1.0000, 0.00, False)

    # ===== data loaders
    def _load_products(self):
        self.cb.clear()
        rows = self.db.query("SELECT product_code, product_name FROM dbo.products ORDER BY product_code")
        for r in rows:
            self.cb.addItem(f"{r['product_code']} - {r['product_name']}", r['product_code'])
        if self.cb.count() > 0:
            self.cb.setCurrentIndex(0); self._on_pick_product()

    def _load_material_cache(self):
        self._materials.clear(); codes=[]
        for m in self.db.list_materials():
            self._materials[m["material_code"]] = m; codes.append(m["material_code"])
        dlg = self.tbl.itemDelegateForColumn(0)
        if isinstance(dlg, MaterialDelegate):
            dlg.codes = codes; dlg.model = QStringListModel(codes)

    def _on_pick_product(self):
        code = self.cb.currentData()
        if not code: return
        self._edit_mode = False; self._edit_version = None
        self._load_bom(code)
        
        try:
            q = self.db.query("""
                SELECT TOP 1 w.planned_qty
                FROM dbo.work_orders w
                JOIN dbo.products p ON p.id = w.product_id
                WHERE p.product_code=?
                ORDER BY w.created_at DESC
            """, [code])
            if q and q[0].get("planned_qty") is not None:
                self.spn_qty.blockSignals(True)
                self.spn_qty.setValue(float(q[0]["planned_qty"]))
                self.spn_qty.blockSignals(False)
        except Exception:
            pass
        self._update_summary()

    def _load_bom(self, code: str):
        rows = self.db.product_bom(code)
        # version label
        try:
            ver = self.db.query("""SELECT b.version_no FROM dbo.product_boms b
                                   JOIN dbo.products p ON p.id=b.product_id
                                   WHERE p.product_code=? AND b.is_active=1""",[code])
            self.lbl_ver.setText(f"BOM: v{int(ver[0]['version_no'])} (active)" if ver else "BOM: chưa có")
        except Exception:
            self.lbl_ver.setText("BOM: –")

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
        def _item(text, editable=True, align_right=False):
            it = QTableWidgetItem(str(text))
            if align_right: it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if not editable: it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            return it
        self.tbl.setItem(i, 0, _item(m_code))
        self.tbl.setItem(i, 1, _item(m_name, editable=False))
        self.tbl.setItem(i, 2, _item(m_type, editable=False))
        self.tbl.setItem(i, 3, _item(unit, editable=False))
        self.tbl.setItem(i, 4, _item(f"{float(per_unit):.4f}", align_right=True))
        self.tbl.setItem(i, 5, _item(f"{float(wast_pct):.2f}", align_right=True))
        chk = QTableWidgetItem()
        chk.setFlags((chk.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
        chk.setCheckState(Qt.Checked if is_main else Qt.Unchecked)
        chk.setTextAlignment(Qt.AlignCenter)
        self.tbl.setItem(i, 6, chk)
        self._paint_row(i, is_main)

    def _paint_row(self, i, main):
        col = QColor("#e3f2fd") if main else QColor("white")
        for c in range(self.tbl.columnCount()):
            it = self.tbl.item(i, c)
            if it: it.setBackground(col)

    def _add_line(self):
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        self._set_row(r, "", "", "", "", 1.0000, 0.00, False)

    def _del_lines(self):
        sel = sorted({i.row() for i in self.tbl.selectedIndexes()}, reverse=True)
        for r in sel: self.tbl.removeRow(r)
        self._update_summary()

    def _set_main_fabric(self):
        if not self.tbl.currentItem(): return
        row = self.tbl.currentRow()
        for r in range(self.tbl.rowCount()):
            it = self.tbl.item(r, 6)
            if it: it.setCheckState(Qt.Unchecked)
            self._paint_row(r, False)
        it = self.tbl.item(row, 6)
        if it: it.setCheckState(Qt.Checked)
        self._paint_row(row, True)

    def _on_tbl_changed(self, it: QTableWidgetItem):
        if it.column() == 0:
            code = it.text().strip()
            m = self.db.material_by_code(code)
            if m:
                self.tbl.item(it.row(), 1).setText(m.get("material_name",""))
                self.tbl.item(it.row(), 2).setText(m.get("material_type",""))
                self.tbl.item(it.row(), 3).setText(m.get("unit",""))
        if it.column() == 6:
            if it.checkState() == Qt.Checked:
                for r in range(self.tbl.rowCount()):
                    if r == it.row(): continue
                    x = self.tbl.item(r, 6)
                    if x and x.checkState() == Qt.Checked:
                        x.setCheckState(Qt.Unchecked); self._paint_row(r, False)
                self._paint_row(it.row(), True)
            else:
                self._paint_row(it.row(), False)
        self._update_summary()

    # ===== actions
    def _start_new_bom(self):
        code = self.cb.currentData()
        if not code: return
        self._edit_mode = True
        self._edit_version = self.db.get_max_bom_version(code) + 1
        self.tbl.setRowCount(0); self._add_line()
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
                          it.get("material_code",""), it.get("material_name",""), it.get("material_type",""), it.get("unit",""),
                          float(it.get("per_unit_qty") or 0), float(it.get("wastage_pct") or 0.0),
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

        lines = []; main_count = 0; seen = set()
        try:
            for r in range(n):
                cell = self.tbl.item(r, 0)
                mat = cell.text().strip() if cell else ""
                if not mat: continue
                if mat in seen: raise ValueError(f"Trùng NVL '{mat}'")
                seen.add(mat)
                per = float((self.tbl.item(r, 4).text() if self.tbl.item(r,4) else "0") or "0")
                wast = float((self.tbl.item(r, 5).text() if self.tbl.item(r,5) else "0") or "0")
                main = (self.tbl.item(r, 6).checkState() == Qt.Checked) if self.tbl.item(r,6) else False
                main_count += 1 if main else 0
                lines.append({"material_code": mat, "per_unit_qty": per, "wastage_pct": wast, "is_main_fabric": main})
            if main_count != 1:
                raise ValueError("Phải chọn đúng 1 dòng vải chính")
        except Exception as e:
            QMessageBox.critical(self, "Dữ liệu không hợp lệ", str(e)); return

        try:
            self.db.bom_upsert(code, self._edit_version or 0, None, None, lines)
            QMessageBox.information(self, "Thành công", "Đã lưu BOM")
            try:
                pid = self.db.product_id_by_code(code)
                if pid is not None:
                    BUS.data_changed.emit("products", "bom_updated", [int(pid)], {})
            except Exception:
                pass
            self._load_bom(code)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _update_summary_header(self):
        sl = int(self.spn_qty.value()) if hasattr(self, "spn_qty") else 0
        buf = float(self.spn_buf.value()) if hasattr(self, "spn_buf") else 0.0
        self.sum.setHorizontalHeaderLabels(["Tên NVL","Đơn vị","Đ định mức x1", f"Nhu cầu (SL={sl}, dư {buf:.1f}%)"])

    def _update_summary(self):
        rows = []
        qty_sp = float(self.spn_qty.value()) if hasattr(self, "spn_qty") else 0.0
        buf_pct = float(self.spn_buf.value())/100.0 if hasattr(self, "spn_buf") else 0.0
        eff_qty = qty_sp * (1.0 + buf_pct)

        for r in range(self.tbl.rowCount()):
            try:
                code = (self.tbl.item(r, 0).text() or "").strip()
                if not code: continue
                per  = float(self.tbl.item(r, 4).text() or "0")
                wast = float(self.tbl.item(r, 5).text() or "0") / 100.0
                m = self.db.material_by_code(code)
                if not m: continue
                need = per * eff_qty * (1.0 + wast)
                rows.append([m.get("material_name",""), m.get("unit",""), per, round(need, 4)])
            except Exception:
                continue

        self.sum.blockSignals(True)
        self.sum.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, c in enumerate(r):
                self.sum.setItem(i, j, QTableWidgetItem(str(c)))
        self.sum.blockSignals(False)
        self.sum.resizeColumnsToContents()
        self._update_summary_header()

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
        # nhớ sản phẩm đang chọn
        cur_code = self.cb.currentData()

        # lấy danh sách sản phẩm mới nhất
        rows = self.db.query(
            "SELECT product_code, product_name FROM dbo.products ORDER BY product_code", []
        )
        new_codes = [r["product_code"] for r in rows]

        # nạp lại combobox sản phẩm
        self.cb.blockSignals(True)
        self.cb.clear()
        for r in rows:
            self.cb.addItem(f"{r['product_code']} - {r['product_name']}", r["product_code"])
        self.cb.blockSignals(False)

        # khôi phục lựa chọn nếu còn, nếu không thì chọn dòng đầu
        target = cur_code if cur_code in new_codes else (new_codes[0] if new_codes else None)
        if target:
            idx = self.cb.findData(target)
            if idx != -1:
                self.cb.setCurrentIndex(idx)
                self._load_bom(target)
        else:
            # không có sản phẩm -> xoá bảng
            self.tbl.setRowCount(0)
            self.sum.setRowCount(0)

        # vật tư có thể thay đổi sau import
        self._load_material_cache()
        self.apply_density()