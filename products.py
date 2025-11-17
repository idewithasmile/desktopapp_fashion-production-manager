from typing import Optional, Any
from PySide6.QtCore import Qt, QSize, QDate, QTimer, QObject, QEvent, QIODevice
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout, QComboBox, QFileDialog, QMessageBox,
    QDoubleSpinBox, QInputDialog, QMenu, QHeaderView, QTabWidget, QTextEdit, QDateEdit, QStackedLayout,
    QListWidget, QListWidgetItem, QSpinBox, QFrame, QGroupBox, QToolButton, QStyle, QGridLayout, QSizePolicy, QAbstractScrollArea,
    QAbstractSpinBox, QCalendarWidget
)
from PySide6.QtGui import QAction, QPixmap, QIcon, QImageReader, QPalette, QFont, QColor, QImage
from PySide6.QtWidgets import QHeaderView
from PySide6.QtCore import QBuffer, QByteArray
from db import DatabaseManager
from models import ProductInfo
from common import STATUSES, PREFS, BUS, STATUS_COLORS as _STATUS_COLORS_BASE, scale_into_box, pm_from_blob_safe
from mimetypes import guess_type
import pyodbc
import pandas as pd
import io, unicodedata, os, math, re, tempfile
try:
    import xlsxwriter
except ImportError:
    xlsxwriter = None

# --- normalize & fuzzy ---
try:
    from rapidfuzz import process, fuzz
    RAPIDFUZZ_AVAILABLE = True
except ImportError:
    RAPIDFUZZ_AVAILABLE = False
    process = None
    fuzz = None

# Hằng số mặc định cho tiến độ
PROG_MIN_DEFAULT = 0
PROG_MAX_DEFAULT = 100

# Hằng số cho QDateEdit
NULL_DATE = QDate(2000, 1, 1)           # sentinel cho "không lọc"
RANGE_MIN = QDate.currentDate().addYears(-10)
RANGE_MAX = QDate.currentDate().addYears(10)

# Helper cho chọn hết khi focus/click
class _SelectAllFilter(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.FocusIn, QEvent.MouseButtonPress):
            le = obj if isinstance(obj, QLineEdit) else getattr(obj, "lineEdit", lambda: None)()
            if le:
                QTimer.singleShot(0, le.selectAll)  # đảm bảo chọn hết sau khi focus
        return False

class _CalTodayOnShow(QObject):
    def __init__(self, de: QDateEdit): super().__init__(); self.de = de
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show:
            # nếu đang ở trạng thái rỗng -> chỉ chuyển trang về tháng hiện tại, KHÔNG chọn ngày
            if self.de.date() == NULL_DATE:
                today = QDate.currentDate()
                obj.setCurrentPage(today.year(), today.month())
        return False

def _setup_fast_date(de: QDateEdit):
    de.setCalendarPopup(True)
    de.setDisplayFormat("yyyy-MM-dd")
    de.setDateRange(RANGE_MIN, RANGE_MAX)
    de.setMinimumDate(NULL_DATE)              # bắt buộc để dùng specialValueText
    de.setSpecialValueText("")                # min date hiển thị rỗng
    de.setDate(NULL_DATE)                     # mặc định = rỗng

    cal = QCalendarWidget()
    cal.setGridVisible(True)
    cal.setFirstDayOfWeek(Qt.Monday)
    cal.setMinimumDate(RANGE_MIN); cal.setMaximumDate(RANGE_MAX)
    de.setCalendarWidget(cal)
    # đảm bảo mở đúng tháng hiện tại khi rỗng
    filt = _CalTodayOnShow(de); cal.installEventFilter(filt)
    # giữ tham chiếu để filter không bị GC
    if not hasattr(de, "_cal_filter"): de._cal_filter = filt

# Item tiến độ để sort theo số, không dùng setSortRole
class ProgItem(QTableWidgetItem):
    def __init__(self, v: int | float | None):
        v = 0 if v is None else int(v)
        super().__init__(f"{v}%")
        self.setData(Qt.UserRole, v)
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    def __lt__(self, other):
        try:
            return int(self.data(Qt.UserRole) or 0) < int(other.data(Qt.UserRole) or 0)
        except Exception:
            return super().__lt__(other)

class ImageDropArea(QLabel):
    """Ô kéo-thả ảnh. Gọi callback on_files(list[str]) khi có file hợp lệ."""
    ALLOWED = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

    def __init__(self, on_files, parent=None):
        super().__init__(parent)
        self.on_files = on_files
        self.setAcceptDrops(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(120)
        self._base_style = (
            "border:2px dashed #999; border-radius:8px; padding:12px; color:#666;"
        )
        self.setStyleSheet(self._base_style)
        self.setText("Kéo & thả ảnh vào đây\nhoặc bấm để chọn")

    def _highlight(self, on: bool):
        self.setStyleSheet(self._base_style if not on else
                           "border:2px dashed #4caf50; border-radius:8px; padding:12px; color:#2e7d32;")

    def mousePressEvent(self, ev):
        paths, _ = QFileDialog.getOpenFileNames(self, "Chọn ảnh", "",
                    "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if paths:
            self.on_files(paths)

    def dragEnterEvent(self, ev):
        md = ev.mimeData()
        ok = False
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    if os.path.splitext(u.toLocalFile())[1].lower() in self.ALLOWED:
                        ok = True; break
        if not ok and md.hasImage():  # kéo từ app khác, không có URL file
            ok = True
        if ok:
            ev.acceptProposedAction(); self._highlight(True)
        else:
            ev.ignore()

    def dragLeaveEvent(self, ev):
        self._highlight(False)

    def dropEvent(self, ev):
        self._highlight(False)
        md = ev.mimeData()
        paths = []
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    p = u.toLocalFile()
                    if os.path.splitext(p)[1].lower() in self.ALLOWED:
                        paths.append(p)
        elif md.hasImage():
            # Lưu tạm ảnh dán/thả không có URL
            img = QImage(md.imageData())
            if not img.isNull():
                fd, tmp = tempfile.mkstemp(suffix=".png"); os.close(fd)
                img.save(tmp)
                paths.append(tmp)
        if paths:
            self.on_files(paths)

# dịch trạng thái giống Kanban
try:
    from kanban import STATUS_LABELS_VI as _KANBAN_STATUS_VI  # nếu có
except Exception:
    _KANBAN_STATUS_VI = {}

_STATUS_VI_FALLBACK = {
    "IDEA":"Ý tưởng","DESIGN":"Thiết kế","PATTERN":"Ra rập","SAMPLE":"May mẫu",
    "APPROVED":"Duyệt mẫu","CUTTING":"Cắt","SEWING":"May","FINISHING":"Hoàn thiện",
    "PACKING":"Đóng gói","DONE":"Hoàn tất","CANCELLED":"Hủy"
}
def _status_vi(s: str) -> str:
    return _KANBAN_STATUS_VI.get(str(s), _STATUS_VI_FALLBACK.get(str(s), str(s)))

# Mã trạng thái chuẩn theo DB -> Nhãn tiếng Việt (chuẩn 10 giá trị)
STATUS_VI = {
    "REJECTED":           "Không được duyệt",
    "IDEATION":           "Ý tưởng",
    "APPROVED":           "Được duyệt",
    "PATTERN_MAKING":     "Đang lên rập",
    "SAMPLE_SEWING":      "Đang may mẫu",
    "COUNTER_SAMPLE":     "May mẫu đối",
    "WAITING_PRODUCTION": "Chờ sản xuất",
    "MANUFACTURING":      "Đang sản xuất",
    "ON_SALE":            "Đang kinh doanh",
    "DISCONTINUED":       "Ngưng kinh doanh",
}
STATUS_VI_TO_CODE = {v: k for k, v in STATUS_VI.items()}

# Map trạng thái tiếng Việt -> mã chuẩn
import unicodedata as _ud

def _fold_accents(s: str) -> str:
    return _ud.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").strip().lower()

_VI_TO_CODE_FOLDED = { _fold_accents(v): k for k, v in STATUS_VI.items() }

# Bổ sung đồng nghĩa hay gặp
_VI_TO_CODE_FOLDED.update({
    "y tuong": "IDEATION",
    "khong duoc duyet": "REJECTED",
    "duoc duyet": "APPROVED",
    "duyet mau": "APPROVED",
    "dang len rap": "PATTERN_MAKING",
    "len rap": "PATTERN_MAKING",
    "dang may mau": "SAMPLE_SEWING",
    "may mau": "SAMPLE_SEWING",
    "may mau doi": "COUNTER_SAMPLE",
    "cho san xuat": "WAITING_PRODUCTION",
    "dang san xuat": "MANUFACTURING",
    "dang kinh doanh": "ON_SALE",
    "ngung kinh doanh": "DISCONTINUED",
})

def _normalize_status_input(v: str, allowed: set[str]) -> str | None:
    if not v:
        return None
    s = str(v).strip()
    code = s.upper().replace(" ", "_")
    if code in allowed:
        return code
    code = _VI_TO_CODE_FOLDED.get(_fold_accents(s))
    return code if code in allowed else None

# màu theo MÃ (giữ màu cũ nếu đã có, chỉ chắc khóa là mã chuẩn)
STATUS_COLORS = {
    "REJECTED":"#e57373","IDEATION":"#90caf9","APPROVED":"#64b5f6",
    "PATTERN_MAKING":"#ffb74d","SAMPLE_SEWING":"#ffd54f","COUNTER_SAMPLE":"#ffe082",
    "WAITING_PRODUCTION":"#a1887f","MANUFACTURING":"#81c784",
    "ON_SALE":"#4db6ac","DISCONTINUED":"#b0bec5",
}
# fallback to previous colors if missing any keys
for _k, _v in _STATUS_COLORS_BASE.items():
    STATUS_COLORS.setdefault(_k, _v)

VI_TO_CODE = {v: k for k, v in STATUS_VI.items()}

def normalize_status(v: str) -> tuple[str, str]:
    """Trả về (code, label_vi). Chấp nhận cả mã EN, nhãn VI, hoặc biến thể."""
    s = (v or "").strip()
    if s in STATUS_VI:
        return s, STATUS_VI[s]
    if s in VI_TO_CODE:
        c = VI_TO_CODE[s]; return c, STATUS_VI[c]
    k = s.upper().replace(" ", "_")
    if k in STATUS_VI:
        return k, STATUS_VI[k]
    return s, s

# Code generation helpers
import re

def normalize_code(name: str, default="X"):
    s = (name or "").upper()
    s = re.sub(r"[^\w]+", "_", s, flags=re.ASCII)  # chỉ A-Z0-9_
    s = re.sub(r"_+", "_", s).strip("_")
    s = re.sub(r"\d+$", "", s).strip("_")          # bỏ số ở cuối tên
    return s or default

def unique_code(db, table: str, col: str, base: str, maxlen=64, batch_seen: set[str] | None=None) -> str:
    base = base[:maxlen]
    def exists(code: str) -> bool:
        if batch_seen and code.upper() in batch_seen: return True
        return bool(db.query(f"SELECT 1 FROM {table} WHERE UPPER({col})=UPPER(?)", [code]))
    if not exists(base): return base
    n = 1
    while True:
        suf = f"_{n:02d}"
        code = (base[:maxlen-len(suf)]).rstrip("_") + suf
        if not exists(code): return code
        n += 1

# Safe image loader to avoid libpng spam when blobs are corrupt
def pm_from_blob_safe(blob) -> QPixmap:  # override imported name locally
    if not blob:
        return QPixmap()
    try:
        ba = QByteArray(bytes(blob))
        buf = QBuffer(); buf.setData(ba); buf.open(QBuffer.ReadOnly)
        rdr = QImageReader(buf)
        img = rdr.read()
        if img.isNull():
            return QPixmap()
        return QPixmap.fromImage(img)
    except Exception:
        return QPixmap()

def _pm_from_blob(blob) -> QPixmap:
    return pm_from_blob_safe(blob)

# Helper ép ô Excel về chuỗi an toàn (dùng chung)
def _cell_str(v: Any) -> str:
    try:
        if pd.isna(v):
            return ""
    except Exception:
        pass
    if v is None:
        return ""
    if isinstance(v, float):
        try:
            # Treat NaN/Inf as empty
            if math.isnan(v) or math.isinf(v):
                return ""
        except Exception:
            pass
        return str(int(v)) if v.is_integer() else str(v)
    return str(v).strip()

def _xlsx_number_or_none(v: Any):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except Exception:
        return None

def _int_or_none(v):
    s = _cell_str(v)
    if not s:
        return None
    try:
        return int(float(s))
    except Exception:
        return None

def _is_na(v):
    try:
        import pandas as pd
        return pd.isna(v)
    except Exception:
        return v is None

def canon(s: str) -> str:
    s = "" if _is_na(s) else str(s).strip()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    s = re.sub(r"[\W_]+", " ", s)           # bỏ ký tự lạ
    return " ".join(s.split())               # gộp khoảng trắng

class FuzzyIndex:
    def __init__(self, records, key_fn, id_fn):
        # records: list[dict] từ DB
        self._by_id = {}
        self._choices = []   # [(canon_name, id, raw_name)]
        for r in records:
            rid = id_fn(r); nm = key_fn(r)
            if not rid or not nm: continue
            can = canon(nm)
            self._by_id[rid] = r
            self._choices.append((can, rid, nm))

    def match(self, q: str, *, min_score: int = 90):
        if not RAPIDFUZZ_AVAILABLE:
            return None
        qcan = canon(q)
        if not qcan: return None
        # tìm best bằng RapidFuzz process.extractOne
        # scorer dùng token_set_ratio để chịu đổi trật tự từ.
        cand = process.extractOne(
            qcan,
            [c[0] for c in self._choices],
            scorer=fuzz.token_set_ratio
        )
        if not cand: return None
        score = cand[1]; idx = cand[2]
        if score < min_score: return None
        can, rid, raw = self._choices[idx]
        return {"id": rid, "name": raw, "score": score}

def _norm_header(s: str) -> str:
    import unicodedata
    s = (s or "").strip().lower()
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.split())

_EXPECT = {
    "anh": "Ảnh", "ma": "Mã", "ten": "Tên", "sku": "SKU",
    "trang thai": "Trạng thái", "tien do": "Tiến độ",
    "bo suu tap": "Bộ sưu tập", "sprint": "Sprint",
    "vai chinh": "Vải chính", "nha cc vai": "Nhà CC vải",
    "ke hoach sx": "Kế hoạch SX", "xuong": "Xưởng",
    "ton kho": "Tồn kho", "tao luc": "Tạo lúc", "cap nhat": "Cập nhật",
}

def _read_excel_frame(path: str):
    import pandas as pd  # type: ignore
    df = pd.read_excel(path, dtype=object)
    cmap = {_norm_header(c): c for c in df.columns}
    for k in ["ma", "ten"]:
        if k not in cmap:
            raise ValueError(f"Thiếu cột: '{_EXPECT.get(k, k)}'")
    return df, cmap

def _slug_code(s: str, maxlen: int = 40) -> str | None:
    s = _cell_str(s)
    if not s: return None
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.upper().replace(" ", "_")
    s = "".join(ch for ch in s if ch.isalnum() or ch == "_")
    s = s[:maxlen]
    return s or None

def _table_cols(db, full_name: str) -> set[str]:
    try:
        rows = db.query("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?)", [full_name])
        return {str(r["name"]).lower() for r in rows}
    except Exception:
        return set()

def _safe_code(self, base: str, table: str, col_code: str="code", maxlen: int=32) -> str:
    base = "".join(ch for ch in (base or "").upper().replace(" ", "_") if ch.isalnum() or ch == "_") or "X"
    base = base[:maxlen]
    code = base; i = 1
    while self._first(f"SELECT 1 FROM {table} WHERE {col_code}=?", [code]):
        suf = f"_{i}"
        code = (base[:maxlen-len(suf)] + suf); i += 1
    return code

def _insert_and_get_id(self, sql: str, params):
    # dùng OUTPUT inserted.id để lấy id ngay.
    row = self._first(sql, params)
    return int(row["id"]) if row and row.get("id") is not None else None

def get_or_create_collection(self, name: str) -> int | None:
    nm = canon(name)
    if not nm: return None
    rows = self.db.query("SELECT id, name FROM dbo.collections", [])
    fx = FuzzyIndex(rows, key_fn=lambda r: r["name"], id_fn=lambda r: int(r["id"]))
    m = fx.match(name, min_score=93)  # gần như trùng
    if m: return int(m["id"])
    code = self._safe_code(name, "dbo.collections", "code")
    return self._insert_and_get_id(
        "INSERT INTO dbo.collections(code,name) OUTPUT inserted.id AS id VALUES(?,?)",
        [code, name])

    def get_or_create_supplier(self, name: str) -> int | None:
        if not name: return None
        # tìm trùng theo tên
        rows = self.db.query("SELECT id, supplier_name FROM dbo.suppliers", [])
        for r in rows:
            if (r["supplier_name"] or "").strip().lower() == name.strip().lower():
                return int(r["id"])
        # sinh mã chuẩn, chỉ thêm _01 nếu trùng
        base = _normalize_code_from_name(name)
        code = _unique_code(self.db, "dbo.suppliers", "supplier_code", base, 64)
        row = self.db.query("INSERT INTO dbo.suppliers(supplier_code, supplier_name) OUTPUT inserted.id AS id VALUES(?,?)", [code, name])
        return int(row[0]["id"]) if row else None
def get_or_create_material(self, name_or_code: str, supplier_name: str|None=None) -> str | None:
    s = (name_or_code or "").strip()
    if not s: return None
    # ưu tiên trùng code
    r = self._first("SELECT material_code FROM dbo.materials WHERE material_code=?", [s])
    if r: return r["material_code"]
    # fuzzy theo tên
    rows = self.db.query("SELECT material_code, material_name FROM dbo.materials", [])
    fx = FuzzyIndex(rows, key_fn=lambda r: r["material_name"], id_fn=lambda r: r["material_code"])
    m = fx.match(s, min_score=90)
    if m: return m["id"]
    # tạo mới
    sup_id = self.get_or_create_supplier(supplier_name) if supplier_name else None
    mcode = self._safe_code(s, "dbo.materials", "material_code")
    if sup_id and self._col_exists("dbo.materials", "supplier_id"):
        self.db.execute("INSERT INTO dbo.materials(material_code, material_name, supplier_id) VALUES(?,?,?)",
                        [mcode, s, int(sup_id)])
    else:
        self.db.execute("INSERT INTO dbo.materials(material_code, material_name) VALUES(?,?)",
                        [mcode, s])
    return mcode

def get_or_create_factory(self, name: str) -> int | None:
    if not name: return None
    # Remove asterisk from factory name
    name = name.replace('*', '').strip()
    
    # First try exact match
    name_col = "factory_name" 
    code_col = "factory_code"
    rows = self.db.query(f"SELECT id, {name_col} AS nm FROM dbo.factories", [])
    fx = FuzzyIndex(rows, key_fn=lambda r: r["nm"], id_fn=lambda r: int(r["id"]))
    m = fx.match(name, min_score=90)
    if m: return int(m["id"])
    
    # Create new factory with cleaned name/code
    code = self._safe_code(name, "dbo.factories", code_col, maxlen=64)
    row = self.db.query(f"INSERT INTO dbo.factories({code_col},{name_col}) OUTPUT inserted.id AS id VALUES(?,?)", [code, name])
    return int(row[0]["id"]) if row else None

class ProductUpdateConfirmDialog(QDialog):
    """Xác nhận cập nhật khi trùng mã: bảng 3 cột dọc (thuộc tính, cũ, mới)."""
    def __init__(self, code: str, old: dict, new: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Xác nhận cập nhật: {code}")
        self.apply = False
        self.apply_all = False

        labels = {
            "product_name": "Tên sản phẩm",
            "sku": "SKU",
            "status": "Trạng thái",
        }
        lay = QGridLayout(self)
        hdr = QFont(); hdr.setBold(True)
        for j, txt in enumerate(("Thuộc tính", "Cũ", "Mới")):
            w = QLabel(txt); w.setFont(hdr); lay.addWidget(w, 0, j)

        row = 1
        for k in ("product_name", "sku", "status"):
            l_attr = QLabel(labels[k]); l_old = QLabel(str(old.get(k, "") or ""))
            new_val = str(new.get(k, "") or "")
            l_new = QLabel(new_val)
            # tô đỏ khi khác giá trị cũ và new có dữ liệu
            if new_val and (new_val.strip() != (old.get(k) or "").strip()):
                l_new.setStyleSheet("color:#d32f2f; font-weight:600;")
            lay.addWidget(l_attr, row, 0)
            lay.addWidget(l_old,  row, 1)
            lay.addWidget(l_new,  row, 2)
            row += 1

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_all = bb.addButton("Cập nhật tất cả", QDialogButtonBox.ActionRole)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        btn_all.clicked.connect(self._ok_all)
        lay.addWidget(bb, row, 0, 1, 3)

    def _ok(self):
        self.apply = True
        self.accept()

    def _ok_all(self):
        self.apply = True
        self.apply_all = True
        self.accept()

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
        
        # Xưởng
        self.cb_factory = QComboBox()
        self.cb_factory.addItem("— Chưa chọn —", None)
        try:
            for r in self.db.list_factories_min():
                self.cb_factory.addItem(r["nm"], int(r["id"]))
        except Exception:
            pass  # không làm vỡ dialog nếu DB chưa có dữ liệu
        row_fac = QHBoxLayout(); row_fac.addWidget(self.cb_factory, 1)
        btn_fac = QPushButton("➕ Xưởng"); btn_fac.clicked.connect(self._new_factory)  # hàm _new_factory bạn đã có
        row_fac.addWidget(btn_fac)
        w_fac = QWidget(); w_fac.setLayout(row_fac)
        form.addRow("Xưởng:", w_fac)
        form.addRow("Sao chép BOM từ:", self.cb_clone)
        container = QWidget(self)
        container.setLayout(row_mat)
        form.addRow("Vải chính (tùy chọn):", container)
        # NCC vải chính với nút ➕ NCC
        row_sup = QHBoxLayout(); row_sup.addWidget(self.cb_main_supplier, 1)
        btn_sup = QPushButton("➕ NCC"); btn_sup.clicked.connect(self._new_supplier)  # viết như _new_factory nhưng dùng suppliers
        row_sup.addWidget(btn_sup)
        w_sup = QWidget(); w_sup.setLayout(row_sup)
        form.addRow("NCC vải:", w_sup)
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
            self.cb_main_supplier.addItem(f"{s['supplier_code']} — {s['supplier_name']}", int(s['id']))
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
                px = pm_from_blob_safe(b)
                self.img.setPixmap(px.scaled(218,158, Qt.KeepAspectRatio, Qt.SmoothTransformation))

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
        px = pm_from_blob_safe(self.image_bytes)
        self.img.setPixmap(px.scaled(218,158, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _rm(self):
        self.image_bytes = None
        self.image_mime = None
        self.img.setText("Không có hình ảnh")

    def _new_collection(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Tạo bộ sưu tập", "Tên bộ sưu tập:")
        if not ok or not name.strip(): return
        try:
            code = self._unique_collection_code(name)
            new_id = self.db.collection_create(code, name.strip())
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Tạo bộ sưu tập thất bại: {e}"); return
        self._reload_collections_and_select(new_id)

    def _new_factory(self):
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        nm, ok = QInputDialog.getText(self, "Thêm xưởng", "Tên xưởng:")
        if not ok or not nm.strip(): return
        try:
            fid = self.db.get_or_create_factory(nm.strip())
            self.cb_factory.clear(); self.cb_factory.addItem("— Chưa chọn —", None)
            for r in self.db.query("SELECT id, factory_name FROM dbo.factories ORDER BY factory_name", []):
                self.cb_factory.addItem(r["factory_name"], int(r["id"]))
            # chọn xưởng vừa tạo
            for i in range(self.cb_factory.count()):
                if self.cb_factory.itemData(i) == fid:
                    self.cb_factory.setCurrentIndex(i); break
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _new_supplier(self):
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        nm, ok = QInputDialog.getText(self, "Thêm nhà cung cấp", "Tên NCC:")
        if not ok or not nm.strip(): return
        try:
            sid = self.db.get_or_create_supplier(nm.strip())
            self.cb_main_supplier.clear(); self.cb_main_supplier.addItem("— Chưa chọn —", None)
            for r in self.db.query("SELECT id, supplier_name FROM dbo.suppliers ORDER BY supplier_name", []):
                self.cb_main_supplier.addItem(r["supplier_name"], int(r["id"]))
            for i in range(self.cb_main_supplier.count()):
                if self.cb_main_supplier.itemData(i) == sid:
                    self.cb_main_supplier.setCurrentIndex(i); break
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _code_from_name(self, name: str, maxlen: int = 32) -> str | None:
        import re
        s = (name or "").strip().upper()
        if not s: return None
        s = re.sub(r"\W+", "_", s, flags=re.UNICODE)
        s = re.sub(r"_+", "_", s).strip("_")
        return (s or "X")[:maxlen]

    def _unique_collection_code(self, name: str) -> str:
        base = self._code_from_name(name) or "X"
        if not self.db.query("SELECT 1 FROM dbo.collections WHERE code=?", [base]):
            return base
        for i in range(1, 100):
            suf = f"_{i:02d}"
            cand = (base[:max(1, 32 - len(suf))] + suf)
            if not self.db.query("SELECT 1 FROM dbo.collections WHERE code=?", [cand]):
                return cand
        raise RuntimeError("Không thể tạo mã bộ sưu tập duy nhất.")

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
        from PySide6.QtWidgets import QMessageBox
        code = " ".join(self.ed_code.text().split()).strip()
        name = self.ed_name.text().strip()
        pid  = getattr(self, "product_id", None)

        if self.db.product_code_exists(code, pid):
            QMessageBox.warning(self, "Mã trùng", "Mã sản phẩm đã tồn tại."); return

        pid = pid or self.db.product_create_or_get(code, name)

        sup_val = self.cb_main_supplier.currentData() if self.cb_main_supplier.currentIndex() >= 0 else None
        factory_val = self.cb_factory.currentData() if self.cb_factory.currentIndex() >= 0 else None
        supplier_id = self.db.resolve_supplier_id(sup_val or self.cb_main_supplier.currentText())
        factory_id  = self.db.resolve_factory_id(factory_val or self.cb_factory.currentText())
        status_code = self.cb_status.currentData() if self.cb_status.currentIndex() >= 0 else None
        coll_id     = self.cb_collection.currentData() if self.cb_collection.currentIndex() >= 0 else None

        self.db.product_update_fields(
            pid,
            product_name=name or code,
            factory_id=factory_id,
            default_supplier_id=supplier_id,
            status_code=status_code,
            collection_id=coll_id
        )
        self.product_id = pid  # giữ lại cho lần sửa tiếp

        # lưu vải chính + NCC ngay khi tạo
        mcode = None
        if hasattr(self, "cb_main_mat"):
            mcode = self.cb_main_mat.currentData() or self.cb_main_mat.currentText().strip() or None
        supplier_id = None
        if hasattr(self, "cb_main_supplier") and self.cb_main_supplier.currentIndex() >= 0:
            supplier_id = self.cb_main_supplier.currentData()

        if mcode:
            self.db.set_main_fabric(pid, code, mcode, supplier_id)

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

    def accept(self):
        super().accept()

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
        self.btn_clear = QPushButton("Xóa lọc")
        btn_add  = QPushButton("Thêm sản phẩm mới"); btn_add.clicked.connect(self._act_new)
        tools.addWidget(self.ed); tools.addWidget(self.btn_clear); tools.addStretch(1)
        tools.addWidget(btn_add)
        lay.addLayout(tools)
        self.btn_clear.clicked.connect(self.clear_filters)
        # table
        self.tbl = QTableWidget(); self.tbl.setColumnCount(13)
        self.tbl.setHorizontalHeaderLabels(["Ảnh","Mã","Tên","SKU","Bộ sưu tập","Vải chính","Nhà CC vải","Kế hoạch SX","Xưởng","Điện thoại xưởng","Email xưởng","Địa chỉ xưởng","Tiến độ"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.verticalHeader().setDefaultSectionSize(72)
        self.tbl.setIconSize(QSize(64,64))
        self.tbl.horizontalHeader().setStretchLastSection(False)
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._ctx_menu)
        lay.addWidget(self.tbl)
        self._apply_column_modes()
        # auto filter
        self._setup_auto_filter()

    def _setup_auto_filter(self):
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(250)
        self._filter_timer.timeout.connect(self._load)
        def trigger():
            self._filter_timer.start()
            self._refresh_clear_style()
        self.ed.textChanged.connect(trigger)

    def _filters_active(self) -> bool:
        return bool(self.ed.text().strip())

    def _refresh_clear_style(self):
        if not hasattr(self, "btn_clear"): return
        if self._filters_active():
            self.btn_clear.setStyleSheet("QPushButton{font-weight:600; text-decoration: underline;}")
        else:
            self.btn_clear.setStyleSheet("")

    def clear_filters(self):
        self.ed.clear()
        self._load()
        self._refresh_clear_style()

    def _rows(self):
        term = self.ed.text().strip()
        return self.db.search_products(term)

    def _load(self):
        self._reentrant = True
        rows = self._rows(); self.tbl.setRowCount(len(rows))

        # TÍNH TỔNG KẾ HOẠCH SX CHO TỪNG SẢN PHẨM
        for r in rows:
            pid = r.get('id')
            if pid is None:
                r['planned_qty'] = r.get('planned_qty') or 0
                continue
            q = self.db.query(
                "SELECT SUM(qty) AS q FROM dbo.work_orders WHERE product_id=?",
                [pid],
            )
            s = q[0] if q else {}
            r['planned_qty'] = s.get('q') or 0
        for i, r in enumerate(rows):
            # image
            img = self.db.query("SELECT TOP 1 thumb FROM dbo.v_product_primary_image WHERE product_id=(SELECT id FROM dbo.products WHERE product_code=?)", [r['product_code']])
            lbl = QLabel(); lbl.setFixedSize(64,64); lbl.setAlignment(Qt.AlignCenter); lbl.setStyleSheet("border:1px solid #eee;background:#fafafa")
            if img and img[0].get('thumb'):
                px = pm_from_blob_safe(img[0]['thumb'])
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
            self.tbl.setItem(i,9,QTableWidgetItem(r.get('factory_phone') or ''))
            self.tbl.setItem(i,10,QTableWidgetItem(r.get('factory_email') or ''))
            self.tbl.setItem(i,11,QTableWidgetItem(r.get('factory_address') or ''))
            # progress
            from PySide6.QtWidgets import QProgressBar
            pb = QProgressBar(); pb.setValue(int(r.get('progress_pct') or 0))
            self.tbl.setCellWidget(i,12,pb)
        self.tbl.resizeColumnsToContents()
        self._apply_column_modes()
        self._reentrant = False
        self._refresh_clear_style()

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
        pid = int(self.tbl.item(row, 1).data(Qt.UserRole))  # ID lưu ở cột "Mã"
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
        it = self.tbl.item(row, 1)  # đọc từ cột "Mã"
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


class ProductImportErrorsDialog(QDialog):
    def __init__(self, imported_ok: int, errors: list[tuple[int, str, str]], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kết quả import Excel")
        self.resize(640, 420)
        v = QVBoxLayout(self)
        lbl = QLabel(f"Đã import thành công: {imported_ok} dòng. Lỗi: {len(errors)} dòng.")
        v.addWidget(lbl)
        tbl = QTableWidget(len(errors), 3, self); self.tbl = tbl
        tbl.setHorizontalHeaderLabels(["Dòng", "Mã sản phẩm", "Lý do"])
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        tbl.verticalHeader().setVisible(False)
        for i,(row_no, code, reason) in enumerate(errors):
            tbl.setItem(i, 0, QTableWidgetItem(str(row_no)))
            tbl.setItem(i, 1, QTableWidgetItem(code))
            tbl.setItem(i, 2, QTableWidgetItem(reason))
        v.addWidget(tbl, 1)
        btns = QDialogButtonBox(QDialogButtonBox.Close)
        btns.rejected.connect(self.reject); btns.accepted.connect(self.accept)
        btns.button(QDialogButtonBox.Close).setText("Đóng")
        v.addWidget(btns)

class ProductConflictDialog(QDialog):
    """So sánh thông tin cũ vs mới cho một sản phẩm khi trùng mã.
       Thuộc tính: apply (bool), apply_all (bool)."""
    def __init__(self, code: str, old: dict, new: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Xử lý trùng mã: {code}")
        self.apply = False
        self.apply_all = False

        fields = [
            ("collection_name", "Bộ sưu tập"),
            ("main_fabric",     "Vải chính"),
            ("fabric_supplier", "Nhà CC vải"),
            ("planned_qty",     "Kế hoạch SX"),
            ("factory_name",    "Xưởng"),
            ("onhand_qty",      "Tồn kho"),
        ]
        lay = QGridLayout(self)
        hdr = QFont(); hdr.setBold(True)
        l0 = QLabel("Thuộc tính"); l1 = QLabel("Cũ"); l2 = QLabel("Mới")
        for w in (l0, l1, l2): w.setFont(hdr)
        lay.addWidget(l0, 0, 0); lay.addWidget(l1, 0, 1); lay.addWidget(l2, 0, 2)

        row = 1
        for key, label in fields:
            o = old.get(key, "")
            n = new.get(key, "")
            lay.addWidget(QLabel(label), row, 0)
            it_old = QLabel("" if o is None else str(o))
            it_new = QLabel("" if n is None else str(n))
            if (str(o) or "") != (str(n) or "") and (n is not None and n != ""):
                it_new.setStyleSheet("color:#DC2626; font-weight:600;")
            lay.addWidget(it_old, row, 1); lay.addWidget(it_new, row, 2)
            row += 1

        bb = QDialogButtonBox(self)
        btn_skip  = bb.addButton("Bỏ qua", QDialogButtonBox.RejectRole)
        btn_apply = bb.addButton("Cập nhật", QDialogButtonBox.AcceptRole)
        btn_all   = bb.addButton("Cập nhật tất cả", QDialogButtonBox.ActionRole)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        btn_all.clicked.connect(self._ok_all)
        lay.addWidget(bb, row, 0, 1, 3)

    def _ok(self):
        self.apply = True
        self.accept()

    def _ok_all(self):
        self.apply = True
        self.apply_all = True
        self.accept()

class ProductsManagementWidget(QWidget):
    def __init__(self, db: DatabaseManager):
        super().__init__()
        self.db = db
        self._bus_connected = False
        self._ui()
        self.reload_filters()
        self.search()
        self.stack.currentChanged.connect(lambda _: self.reflow())
        self._bus_connect()
        self.tbl.itemDoubleClicked.connect(self._on_table_dbl)
        # Sorting: header double-click with numeric handling for progress
        try:
            self.PROG_COL = self._col_keys.index("progress")
        except Exception:
            self.PROG_COL = 5
        self._sort_state = {}
        hdr = self.tbl.horizontalHeader()
        hdr.sectionClicked.connect(self._on_header_click)
        self.tbl.setSortingEnabled(True)

    def _first(self, sql: str, params=None):
        rows = self.db.query(sql, params or [])
        return rows[0] if rows else None

    def _col_exists(self, table: str, col: str) -> bool:
        return bool(self.db.query(
            "SELECT 1 FROM sys.columns WHERE name=? AND object_id=OBJECT_ID(?)",
            [col, table]
        ))

    def _safe_code(self, base: str, table: str, col_code: str = "code", maxlen: int = 32) -> str:
        import unicodedata
        s = (base or "").strip()
        s = unicodedata.normalize("NFD", s)
        s = "".join(ch for ch in s if not unicodedata.combining(ch))
        s = s.upper().replace(" ", "_")
        code = "".join(ch for ch in s if ch.isalnum() or ch == "_") or "X"
        code = code[:maxlen]
        sql = f"SELECT 1 FROM {table} WHERE {col_code}=?"
        cur = code; i = 1
        while self.db.query(sql, [cur]):
            suf = f"_{i}"; cur = code[: maxlen - len(suf)] + suf; i += 1
        return cur

    def _insert_and_get_id(self, sql: str, params):
        rows = self.db.query(sql, params or [])
        row = rows[0] if rows else None
        return int(row["id"]) if row and row.get("id") is not None else None

    def get_or_create_supplier(self, name: str) -> int | None:
        if not name: return None
        r = self._first("SELECT id FROM dbo.suppliers WHERE LOWER(supplier_name)=LOWER(?)", [name])
        if r: return int(r["id"])
        base = normalize_code(name, default="NCC")
        code = unique_code(self.db, "dbo.suppliers", "supplier_code", base, 64)
        return self._insert_and_get_id(
            "INSERT INTO dbo.suppliers(supplier_code,supplier_name) OUTPUT inserted.id VALUES(?,?)",
            [code, name]
        )

    def _material_type_meta(self):
        r = self._first(
            "SELECT DATA_TYPE, IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='materials' AND COLUMN_NAME='material_type'"
        )
        if not r: return (None, True)  # không có cột
        dt = (r.get("DATA_TYPE") or "").lower()
        nullable = str(r.get("IS_NULLABLE") or "").upper() == "YES"
        return (dt, nullable)

    def _material_type_default(self, data_type: str):
        # số -> 1, còn lại -> 'FABRIC'
        return 1 if data_type in ("int","bigint","smallint","tinyint","numeric","decimal","float","real") else "FABRIC"

    def get_or_create_material(self, name_or_code: str, supplier_name: str | None = None) -> str | None:
        s = (name_or_code or "").strip()
        if not s:
            return None

        r = self._first("SELECT material_code FROM dbo.materials WHERE material_code=?", [s])
        if r:
            return r["material_code"]
        r = self._first("SELECT material_code FROM dbo.materials WHERE material_name=?", [s])
        if r:
            return r["material_code"]

        mcode  = self._safe_code(s, "dbo.materials", "material_code")
        sup_id = self.get_or_create_supplier(supplier_name) if supplier_name else None

        # cột hiện có trong dbo.materials
        cols_in_db = {str(r["name"]).lower() for r in self.db.query(
            "SELECT name FROM sys.columns WHERE object_id=OBJECT_ID('dbo.materials')", []
        )}

        # xác định material_type và giá trị mặc định hợp lệ
        has_mtype = "material_type" in cols_in_db
        mtype_val = None
        if has_mtype:
            meta = self._first(
                "SELECT DATA_TYPE, IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
                "WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='materials' AND COLUMN_NAME='material_type'"
            )
            dt = (meta.get("DATA_TYPE") or "").lower() if meta else ""
            nullable = str(meta.get("IS_NULLABLE") or "").upper() == "YES" if meta else True
            # luôn truyền để tránh NULL
            mtype_val = 1 if dt in ("int","bigint","smallint","tinyint","numeric","decimal","float","real") else "FABRIC"

        cols = ["material_code", "material_name"]
        vals = [mcode, s]
        if "supplier_id" in cols_in_db and sup_id is not None:
            cols.append("supplier_id"); vals.append(int(sup_id))
        if has_mtype:
            cols.append("material_type"); vals.append(mtype_val)

        placeholders = ",".join(["?"] * len(vals))
        sql = f"INSERT INTO dbo.materials({','.join(cols)}) VALUES({placeholders})"
        self.db.execute(sql, vals)

        return mcode

    def get_or_create_collection(self, name: str) -> int | None:
        name = (name or "").strip()
        if not name: return None
        r = self._first("SELECT id FROM dbo.collections WHERE name=?", [name])
        if r: return int(r["id"])
        row_id = self._insert_and_get_id(
            "INSERT INTO dbo.collections(code,name) OUTPUT inserted.id AS id VALUES(?,?)",
            [self._safe_code(name, "dbo.collections", "code"), name]
        )
        return row_id

    def get_or_create_factory(self, name: str) -> int | None:
        if not name: return None
        r = self._first("SELECT id FROM dbo.factories WHERE LOWER(factory_name)=LOWER(?)", [name]) 
        if r: return int(r["id"])
        base = normalize_code(name, default="XUONG")
        code = unique_code(self.db, "dbo.factories", "factory_code", base, 64)
        return self._insert_and_get_id(
            "INSERT INTO dbo.factories(factory_code,factory_name) OUTPUT inserted.id VALUES(?,?)",
            [code, name]
        )

    def _ui(self):
        root = QVBoxLayout(self)
        # Filters
        f = QHBoxLayout()
        self.txt_kw = QLineEdit(); self.txt_kw.setPlaceholderText("Tìm mã / tên / SKU")
        self.cmb_status = QComboBox(); self.cmb_status.addItem("Tất cả", None)
        for code, vi in STATUS_VI.items():
            self.cmb_status.addItem(vi, code)
        self.cmb_coll = QComboBox()
        self.cmb_coll.setEditable(True)
        self.cmb_coll.lineEdit().setReadOnly(True)
        self.cmb_coll.lineEdit().setPlaceholderText("Bộ sưu tập: chưa chọn")
        self.cmb_coll.setInsertPolicy(QComboBox.NoInsert)
        # chặn lăn chuột đổi lựa chọn ngoài ý muốn
        self.cmb_coll.wheelEvent = lambda e: e.ignore()
        self.cmb_sprint = QComboBox(); self.cmb_sprint.addItem("Sprint: Tất cả", "")
        self.sp_min = QSpinBox(); self.sp_min.setRange(0,100); self.sp_min.setPrefix("Tiến độ ≥ "); self.sp_min.setValue(0)
        self.sp_max = QSpinBox(); self.sp_max.setRange(0,100); self.sp_max.setPrefix(" ≤ "); self.sp_max.setValue(100)
        self.dt_from = QDateEdit()
        self.dt_to = QDateEdit()
        
        # Tối ưu QDateEdit và làm "rỗng thật"
        _setup_fast_date(self.dt_from)
        _setup_fast_date(self.dt_to)
        
        # chỉ còn nút Xóa lọc + View + Export/Import/Thêm sản phẩm
        self.btn_reset = QPushButton("Xóa lọc")
        self.btn_export_xlsx = QPushButton("Export Excel")
        self.btn_import_xlsx = QPushButton("Import Excel")
        self.btn_add_product = QPushButton("Thêm sản phẩm")
        self.btn_view_toggle = QPushButton("Grid/List")
        for w in [self.txt_kw, self.cmb_status, self.cmb_coll, self.cmb_sprint,
                  self.sp_min, self.sp_max, self.dt_from, self.dt_to,
                  self.btn_reset, self.btn_view_toggle,
                  self.btn_export_xlsx, self.btn_import_xlsx, self.btn_add_product]:
            f.addWidget(w)
        root.addLayout(f)

        # LƯU GIÁ TRỊ MẶC ĐỊNH để biết khi nào đang "có lọc"
        self._filter_defaults = {
            "kw": None,
            "status_idx": 0, "coll_idx": -1, "sprint_idx": 0,
            "min": PROG_MIN_DEFAULT, "max": PROG_MAX_DEFAULT,
            "from": None, "to": None,
        }
        # Views
        self.stack = QStackedLayout()
        # Table
        self.tbl = QTableWidget()
        headers = [
            "Ảnh","Mã","Tên","SKU","Trạng thái","Tiến độ",
            "Bộ sưu tập","Sprint",
            "Vải chính","Nhà CC vải",
            "Kế hoạch SX","Xưởng","Tồn kho",
            "Tạo lúc","Cập nhật"
        ]
        self._col_keys = [
            None, "product_code","product_name","sku","status","progress",
            "collection_name","sprint_name",
            "main_fabric","fabric_supplier_name",
            "planned_qty","factory_name","onhand_qty",
            "created_at","updated_at"
        ]
        self.tbl.setColumnCount(len(headers))
        self.tbl.setHorizontalHeaderLabels(headers)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setIconSize(QSize(40,40))
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._table_context_menu)
        # Grid
        self.grid = QListWidget(); self.grid.setViewMode(QListWidget.IconMode); self.grid.setIconSize(QSize(160,160))
        self.grid.setResizeMode(QListWidget.Adjust); self.grid.setMovement(QListWidget.Static); self.grid.setSpacing(12)
        self.stack.addWidget(self.tbl); self.stack.addWidget(self.grid)
        root.addLayout(self.stack)
        # events
        self.btn_reset.clicked.connect(self._clear_filters)
        self.btn_export_xlsx.clicked.connect(self.export_excel)
        self.btn_import_xlsx.clicked.connect(self.import_excel_products)
        self.btn_add_product.clicked.connect(self._add_product)
        self.btn_view_toggle.clicked.connect(self.toggle_view)
        # TỰ ĐỘNG LỌC khi thay đổi bất cứ điều kiện nào
        self._setup_auto_filter()
        
        # Gắn select-all filter cho các widget lọc
        self._install_select_all()
        self._install_select_all_progress()  # đặc biệt cho 2 ô tiến độ
        self._wire_filter_state()
        self._update_clear_button()  # lần đầu, để nút mờ
        # State mặc định cho so sánh đang lọc
        try:
            self._default_state = self._current_state()
        except Exception:
            self._default_state = (None, 0, -1, 0, None, None, PROG_MIN_DEFAULT, PROG_MAX_DEFAULT)
        # chặn chọn collection disabled
        try:
            self.cmb_coll.activated.connect(self._on_coll_activated)
        except Exception:
            pass

    def _on_header_click(self, col: int):
        order = self._sort_state.get(col, Qt.DescendingOrder if col == self.PROG_COL else Qt.DescendingOrder)
        self.tbl.sortItems(col, order)
        self._sort_state[col] = Qt.AscendingOrder if order == Qt.DescendingOrder else Qt.DescendingOrder

    def _install_select_all(self):
        from PySide6.QtCore import QObject, QEvent, QTimer
        class _SelAll(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() in (QEvent.FocusIn, QEvent.MouseButtonPress):
                    le = obj.lineEdit() if hasattr(obj, "lineEdit") else None
                    if le: QTimer.singleShot(0, le.selectAll)
                return False
        f = _SelAll()
        
        widgets = [
            getattr(self, "txt_kw", None),
            getattr(self, "sp_min", None), getattr(self, "sp_max", None),
            getattr(self, "dt_from", None), getattr(self, "dt_to", None),
            # hai ô tiến độ, tùy tên bạn dùng:
            getattr(self, "sp_progress_min", None), getattr(self, "sp_progress_max", None),
            getattr(self, "sp_tiendo_min", None),  getattr(self, "sp_tiendo_max", None),
        ]
        for w in widgets:
            if not w: continue
            if isinstance(w, QLineEdit):
                w.installEventFilter(f)
                w.returnPressed.connect(self.search)
                w.editingFinished.connect(self.search)
            elif isinstance(w, QAbstractSpinBox):
                le = w.lineEdit()
                if le:
                    le.installEventFilter(f)
                    le.returnPressed.connect(self.search)
                    le.editingFinished.connect(self.search)
            elif isinstance(w, QDateEdit):
                le = w.lineEdit()
                if le:
                    le.installEventFilter(f)
                    le.returnPressed.connect(self.search)
                    le.editingFinished.connect(self.search)
        self._select_all_filter = f  # giữ tham chiếu
        
        # Đặc biệt cho 2 ô tiến độ
        for sb in (getattr(self, "sp_progress_min", None), getattr(self, "sp_progress_max", None),
                   getattr(self, "sp_tiendo_min", None),  getattr(self, "sp_tiendo_max", None)):
            if sb and sb.lineEdit(): sb.lineEdit().installEventFilter(f)
            # cập nhật nút khi người dùng gõ số (chưa commit)
            le = sb.lineEdit() if sb and hasattr(sb, "lineEdit") else None
            if le:
                try: le.textChanged.connect(self._update_clear_button)
                except Exception: pass
                try: le.editingFinished.connect(self._update_clear_button)
                except Exception: pass
        self._sel_all_progress = f

    def _kw_or_none(self, le):
        return ((le.text() if le else "") or "").strip() or None

    def _date_or_none(self, de: QDateEdit):
        if not de:
            return None
        d = de.date()
        if not d.isValid() or d == NULL_DATE:
            return None
        return d.toString("yyyy-MM-dd")

    def _num_or_none(self, sb):
        if not sb: return None
        le = sb.lineEdit() if hasattr(sb, "lineEdit") else None
        if le and le.text().strip() == "":
            return None
        try: return sb.value()
        except Exception: return None

    def _progress_range(self):
        sb_min = getattr(self, "sp_min", None) or getattr(self, "sp_progress_min", None) or getattr(self, "sp_tiendo_min", None)
        sb_max = getattr(self, "sp_max", None) or getattr(self, "sp_progress_max", None) or getattr(self, "sp_tiendo_max", None)

        def read(sb, default):
            if not sb: return default
            le = sb.lineEdit() if hasattr(sb, "lineEdit") else None
            if le and le.text().strip() == "":
                return default
            try:
                return int(sb.value())
            except Exception:
                return default

        return read(sb_min, PROG_MIN_DEFAULT), read(sb_max, PROG_MAX_DEFAULT)

    def _progress_values(self):
        # Đọc giá trị đang gõ trong spinbox, không đợi commit
        def _spin_text_or_default(sb, default):
            try:
                le = sb.lineEdit()
                if le:
                    txt = le.text().strip()
                    if txt == "":
                        return default
                    return int(txt)
            except Exception:
                pass
            try:
                return int(sb.value())
            except Exception:
                return default

        sb_min = getattr(self, "sp_min", None)
        sb_max = getattr(self, "sp_max", None)
        pmin = _spin_text_or_default(sb_min, PROG_MIN_DEFAULT) if sb_min else PROG_MIN_DEFAULT
        pmax = _spin_text_or_default(sb_max, PROG_MAX_DEFAULT) if sb_max else PROG_MAX_DEFAULT
        return pmin, pmax

    def _current_state(self):
        kw = self.txt_kw.text().strip() or None
        st_i = self.cmb_status.currentIndex()
        coll_i = self.cmb_coll.currentIndex()
        spr_i = self.cmb_sprint.currentIndex()
        f = self._date_or_none(self.dt_from)
        t = self._date_or_none(self.dt_to)
        if f and t and f > t:
            f, t = t, f
        pmin, pmax = self._progress_values()
        return (kw, st_i, coll_i, spr_i, f, t, pmin, pmax)

    def _on_coll_activated(self, idx: int):
        if idx < 0:
            return
        m = self.cmb_coll.model()
        try:
            it = m.item(idx)
        except Exception:
            it = None
        if it is not None and hasattr(it, "isEnabled") and not it.isEnabled():
            self.cmb_coll.setCurrentIndex(-1)
            return
        self._on_filter_changed()

    def _current_filters(self):
        return {
            "kw": self._kw_or_none(getattr(self, "txt_kw", None)),
            "status": (self.cmb_status.currentIndex() if getattr(self, "cmb_status", None) else 0),
            "coll":   (self.cmb_coll.currentIndex()   if getattr(self, "cmb_coll", None)   else 0),
            "sprint": (self.cmb_sprint.currentIndex() if getattr(self, "cmb_sprint", None) else 0),
            "dfrom": self._date_or_none(getattr(self, "dt_from", None)),
            "dto":   self._date_or_none(getattr(self, "dt_to", None)),
            "pmin": None,  # nếu có thêm số khác thì điền _num_or_none(...)
            "pmax": None,
            "prog": self._progress_range(),  # (min,max)
        }

    def _default_filters(self):
        # chuẩn mặc định: không lọc gì, tiến độ 0→100
        return {
            "kw": None, "status": 0, "coll": 0, "sprint": 0,
            "dfrom": None, "dto": None, "pmin": None, "pmax": None,
            "prog": (PROG_MIN_DEFAULT, PROG_MAX_DEFAULT),
        }

    def _filters_active(self) -> bool:
        d = self._filter_defaults
        if (self.txt_kw.text().strip() or None) is not None: return True
        if self.cmb_status.currentIndex() != d["status_idx"]: return True
        if self.cmb_coll.currentIndex()   != d["coll_idx"]:   return True
        if self.cmb_sprint.currentIndex() != d["sprint_idx"]: return True

        # ngày rỗng thật
        if self._date_or_none(self.dt_from) is not None: return True
        if self._date_or_none(self.dt_to)   is not None: return True

        # tiến độ 0..100 là mặc định
        pmin, pmax = self._progress_values()
        if pmin != d["min"] or pmax != d["max"]: return True
        return False

    def _update_clear_button(self):
        btn: QPushButton = getattr(self, "btn_reset", None)
        if not btn: return
        try:
            active = (self._current_state() != getattr(self, "_default_state", (None, 0, -1, 0, None, None, PROG_MIN_DEFAULT, PROG_MAX_DEFAULT)))
        except Exception:
            active = self._filters_active() if hasattr(self, "_filters_active") else False
        btn.setEnabled(True)
        btn.setStyleSheet(
            "QPushButton{background:#d32f2f;color:white;}" if active
            else "QPushButton{background:#e0e0e0;color:#777;}"
        )

    def _clear_filters(self):
        # dừng debounce đang chờ để tránh chạy search với trạng thái cũ
        if getattr(self, "_filter_timer", None):
            self._filter_timer.stop()

        # text
        if getattr(self, "txt_kw", None): self.txt_kw.clear()
        # combo
        if getattr(self, "cmb_status", None): self.cmb_status.setCurrentIndex(0)
        if getattr(self, "cmb_coll", None):   self.cmb_coll.setCurrentIndex(-1)
        if getattr(self, "cmb_sprint", None): self.cmb_sprint.setCurrentIndex(0)
        # date -> rỗng (không lọc)
        for de in (getattr(self, "dt_from", None), getattr(self, "dt_to", None)):
            if de: de.setDate(NULL_DATE)
        # tiến độ -> 0..100 (đồng bộ cả value lẫn text)
        for sb, val in ((getattr(self, "sp_min", None), 0), (getattr(self, "sp_max", None), 100)):
            if sb:
                sb.blockSignals(True)
                sb.setValue(val)
                if sb.lineEdit(): sb.lineEdit().setText(str(val))
                sb.blockSignals(False)

        # 👇 quan trọng: full reload, bỏ mọi filter còn sót
        self.search(ignore_filters=True)
        self._update_clear_button()

    def _install_select_all_progress(self):
        from PySide6.QtCore import QObject, QEvent, QTimer
        class _SelAll(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() in (QEvent.FocusIn, QEvent.MouseButtonPress):
                    le = obj.lineEdit() if hasattr(obj, "lineEdit") else None
                    if le: QTimer.singleShot(0, le.selectAll)
                return False
        f = _SelAll()
        for sb in (getattr(self, "sp_progress_min", None), getattr(self, "sp_progress_max", None),
                   getattr(self, "sp_tiendo_min", None),  getattr(self, "sp_tiendo_max", None)):
            if sb and sb.lineEdit(): sb.lineEdit().installEventFilter(f)
        self._sel_all_progress = f

    def _wire_filter_state(self):
        # gọi sau _build_ui(); đảm bảo cập nhật nút khi người dùng thay đổi bất kỳ filter nào
        sigs = []
        for w in [getattr(self, "txt_kw", None)]:
            if w: sigs += [w.textChanged, w.editingFinished]
        for w in [getattr(self, "sp_min", None), getattr(self, "sp_max", None),
                  getattr(self, "sp_progress_min", None), getattr(self, "sp_progress_max", None),
                  getattr(self, "sp_tiendo_min", None), getattr(self, "sp_tiendo_max", None)]:
            if w: sigs += [w.valueChanged]
            le = w.lineEdit() if isinstance(w, QAbstractSpinBox) else None
            if le: sigs += [le.editingFinished]
        for w in [getattr(self, "dt_from", None), getattr(self, "dt_to", None)]:
            if w: sigs += [w.dateChanged]
            le = w.lineEdit() if isinstance(w, QDateEdit) else None
            if le: sigs += [le.editingFinished]
        for w in [getattr(self, "cmb_status", None), getattr(self, "cmb_coll", None), getattr(self, "cmb_sprint", None)]:
            if w: sigs += [w.currentIndexChanged]
        for s in sigs:
            try: s.connect(self._update_clear_button)
            except Exception: pass
        self._update_clear_button()

    def _sort_key(self, s: str) -> str:
        # số -> padding để sort đúng số học; ngày ISO -> giữ nguyên; còn lại -> chữ thường
        ss = s.strip()
        try:
            f = float(ss.replace(",", ""))
            return f"{f:020.6f}"
        except Exception:
            pass
        if len(ss) >= 10 and len(ss) > 7 and ss[4:5] == '-' and ss[7:8] == '-':
            return ss
        return ss.lower()

    def reload_filters(self):
        self.cmb_status.blockSignals(True)
        self.cmb_status.clear(); self.cmb_status.addItem("Tất cả", None)
        for code, vi in STATUS_VI.items():
            self.cmb_status.addItem(vi, code)
        self.cmb_status.blockSignals(False)
        # Collections: kèm số sản phẩm, disable mục rỗng
        self.cmb_coll.blockSignals(True)
        self.cmb_coll.clear()
        try:
            rows = self.db.query(
                """
                SELECT c.id, c.name, c.code, COUNT(p.id) AS cnt
                FROM dbo.collections c
                LEFT JOIN dbo.products p ON p.collection_id = c.id
                GROUP BY c.id, c.name, c.code
                ORDER BY c.name
                """,
                []
            )
        except Exception:
            rows = []
        for r in rows:
            self.cmb_coll.addItem(f"{r['name']} ({r['code']})", int(r["id"]))
            i = self.cmb_coll.count() - 1
            try:
                cnt = int(r.get("cnt") or 0)
            except Exception:
                cnt = 0
            if cnt == 0:
                m = self.cmb_coll.model()
                try:
                    it = m.item(i)
                    if it is not None:
                        it.setEnabled(False)
                        try:
                            from PySide6.QtGui import QColor
                            it.setForeground(QColor("#999999"))
                        except Exception:
                            pass
                except Exception:
                    pass
        # Cho phép placeholder khi index = -1
        try:
            self.cmb_coll.setEditable(True)
            if hasattr(self.cmb_coll, "setPlaceholderText"):
                self.cmb_coll.setPlaceholderText("Bộ sưu tập: chưa chọn")
        except Exception:
            pass
        self.cmb_coll.setCurrentIndex(-1)
        self.cmb_coll.blockSignals(False)
        # Guard chọn item disable trong cả view
        try:
            v = self.cmb_coll.view()
            def _guard_press(model_index):
                try:
                    it = self.cmb_coll.model().itemFromIndex(model_index)
                except Exception:
                    it = None
                if it is not None and hasattr(it, "isEnabled") and not it.isEnabled():
                    QTimer.singleShot(0, lambda: self.cmb_coll.setCurrentIndex(-1))
            v.pressed.connect(_guard_press)
            v.clicked.connect(_guard_press)
        except Exception:
            pass
        self.cmb_sprint.blockSignals(True)
        self.cmb_sprint.clear(); self.cmb_sprint.addItem("Sprint: Tất cả","")
        for r in self.db.list_sprints():
            self.cmb_sprint.addItem(f"{r['name']} ({r['code']})", r["id"])
        self.cmb_sprint.blockSignals(False)

    def filters(self):
        kw = self.txt_kw.text().strip() or None
        st = self.cmb_status.currentData() or None
        # chỉ áp lọc khi item hiện hành và enabled
        coll = None
        idx = self.cmb_coll.currentIndex()
        if idx >= 0:
            try:
                it = self.cmb_coll.model().item(idx)
            except Exception:
                it = None
            if it is None or (hasattr(it, "isEnabled") and it.isEnabled()):
                coll = self.cmb_coll.currentData()
        spr = self.cmb_sprint.currentData() or None

        f = self._date_or_none(self.dt_from)
        t = self._date_or_none(self.dt_to)
        if f and t and f > t:
            f, t = t, f

        pmin, pmax = self._progress_values()
        return dict(kw=kw, status=st, coll_id=coll, sprint_id=spr,
                    prog_min=pmin, prog_max=pmax,
                    created_from=f, created_to=t)

    def search(self, ignore_filters: bool = False):
        # nếu bấm "Xóa lọc" hoặc hiện không có filter nào đang bật → bỏ lọc
        if ignore_filters or not self._filters_active():
            flt = {}
        else:
            flt = self.filters()

        rows = self.db.product_full_table(**flt)
        self._rows_cache = rows
        self._fill_table(rows)
        self._fill_grid(rows)
        if hasattr(self, "_refresh_clear_style"):
            self._refresh_clear_style()
        self._update_clear_button()

    def reset_filters(self):
        self.txt_kw.clear(); self.cmb_status.setCurrentIndex(0)
        self.cmb_coll.setCurrentIndex(0); self.cmb_sprint.setCurrentIndex(0)
        # tiến độ -> 0..100 và cập nhật text hiển thị
        if getattr(self, "sp_min", None):
            self.sp_min.setValue(PROG_MIN_DEFAULT)
            if self.sp_min.lineEdit(): self.sp_min.lineEdit().setText(str(PROG_MIN_DEFAULT))
        if getattr(self, "sp_max", None):
            self.sp_max.setValue(PROG_MAX_DEFAULT)
            if self.sp_max.lineEdit(): self.sp_max.lineEdit().setText(str(PROG_MAX_DEFAULT))
        # date -> rỗng (không lọc)
        for de in (self.dt_from, self.dt_to):
            if de: de.setDate(NULL_DATE)
        self.search()
        self._refresh_clear_style()

    def _fill_table(self, rows):
        self._reentrant = True
        self.tbl.setSortingEnabled(False)
        self.tbl.blockSignals(True)
        
        # Clean up old cell widgets first
        for r in range(self.tbl.rowCount()):
            for c in range(self.tbl.columnCount()):
                w = self.tbl.cellWidget(r, c)
                if w: w.deleteLater()
                
        self.tbl.clearContents()
        self.tbl.setRowCount(0)
        for r in rows:
            row = self.tbl.rowCount(); self.tbl.insertRow(row)

            # Ảnh: ưu tiên blob thumb, fallback blob DB, cuối cùng bỏ trống
            it0 = QTableWidgetItem()
            pm = QPixmap()
            th = r.get("thumb")
            if isinstance(th, (bytes, bytearray, memoryview)):
                pm = pm_from_blob_safe(th)
            elif isinstance(th, str) and th:
                pm = QPixmap(th)
            if pm.isNull():
                blob = self.db.product_primary_image_blob(int(r["id"]))
                pm = pm_from_blob_safe(blob)
            it0.setIcon(QIcon(scale_into_box(pm, QSize(40,40))))
            it0.setData(Qt.UserRole, int(r["id"]))  # lưu pid vào cột 0
            self.tbl.setItem(row, 0, it0)

            # Các cột còn lại theo _col_keys
            # Chuẩn bị chỉ số cột để xử lý riêng trạng thái/tiến độ
            def _col_index(key: str) -> int:
                try: return self._col_keys.index(key)
                except ValueError: return -1
            self.COL_STATUS_INDEX   = _col_index("status")
            self.COL_PROGRESS_INDEX = _col_index("progress")

            for c, key in enumerate(self._col_keys[1:], start=1):
                val = r.get(key) if key else ""
                if key in ("created_at","updated_at") and val:
                    val = str(val)[:19]

                # Ô trạng thái: hiển thị tiếng Việt, màu theo mã gốc
                if key == "status":
                    from PySide6.QtGui import QColor
                    st_code, st_label = normalize_status(r.get("status"))
                    it_st = QTableWidgetItem(st_label)
                    it_st.setData(Qt.UserRole, st_code)
                    it_st.setBackground(QColor(STATUS_COLORS.get(st_code, "#cccccc")))
                    self.tbl.setItem(row, c, it_st)
                    continue

                # Ô tiến độ: số, đặt dữ liệu số để sort đúng
                if key == "progress":
                    PROG_COL = self._col_keys.index("progress")
                    v = r.get("progress")
                    self.tbl.setItem(row, PROG_COL, ProgItem(v))
                    continue

                it = QTableWidgetItem("" if val is None else str(val))
                # lưu id ở cột Mã để tiện thao tác
                if c == 1:
                    it.setData(Qt.UserRole, int(r["id"]))
                self.tbl.setItem(row, c, it)

        self.tbl.blockSignals(False)
        self.tbl.setSortingEnabled(True)
        QTimer.singleShot(0, self.reflow)
        self._reentrant = False

    def _fill_grid(self, rows):
        self.grid.clear()
        for r in rows:
            item = QListWidgetItem()
            pm = QPixmap()
            th = r.get("thumb")
            if isinstance(th, (bytes, bytearray, memoryview)):
                pm = pm_from_blob_safe(th)
            elif isinstance(th, str) and th:
                pm = QPixmap(th)
            if pm.isNull():
                blob = self.db.product_primary_image_blob(int(r["id"]))
                pm = pm_from_blob_safe(blob)
            item.setIcon(QIcon(scale_into_box(pm, QSize(160,160))))
            item.setText(f"{r['product_code']}\n{r.get('product_name','')}")
            item.setToolTip(f"SKU: {r.get('sku','')} | {STATUS_VI.get(r.get('status') or '', r.get('status') or '')}")
            item.setData(Qt.UserRole, int(r["id"]))
            self.grid.addItem(item)
        QTimer.singleShot(0, self.reflow)

    def toggle_view(self):
        self.stack.setCurrentIndex(1 - self.stack.currentIndex())
        QTimer.singleShot(0, self.reflow)

    def _table_context_menu(self, pos):
        row = self.tbl.indexAt(pos).row()
        pid = self._pid_from_row(row)
        if not pid: return
        
        m = QMenu(self)
        a_edit = m.addAction("Chỉnh sửa"); a_del = m.addAction("Xóa")
        act = m.exec(self.tbl.viewport().mapToGlobal(pos))
        if act == a_edit: self._edit_product(int(pid))
        elif act == a_del: self._delete_product(int(pid))

    def _row_menu(self):
        btn = self.sender(); pid = btn.property("pid")
        m = QMenu(self)
        a_edit = m.addAction("Chỉnh sửa"); a_del = m.addAction("Xóa")
        act = m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))
        if act == a_edit: self._edit_product(int(pid))
        elif act == a_del: self._delete_product(int(pid))

    def _edit_product(self, pid: int):
        dlg = ProductFormDialog(self.db, pid=pid, parent=self)
        if dlg.exec() == QDialog.Accepted:
            self.search()

    def _delete_product(self, pid: int):
        if QMessageBox.question(self, "Xóa", "Xóa sản phẩm này?") == QMessageBox.Yes:
            self.db.delete_product_by_id(pid); self.search()

    def _view_product(self, pid: int):
        ProductFormDialog(self.db, pid=pid, read_only=True, parent=self).exec()

    def export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Xuất Excel",
            f"san_pham_{QDate.currentDate().toString('yyyyMMdd')}.xlsx",
            "Excel (*.xlsx)"
        )
        if not path:
            return
        if xlsxwriter is None:
            QMessageBox.warning(self, "Thiếu thư viện", "Cần cài: pip install xlsxwriter")
            return

        wb = xlsxwriter.Workbook(path, {"nan_inf_to_errors": True})
        ws = wb.add_worksheet("SanPham")

        # formats
        f_hdr = wb.add_format({"bold": True, "bg_color": "#F2F2F2", "border": 1})
        f_txt = wb.add_format({"border": 1})
        f_num = wb.add_format({"border": 1, "num_format": "0.00"})
        f_pct = wb.add_format({"border": 1, "num_format": "0%"})

        # headers theo bảng đang hiển thị
        cols = self.tbl.columnCount()
        headers = [(self.tbl.horizontalHeaderItem(c).text() if self.tbl.horizontalHeaderItem(c) else f"C{c+1}") for c in range(cols)]
        for j, h in enumerate(headers):
            ws.write(0, j, h, f_hdr)

        # data
        rows = self.tbl.rowCount()
        max_len = [len(h) for h in headers]
        for i in range(rows):
            for j in range(cols):
                it = self.tbl.item(i, j)
                val = "" if it is None else it.text()

                # cố gắng ghi số hoặc %
                fmt = f_txt
                out = val
                wrote_num = False
                try:
                    if isinstance(val, str) and val.strip().endswith("%"):
                        out = float(val.strip().rstrip("%")) / 100.0
                        num = _xlsx_number_or_none(out)
                        if num is None:
                            ws.write(i + 1, j, "", f_txt)
                        else:
                            ws.write_number(i + 1, j, num, f_pct)
                        wrote_num = True
                        fmt = f_pct
                    else:
                        out = float(val.replace(",", ""))  # hỗ trợ số có dấu phẩy
                        num = _xlsx_number_or_none(out)
                        if num is None:
                            ws.write(i + 1, j, "", f_txt)
                        else:
                            ws.write_number(i + 1, j, num, f_num)
                        wrote_num = True
                        fmt = f_num
                except Exception:
                    # not a number, write as text
                    ws.write(i + 1, j, out, f_txt)

                if not wrote_num:
                    max_len[j] = max(max_len[j], len(str(val)))
                else:
                    max_len[j] = max(max_len[j], len(str(out)))

        # width
        for j, w in enumerate(max_len):
            ws.set_column(j, j, min(60, w + 2))

        wb.close()
        QMessageBox.information(self, "Hoàn tất", f"Đã xuất: {path}")

    def _table_cols(self, full_name: str) -> set[str]:
        try:
            rows = self.db.query(
                "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?)", [full_name]
            )
            return {str(r["name"]).lower() for r in rows}
        except Exception:
            return set()

    # --- helpers: kiểm tra tồn tại cột/bảng ---
    def _col_exists(self, table: str, col: str) -> bool:
        sql = "SELECT 1 FROM sys.columns WHERE name=? AND object_id=OBJECT_ID(?)"
        return bool(self.db.query(sql, [col, table]))

    def _first(self, sql: str, params=None):
        rows = self.db.query(sql, params or [])
        return rows[0] if rows else None

    # --- snapshot an toàn, không gọi cột ảo ---
    def _snapshot_product(self, code: str) -> dict:
        base = self._first(
            "SELECT TOP 1 id AS pid, product_code, product_name, sku, status "
            "FROM dbo.products WHERE product_code=?", [code]
        )
        if not base:
            return {}
        pid = int(base["pid"])
        snap = dict(base)

        # Bộ sưu tập
        if self._col_exists("dbo.products", "collection_id"):
            r = self._first(
                "SELECT c.name AS collection_name "
                "FROM dbo.products p JOIN dbo.collections c ON c.id=p.collection_id "
                "WHERE p.id= ?", [pid]
            )
            snap["collection_name"] = r.get("collection_name") if r else None
        
        # Sprint
        if self._col_exists("dbo.products", "sprint_id"):
            r = self._first(
                "SELECT s.name AS sprint_name "
                "FROM dbo.products p JOIN dbo.sprints s ON s.id=p.sprint_id "
                "WHERE p.id= ?", [pid]
            )
            snap["sprint_name"] = r.get("sprint_name") if r else None

        # Vải chính + NCC: dùng API đã có để không phụ thuộc schema
        try:
            mfs = self.db.product_main_fabric(pid)
            if mfs:
                snap["main_fabric_code"]   = mfs[0].get("material_code")
                snap["fabric_supplier_name"] = mfs[0].get("fabric_supplier_name")
        except Exception:
            pass

        # Kế hoạch SX
        if self._col_exists("dbo.products", "planned_qty"):
            r = self._first("SELECT planned_qty FROM dbo.products WHERE id=?", [pid])
            snap["planned_qty"] = r.get("planned_qty") if r else None

        # Xưởng
        if self._col_exists("dbo.products", "factory_id"):
            r = self._first("SELECT factory_id FROM dbo.products WHERE id=?", [pid])
            fid = r.get("factory_id") if r else None
            if fid:
                # tên cột trong bảng xưởng có thể là 'name' hoặc 'factory_name'
                name_col = "name" if self._col_exists("dbo.factories", "name") \
                          else ("factory_name" if self._col_exists("dbo.factories", "factory_name") else None)
                if name_col:
                    r2 = self._first(f"SELECT {name_col} AS factory_name FROM dbo.factories WHERE id=?", [int(fid)])
                    snap["factory_name"] = r2.get("factory_name") if r2 else None

        return snap

    def _diff_for_dialog(self, old: dict, new_cand: dict) -> tuple[list[str], dict]:
        needs: list[str] = []
        out: dict = {}
        for k, v in new_cand.items():
            vv = v.strip() if isinstance(v, str) else v
            if vv is None or (isinstance(vv, str) and vv == ""):
                continue
            out[k] = vv
            if str(vv) != str(old.get(k, "")):
                needs.append(k)
        return needs, out

    def _build_new_payload(self, excel_row: dict) -> dict:
        def g(col):
            return _cell_str(excel_row.get(col)) if col else ""
        return {
            "collection_name": (g(getattr(self, "col_coll", None)) or None),
            "sprint_name":    (g(getattr(self, "col_sprint", None)) or None),
            "main_fabric":     (g(getattr(self, "col_main_fabric", None)) or None),
            "fabric_supplier": (g(getattr(self, "col_fabric_supplier", None)) or None),
            "factory_name":    (g(getattr(self, "col_factory", None)) or None),
            "planned_qty":     (_int_or_none(excel_row.get(getattr(self, "col_planned_qty", None))) if getattr(self, "col_planned_qty", None) else None),
            "onhand_qty":      (_int_or_none(excel_row.get(getattr(self, "col_onhand", None)))      if getattr(self, "col_onhand", None)      else None),
        }

    def get_or_create_sprint(self, name: str) -> int | None:
        name = (name or "").strip()
        if not name: return None
        r = self._first("SELECT id FROM dbo.sprints WHERE name=?", [name])
        if r: return int(r["id"])
        return self._insert_and_get_id(
            "INSERT INTO dbo.sprints(name) OUTPUT inserted.id AS id VALUES(?)", [name]
        )

    def _apply_updates(self, pid: int, code: str, old: dict, new: dict, *, force: bool=False) -> bool:
        changed = False

        coll_name = (new.get("collection_name") or "").strip()
        if coll_name and (force or coll_name != (old.get("collection_name") or "")):
            cid = get_or_create_collection(self, coll_name)
            if cid:
                if self._col_exists("dbo.products", "collection_id"):
                    try:
                        self.db.execute("UPDATE dbo.products SET collection_id=? WHERE id=?", [int(cid), int(pid)])
                        changed = True
                    except Exception:
                        pass
                else:
                    try:
                        self.db.assign_products_to_collection(int(cid), [pid])
                        changed = True
                    except Exception:
                        pass

        spr = (new.get("sprint_name") or "").strip()
        if spr and (force or spr != (old.get("sprint_name") or "")):
            sid = self.get_or_create_sprint(spr)
            if sid and self._col_exists("dbo.products", "sprint_id"):
                try:
                    self.db.execute("UPDATE dbo.products SET sprint_id=? WHERE id=?", [int(sid), int(pid)])
                    changed = True
                except Exception:
                    pass

        mf = (new.get("main_fabric") or "").strip()
        sup = (new.get("fabric_supplier") or "").strip() or None
        if mf and (force or mf != (old.get("main_fabric_code") or old.get("main_fabric") or "")):
            mcode = get_or_create_material(self, mf, sup)
            if mcode:
                try:
                    self.db.bom_upsert(code, 1, None, None, [{
                        "material_code": mcode, "per_unit_qty": None,
                        "wastage_pct": None, "is_main_fabric": 1
                    }])
                except Exception:
                    pass
                try:
                    self.db.set_main_fabric(code, mcode)
                    changed = True
                except Exception:
                    pass

        pq = new.get("planned_qty")
        if pq is not None and (force or pq != old.get("planned_qty")) and self._col_exists("dbo.products", "planned_qty"):
            try:
                self.db.execute("UPDATE dbo.products SET planned_qty=? WHERE id=?", [int(pq), int(pid)])
                changed = True
            except Exception:
                pass

        fac = (new.get("factory_name") or "").strip()
        if fac and (force or fac != (old.get("factory_name") or "")):
            fid = get_or_create_factory(self, fac)
            if fid and self._col_exists("dbo.products", "factory_id"):
                try:
                    self.db.execute("UPDATE dbo.products SET factory_id=? WHERE id=?", [int(fid), int(pid)])
                    changed = True
                except Exception:
                    pass

        nm  = (new.get("product_name") or "").strip()
        sku = (new.get("sku") or "").strip()
        st  = (new.get("status") or "").strip()
        if nm and (force or nm != (old.get("product_name") or "")):
            try:
                self.db.update_product_field(pid, "product_name", nm)
                changed = True
            except Exception:
                pass
        if sku and (force or sku != (old.get("sku") or "")):
            try:
                self.db.update_product_field(pid, "sku", sku)
                changed = True
            except Exception:
                pass
        if st and (force or st != (old.get("status") or "")):
            try:
                self.db.update_product_field(pid, "status", st)
                changed = True
            except Exception:
                pass

        return changed

    def import_excel_products(self, path: str | None = None):
        import pandas as pd
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        self.db.connect()

        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Chọn file Excel", "", "Excel (*.xlsx *.xls)")
            if not path:
                return

        try:
            df = pd.read_excel(path, sheet_name="SanPham", dtype=str)
            df.columns = [str(c).strip() for c in df.columns]
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Không đọc được file Excel: {e}")
            return

        # làm sạch tất cả cột trước
        for c in df.columns:
            df[c] = df[c].apply(self._clean_str)

        # chỉ map các cột có trong staging (KHÔNG có 'Tiến độ')
        col_map = {
            "Mã": "product_code",
            "Tên": "product_name",
            "SKU": "sku",
            "Trạng thái": "status",
            "Bộ sưu tập": "collection_name",
            "Sprint": "sprint_name",
            "Vải chính": "material_name",
            "Nhà CC vải": "supplier_name",
            "Xưởng": "factory_name",
        }
        df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

        # Nếu thiếu cột Tên thì dừng
        if "product_name" not in df.columns:
            QMessageBox.warning(self, "Thiếu cột", "Cần cột 'Tên' trong file."); return

        def _gen_base(s: str) -> str:
            s = (s or "").upper().replace(" ", "_")
            return "".join(ch for ch in s if ch.isalnum() or ch == "_") or "X"

        if "product_code" not in df.columns:
            # tự sinh toàn bộ mã khi file không có cột “Mã”
            seen = set(x["product_code"] for x in self.db.query("SELECT product_code FROM dbo.products", []))
            codes = []
            cnt = {}
            for _, r in df.iterrows():
                base = _gen_base(r.get("product_name", ""))
                cur = base
                k = base
                cnt[k] = cnt.get(k, 0)
                while cur in seen or cur in codes:
                    cnt[k] += 1
                    suf = f"_{cnt[k]}"
                    cur = (base[:128-len(suf)] + suf)
                codes.append(cur)
            df["product_code"] = codes
        else:
            # điền mã thiếu theo tên
            seen = set(x["product_code"] for x in self.db.query("SELECT product_code FROM dbo.products", []))
            used = set()
            def _fill(row):
                code = (row.get("product_code") or "").strip()
                if code: 
                    used.add(code.upper()); return code.upper()
                base = _gen_base(row.get("product_name", ""))
                cur = base; i = 1
                while cur.upper() in seen or cur.upper() in used:
                    suf = f"_{i}"; cur = base[:128-len(suf)] + suf; i += 1
                used.add(cur.upper()); return cur
            df["product_code"] = df.apply(_fill, axis=1)

        # giữ dữ liệu bổ sung để update sau staging (không đưa vào staging)
        extra = {}
        for i, r in df.iterrows():
            code = self._clean_str(r.get("product_code") or r.get("Mã"))
            if not code: continue
            extra[code.upper()] = {
                "planned_qty": self._clean_num(r.get("Kế hoạch SX") or df.iloc[i].get("Kế hoạch SX")),
                "factory_name": self._clean_str(r.get("Xưởng")        or df.iloc[i].get("Xưởng")),
                # "Tiến độ" bỏ hoàn toàn: lấy từ view khi hiển thị
            }

        # chuẩn hoá mã và trạng thái
        if "product_code" in df.columns:
            df["product_code"] = df["product_code"].apply(lambda x: x.upper() if x else None)
        allowed = self.db.get_allowed_product_statuses()
        if "status" in df.columns:
            df["status"] = df["status"].apply(lambda v: _normalize_status_input(v, allowed))

        # đảm bảo đủ cột staging
        for col in ["material_code","material_type","unit"]:
            if col not in df.columns: df[col] = None
        keep = ["product_code","product_name","sku","status",
                "collection_name","sprint_name",
                "material_code","material_name","material_type","unit","supplier_name",
                "factory_name"]
        df_stg = df[[c for c in keep if c in df.columns]].copy()

        # nạp staging và merge
        try:
            self.db.ensure_import_prereqs()
            self.db.truncate_staging()
            self.db.stage_products_df(df_stg)

            # 1) Thêm mới các mã chưa tồn tại
            n_ins = self.db.insert_new_products_via_sp()

            # 2) Mã trùng: hỏi xác nhận từng sản phẩm trước khi cập nhật
            rows_dup = self.db.query("""
SELECT
  p.product_code,
  p.product_name, p.sku, p.status,
  NULLIF(LTRIM(RTRIM(s.product_name)),'') AS new_product_name,
  NULLIF(LTRIM(RTRIM(s.sku)),'')          AS new_sku,
  NULLIF(LTRIM(RTRIM(s.status)),'')       AS new_status
FROM dbo.products p
JOIN dbo.stg_products s
  ON UPPER(p.product_code) COLLATE Latin1_General_CI_AI
   = UPPER(s.product_code) COLLATE Latin1_General_CI_AI
""")

            allowed = self.db.get_allowed_product_statuses()
            default_st = self.db.get_default_product_status()
            n_upd = 0
            apply_all = False

            from common import BUS
            for r in rows_dup:
                code = r["product_code"]
                old = {"product_name": r["product_name"] or "",
                       "sku": r["sku"] or "",
                       "status": (r["status"] or "").upper()}
                new = {"product_name": r["new_product_name"] or "",
                       "sku": r["new_sku"] or "",
                       "status": (r["new_status"] or "").upper()}

                # Nếu không có gì khác thì bỏ qua
                changed = any(new[k] and new[k].strip() != (old[k] or "").strip() for k in old.keys())
                if not changed:
                    continue

                do_update = True
                if not apply_all:
                    dlg = ProductUpdateConfirmDialog(code, old, new, self)
                    if dlg.exec() != QDialog.Accepted or not dlg.apply:
                        do_update = False
                    apply_all = dlg.apply_all

                if not do_update:
                    continue

                name = new["product_name"] or old["product_name"]
                sku  = new["sku"] or old["sku"]
                st   = new["status"] or old["status"]
                st   = st if (st and st in allowed) else (default_st or old["status"])

                try:
                    self.db.exec_proc("dbo.sp_upsert_product", [code, name, sku, st])
                    n_upd += 1
                    try:
                        BUS.data_changed.emit("products", "upsert", [], {"code": code})
                    except Exception:
                        pass
                except Exception as e:
                    QMessageBox.warning(self, "Cập nhật lỗi", f"{code}: {e}")

            n_col = self.db.update_product_collection_from_staging()
            n_spr = self.db.update_product_sprint_from_staging()
            n_main = self.db.apply_main_fabric_from_staging()  # đã fix per_unit_qty=1.0

            # Xưởng + kế hoạch SX từ staging
            n_fac_new = self.db.upsert_factories_from_staging()
            n_plan_set, n_fac_set = self.db.update_product_plan_factory_from_staging()

            # Thông báo cho các menu danh mục tự reload
            from common import BUS
            BUS.data_changed.emit("factories",  "import", [], {"inserted": int(n_fac_new), "linked": int(n_fac_set)})
            BUS.data_changed.emit("suppliers",  "import", [], {})  # NCC có thể thêm khi cắm vải chính
        except Exception as e:
            QMessageBox.critical(self, "Lỗi staging", f"Import staging thất bại:\n{e}")
            return

        # cập nhật bổ sung sau staging
        updated_extra, warns = 0, []
        for code, ex in extra.items():
            pid = self.db.product_id_by_code(code)
            if not pid: continue
            if ex.get("planned_qty") is not None and self._col_exists("dbo.products","planned_qty"):
                try:
                    self.db.execute("UPDATE dbo.products SET planned_qty=? WHERE id=?",
                                    [float(ex["planned_qty"]), int(pid)])
                    updated_extra += 1
                except Exception as e:
                    warns.append((code, f"Kế hoạch SX: {e}"))
            if ex.get("factory_name") and self._col_exists("dbo.products","factory_id"):
                try:
                    fid = self.get_or_create_factory(ex["factory_name"])
                    if fid:
                        self.db.execute("UPDATE dbo.products SET factory_id=? WHERE id=?",
                                        [int(fid), int(pid)])
                        updated_extra += 1
                except Exception as e:
                    warns.append((code, f"Xưởng: {e}"))

        self.search(ignore_filters=True)  # <— dùng bỏ lọc để thấy đầy đủ dữ liệu
        from common import BUS
        BUS.data_changed.emit("products","import",[],{
            "source":"excel","rows":int(len(df_stg)),
            "updated":int(n_upd),"inserted":int(n_ins),
            "collections_set":int(n_col),"sprints_set":int(n_spr),
            "main_fabric_set":int(n_main),"extra_updated":int(updated_extra),
            "factories_set":int(n_fac_new),"plan_set":int(n_plan_set),"factory_linked":int(n_fac_set)
        })
        msg = f"OK. Cập nhật {n_upd}, thêm {n_ins}, BSưu tập {n_col}, Sprint {n_spr}, Vải chính {n_main}, Xưởng {n_fac_new}, bổ sung {updated_extra}."
        if warns: msg += f"\nCảnh báo: {len(warns)}"
        QMessageBox.information(self, "Import", msg)

    def _clean_str(self, x):
        if x is None: return None
        try:
            import pandas as pd
            if isinstance(x, float) and pd.isna(x): return None
        except Exception:
            pass
        s = str(x).strip()
        return s if s and s.lower() not in ("nan","none","null","","nat") else None

    def _clean_num(self, x):
        s = self._clean_str(x)
        if not s: return None
        s = s.replace(",", "").replace("%","")
        try: return float(s)
        except: return None

    def _add_product(self):
        dlg = ProductDialog(self.db)  # <-- KHÔNG truyền parent
        if dlg.exec() == QDialog.Accepted:  # <-- dùng QDialog.Accepted
            try:
                code = dlg.ed_code.text().strip()
            except Exception:
                code = None
            self.search(ignore_filters=True)  # reload ngay danh sách
            if code:
                try:
                    BUS.data_changed.emit("products", "upsert", [], {"code": code})
                except Exception:
                    pass

    def import_excel(self):
        try:
            import pandas as pd
        except ImportError:
            QMessageBox.warning(self, "", "Cần cài pandas: pip install pandas"); return

        path, _ = QFileDialog.getOpenFileName(self, "Chọn Excel", "", "Excel (*.xlsx *.xls)")
        if not path: return

        df = pd.read_excel(path)  # đọc Excel thành DataFrame

        # Chuẩn hoá tên cột để map linh hoạt
        import unicodedata, os, math
        def norm(s: str) -> str:
            s = (s or "").strip().lower()
            s = unicodedata.normalize("NFD", s)
            s = "".join(ch for ch in s if not unicodedata.combining(ch))
            return " ".join(s.split())

        # Helper: ép ô Excel về chuỗi an toàn
        import pandas as pd
        def _cell_str(v) -> str:
            try:
                if pd.isna(v):
                    return ""
            except Exception:
                pass
            if v is None:
                return ""
            if isinstance(v, float):
                try:
                    if math.isnan(v):
                        return ""
                except Exception:
                    pass
                return str(int(v)) if v.is_integer() else str(v)
            return str(v).strip()

        cmap = {norm(c): c for c in df.columns}
        # Chấp nhận nhiều biến thể cho 2 cột bắt buộc
        col_code = next((cmap[k] for k in ("ma", "mã", "ma san pham", "ten ma na", "product code") if k in cmap), None)
        col_name = next((cmap[k] for k in ("ten", "tên", "product name", "ten san pham") if k in cmap), None)
        if not col_code or not col_name:
            QMessageBox.warning(self, "Thiếu cột", "Cần cột 'Mã' và 'Tên' trong file."); return

        # Tập mã đã có trong DB (UPPER)
        exist_rows = self.db.query("SELECT product_code FROM dbo.products", [])
        exist = {str(r["product_code"]).strip().upper() for r in exist_rows}

        # Đếm trùng ngay trong file (UPPER)
        from collections import Counter
        file_codes = []
        for _, r in df.iterrows():
            raw = r.get(col_code)
            code = "" if raw is None else str(raw).strip()
            file_codes.append(code.upper())
        dup_counter = Counter([c for c in file_codes if c])

        imported_ok = 0
        errors: list[tuple[int, str, str]] = []  # (row_no_Excel, code, reason)
        seen_in_run: set[str] = set()            # tránh upsert nhiều lần cùng một mã trong file

        # CÁC CỘT TUỲ CHỌN KHÁC (nếu có)
        col_img     = next((cmap[k] for k in ("hinh anh", "anh", "image") if k in cmap), None)
        col_matname = next((cmap[k] for k in ("ten vai", "vai chinh") if k in cmap), None)
        col_dmx1    = next((cmap[k] for k in ("dinh muc x1", "dinh muc", "dm x1") if k in cmap), None)
        col_status  = cmap.get("trang thai") or cmap.get("status")
        col_coll    = cmap.get("bo suu tap") or cmap.get("collection")

        # Helper: tìm collection id từ ô bất kỳ ("Tên (CODE)" hoặc mã/ tên)
        def get_coll_id(v):
            s = _cell_str(v)
            if not s:
                return None
            import re
            m = re.search(r"\(([^()]+)\)\s*$", s)
            code_or_name = m.group(1).strip() if m else s
            up = _cell_str(code_or_name).upper()
            code_norm = "".join(ch for ch in up if ch.isalnum() or ch == "_")
            row = self.db.query(
                "SELECT TOP 1 id FROM dbo.collections WHERE code=?",
                [code_norm]
            ) or self.db.query(
                "SELECT TOP 1 id FROM dbo.collections WHERE name=?",
                [s]
            )
            return int(row[0]["id"]) if row else None

        # Cache vật tư theo tên để link vải chính (tuỳ chọn)
        mats = self.db.list_materials()
        mats_by_name = {norm(m["material_name"]): m for m in mats}

        for i, r in df.iterrows():
            excel_row_no = i + 2  # +2 vì header là dòng 1
            raw_code = r.get(col_code)
            raw_name = r.get(col_name)
            code = _cell_str(raw_code).upper()
            name = _cell_str(raw_name)

            if not code:
                errors.append((excel_row_no, "", "Thiếu mã sản phẩm")); continue
            if code in exist:
                errors.append((excel_row_no, code, "Trùng với mã đã có trong hệ thống")); continue
            if dup_counter.get(code, 0) > 1:
                # trùng lặp ngay trong file
                if code in seen_in_run:
                    errors.append((excel_row_no, code, "Bị trùng nhiều dòng trong file")); continue
            if not name:
                errors.append((excel_row_no, code, "Thiếu tên sản phẩm")); continue

            try:
                # Xử lý trạng thái an toàn NaN -> chuỗi
                status_raw = _cell_str(r.get(col_status)) if col_status else ""
                status_code = "IDEATION" if not status_raw else normalize_status(status_raw)[0]

                # Collection (tuỳ chọn)
                coll_id = get_coll_id(r.get(col_coll)) if col_coll else None

                # Thêm sản phẩm với trạng thái và collection đã xử lý
                self.db.upsert_product(code, name, None, status_code, coll_id, None, None)
                pid = self.db.product_id_by_code(code)

                # Ảnh (tuỳ chọn): nếu cột ảnh có path hợp lệ
                if col_img:
                    ipath = r.get(col_img)
                    ipath = str(ipath).strip() if isinstance(ipath, str) else ""
                    if ipath and os.path.exists(ipath) and pid:
                        try:
                            self.db.add_product_image(int(pid), ipath, 1)
                        except Exception:
                            pass

                # Vải chính (tuỳ chọn)
                if col_matname and col_dmx1:
                    mat_name = r.get(col_matname)
                    per_unit = r.get(col_dmx1)
                    key = norm(str(mat_name)) if isinstance(mat_name, str) else ""
                    try:
                        per_unit = float(per_unit) if per_unit not in (None, "", "nan") else None
                    except Exception:
                        per_unit = None
                    m = mats_by_name.get(key)
                    if m and per_unit:
                        lines = [{
                            "material_code": m["material_code"],
                            "per_unit_qty": per_unit,
                            "wastage_pct": None,
                            "is_main_fabric": 1
                        }]
                        try:
                            self.db.bom_upsert(code, 1, None, None, lines)
                        except Exception:
                            pass

                imported_ok += 1
                seen_in_run.add(code)
                exist.add(code)  # tránh dòng sau trùng lại
            except Exception as e:
                errors.append((excel_row_no, code, f"Lỗi ghi DB: {e}"))

        # Cập nhật UI và báo cáo
        self.search()
        ProductImportErrorsDialog(imported_ok, errors, self).exec()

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

    # ----- Auto filter helpers -----
    def _ensure_filter_timer(self):
        if getattr(self, "_filter_timer", None): return
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(250)  # debounce
        self._filter_timer.timeout.connect(self.search)

    def _on_filter_changed(self, *args):
        self._ensure_filter_timer()
        self._filter_timer.start()
        self._refresh_clear_style()

    def _setup_auto_filter(self):
        self._ensure_filter_timer()
        widgets = [self.txt_kw, self.cmb_status, self.cmb_coll, self.cmb_sprint,
                   self.sp_min, self.sp_max, self.dt_from, self.dt_to]
        for w in widgets:
            if isinstance(w, QLineEdit):
                w.textChanged.connect(self._on_filter_changed)
                try: w.returnPressed.connect(self.search)
                except Exception: pass
            elif isinstance(w, QComboBox):
                w.currentIndexChanged.connect(self._on_filter_changed)
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                w.valueChanged.connect(self._on_filter_changed)
                try:
                    le = w.lineEdit()
                    if le is not None:
                        le.textChanged.connect(self._on_filter_changed)
                        le.editingFinished.connect(self._on_filter_changed)
                except Exception:
                    pass
            elif isinstance(w, QDateEdit):
                w.dateChanged.connect(self._on_filter_changed)
                try:
                    le = w.lineEdit()
                    if le:
                        le.editingFinished.connect(self._on_filter_changed)
                except Exception:
                    pass

    def _filters_active(self) -> bool:
        d = getattr(self, "_filter_defaults", {})
        if self.txt_kw.text().strip() != (d.get("kw", "") or ""): return True
        if self.cmb_status.currentIndex() != d.get("status_idx", 0): return True
        if self.cmb_coll.currentIndex() != d.get("coll_idx", 0): return True
        if self.cmb_sprint.currentIndex() != d.get("sprint_idx", 0): return True
        cur_min, cur_max = self._progress_values()
        if cur_min != d.get("min", PROG_MIN_DEFAULT): return True
        if cur_max != d.get("max", PROG_MAX_DEFAULT): return True
        if (self.dt_from.date().toString("yyyy-MM-dd") if self.dt_from else None) != d.get("from"): return True
        if (self.dt_to.date().toString("yyyy-MM-dd")   if self.dt_to   else None) != d.get("to"):   return True
        return False

    def _refresh_clear_style(self):
        if not hasattr(self, "btn_reset"): return
        self._update_clear_button()

    def _bus_connect(self):
        if not self._bus_connected:
            BUS.data_changed.connect(self._on_bus)
            self._bus_connected = True
        self._bus_reload_pending = False

    def _on_bus(self, entity, action, ids, fields):
        # React to product-related events as well as material/supplier changes
        if entity not in ("products", "materials", "suppliers"): return
        if self._bus_reload_pending: return
        self._bus_reload_pending = True
        QTimer.singleShot(150, lambda: self._do_bus_reload(action))

    def _do_bus_reload(self, action=None):
        self._bus_reload_pending = False
        if action in ("import", "upsert", "merge"):
            self.search(ignore_filters=True)  # <— đảm bảo UI không trống sau import
        else:
            self.search()

    def _pid_from_row(self, row: int) -> int | None:
        for c in range(self.tbl.columnCount()):
            it = self.tbl.item(row, c)
            if it is not None:
                v = it.data(Qt.UserRole)
                if v: return int(v)
        return None

    def _on_table_dbl(self, it):
        pid = self._pid_from_row(it.row())
        if pid: self._edit_product(int(pid))

    def closeEvent(self, e):
        if self._bus_connected:
            try: BUS.data_changed.disconnect(self._on_bus)
            except Exception: pass
            self._bus_connected = False
        super().closeEvent(e)


class ProductFormDialog(QDialog):
    def __init__(self, db: DatabaseManager, pid: int | None = None, read_only: bool = False, parent=None):
        super().__init__(parent); self.db=db; self.pid=pid; self.ro=read_only
        self.setWindowTitle("Sản phẩm"); self.resize(900, 640)
        self._ui(); self._load()
        
        # Kết nối BUS để tự reload menu khi có thay đổi
        self._bus_connected = True
        from common import BUS
        BUS.data_changed.connect(self._on_bus)

    def _ui(self):
        self.setWindowTitle("Chỉnh sửa sản phẩm")
        self.resize(1200, 760)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)


        # ---- VÙNG NỘI DUNG: form trái (3/4) + ô ảnh phải (1/4)
        content = QGridLayout(); content.setHorizontalSpacing(12); content.setVerticalSpacing(10)
        content.setColumnStretch(0, 3); content.setColumnStretch(1, 1)
        root.addLayout(content, 1)

        # Form trái
        left_card = QFrame(); left_card.setObjectName("LeftCard")
        left_card.setStyleSheet("QFrame#LeftCard{background:#fff;border:1px solid #e5e7eb;border-radius:8px;}")
        lf = QVBoxLayout(left_card); lf.setContentsMargins(12, 12, 12, 12); lf.setSpacing(10)

        # Thông tin cơ bản
        gb_basic = QGroupBox("Thông tin cơ bản"); gl = QFormLayout(gb_basic)
        gl.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        gl.setFormAlignment(Qt.AlignTop); gl.setHorizontalSpacing(12); gl.setVerticalSpacing(8)

        def add_row(name, label):
            w = getattr(self, name, None)
            if w is not None: gl.addRow(label, w)

        add_row("ed_code",       "Mã:")
        add_row("ed_name",       "Tên:")
        add_row("ed_sku",        "SKU:")
        add_row("cb_status",     "Trạng thái:")
        add_row("cb_collection", "Bộ sưu tập:")
        add_row("cb_sprint",     "Sprint:")

        lf.addWidget(gb_basic)

        # Liên kết thực thể sẵn có: Vải chính (BOM active)
        gb_rel = QGroupBox(" "); fl = QFormLayout(gb_rel)
        self.cb_main_fabric = QComboBox(self)
        self.lbl_fabric_sup = QLabel("")  # hiển thị NCC từ view v_product_main_fabric nếu có
        fl.addRow("Vải chính:", self.cb_main_fabric)
        fl.addRow("Nhà CC vải:", self.lbl_fabric_sup)
        lf.addWidget(gb_rel, 1)

        content.addWidget(left_card, 0, 0, 1, 1)

        # Ô ảnh phải, trên cùng
        right_card = QFrame(); right_card.setObjectName("RightCard")
        right_card.setStyleSheet("QFrame#RightCard{background:#fff;border:1px solid #e5e7eb;border-radius:8px;}")
        right_card.setMinimumWidth(320); right_card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        rv = QVBoxLayout(right_card); rv.setContentsMargins(12, 12, 12, 12); rv.setSpacing(8)
        self.img_preview = QLabel("Chưa có ảnh"); self.img_preview.setAlignment(Qt.AlignCenter)
        self.img_preview.setFixedHeight(240)
        self.img_preview.setStyleSheet("QLabel{background:#f9fafb;border:1px solid #e5e7eb;border-radius:6px;}")
        rv.addWidget(QLabel("Ảnh hiển thị")); rv.addWidget(self.img_preview, 1)
        content.addWidget(right_card, 0, 1, 1, 1)

        # Tabs chi tiết (giữ tab sẵn có nếu có)
        if not hasattr(self, "tabs"):
            self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 1)

        # Footer
        self.bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.bb.accepted.connect(self._on_save_clicked); self.bb.rejected.connect(self.reject)
        root.addWidget(self.bb)

        # sự kiện
        self.cb_main_fabric.currentIndexChanged.connect(self._on_main_fabric_changed)
        lst = getattr(self, "lst_img", None)
        if lst is not None:
            lst.currentItemChanged.connect(lambda *_: self._refresh_primary_preview(from_selection=True))

        QTimer.singleShot(0, self._refresh_primary_preview)
        self._expand_tabs()

        # tabs mở rộng tối đa
        self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # mỗi tab phải có layout riêng và margin = 0
        def _ensure_tab_layout(tab_widget, child):
            if tab_widget is None or child is None: return
            lay = QVBoxLayout(tab_widget)
            lay.setContentsMargins(0,0,0,0)
            lay.setSpacing(6)
            child.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            lay.addWidget(child)

        # các tab đã khai báo trước đó:
        _ensure_tab_layout(getattr(self, "tab_over", None), getattr(self, "tab_over_tbl", None))
        _ensure_tab_layout(getattr(self, "tab_img",  None), getattr(self, "lst_img", None))
        _ensure_tab_layout(getattr(self, "tab_bom",  None), getattr(self, "tbl_bom", None))
        _ensure_tab_layout(getattr(self, "tab_inv",  None), getattr(self, "tbl_inv", None))
        _ensure_tab_layout(getattr(self, "tab_wo",   None), getattr(self, "tbl_wo", None))

        # ưu tiên tabs chiếm không gian, footer vừa đủ
        # thứ tự: 0=header grid (form+ảnh), 1=tabs, 2=footer
        root = self.layout()
        root.setStretch(0, 0)
        root.setStretch(1, 1)
        root.setStretch(2, 0)

    def _load(self):
        # Tạo các widget form nếu chưa có
        if not hasattr(self, "ed_code"):
            self.ed_code = QLineEdit()
            self.ed_name = QLineEdit()
            self.ed_sku = QLineEdit()
            self.cmb_status = QComboBox()
            [self.cmb_status.addItem(x["name"], x["code"]) for x in self.db.list_status()]
            self.cmb_collection = QComboBox()
            self.cmb_collection.addItem("—", None)
            [self.cmb_collection.addItem(r["name"], r["id"]) for r in self.db.list_collections()]
            self.cmb_sprint = QComboBox()
            self.cmb_sprint.addItem("—", None)
            [self.cmb_sprint.addItem(r["name"], r["id"]) for r in self.db.list_sprints()]
            
            # Combobox xưởng sản xuất
            self.cb_factory = QComboBox()
            self.cb_factory.addItem("—", None)
            self._reload_factories_combo()
        
        # Tạo các tab nếu chưa có
        if self.tabs.count() == 0:
            # Tab 1: Cơ bản
            w1 = QWidget(); f1 = QFormLayout(w1)
            f1.addRow("Mã", self.ed_code); f1.addRow("Tên", self.ed_name); f1.addRow("SKU", self.ed_sku)
            f1.addRow("Trạng thái", self.cmb_status); f1.addRow("Collection", self.cmb_collection); f1.addRow("Sprint", self.cmb_sprint)
            
            # Xưởng sản xuất với nút tạo mới
            factory_row = QHBoxLayout()
            factory_row.addWidget(self.cb_factory, 1)
            self.btn_new_factory = QPushButton("➕ Xưởng")
            self.btn_new_factory.clicked.connect(self._new_factory)
            factory_row.addWidget(self.btn_new_factory)
            f1.addRow("Xưởng", factory_row)
            self.tabs.addTab(w1, "Cơ bản")
            
            # Tab 2: Tổng quan
            self.tab_over = QWidget(); self.tab_over_tbl = QTableWidget(0, 2, self.tab_over)
            self.tab_over_tbl.setHorizontalHeaderLabels(["Thuộc tính","Giá trị"])
            self.tabs.addTab(self.tab_over, "Tổng quan")
            
            # Tab 3: Hình ảnh
            w2 = QWidget(); self.tab_img = w2; v2 = QVBoxLayout(w2)
            self.drop_area = ImageDropArea(self._add_images_from_paths, self)
            v2.addWidget(self.drop_area)
            self.lst_img = QListWidget(); self.lst_img.setViewMode(QListWidget.IconMode); self.lst_img.setIconSize(QSize(160,160))
            hb = QHBoxLayout(); self.btn_add_img=QPushButton("Thêm ảnh"); self.btn_del_img=QPushButton("Xóa"); self.btn_primary=QPushButton("Đặt ảnh chính")
            hb.addWidget(self.btn_add_img); hb.addWidget(self.btn_del_img); hb.addWidget(self.btn_primary)
            v2.addWidget(self.lst_img); v2.addLayout(hb)
            self.btn_add_img.clicked.connect(self._add_img); self.btn_del_img.clicked.connect(self._del_img); self.btn_primary.clicked.connect(self._primary_img)
            self.tabs.addTab(w2, "Ảnh")
            
            # Tab 4: BOM (rút gọn, hiển thị dòng chính)
            self.tab_bom = QWidget(); self.tbl_bom = QTableWidget(0, 3, self.tab_bom)
            self.tbl_bom.setHorizontalHeaderLabels(["Mã NVL","Tên NVL","Nhà CC vải"])
            self.tabs.addTab(self.tab_bom, "BOM")
            
            # Tab 5: Tồn kho
            self.tab_inv = QWidget(); self.tbl_inv = QTableWidget(0, 2, self.tab_inv)
            self.tbl_inv.setHorizontalHeaderLabels(["Kho","Tồn"])
            self.tabs.addTab(self.tab_inv, "Tồn kho")
            
            # Tab 6: Lệnh SX
            self.tab_wo = QWidget(); self.tbl_wo = QTableWidget(0, 6, self.tab_wo)
            self.tbl_wo.setHorizontalHeaderLabels(["WO","Trạng thái","SL KH","Bắt đầu","Kết thúc","Xưởng"])
            self.tabs.addTab(self.tab_wo, "Lệnh SX")
            
            # (Loại bỏ BOMWidget để không phụ thuộc)
            
            # Tab 8: Lịch sử
            self.audit = QTextEdit(); self.audit.setReadOnly(True)
            self.tabs.addTab(self.audit, "Lịch sử")
            
            # Kết nối lại signal cho preview
            self.lst_img.currentItemChanged.connect(lambda *_: self._refresh_primary_preview(from_selection=True))

        if not self.pid: return
        
        # Load thông tin cơ bản
        r = self.db.query("SELECT * FROM dbo.products WHERE id=?", [int(self.pid)])[0]
        self.ed_code.setText(r.get("product_code") or ""); self.ed_name.setText(r.get("product_name") or ""); self.ed_sku.setText(r.get("sku") or "")
        ix = self.cmb_status.findData(r.get("status")); self.cmb_status.setCurrentIndex(max(0, ix))
        self._set_combo_by_value(self.cmb_collection, r.get("collection_id"))
        self._set_combo_by_value(self.cmb_sprint, r.get("sprint_id"))
        
        # 1) Tổng quan
        row = self.db.product_detail_by_id(int(self.pid))
        if row:
            r = row[0]
            items = [
                ("Mã", r.get("product_code")),
                ("Tên", r.get("product_name")),
                ("SKU", r.get("sku")),
                ("Trạng thái", r.get("status")),
                ("Tiến độ %", r.get("progress_pct")),
                ("Bộ sưu tập", r.get("collection_name")),
                ("Sprint", r.get("sprint_name")),
                ("Tạo lúc", str(r.get("created_at") or "")),
                ("Cập nhật", str(r.get("updated_at") or "")),
            ]
            self.tab_over_tbl.setRowCount(len(items))
            for i,(k,v) in enumerate(items):
                self.tab_over_tbl.setItem(i,0,QTableWidgetItem(str(k)))
                self.tab_over_tbl.setItem(i,1,QTableWidgetItem("" if v is None else str(v)))
        
        # 2) Ảnh (VARBINARY)
        imgs = self.db.query(
            "SELECT id, is_primary, mime, thumb, bytes FROM dbo.product_images "
            "WHERE product_id=? ORDER BY is_primary DESC, id DESC", [int(self.pid)]
        )
        self.lst_img.clear()
        for im in imgs:
            pm = _pm_from_blob(im.get("thumb") or im.get("bytes"))
            it = QListWidgetItem(QIcon(pm), f"#{im['id']}")
            it.setData(Qt.UserRole, int(im["id"]))
            if im.get("is_primary"): it.setText(f"★ {it.text()}")
            self.lst_img.addItem(it)
        
        # 3) BOM (vải chính)
        mfs = self.db.product_main_fabric(int(self.pid))
        self.tbl_bom.setRowCount(len(mfs))
        for i, mf in enumerate(mfs):
            self.tbl_bom.setItem(i,0,QTableWidgetItem(mf.get("material_code","")))
            self.tbl_bom.setItem(i,1,QTableWidgetItem(mf.get("material_name","")))
            self.tbl_bom.setItem(i,2,QTableWidgetItem(mf.get("fabric_supplier_name","")))
        
        # 4) Tồn kho (v_product_onhand)
        invs = self.db.product_onhand_by_product(int(self.pid))
        self.tbl_inv.setRowCount(len(invs))
        for i, iv in enumerate(invs):
            self.tbl_inv.setItem(i,0,QTableWidgetItem(str(iv.get("warehouse_id"))))
            self.tbl_inv.setItem(i,1,QTableWidgetItem(str(iv.get("qty_on_hand"))))
        
        # 5) Lệnh sản xuất (v_work_orders)
        code = row[0].get("product_code") if row else None
        wos = self.db.product_work_orders(code) if code else []
        self.tbl_wo.setRowCount(len(wos))
        for i, w in enumerate(wos):
            self.tbl_wo.setItem(i,0,QTableWidgetItem(str(w.get("wo_no"))))
            self.tbl_wo.setItem(i,1,QTableWidgetItem(str(w.get("status"))))
            self.tbl_wo.setItem(i,2,QTableWidgetItem(str(w.get("planned_qty"))))
            self.tbl_wo.setItem(i,3,QTableWidgetItem(str(w.get("planned_start") or "")))
            self.tbl_wo.setItem(i,4,QTableWidgetItem(str(w.get("planned_end") or "")))
            self.tbl_wo.setItem(i,5,QTableWidgetItem(str(w.get("factory_name") or "")))
        
        # VẢI CHÍNH
        # nạp danh mục NVL
        mats = self.db.list_materials()
        self.cb_main_fabric.blockSignals(True)
        self.cb_main_fabric.clear()
        for m in mats:
            self.cb_main_fabric.addItem(f"{m['material_code']} - {m['material_name']}", m["material_code"])
        self.cb_main_fabric.blockSignals(False)

        # chọn theo BOM active
        mfs = self.db.product_main_fabric(int(self.pid))
        cur_code = mfs[0]["material_code"] if mfs else None
        if cur_code:
            idx = self.cb_main_fabric.findData(cur_code)
            if idx >= 0: self.cb_main_fabric.setCurrentIndex(idx)
        # NCC từ view
        self.lbl_fabric_sup.setText(mfs[0].get("fabric_supplier_name","") if mfs else "")
        # preview ảnh
        self._refresh_primary_preview()

        # Lịch sử
        try:
            aud = self.db.query("SELECT TOP 200 action, at, details FROM dbo.audit_log WHERE entity='products' AND entity_id=? ORDER BY at DESC", [int(self.pid)])
            self.audit.setPlainText("\n".join([f"{a['at']}: {a['action']} {a['details']}" for a in aud]))
        except Exception:
            self.audit.setPlainText("")

        self._fit_tabs()
        self._expand_tabs()

    def _set_combo_by_value(self, cmb: QComboBox, val):
        for i in range(cmb.count()):
            if cmb.itemData(i)==val:
                cmb.setCurrentIndex(i); return

    def _on_main_fabric_changed(self):
        code = self.cb_main_fabric.currentData()
        if not code: return
        try:
            # đặt vải chính trong BOM active
            # self.ed_code: mã sản phẩm (giữ nguyên theo form sẵn có)
            pcode = self.ed_code.text().strip()
            if pcode:
                self.db.set_main_fabric(pcode, code)
                # cập nhật NCC hiển thị lại
                mf = self.db.product_main_fabric(int(self.pid))
                self.lbl_fabric_sup.setText(mf[0].get("fabric_supplier_name","") if mf else "")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _save(self):
        from PySide6.QtWidgets import QMessageBox
        code = " ".join(self.ed_code.text().split()).strip()
        name = self.ed_name.text().strip()
        pid  = getattr(self, "product_id", None)

        if self.db.product_code_exists(code, pid):
            QMessageBox.warning(self, "Mã trùng", "Mã sản phẩm đã tồn tại."); return

        pid = pid or self.db.product_create_or_get(code, name)

        sup_val = self.cb_main_supplier.currentData() if self.cb_main_supplier.currentIndex() >= 0 else None
        factory_val = self.cb_factory.currentData() if self.cb_factory.currentIndex() >= 0 else None
        supplier_id = self.db.resolve_supplier_id(sup_val or self.cb_main_supplier.currentText())
        factory_id  = self.db.resolve_factory_id(factory_val or self.cb_factory.currentText())
        status_code = self.cmb_status.currentData() if self.cmb_status.currentIndex() >= 0 else None
        coll_id     = self.cmb_collection.currentData() if self.cmb_collection.currentIndex() >= 0 else None

        self.db.product_update_fields(
            pid,
            product_name=name or code,
            factory_id=factory_id,
            default_supplier_id=supplier_id,
            status_code=status_code,
            collection_id=coll_id
        )
        self.product_id = pid  # giữ lại cho lần sửa tiếp

        # lưu vải chính + NCC ngay khi tạo
        mcode = None
        if hasattr(self, "cb_main_mat"):
            mcode = self.cb_main_mat.currentData() or self.cb_main_mat.currentText().strip() or None
        supplier_id = None
        if hasattr(self, "cb_main_supplier") and self.cb_main_supplier.currentIndex() >= 0:
            supplier_id = self.cb_main_supplier.currentData()

        if mcode:
            self.db.set_main_fabric(pid, code, mcode, supplier_id)

        QMessageBox.information(self, "Đã lưu", "Sản phẩm đã được lưu.")
        self.accept()

    def _add_img(self):
        if not self.pid:
            QMessageBox.warning(self, "", "Lưu sản phẩm trước khi thêm ảnh"); return
        paths, _ = QFileDialog.getOpenFileNames(self, "Chọn ảnh", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not paths: return

        has_img = bool(self.db._first("SELECT TOP 1 1 AS v FROM dbo.product_images WHERE product_id=?", [int(self.pid)]))
        errs = []
        for i, p in enumerate(paths):
            try:
                self.db.add_product_image(int(self.pid), p, 1 if (not has_img and i == 0) else 0)
            except Exception as e:
                errs.append(f"{p}: {e}")
        if errs:
            QMessageBox.warning(self, "Lỗi thêm ảnh", "\n".join(errs))
        self._load()

    def _add_images_from_paths(self, paths: list[str]):
        if not getattr(self, "pid", None):
            QMessageBox.warning(self, "", "Lưu sản phẩm trước khi thêm ảnh"); return
        has_img = bool(self.db._first(
            "SELECT TOP 1 1 FROM dbo.product_images WHERE product_id=?", [int(self.pid)]
        ))
        errs = []
        for i, p in enumerate(paths):
            try:
                self.db.add_product_image(int(self.pid), p, 1 if (not has_img and i == 0) else 0)
            except Exception as e:
                errs.append(f"{os.path.basename(p)}: {e}")
        if errs:
            QMessageBox.warning(self, "Lỗi thêm ảnh", "\n".join(errs))
        # reload UI + Kanban sẽ tự reload nếu bạn đã emit BUS trong add_product_image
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

    def _on_save_clicked(self):
        # Chuẩn hóa mã sản phẩm (gộp khoảng trắng)
        code = " ".join(self.ed_code.text().split())
        code = code.strip()
        self.ed_code.setText(code)  # đồng bộ UI
        
        # gọi hàm save hiện có nếu tồn tại, rồi đóng dialog
        for fn in ("save", "_save", "_do_save", "on_save"):
            f = getattr(self, fn, None)
            if callable(f):
                try:
                    res = f()
                    if res is False: return
                except Exception as e:
                    QMessageBox.critical(self, "Lỗi", str(e)); return
                break
        self.accept()

    def _refresh_primary_preview(self, from_selection: bool=False):
        pm = QPixmap()
        if from_selection and hasattr(self, "lst_img") and self.lst_img.currentItem():
            iid = self.lst_img.currentItem().data(Qt.UserRole)
            if iid:
                row = self.db.query("SELECT TOP 1 COALESCE(thumb,bytes) AS blob FROM dbo.product_images WHERE id=?", [int(iid)])
                if row and row[0].get("blob"): pm = pm_from_blob_safe(row[0]["blob"])
        if pm.isNull():
            try:
                blob = self.db.product_primary_image_blob(int(self.pid))
                pm = pm_from_blob_safe(blob)
            except Exception: pass
        if pm.isNull():
            self.img_preview.setText("Chưa có ảnh")
        else:
            self.img_preview.setPixmap(pm.scaled(self.img_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _expand_tabs(self):
        # Tab widget tự giãn
        if hasattr(self, "tabs"):
            self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.tabs.setContentsMargins(0, 0, 0, 0)

        def fit(tab_w, child):
            if not tab_w or not child: return
            # ép parent đúng tab để layout điều khiển kích thước
            child.setParent(tab_w)
            lay = tab_w.layout() or QVBoxLayout(tab_w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)
            child.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            child.setMinimumSize(0, 0)
            if getattr(child, "setSizeAdjustPolicy", None):
                child.setSizeAdjustPolicy(QAbstractScrollArea.AdjustIgnored)
            if isinstance(child, QTableWidget):
                try:
                    child.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
                    child.verticalHeader().setVisible(False)
                except Exception:
                    pass
            if child.parent() is tab_w and child not in [lay.itemAt(i).widget() for i in range(lay.count())]:
                lay.addWidget(child, 1)

        fit(getattr(self, "tab_over", None), getattr(self, "tab_over_tbl", None))
        fit(getattr(self, "tab_img",  None), getattr(self, "lst_img",      None))
        fit(getattr(self, "tab_bom",  None), getattr(self, "tbl_bom",      None))
        fit(getattr(self, "tab_inv",  None), getattr(self, "tbl_inv",      None))
        fit(getattr(self, "tab_wo",   None), getattr(self, "tbl_wo",       None))

        # tabs chiếm toàn bộ phần còn lại của dialog
        root = self.layout()
        if root and hasattr(self, "tabs"):
            for i in range(root.count()):
                root.setStretch(i, 0)
            for i in range(root.count()):
                w = root.itemAt(i).widget()
                if w is self.tabs:
                    root.setStretch(i, 1)
                    break

    def _ensure_tab(self, tab_w, child):
        if not tab_w or not child: return
        lay = tab_w.layout() or QVBoxLayout(tab_w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        child.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        child.setMinimumSize(0, 0)
        if child.parent() is not tab_w:
            lay.addWidget(child)

    def _fit_tabs(self):
        # nền trắng toàn dialog
        self.setAutoFillBackground(True)
        pal = self.palette(); pal.setColor(QPalette.Window, Qt.white); self.setPalette(pal)

        # tab widget giãn tối đa
        if hasattr(self, "tabs"):
            self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.tabs.setMinimumSize(0, 0)

        # phần tabs chiếm toàn bộ không gian còn lại
        root = self.layout()
        if root and hasattr(self, "tabs"):
            for i in range(root.count()):
                root.setStretch(i, 0)
            for i in range(root.count()):
                w = root.itemAt(i).widget()
                if w is self.tabs:
                    root.setStretch(i, 1)
                    break

        # mỗi tab con full-size
        self._ensure_tab(getattr(self, "tab_over", None), getattr(self, "tab_over_tbl", None))
        self._ensure_tab(getattr(self, "tab_img",  None), getattr(self, "lst_img",      None))
        self._ensure_tab(getattr(self, "tab_bom",  None), getattr(self, "tbl_bom",      None))
        self._ensure_tab(getattr(self, "tab_inv",  None), getattr(self, "tbl_inv",      None))
        self._ensure_tab(getattr(self, "tab_wo",   None), getattr(self, "tbl_wo",       None))

    def showEvent(self, e):
        super().showEvent(e)
        self._fit_tabs()
        self._expand_tabs()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # scale lại preview cho nét khi đổi kích thước
        self._refresh_primary_preview()
        self._fit_tabs()

    def _open_bom_widget(self):
        try:
            from bom import BOMWidget
            dlg = BOMWidget(self.db)
            # chọn đúng sản phẩm hiện tại
            code = self.ed_code.text().strip()
            if code and dlg.cb.findData(code) >= 0:
                dlg.cb.setCurrentIndex(dlg.cb.findData(code))
                dlg._on_pick_product()
            dlg.setWindowModality(Qt.ApplicationModal)
            dlg.show()
        except Exception:
            pass

    def closeEvent(self, e):
        if hasattr(self, '_bus_connected') and self._bus_connected:
            try: 
                from common import BUS
                BUS.data_changed.disconnect(self._on_bus)
            except Exception: 
                pass
            self._bus_connected = False
        super().closeEvent(e)

    def _on_bus(self, entity, action, ids, fields):
        """Xử lý sự kiện BUS để tự reload menu khi có thay đổi"""
        if entity == "suppliers":
            self._reload_suppliers_combo()
        if entity == "factories":
            self._reload_factories_combo()

    def _reload_suppliers_combo(self):
        """Reload combobox nhà cung cấp vải chính"""
        if not hasattr(self, 'cb_main_supplier'):
            return
            
        cur = self.cb_main_supplier.currentData()
        self.cb_main_supplier.blockSignals(True)
        self.cb_main_supplier.clear()
        
        try:
            suppliers = self.db.list_suppliers()
            for s in suppliers:
                self.cb_main_supplier.addItem(f"{s['supplier_code']} — {s['supplier_name']}", int(s['id']))
        except Exception:
            pass
            
        # Khôi phục lựa chọn nếu còn
        if cur is not None:
            for i in range(self.cb_main_supplier.count()):
                if self.cb_main_supplier.itemData(i) == cur:
                    self.cb_main_supplier.setCurrentIndex(i)
                    break
        self.cb_main_supplier.blockSignals(False)

    def _reload_factories_combo(self):
        """Reload combobox xưởng sản xuất"""
        if not hasattr(self, 'cb_factory'):
            return
            
        cur = self.cb_factory.currentData()
        self.cb_factory.blockSignals(True)
        self.cb_factory.clear()
        
        try:
            factories = self.db.list_factories_min()
            for f in factories:
                self.cb_factory.addItem(f["nm"], f["id"])
        except Exception:
            pass  # không làm vỡ dialog nếu DB chưa có dữ liệu
            
        # Khôi phục lựa chọn nếu còn
        if cur is not None:
            for i in range(self.cb_factory.count()):
                if self.cb_factory.itemData(i) == cur:
                    self.cb_factory.setCurrentIndex(i)
                    break
        self.cb_factory.blockSignals(False)

    def _code_from_name(self, name: str, maxlen: int = 32) -> str:
        import re
        s = (name or "").strip().upper()
        s = re.sub(r"\W+", "_", s, flags=re.UNICODE)
        s = re.sub(r"_+", "_", s).strip("_")
        return (s or "X")[:maxlen]

    def _unique_factory_code(self, name: str) -> str:
        base = self._code_from_name(name)
        if not self.db.query("SELECT 1 FROM dbo.factories WHERE factory_code=?", [base]):
            return base
        for i in range(1, 100):
            suf = f"_{i:02d}"
            cand = (base[:max(1, 32 - len(suf))] + suf)
            if not self.db.query("SELECT 1 FROM dbo.factories WHERE factory_code=?", [cand]):
                return cand
        raise RuntimeError("Không tạo được mã xưởng duy nhất.")

    def _reload_factories_and_select(self, new_id: int | None = None):
        """Reload combobox xưởng và chọn xưởng mới nếu có"""
        self._reload_factories_combo()
        if new_id:
            # chọn đúng item mới
            for i in range(self.cb_factory.count()):
                if self.cb_factory.itemData(i) == new_id:
                    self.cb_factory.setCurrentIndex(i)
                    break

    def _new_factory(self):
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        name, ok = QInputDialog.getText(self, "Thêm xưởng sản xuất", "Tên xưởng:")
        if not ok or not name.strip(): 
            return
        try:
            code = self._unique_factory_code(name)
            # dùng hàm DB hiện có. Nếu bạn có sp, exec_proc cũng được.
            cur = self.db._ensure_cursor()
            # ưu tiên SP nếu có:
            try:
                cur.execute("EXEC dbo.usp_factory_upsert ?, ?, ?, ?, ?, ?, ?",
                            (code, name.strip(), None, None, None, None, None))
            except Exception:
                cur.execute(
                    "INSERT INTO dbo.factories(factory_code,factory_name) VALUES(?,?)",
                    (code, name.strip())
                )
            self.db.cnxn.commit()
            rid = self.db.query("SELECT id FROM dbo.factories WHERE factory_code=?", [code])[0]["id"]
            self._reload_factories_and_select(int(rid))
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Tạo xưởng thất bại: {e}")