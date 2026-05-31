# Python Fashion Manager

Ứng dụng quản lý sản xuất thời trang (PySide6 + SQL Server qua `pyodbc`).

## Chạy trên Ubuntu

### 1) Cài dependency hệ điều hành (ODBC)

`pyodbc` cần unixODBC + ODBC Driver for SQL Server.

- Cài `unixodbc` và `unixodbc-dev`
- Cài Microsoft ODBC Driver 18 for SQL Server (`msodbcsql18`)

> Lưu ý: Khi dùng Linux, nên dùng SQL Authentication (`DB_UID` / `DB_PWD` hoặc `DB_URL` có user/password), không phụ thuộc Windows Integrated Auth.

### 2) Tạo môi trường Python mới (không dùng lại `.venv` từ Windows)

- Python 3.11+ (khuyến nghị 3.12)
- Tạo virtual environment mới trên Ubuntu
- Cài package từ `requirements.txt`

### 3) Cấu hình biến môi trường

Sao chép `.env.example` thành `.env`, sau đó chỉnh thông tin DB.

Ví dụ dùng `DB_URL`:

`mssql+pyodbc://Account:Password@localhost:1433/FashionDB?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=no&TrustServerCertificate=yes`

### 4) Chạy ứng dụng

Chạy file `app.py` sau khi đã kích hoạt virtual environment.

## PostgreSQL local bằng Docker (mới)

Project đã thêm cấu hình Docker tại [docker-compose.yml](docker-compose.yml).

- Image: `postgres:15-alpine`
- Port host: `5433` (container `5432`)
- User/Password: `admin/admin`
- DB: `my_desktop_app`

Biến môi trường mẫu nằm trong [.env.example](.env.example) và đã có file [.env](.env) mặc định cho local.

Khi chạy migration ORM ban đầu, app sẽ có thể khởi động ở chế độ an toàn (offline hoặc migration mode) thay vì thoát ngay.

---

## Nguyên tắc để giữ đa nền tảng

1. Không commit thư mục môi trường ảo (`.venv/`), cache (`__pycache__/`), file build tạm.
2. Không hard-code đường dẫn kiểu Windows (`C:\\...`), dùng `pathlib.Path` hoặc `os.path.join`.
3. Không hard-code executable theo OS (`.exe`).
4. Tách cấu hình khỏi code qua `.env` (DB, theme, ngôn ngữ...).
5. Nếu dùng SQL Server trên Linux/macOS, ưu tiên SQL Authentication.

---

## Gợi ý nhanh cho dự án hiện tại

- `settings.py` đã hỗ trợ `DB_URL` và `ODBC Driver 18`.
- Nếu không khai báo user/password, chuỗi kết nối sẽ fallback `Trusted_Connection=yes` (phù hợp Windows hơn Linux).

Vì vậy khi chạy trên Ubuntu, nên luôn điền user/password trong `.env`.




