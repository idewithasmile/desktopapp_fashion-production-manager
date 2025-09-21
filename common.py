from typing import Any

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
        return bytes(v)  # pyodbc memoryview
    except Exception:
        return None

