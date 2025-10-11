from typing import Any
from PySide6.QtGui import QPalette, QColor, QPixmap
from PySide6.QtCore import QObject, Signal, QSettings, QSize, Qt

# 10 trạng thái theo quy trình đã chuẩn hoá trong DB
STATUSES = [
    ("REJECTED", "Không được duyệt"),
    ("IDEATION", "Ý tưởng"),
    ("APPROVED", "Được duyệt"),
    ("PATTERN_MAKING", "Đang lên rập"),
    ("SAMPLE_SEWING", "Đang may mẫu"),
    ("COUNTER_SAMPLE", "May mẫu đối"),
    ("WAITING_PRODUCTION", "Chờ sản xuất"),
    ("MANUFACTURING", "Đang sản xuất"),
    ("ON_SALE", "Đang kinh doanh"),
    ("DISCONTINUED", "Ngưng kinh doanh"),
]

STATUS_BG = {
    "REJECTED": "#ffebee",
    "IDEATION": "#e8f5e8",
    "APPROVED": "#e3f2fd",
    "PATTERN_MAKING": "#fff3e0",
    "SAMPLE_SEWING": "#f3e5f5",
    "COUNTER_SAMPLE": "#e0f2f1",
    "WAITING_PRODUCTION": "#fce4ec",
    "MANUFACTURING": "#fff8e1",
    "ON_SALE": "#e8f5e8",
    "DISCONTINUED": "#efebe9",
}

# Badge màu trạng thái (đầy đủ, dùng cho bảng)
STATUS_COLORS = {
    "REJECTED":"#e74c3c","IDEATION":"#7f8c8d","APPROVED":"#2ecc71",
    "PATTERN_MAKING":"#f5b27d","SAMPLE_SEWING":"#e67e22",
    "COUNTER_SAMPLE":"#f1c40f","WAITING_PRODUCTION":"#a3d5ff",
    "MANUFACTURING":"#3498db","ON_SALE":"#1e8449","DISCONTINUED":"#4b4b4b"
}

def scale_into_box(pix: QPixmap, box: QSize) -> QPixmap:
    if pix.isNull():
        return pix
    return pix.scaled(box, Qt.KeepAspectRatio, Qt.SmoothTransformation)

def to_bytes(v: Any) -> bytes | None:
    if v is None:
        return None
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    try:
        return bytes(v)
    except Exception:
        return None

# === Preferences singleton (runtime, không cần sửa code) ===
class Prefs(QObject):
    changed = Signal(str, object)

    def __init__(self, org="UngDungDesktop", app="FashionApp"):
        super().__init__()
        self._qs = QSettings(org, app)
        self._defaults = {
            "theme": "dark",          # "light" | "dark"
            "density": "compact",     # "compact" | "comfortable"
            "card_scale": 50,         # 40..100 (%)
            "kanban_compact": True,   # bool
            "show_header": True,      # bool
            "lang": "vi",
        }

    def _as_bool(self, v):
        return str(v).lower() in ("1","true","yes","on")

    def _norm_theme(self, v):
        s = str(v).lower()
        if s in ("light","dark"):
            return s
        # dữ liệu cũ có thể là bool
        return "light" if self._as_bool(v) else "dark"

    def get(self, key: str, *, default=None, typ=None):
        v = self._qs.value(key, default)
        if key == "theme":
            s = str(v).lower()
            if s in ("light", "dark"): return s
            return "light" if str(v).lower() in ("1","true","yes","on") else "dark"
        if typ is int:
            try: return int(v)
            except: return int(default or 0)
        if typ is bool:
            return self._as_bool(v)
        return v if v is not None else default

    def set(self, key: str, value):
        # lưu nguyên giá trị
        self._qs.setValue(key, value)
        # PHẢI emit đúng "value" (tránh lỗi gõ nhầm)
        self.changed.emit(key, value)

# tạo singleton
PREFS = Prefs()

THEMES = {
    "light": {
        "bg": "#F5F7FA", "bg_elev": "#FFFFFF",
        "text": "#1F2937", "subtext": "#4B5563",
        "border": "#E5E7EB",
        "border_strong": "#94a3b8",   # xám nhạt hơn cho viền dày ở light
        "primary": "#2563EB", "primary_text": "#FFFFFF",
        "accent": "#10B981",
        "hover": "#EEF2FF", "selection": "#DBEAFE",
        "danger": "#EF4444", "warning": "#F59E0B", "success": "#10B981",
        "scroll_bg": "#E5E7EB", "scroll_handle": "#9CA3AF"
    },
    "dark": {
        "bg": "#0F172A", "bg_elev": "#111827",
        "text": "#E5E7EB", "subtext": "#9CA3AF",
        "border": "#374151",
        "border_strong": "#cbd5e1",   # xám nhạt hơn cho viền dày ở dark
        "primary": "#60A5FA", "primary_text": "#0B1220",
        "accent": "#34D399",
        "hover": "#1F2937", "selection": "#1D4ED8",
        "danger": "#F87171", "warning": "#FBBF24", "success": "#34D399",
        "scroll_bg": "#111827", "scroll_handle": "#374151"
    },
}

def _density_css(mode: str) -> str:
    if str(mode).lower() == "compact":
        return """
        * { font-size: 12px; }
        QTabBar::tab, QPushButton, QLineEdit, QComboBox, QSpinBox { padding: 4px 8px; }
        QTableView::item, QTreeView::item { padding: 2px; }
        """
    return """
    * { font-size: 13px; }
    QTabBar::tab, QPushButton, QLineEdit, QComboBox, QSpinBox { padding: 6px 10px; }
    QTableView::item, QTreeView::item { padding: 4px; }
    """

def apply_theme(app, name: str):
    c = THEMES.get(str(name).lower(), THEMES["dark"])

    # QPalette
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(c["bg"]))
    pal.setColor(QPalette.Base, QColor(c["bg_elev"]))
    pal.setColor(QPalette.AlternateBase, QColor(c["bg"]))
    pal.setColor(QPalette.ToolTipBase, QColor(c["bg_elev"]))
    pal.setColor(QPalette.ToolTipText, QColor(c["text"]))
    pal.setColor(QPalette.Text, QColor(c["text"]))
    pal.setColor(QPalette.Button, QColor(c["bg_elev"]))
    pal.setColor(QPalette.ButtonText, QColor(c["text"]))
    pal.setColor(QPalette.WindowText, QColor(c["text"]))
    pal.setColor(QPalette.Link, QColor(c["primary"]))
    pal.setColor(QPalette.Highlight, QColor(c["selection"]))
    pal.setColor(QPalette.HighlightedText, QColor(c["text"]))
    app.setPalette(pal)

    # Stylesheet (áp dụng nền, chữ, border, hover, scrollbar, tab, menu, bảng…)
    css = f"""
    QWidget {{
        background: {c["bg"]};
        color: {c["text"]};
    }}
    QMainWindow, QDialog, QMenu, QMenuBar, QStatusBar {{
        background: {c["bg"]};
    }}
    QGroupBox, QFrame#Card, QFrame#KanbanColumn {{
        background: {c["bg_elev"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
    }}
    QLabel#KanbanHeader {{
        background: {c["primary"]};
        color: {c["primary_text"]};
        padding: 6px;
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
    }}
    QPushButton {{
        background: {c["bg_elev"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
    }}
    QPushButton:hover {{ background: {c["hover"]}; }}
    QPushButton:pressed {{ background: {c["selection"]}; }}
    QPushButton[primary="true"] {{
        background: {c["primary"]};
        color: {c["primary_text"]};
        border: none;
    }}
    QLineEdit, QComboBox, QSpinBox, QTextEdit {{
        background: {c["bg_elev"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        selection-background-color: {c["selection"]};
    }}
    QTabWidget::pane {{
        border: 1px solid {c["border"]};
        border-radius: 8px;
        background: {c["bg_elev"]};
    }}
    QTabBar::tab {{
        background: {c["bg_elev"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        border-bottom: none;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        padding: 6px 10px;
        margin-right: 4px;
    }}
    QTabBar::tab:selected {{ background: {c["hover"]}; }}
    QHeaderView::section {{
        background: {c["bg_elev"]};
        color: {c["subtext"]};
        border: 1px solid {c["border"]};
        padding: 6px;
    }}
    QTableView {{
        gridline-color: {c["border"]};
        selection-background-color: {c["selection"]};
        selection-color: {c["text"]};
        alternate-background-color: {c["bg"]};
        background: {c["bg_elev"]};
    }}
    QScrollBar:vertical {{
        background: {c["scroll_bg"]};
        width: 12px; margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {c["scroll_handle"]};
        min-height: 24px; border-radius: 6px;
    }}
    QScrollBar:horizontal {{
        background: {c["scroll_bg"]};
        height: 12px; margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {c["scroll_handle"]};
        min-width: 24px; border-radius: 6px;
    }}
    QToolTip {{
        background: {c["bg_elev"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        padding: 4px 6px;
    }}
    """
    # gộp thêm density
    css += _density_css(PREFS.get("density"))
    # >>> Viền dày cho CỘT và ITEM theo yêu cầu <<<
    css += f"""
    QFrame#KanbanColumn {{ border: 2px solid {c["border_strong"]}; }}
    QFrame#Card         {{ border: 2px solid {c["border_strong"]}; }}
    """
    # Thêm CSS ưu tiên cao nhất cho cột và item Kanban
    css += f"""
    /* reset chung để tránh double-frame */
    QScrollArea, QScrollArea QWidget {{ border: none; background: transparent; }}

    /* CỘT */
    QFrame#KanbanColumn {{
        background: {c["bg_elev"]};
        border: 1.5px solid {c["border_strong"]};
        border-radius: 10px;
        margin: 0px;
        padding: 0px;
    }}

    /* ITEM */
    QFrame#KanbanCard {{
        background: {c["bg_elev"]};
        border: 1.5px solid {c["border_strong"]};
        border-radius: 10px;
        padding: 6px;
    }}

    /* Header cột giữ màu, không che viền */
    QLabel#KanbanHeader {{
        background: {c["primary"]};
        color: {c["primary_text"]};
        border: none;
        border-top-left-radius: 10px;
        border-top-right-radius: 10px;
        padding: 6px;
    }}
    """
    app.setStyleSheet(css)

class EventBus(QObject):
    data_changed = Signal(str, str, list, dict)  # entity, action, ids, fields
    
    def notify(self, scope="app", action="refresh", ids=None, meta=None):
        if ids is None: ids=[]
        if meta is None: meta={}
        self.data_changed.emit(scope, action, ids, meta)

BUS = EventBus()

def notify(entity: str, action: str, ids=None, fields=None):
    BUS.data_changed.emit(entity, action, ids or [], fields or {})

def notify_product_change(*args):
    """
    Chấp nhận cả 2 kiểu gọi:
      - notify_product_change(action, ids=None, fields=None)
      - notify_product_change(entity, action, ids, fields)
    """
    if not args:
        return
    if len(args) >= 4:
        entity, action, ids, fields = args[0], args[1], args[2], args[3]
    else:
        entity, action = "products", args[0]
        ids    = args[1] if len(args) > 1 else []
        fields = args[2] if len(args) > 2 else {}
    notify(entity, action, ids, fields)

def connect_once(signal, slot, owner):
    key = f"_bus_{slot.__name__}_connected"
    if not getattr(owner, key, False):
        signal.connect(slot)
        setattr(owner, key, True)

def pm_from_blob_safe(blob) -> QPixmap:
    pm = QPixmap()
    if not blob: return pm
    try:
        data = bytes(blob)
        sig = data[:12]
        ok = (
            sig.startswith(b"\x89PNG\r\n\x1a\n") or
            sig[:3] == b"\xff\xd8\xff" or
            sig[:6] in (b"GIF87a", b"GIF89a") or
            sig[:2] == b"BM" or
            (sig[:4] == b"RIFF" and b"WEBP" in sig[:12])
        )
        if ok: pm.loadFromData(data)
    except Exception:
        pass
    return pm

