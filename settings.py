import os
from urllib.parse import urlparse, parse_qs, unquote_plus
from dotenv import load_dotenv, find_dotenv

# Load thứ tự: .env -> .env.local (ghi đè nếu cùng khóa)
load_dotenv(find_dotenv(".env"), override=False)
load_dotenv(find_dotenv(".env.local"), override=True)

def _from_db_url(db_url: str) -> str:
    """Chuyển DB_URL kiểu SQLAlchemy (mssql+pyodbc://user:pass@host:port/db?driver=...) 
    thành ODBC connection string cho pyodbc.connect().
    Ví dụ:
    mssql+pyodbc://ACCOUNT:PASSWORD@localhost:14335/FashionDB?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=no&TrustServerCertificate=yes
    """
    u = urlparse(db_url)
    if not u.scheme.startswith("mssql"):
        raise ValueError("DB_URL must start with mssql+pyodbc:// …")
    user = unquote_plus(u.username) if u.username else None
    pwd = unquote_plus(u.password) if u.password else None
    host = u.hostname or "localhost"
    port = f",{u.port}" if u.port else ""
    import os
    database = (u.path or "/").lstrip("/")
    if not database:
        database = os.getenv("DB_NAME", "FashionDB")  # fallback cứng
    if database.lower() == "master":
        database = os.getenv("DB_NAME", "FashionDB")  # không cho dùng master
    q = {k: unquote_plus(v[0]) for k, v in parse_qs(u.query).items()}
    driver = q.pop("driver", "ODBC Driver 18 for SQL Server")
    creds = f"UID={user};PWD={pwd}" if user and pwd else "Trusted_Connection=yes"
    extras = ";".join(f"{k}={v}" for k, v in q.items())
    tail = f";{extras}" if extras else ""
    return f"DRIVER={{{driver}}};SERVER={host}{port};DATABASE={database};{creds}{tail}"

def build_connection_string() -> str:
    """Tạo ODBC connection string từ .env.
    Ưu tiên DB_URL. Nếu không có, dùng DB_SERVER/DB_NAME/DB_UID/DB_PWD/ODBC_DRIVER.
    Mặc định Encrypt=yes;TrustServerCertificate=yes khi không nêu rõ trong .env.
    """
    db_url = os.getenv("DB_URL")
    if db_url:
        cs = _from_db_url(db_url)
        if "Encrypt=" not in cs:
            cs += ";Encrypt=yes"
        if "TrustServerCertificate=" not in cs:
            cs += ";TrustServerCertificate=yes"
        return cs

    server = os.getenv("DB_SERVER", "localhost")
    database = os.getenv("DB_NAME", "FashionDB")
    driver = os.getenv("ODBC_DRIVER", "ODBC Driver 18 for SQL Server")
    uid = os.getenv("DB_UID")
    pwd = os.getenv("DB_PWD")
    security = "Encrypt=yes;TrustServerCertificate=yes"
    if uid and pwd:
        return f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};UID={uid};PWD={pwd};{security}"
    return f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};Trusted_Connection=yes;{security}"


def get_lang(default: str = "vi") -> str:
    return os.getenv("APP_LANG", default).lower()


def get_theme(default: str = "light") -> str:
    """Đọc chủ đề mặc định từ .env (APP_THEME=light|dark)."""
    v = os.getenv("APP_THEME", default).lower()
    return "light" if v == "light" else "dark"