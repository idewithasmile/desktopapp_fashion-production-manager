from typing import Any
from PySide6.QtGui import QPalette, QColor
from PySide6.QtCore import QObject, Signal, QSettings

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
class AppPrefs(QObject):
    changed = Signal(str, object)  # key, value

    def __init__(self, org: str = "UngDungDesktop", app: str = "FashionApp") -> None:
        super().__init__()
        self._qs = QSettings(org, app)
        # default values
        self._defaults = {
            "theme": "dark",            # light | dark
            "density": "compact",       # compact | comfortable
            "card_scale": 90,            # 70..150 (%)
            "kanban_compact": True,      # bool
            "show_header": True,         # bool
            "lang": "vi",               # vi | en (dành cho tương lai)
        }

    def get(self, key: str):
        return self._qs.value(key, self._defaults.get(key))

    def set(self, key: str, value):
        self._qs.setValue(key, value)
        self.changed.emit(key, value)

PREFS = AppPrefs()

# === Theme engine ===
def apply_theme(app, theme: str = "dark") -> None:
    """Áp dụng theme light/dark ở mức QPalette. theme in {"light","dark"}."""
    theme = (theme or "dark").lower()
    if theme == "light":
        app.setPalette(app.style().standardPalette())
        app.setStyleSheet("")
        return

    # Dark palette theo khuyến nghị Qt
    p = QPalette()
    p.setColor(QPalette.Window, QColor(53, 53, 53))
    p.setColor(QPalette.WindowText, QColor(220, 220, 220))
    p.setColor(QPalette.Base, QColor(35, 35, 35))
    p.setColor(QPalette.AlternateBase, QColor(53, 53, 53))
    p.setColor(QPalette.ToolTipBase, QColor(220, 220, 220))
    p.setColor(QPalette.ToolTipText, QColor(220, 220, 220))
    p.setColor(QPalette.Text, QColor(220, 220, 220))
    p.setColor(QPalette.Button, QColor(53, 53, 53))
    p.setColor(QPalette.ButtonText, QColor(220, 220, 220))
    p.setColor(QPalette.BrightText, QColor(255, 0, 0))
    p.setColor(QPalette.Highlight, QColor(76, 175, 80))
    p.setColor(QPalette.HighlightedText, QColor(0, 0, 0))
    app.setPalette(p)

    # Một chút QSS để thanh tab và progress bar hài hoà
    app.setStyleSheet(
        """
        QTabBar::tab:selected{background:#4CAF50;color:white;font-weight:bold}
        QProgressBar{border:1px solid #555;border-radius:4px;text-align:center}
        QProgressBar::chunk{background:#4CAF50}
        """
    )

