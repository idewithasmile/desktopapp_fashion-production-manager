import pyodbc
from typing import Any, Dict, Iterable, List, Optional
import pandas as pd, json, re
from settings import build_connection_string
from common import notify_product_change, notify

class DatabaseManager:
    def __init__(self, conn_str: str):
        self.connection_string = conn_str
        self.cnxn: Optional[pyodbc.Connection] = None
        self.cursor: Optional[pyodbc.Cursor] = None

    # ----- context manager cho transaction -----
    class _TxCursor:
        def __init__(self, manager):
            self._m = manager
            self._cur = manager._ensure_cursor()
        # Cho phép gọi y như cursor bình thường
        def __getattr__(self, name):  # proxy execute, fetch*, etc.
            return getattr(self._cur, name)
        # Nếu code cũ dùng cn.cursor(), trả lại chính nó
        def cursor(self):
            return self._cur
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            if exc_type is None:
                try: self._m.cnxn.commit()
                except Exception: pass
            else:
                try: self._m.cnxn.rollback()
                except Exception: pass
            return False  # không nuốt exception

    # ----- kết nối ổn định -----
    def connect(self):
        return self._TxCursor(self) if hasattr(self, "_TxCursor") else self._TxCursor(self)

    def close(self):
        try:
            if self.cursor: self.cursor.close()
        finally:
            if self.cnxn: self.cnxn.close()
        self.cursor = None; self.cnxn = None

    def _ensure_cursor(self) -> pyodbc.Cursor:
        if not self.cursor: 
            self.cnxn = pyodbc.connect(self.connection_string)
            self.cursor = self.cnxn.cursor()
        return self.cursor

    # ----- low-level -----
    def query(self, sql, params=None):
        cur = self._ensure_cursor()
        cur.execute(sql, params or [])
        while cur.description is None:
            if not cur.nextset():
                if self.cnxn: self.cnxn.commit()
                return []
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        if self.cnxn: self.cnxn.commit()
        return [dict(zip(cols, r)) for r in rows]

    # --- SEARCH VN: accent-aware / accent-insensitive ---
    @staticmethod
    def _vn_has_accent(text: str) -> bool:
        import unicodedata
        if not text:
            return False
        norm = unicodedata.normalize("NFD", text)
        return any(unicodedata.category(ch) == "Mn" for ch in norm)

    @staticmethod
    def _vn_like_clause(cols, kw):
        """
        Build a combined LIKE fragment that respects Vietnamese diacritics.
        When keyword has accents → use default collation, otherwise fall back to CI_AI.
        """
        kw = (kw or "").strip()
        if not kw:
            return "", []

        patt = f"%{kw}%"
        if DatabaseManager._vn_has_accent(kw):
            parts = [f"{c} LIKE ?" for c in cols]
            params = [patt] * len(cols)
        else:
            parts = [f"{c} COLLATE Vietnamese_CI_AI LIKE ?" for c in cols]
            params = [patt] * len(cols)

        return " AND (" + " OR ".join(parts) + ")", params

    # --- ADD: check column existence ---
    def has_col(self, table: str, col: str) -> bool:
        try:
            return bool(self.scalar(
                "SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID(?) AND name = ?",
                [table, col]
            ))
        except Exception:
            return False

    # NEW: factories list with optional cols + suppliers (built in Python, no STRING_AGG dependency)
    def list_factories_safe_with_suppliers(self, kw: str | None = None):
        has_phone  = self.has_col("dbo.factories", "phone")
        has_email  = self.has_col("dbo.factories", "email")
        has_addr   = self.has_col("dbo.factories", "address")
        has_cp     = self.has_col("dbo.factories", "contact_person")
        sel = [
            "f.id",
            "f.factory_code",
            "f.factory_name",
            ("f.contact_person" if has_cp else "CAST(NULL AS NVARCHAR(1)) AS contact_person"),
            ("f.phone" if has_phone else "CAST(NULL AS NVARCHAR(1)) AS phone"),
            ("f.email" if has_email else "CAST(NULL AS NVARCHAR(1)) AS email"),
            ("f.address" if has_addr else "CAST(NULL AS NVARCHAR(1)) AS address"),
        ]
        sql_parts = [
            f"SELECT {', '.join(sel)}",
            "FROM dbo.factories f",
        ]
        where = ["1=1"]
        args: list[str] = []
        cols = ["f.factory_code", "f.factory_name"]
        if has_cp:
            cols.append("f.contact_person")
        if has_phone:
            cols.append("f.phone")
        if has_email:
            cols.append("f.email")
        if has_addr:
            cols.append("f.address")
        frag, params = self._vn_like_clause(cols, kw)
        if frag:
            where.append(frag[5:])
            args.extend(params)
        sql_parts.append("WHERE " + " AND ".join(where))
        sql_parts.append("ORDER BY f.id DESC")
        facs = self.query("\n".join(sql_parts), args) or []
        # suppliers map
        suppliers_map = {}
        try:
            rows = self.query(
                "SELECT fs.factory_id, s.supplier_code, s.supplier_name "
                "FROM dbo.factory_suppliers fs "
                "JOIN dbo.suppliers s ON s.id = fs.supplier_id", []
            ) or []
            for r in rows:
                fid = int(r["factory_id"])
                suppliers_map.setdefault(fid, []).append(
                    f'{r.get("supplier_code") or ""} — {r.get("supplier_name") or ""}'.strip(" —")
                )
        except Exception:
            suppliers_map = {}
        # attach suppliers string
        for f in facs:
            fid = int(f["id"])
            # MỖI NHÀ CUNG CẤP TRÊN 1 DÒNG
            f["suppliers"] = "\n".join(suppliers_map.get(fid, []))
        return facs

    # === NEW: ensure factories optional column + M2M table with suppliers ===
    def ensure_factory_optional_cols(self):
        try:
            if not self.has_col("dbo.factories", "contact_person"):
                self.execute("ALTER TABLE dbo.factories ADD contact_person NVARCHAR(128) NULL")
        except Exception:
            pass
        try:
            self.execute("""
IF OBJECT_ID('dbo.factory_suppliers','U') IS NULL
BEGIN
    CREATE TABLE dbo.factory_suppliers(
        factory_id  INT NOT NULL,
        supplier_id INT NOT NULL,
        CONSTRAINT PK_factory_suppliers PRIMARY KEY CLUSTERED(factory_id, supplier_id),
        CONSTRAINT FK_fs_factory  FOREIGN KEY(factory_id)  REFERENCES dbo.factories(id)  ON DELETE CASCADE,
        CONSTRAINT FK_fs_supplier FOREIGN KEY(supplier_id) REFERENCES dbo.suppliers(id) ON DELETE CASCADE
    );
END
""")
        except Exception:
            pass

    # === NEW: minimal supplier list for checkbox ===
    def list_suppliers_min(self):
        return self.query("SELECT id, supplier_code, supplier_name FROM dbo.suppliers ORDER BY supplier_name ASC", [])

    # === NEW: get/set M2M suppliers of a factory ===
    def factory_suppliers_get(self, factory_id: int) -> list[int]:
        rows = self.query("SELECT supplier_id FROM dbo.factory_suppliers WHERE factory_id=?", [int(factory_id)])
        return [int(r["supplier_id"]) for r in rows] if rows else []

    def factory_suppliers_set(self, factory_id: int, supplier_ids: list[int]):
        self.execute("DELETE FROM dbo.factory_suppliers WHERE factory_id=?", [int(factory_id)])
        for sid in (supplier_ids or []):
            self.execute("INSERT INTO dbo.factory_suppliers(factory_id, supplier_id) VALUES(?,?)", [int(factory_id), int(sid)])

    # --- ADD: ensure optional columns for suppliers (safe, idempotent) ---
    def ensure_supplier_optional_cols(self):
        try:
            if not self.has_col("dbo.suppliers", "phone"):
                self.execute("ALTER TABLE dbo.suppliers ADD phone NVARCHAR(64) NULL")
            if not self.has_col("dbo.suppliers", "email"):
                self.execute("ALTER TABLE dbo.suppliers ADD email NVARCHAR(255) NULL")
            if not self.has_col("dbo.suppliers", "address"):
                self.execute("ALTER TABLE dbo.suppliers ADD address NVARCHAR(255) NULL")
        except Exception:
            # thiếu quyền -> bỏ qua (UI vẫn hoạt động nhờ truy vấn an toàn phía dưới)
            pass

    # --- ADD: safe supplier list (never references missing columns) ---
    def list_suppliers_safe(self, kw: str | None = None):
        has_phone  = self.has_col("dbo.suppliers", "phone")
        has_email  = self.has_col("dbo.suppliers", "email")
        has_addr   = self.has_col("dbo.suppliers", "address")
        sel_cols = [
            "s.id", "s.supplier_code", "s.supplier_name",
            ("s.phone"   if has_phone else "CAST(NULL AS NVARCHAR(1)) AS phone"),
            ("s.email"   if has_email else "CAST(NULL AS NVARCHAR(1)) AS email"),
            ("s.address" if has_addr  else "CAST(NULL AS NVARCHAR(1)) AS address"),
        ]
        sql_parts = [
            f"SELECT {', '.join(sel_cols)}",
            "FROM dbo.suppliers s",
        ]
        where = ["1=1"]
        params: list[str] = []
        cols = ["s.supplier_code", "s.supplier_name"]
        if has_phone:
            cols.append("s.phone")
        if has_email:
            cols.append("s.email")
        if has_addr:
            cols.append("s.address")
        frag, extra = self._vn_like_clause(cols, kw)
        if frag:
            where.append(frag[5:])
            params.extend(extra)
        sql_parts.append("WHERE " + " AND ".join(where))
        sql_parts.append("ORDER BY s.id DESC")
        return self.query("\n".join(sql_parts), params)

    # --- ADD: safe supplier by id (never references missing columns) ---
    def get_supplier_by_id_safe(self, supplier_id: int):
        has_phone  = self.has_col("dbo.suppliers", "phone")
        has_email  = self.has_col("dbo.suppliers", "email")
        has_addr   = self.has_col("dbo.suppliers", "address")
        sel_cols = ["id", "supplier_code", "supplier_name"]
        if has_phone: sel_cols.append("phone")
        if has_email: sel_cols.append("email")
        if has_addr:  sel_cols.append("address")
        rows = self.query(f"SELECT TOP 1 {', '.join(sel_cols)} FROM dbo.suppliers WHERE id=?", [supplier_id])
        return rows[0] if rows else None

    def execute(self, sql: str, params: Optional[list] = None) -> None:
        cur = self._ensure_cursor(); cur.execute(sql, params or []); self.cnxn.commit()

    def exec_proc(self, name: str, params: Iterable[Any] | None = None) -> None:
        cur = self._ensure_cursor()
        p = list(params or [])
        cur.execute(f"EXEC {name} " + ",".join(["?"]*len(p)) if p else f"EXEC {name}", p)
        # consume all result sets to avoid leaving cursor in intermediate state
        while cur.nextset():
            pass
        if self.cnxn: self.cnxn.commit()

    def exec_proc_scalar(self, name, params=None) -> int:
        cur = self._ensure_cursor()
        p = list(params or [])
        cur.execute(f"EXEC {name} " + ",".join("?"*len(p)) if p else f"EXEC {name}", p)
        val = self._fetch_scalar(cur)
        if self.cnxn: self.cnxn.commit()
        return val

    def _first(self, sql: str, params=None):
        rows = self.query(sql, params or []); return rows[0] if rows else None

    def _fetch_scalar(self, cur) -> int:
        while cur.description is None:
            if not cur.nextset():
                return 0
        row = cur.fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    def _split_schema_obj(self, name: str) -> tuple[str, str]:
        p = name.strip().strip("[]").split(".", 1)
        return (p[0], p[1]) if len(p) == 2 else ("dbo", p[0])

    def _obj_exists(self, name: str) -> bool:
        sch, obj = self._split_schema_obj(name)
        return bool(self.query(
            "SELECT 1 FROM sys.objects WHERE name=? AND schema_id=SCHEMA_ID(?)", [obj, sch]
        ))

    def _col_exists(self, table: str, col: str) -> bool:
        sch, obj = self._split_schema_obj(table)
        return bool(self.query("""
            SELECT 1
            FROM sys.columns c
            JOIN sys.objects o ON o.object_id=c.object_id
            WHERE o.name=? AND o.schema_id=SCHEMA_ID(?) AND c.name=?
        """, [obj, sch, col]))

    def set_main_fabric(self, *args):
        """
        Hỗ trợ 3 cách gọi:
          set_main_fabric(product_code, material_code)
          set_main_fabric(pid, product_code, material_code)
          set_main_fabric(pid, product_code, material_code, supplier_id)
        """
        # --- Chuẩn hoá tham số
        supplier_id = None
        if len(args) == 2:
            product_code, material_code = args
            r = self.query("SELECT id FROM dbo.products WHERE product_code=?", [product_code])
            if not r: return
            pid = int(r[0]["id"])
        elif len(args) == 3:
            pid, product_code, material_code = args
        elif len(args) == 4:
            pid, product_code, material_code, supplier_id = args
        else:
            raise TypeError("set_main_fabric: số tham số không hợp lệ")

        if not material_code: 
            return

        # --- Đảm bảo vật tư tồn tại
        r = self.query("SELECT id, default_supplier_id FROM dbo.materials WHERE material_code=?", [material_code])
        if r:
            mid = int(r[0]["id"])
        else:
            cur = self._ensure_cursor()
            cur.execute("INSERT INTO dbo.materials(material_code, material_name) VALUES(?,?)",
                        (material_code, material_code))
            self.cnxn.commit()
            mid = int(self.query("SELECT id FROM dbo.materials WHERE material_code=?", [material_code])[0]["id"])

        # --- Cập nhật default_supplier_id cho vật tư nếu có cột + có NCC
        has_col = lambda tbl, col: bool(self.query(
            "SELECT 1 FROM sys.columns WHERE object_id=OBJECT_ID(?) AND name=?",
            [tbl, col]
        ))
        if supplier_id and has_col('dbo.materials','default_supplier_id'):
            cur = self._ensure_cursor()
            cur.execute("UPDATE dbo.materials SET default_supplier_id=? WHERE id=?", (int(supplier_id), mid))
            self.cnxn.commit()

        # --- Ghi vào sản phẩm nếu có cột
        sets, vals = [], []
        if has_col('dbo.products','main_fabric_id'):
            sets.append("main_fabric_id=?"); vals.append(mid)
        if supplier_id and has_col('dbo.products','main_supplier_id'):
            sets.append("main_supplier_id=?"); vals.append(int(supplier_id))
        if sets:
            sql = f"UPDATE dbo.products SET {', '.join(sets)} WHERE id=?"
            vals.append(pid)
            cur = self._ensure_cursor(); cur.execute(sql, vals); self.cnxn.commit()

        # --- Đồng bộ BOM (ưu tiên SP nếu có)
        try:
            if self._proc_exists("sp_bom_upsert"):
                import json
                payload = json.dumps([{
                    "material_code": material_code,
                    "per_unit_qty": 1,
                    "wastage_pct": 0,
                    "is_main_fabric": 1
                }], ensure_ascii=False)
                self.exec_proc("sp_bom_upsert", [product_code, 1, payload])
            elif bool(self.query("SELECT 1 FROM sys.objects WHERE object_id=OBJECT_ID('dbo.bom_lines') AND type='U'")) \
                 and bool(self.query("SELECT 1 FROM sys.columns WHERE object_id=OBJECT_ID('dbo.bom_lines') AND name='product_id'")):
                cur = self._ensure_cursor()
                cur.execute("UPDATE dbo.bom_lines SET is_main_fabric=0 WHERE product_id=?", (pid,))
                cur.execute("""
                    MERGE dbo.bom_lines AS t
                    USING (SELECT ? AS product_id, ? AS material_id) s
                    ON t.product_id=s.product_id AND t.material_id=s.material_id
                    WHEN MATCHED THEN UPDATE SET is_main_fabric=1
                    WHEN NOT MATCHED THEN
                      INSERT(product_id, material_id, per_unit_qty, wastage_pct, is_main_fabric)
                      VALUES(s.product_id, s.material_id, 1, 0, 1);
                """, (pid, mid))
                self.cnxn.commit()
        except Exception:
            pass

    def resolve_supplier_id(self, v):
        if v is None: return None
        if isinstance(v, int): return v
        s = str(v).strip()
        if s.isdigit(): return int(s)
        r = self.query("SELECT id FROM dbo.suppliers WHERE supplier_code=? OR supplier_name=?", [s, s])
        if r: return int(r[0]["id"])
        # không có thì tạo mới
        return self.get_or_create_supplier(s)

    def resolve_factory_id(self, v):
        if v is None: return None
        if isinstance(v, int): return v
        s = str(v).strip()
        if s.isdigit(): return int(s)
        r = self.query("SELECT id FROM dbo.factories WHERE factory_code=? OR factory_name=?", [s, s])
        if r: return int(r[0]["id"])
        # không có thì tạo mới
        return self.get_or_create_factory(s)

    # ----- chuẩn bị import -----
    def ensure_material_defaults(self):
        self.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.default_constraints dc
          JOIN sys.columns c ON dc.parent_object_id=c.object_id AND dc.parent_column_id=c.column_id
          WHERE dc.parent_object_id=OBJECT_ID('dbo.materials') AND c.name='material_type')
        ALTER TABLE dbo.materials ADD CONSTRAINT DF_materials_type DEFAULT (N'FABRIC') FOR material_type;
        IF NOT EXISTS (SELECT 1 FROM sys.default_constraints dc
          JOIN sys.columns c ON dc.parent_object_id=c.object_id AND dc.parent_column_id=c.column_id
          WHERE dc.parent_object_id=OBJECT_ID('dbo.materials') AND c.name='unit')
        ALTER TABLE dbo.materials ADD CONSTRAINT DF_materials_unit DEFAULT (N'm') FOR unit;
        """)

    def ensure_import_staging(self):
        self.execute("""
        IF OBJECT_ID('dbo.stg_products','U') IS NULL
        CREATE TABLE dbo.stg_products(
            product_code    nvarchar(128) NULL,
            product_name    nvarchar(255) NULL,
            sku             nvarchar(128) NULL,
            status          nvarchar(64)  NULL,
            collection_name nvarchar(255) NULL,
            sprint_name     nvarchar(255) NULL,
            material_code   nvarchar(128) NULL,
            material_name   nvarchar(255) NULL,
            material_type   nvarchar(64)  NULL,
            unit            nvarchar(32)  NULL,
            supplier_name   nvarchar(255) NULL
        );
        """)  # không có progress/planned/factory/onhand
        
        self.execute("""
IF COL_LENGTH('dbo.stg_products','factory_name') IS NULL
  ALTER TABLE dbo.stg_products ADD factory_name nvarchar(255) NULL;
""")

    def ensure_import_helpers(self):
        # tạo bảng staging nếu thiếu
        self.ensure_import_staging()

        # --- Collections ---
        self.execute(r"""
IF OBJECT_ID(N'dbo.usp_Import_UpdateCollections','P') IS NOT NULL
  DROP PROCEDURE dbo.usp_Import_UpdateCollections;
""")
        self.execute(r"""
CREATE PROCEDURE dbo.usp_Import_UpdateCollections
AS
BEGIN
  SET NOCOUNT ON;

  IF OBJECT_ID('tempdb..#raw') IS NOT NULL DROP TABLE #raw;
  SELECT DISTINCT cname = NULLIF(LTRIM(RTRIM(collection_name)),'')
  INTO #raw
  FROM dbo.stg_products
  WHERE NULLIF(LTRIM(RTRIM(collection_name)),'') IS NOT NULL;

  DECLARE @HasCode bit = CASE WHEN EXISTS(
      SELECT 1 FROM sys.columns
      WHERE object_id=OBJECT_ID('dbo.collections') AND name='code' AND is_nullable=0
  ) THEN 1 ELSE 0 END;

  IF @HasCode = 1
  BEGIN
    IF OBJECT_ID('tempdb..#final') IS NOT NULL DROP TABLE #final;
    SELECT cname,
           base_code = LEFT(UPPER(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(cname,' ','_'),'-','_'),'/','_'),'.','_'),',','_')),64)
    INTO #final
    FROM #raw;

    INSERT INTO dbo.collections(code,name)
    SELECT f.base_code, f.cname
    FROM #final f
    WHERE NOT EXISTS (
      SELECT 1 FROM dbo.collections c
      WHERE c.code = f.base_code
         OR c.name COLLATE Latin1_General_CI_AI = f.cname COLLATE Latin1_General_CI_AI
    );
  END
  ELSE
  BEGIN
    INSERT INTO dbo.collections(name)
    SELECT r.cname
    FROM #raw r
    WHERE NOT EXISTS (
      SELECT 1 FROM dbo.collections c
      WHERE c.name COLLATE Latin1_General_CI_AI = r.cname COLLATE Latin1_General_CI_AI
    );
  END

  UPDATE p
     SET p.collection_id = c.id
  FROM dbo.products p
  JOIN dbo.stg_products s ON UPPER(p.product_code)=UPPER(s.product_code)
  JOIN dbo.collections c
    ON c.name COLLATE Latin1_General_CI_AI = s.collection_name COLLATE Latin1_General_CI_AI
  WHERE NULLIF(LTRIM(RTRIM(s.collection_name)),'') IS NOT NULL;

  SELECT @@ROWCOUNT;
END
""")

        # --- Sprints ---
        self.execute(r"""
IF OBJECT_ID(N'dbo.usp_Import_UpdateSprints','P') IS NOT NULL
  DROP PROCEDURE dbo.usp_Import_UpdateSprints;
""")
        self.execute(r"""
CREATE PROCEDURE dbo.usp_Import_UpdateSprints
AS
BEGIN
  SET NOCOUNT ON;

  IF OBJECT_ID('tempdb..#raw') IS NOT NULL DROP TABLE #raw;
  SELECT DISTINCT sname = NULLIF(LTRIM(RTRIM(sprint_name)),'')
  INTO #raw
  FROM dbo.stg_products
  WHERE NULLIF(LTRIM(RTRIM(sprint_name)),'') IS NOT NULL;

  INSERT INTO dbo.sprints(name)
  SELECT r.sname
  FROM #raw r
  WHERE NOT EXISTS (
    SELECT 1 FROM dbo.sprints sp
    WHERE sp.name COLLATE Latin1_General_CI_AI = r.sname COLLATE Latin1_General_CI_AI
  );

  UPDATE p
     SET p.sprint_id = sp.id
  FROM dbo.products p
  JOIN dbo.stg_products s ON UPPER(p.product_code)=UPPER(s.product_code)
  JOIN dbo.sprints sp
    ON sp.name COLLATE Latin1_General_CI_AI = s.sprint_name COLLATE Latin1_General_CI_AI
  WHERE NULLIF(LTRIM(RTRIM(s.sprint_name)),'') IS NOT NULL;

  SELECT @@ROWCOUNT;
END
""")

    def ensure_import_prereqs(self):
        self.ensure_material_defaults()
        self.ensure_import_staging()
        self.ensure_import_helpers()

    def truncate_staging(self):
        self.execute("TRUNCATE TABLE dbo.stg_products;")

    def stage_products_df(self, df):
        cur = self._ensure_cursor()
        def _s(x):
            try:
                import pandas as pd
                if x is None or (isinstance(x, float) and pd.isna(x)): return None
            except Exception:
                if x is None: return None
            s = str(x).strip()
            return s if s and s.lower() not in ("nan","none","null","","nat") else None

        cols = ["product_code","product_name","sku","status",
                "collection_name","sprint_name","material_code",
                "material_name","material_type","unit","supplier_name",
                "factory_name"]
        for c in cols:
            if c not in df.columns: df[c] = None
            df[c] = df[c].map(_s)

        rows = df[cols].values.tolist()
        q = ("INSERT INTO dbo.stg_products("
             "product_code,product_name,sku,status,collection_name,sprint_name,"
             "material_code,material_name,material_type,unit,supplier_name,factory_name) "
             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)")
        try:
            cur.setinputsizes([(pyodbc.SQL_WVARCHAR, 4000, 0)] * 12)
            cur.fast_executemany = True
            cur.executemany(q, rows); self.cnxn.commit()
        except pyodbc.Error:
            self.cnxn.rollback(); cur.fast_executemany = False
            cur.executemany(q, rows); self.cnxn.commit()

    # ----- nghiệp vụ import -----
    def get_allowed_product_statuses(self) -> set[str]:
        row = self._first("""
            SELECT cc.definition FROM sys.check_constraints AS cc
            WHERE cc.name='CK_products_status' AND cc.parent_object_id=OBJECT_ID('dbo.products');
        """, [])
        allowed = set()
        if row and row.get("definition"):
            allowed = {m.strip().upper() for m in re.findall(r"'([^']+)'", row["definition"])}
        if not allowed:
            rows = self.query("SELECT DISTINCT status FROM dbo.products WHERE status IS NOT NULL;", [])
            allowed = {(r["status"] or "").strip().upper() for r in rows if r.get("status")}
        return allowed

    def get_default_product_status(self) -> Optional[str]:
        row = self._first("""
        SELECT dc.definition
        FROM sys.default_constraints dc
        JOIN sys.columns c ON c.object_id=dc.parent_object_id AND c.column_id=dc.parent_column_id
        WHERE dc.parent_object_id=OBJECT_ID('dbo.products') AND c.name='status';
        """, [])
        if row and row.get("definition"):
            m = re.search(r"(?:DEFAULT\s*\()?\s*N?'([^']+)'\s*\)?", row["definition"], re.IGNORECASE)
            return m.group(1).strip().upper() if m else None
        return None

    def merge_update_products(self) -> int:
        cur = self._ensure_cursor()
        cur.execute(r"""
        SET NOCOUNT ON; DECLARE @n int=0;
        ;WITH S AS (
          SELECT
            UPPER(LTRIM(RTRIM(product_code))) COLLATE Latin1_General_CI_AI AS product_code,
            NULLIF(LTRIM(RTRIM(product_name)),'') AS product_name,
            NULLIF(LTRIM(RTRIM(sku)),'')          AS sku,
            NULLIF(LTRIM(RTRIM(status)),'')       AS status
          FROM dbo.stg_products
          WHERE product_code IS NOT NULL AND LTRIM(RTRIM(product_code))<>''
        )
        UPDATE p SET
          p.product_name = COALESCE(S.product_name, p.product_name),
          p.sku          = COALESCE(S.sku,          p.sku),
          p.status       = COALESCE(S.status,       p.status)
        FROM dbo.products p
        JOIN S ON UPPER(p.product_code) COLLATE Latin1_General_CI_AI = S.product_code;
        SET @n=@@ROWCOUNT; SELECT @n;
        """)
        n = int((cur.fetchone() or [0])[0]); self.cnxn.commit(); return n

    def insert_new_products_via_sp(self) -> int:
        allowed = self.get_allowed_product_statuses()
        default_status = self.get_default_product_status()
        rows = self.query("""
          SELECT s.product_code, s.product_name, s.sku, NULLIF(LTRIM(RTRIM(s.status)),'') AS status
          FROM dbo.stg_products s
          WHERE LTRIM(RTRIM(s.product_code))<>''
            AND NOT EXISTS (SELECT 1 FROM dbo.products p WHERE p.product_code=s.product_code)
        """)
        if not rows: return 0
        cur = self._ensure_cursor(); n=0
        for r in rows:
            st = (r["status"] or "").strip().upper() or None
            st = st if (st and st in allowed) else (default_status or None)
            cur.execute("EXEC dbo.sp_upsert_product ?, ?, ?, ?", r["product_code"], r["product_name"], r["sku"], st); n+=1
        self.cnxn.commit(); return n

    def update_product_collection_from_staging(self) -> int:
        self.ensure_import_helpers()
        return int(self.exec_proc_scalar("dbo.usp_Import_UpdateCollections") or 0)

    def update_product_sprint_from_staging(self) -> int:
        self.ensure_import_helpers()
        return int(self.exec_proc_scalar("dbo.usp_Import_UpdateSprints") or 0)

    # ----- domain helpers (giữ nguyên các methods cần thiết) -----
    def get_collections(self):
        sql = "SELECT id, code, name FROM dbo.collections WHERE active=1 ORDER BY code"
        return self.query(sql)

    def _proc_exists(self, name: str) -> bool:
        rows = self.query("SELECT 1 FROM sys.objects WHERE type='P' AND name=?", [name])
        return bool(rows)

    def scalar(self, sql: str, params=None):
        rows = self.query(sql, params or [])
        if not rows:
            return None
        return next(iter(rows[0].values()))

    def product_exists(self, code: str) -> bool:
        rows = self.query("SELECT 1 FROM dbo.products WHERE product_code=?", [code])
        return bool(rows)

    def product_code_used_by_other(self, code: str, product_id: int) -> bool:
        rows = self.query("SELECT 1 FROM dbo.products WHERE product_code=? AND id<>?", [code, product_id])
        return bool(rows)

    def product_id_by_code(self, code: str) -> int | None:
        rows = self.query("SELECT id FROM dbo.products WHERE product_code=?", [code])
        return int(rows[0]["id"]) if rows else None

    def product_code_exists(self, code: str, exclude_id: int | None = None) -> bool:
        sql = "SELECT 1 FROM dbo.products WHERE UPPER(product_code)=UPPER(?)"
        params = [code]
        if exclude_id:
            sql += " AND id<>?"
            params.append(int(exclude_id))
        return bool(self.query(sql, params))

    def product_create_or_get(self, code: str, name: str | None = None) -> int:
        code = (code or "").strip()
        nm = (name or code).strip() or code
        cur = self._ensure_cursor()

        # Tránh tạo trùng khi chạy song song
        row = cur.execute(
            "SELECT id FROM dbo.products WITH (UPDLOCK, HOLDLOCK) WHERE product_code=?",
            (code,)
        ).fetchone()
        if row:
            return int(row[0])

        # Lấy ID bằng OUTPUT ... INTO + NOCOUNT, rồi duyệt nextset tới SELECT kết quả
        sql = """
        SET NOCOUNT ON;
        DECLARE @t TABLE(id INT);
        INSERT INTO dbo.products(product_code, product_name)
          OUTPUT inserted.id INTO @t
          VALUES (?, ?);
        SELECT id FROM @t;
        """
        cur.execute(sql, (code, nm))

        # Một số trigger/informational result gây lệch result set -> nextset() tới SELECT
        while cur.description is None:
            if not cur.nextset():
                # fallback cuối cùng
                self.cnxn.commit()
                rid = self.query("SELECT id FROM dbo.products WHERE product_code=?", [code])[0]["id"]
                return int(rid)

        rid = int(cur.fetchone()[0])
        self.cnxn.commit()
        return rid

    def product_update_fields(self, pid: int, **fields) -> None:
        # Lấy danh sách cột thật của dbo.products
        cols = {r["name"] for r in self.query(
            "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('dbo.products')"
        )}

        # Map alias -> cột thực tế nếu có
        alias = {}
        if "supplier_id" in cols:
            alias["default_supplier_id"] = "supplier_id"
        if "main_supplier_id" in cols:
            alias["default_supplier_id"] = "main_supplier_id"
        if "status" in cols:
            alias["status_code"] = "status"
        if "state" in cols:
            alias["status_code"] = "state"

        # Chỉ cập nhật cột tồn tại, bỏ None
        sets, vals = [], []
        for k, v in fields.items():
            if v is None:
                continue
            col = alias.get(k, k)
            if col in cols:
                sets.append(f"{col}=?")
                vals.append(v)

        if not sets:
            return

        sql = f"UPDATE dbo.products SET {', '.join(sets)} WHERE id=?"
        vals.append(pid)
        cur = self._ensure_cursor()
        cur.execute(sql, vals)
        self.cnxn.commit()

    def collection_create(self, code: str, name: str) -> int | None:
        code = (code or "").strip().upper()
        name = (name or "").strip()
        if not code or not name:
            raise ValueError("Mã/Tên bộ sưu tập không được rỗng")
        if self.query("SELECT 1 FROM dbo.collections WHERE code=?", [code]):
            raise RuntimeError("Mã bộ sưu tập đã tồn tại")

        cur = self._ensure_cursor()
        try:
            if self._proc_exists("usp_collection_create"):
                cur.execute("EXEC usp_collection_create ?, ?", (code, name))
            else:
                cur.execute("INSERT INTO dbo.collections(code,name) VALUES (?,?)", (code, name))
            self.cnxn.commit()
        except pyodbc.IntegrityError:
            raise RuntimeError("Mã bộ sưu tập đã tồn tại")

        rid_row = self.query("SELECT id FROM dbo.collections WHERE code=?", [code])
        rid = int(rid_row[0]["id"]) if rid_row else None
        notify("collections", "create", [rid] if rid is not None else [], {"code": code})
        return rid

    def collection_rename(self, collection_id: int, new_name: str):
        self.execute("UPDATE dbo.collections SET name=? WHERE id=?", [new_name, collection_id])
        notify("collections", "rename", [collection_id], {"name": new_name})

    def collection_delete(self, collection_id: int):
        self.exec_proc("usp_collection_delete", [collection_id])
        notify("collections", "delete", [collection_id], {})

    def collection_delete_safe(self, collection_id: int):
        row = self.query("SELECT COUNT(1) AS n FROM dbo.products WHERE collection_id=?", [collection_id])
        n = int(row[0]["n"]) if row else 0
        if n > 0:
            raise RuntimeError("Bộ sưu tập không rỗng")
        self.exec_proc("usp_collection_delete", [collection_id])

    def kanban_products(self, collection_id: Optional[int] = None) -> List[Dict[str, Any]]:
        where = "WHERE p.collection_id=?" if collection_id else ""
        params = [collection_id] if collection_id else []

        sql = f"""
        SELECT 
            p.id, p.product_code, p.product_name, p.sku, p.status,
            p.progress_pct, p.collection_id,
            c.code AS collection_code, c.name AS collection_name,
            mf.material_name AS main_fabric,
            mf.fabric_supplier_name,
            bl.per_unit_qty,
            wo.planned_qty AS production_qty,
            f.factory_name,
            img.thumb AS image_data
        FROM dbo.v_products_with_progress p
        LEFT JOIN dbo.collections c ON c.id = p.collection_id
        LEFT JOIN dbo.product_boms b ON b.product_id = p.id AND b.is_active = 1
        LEFT JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id AND bl.is_main_fabric = 1
        LEFT JOIN dbo.v_product_main_fabric mf ON mf.product_id = p.id
        OUTER APPLY (
            SELECT TOP 1 w.planned_qty, w.factory_id
            FROM dbo.work_orders w
            WHERE w.product_id = p.id
            ORDER BY w.created_at DESC
        ) wo
        LEFT JOIN dbo.factories f ON f.id = wo.factory_id
        LEFT JOIN dbo.v_product_primary_image img ON img.product_id = p.id
        {where}
        ORDER BY p.status, p.collection_id, p.collection_order, p.product_code
        """
        return self.query(sql, params)

    def search_products(self, kw: str | None = None, status: str | None = None, coll_id: int | None = None,
                        sprint_id: int | None = None, prog_min: int = 0, prog_max: int = 100,
                        created_from: str | None = None, created_to: str | None = None, limit: int = 1000) -> list[dict]:
        sql = [
            f"""
            SELECT TOP ({int(limit)})
                p.id, p.product_code, p.product_name, p.sku, p.status,
                COALESCE(v.progress_pct, 0) AS progress,
                p.collection_id, c.name AS collection_name,
                p.sprint_id, sp.name AS sprint_name,
                img.thumb AS thumb,
                f.factory_name, f.phone AS factory_phone, f.email AS factory_email, f.address AS factory_address,
                p.created_at, p.updated_at,
                ISNULL(wo_planned.total_qty, 0) AS planned_qty
            FROM dbo.products p
            OUTER APPLY (
                SELECT SUM(w.qty) AS total_qty
                FROM dbo.work_orders w
                WHERE w.product_id = p.id
            ) AS wo_planned
            LEFT JOIN dbo.collections c ON c.id = p.collection_id
            LEFT JOIN dbo.sprints sp     ON sp.id = p.sprint_id
            LEFT JOIN dbo.factories f    ON f.id = p.factory_id
            LEFT JOIN dbo.v_products_with_progress v ON v.id = p.id
            LEFT JOIN dbo.v_product_primary_image img ON img.product_id = p.id
            WHERE 1=1
            """
        ]
        args: list[Any] = []
        if kw:
            sql.append("AND (p.product_code LIKE ? OR p.product_name LIKE ? OR p.sku LIKE ?)")
            like = f"%{kw}%"; args += [like, like, like]
        if status:
            sql.append("AND p.status=?"); args.append(status)
        if coll_id:
            sql.append("AND p.collection_id=?"); args.append(int(coll_id))
        if sprint_id:
            sql.append("AND p.sprint_id=?"); args.append(int(sprint_id))
        sql.append("AND COALESCE(v.progress_pct,0) BETWEEN ? AND ?"); args += [int(prog_min), int(prog_max)]
        sql.append("ORDER BY p.created_at DESC, p.id DESC")
        return self.query("\n".join(sql), args)

    def product_bom(self, product_code: str) -> List[Dict[str, Any]]:
        sql = """
        SELECT m.material_code, m.material_name, m.material_type, m.unit,
               bl.per_unit_qty, bl.wastage_pct, bl.is_main_fabric
        FROM dbo.products p
        JOIN dbo.product_boms b ON b.product_id = p.id AND b.is_active = 1
        JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id
        JOIN dbo.materials m ON m.id = bl.material_id
        WHERE p.product_code=?
        ORDER BY bl.is_main_fabric DESC, m.material_name
        """
        return self.query(sql, [product_code])

    def get_max_bom_version(self, product_code: str) -> int:
        sql = """
        SELECT COALESCE(MAX(b.version_no), 0) AS max_ver
        FROM dbo.product_boms b
        JOIN dbo.products p ON p.id=b.product_id
        WHERE p.product_code=?
        """
        rows = self.query(sql, [product_code])
        return int(rows[0]["max_ver"]) if rows else 0

    def material_by_code(self, material_code: str):
        rows = self.query(
            "SELECT material_code, material_name, material_type, unit FROM dbo.materials WHERE material_code=?",
            [material_code],
        )
        return rows[0] if rows else None

    def list_suppliers(self):
        cols = {r["name"] for r in self.query(
            "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('dbo.suppliers')"
        )}
        sel = ["id", "supplier_code", "supplier_name"]
        for opt in ("phone", "email", "address"):
            sel.append(opt if opt in cols else f"NULL AS {opt}")
        sql = f"SELECT {', '.join(sel)} FROM dbo.suppliers ORDER BY supplier_code"
        return self.query(sql)

    def supplier_upsert(self, supplier_id: int | None, supplier_code: str, supplier_name: str, phone: str | None = None, email: str | None = None, address: str | None = None):
        cols = ["supplier_code", "supplier_name"]
        vals: list = [supplier_code, supplier_name]
        if self.has_col("dbo.suppliers", "phone"):
            cols.append("phone"); vals.append(phone)
        if self.has_col("dbo.suppliers", "email"):
            cols.append("email"); vals.append(email)
        if self.has_col("dbo.suppliers", "address"):
            cols.append("address"); vals.append(address)

        if supplier_id:
            set_clause = ", ".join(f"{c}=?" for c in cols)
            self.execute(f"UPDATE dbo.suppliers SET {set_clause} WHERE id=?", [*vals, int(supplier_id)])
        else:
            placeholders = ",".join("?" for _ in cols)
            self.execute(f"INSERT INTO dbo.suppliers ({','.join(cols)}) VALUES ({placeholders})", vals)

        try:
            notify("suppliers", "upsert", [], {"code": supplier_code})
        except Exception:
            pass

    def supplier_delete(self, supplier_id: int):
        self.execute("DELETE FROM dbo.suppliers WHERE id=?", [supplier_id])
        notify("suppliers", "delete", [supplier_id], {})

    def list_warehouses(self):
        return self.query(
            "SELECT id, name AS warehouse_name, name AS warehouse_code, location "
            "FROM dbo.warehouses ORDER BY name"
        )

    def material_onhand(self, warehouse_id: int | None = None):
        sql = "SELECT * FROM dbo.v_material_onhand"
        return self.query(sql if warehouse_id is None else sql+" WHERE warehouse_id=?", [warehouse_id] if warehouse_id is not None else [])

    def product_onhand(self, warehouse_id: int | None = None):
        sql = "SELECT * FROM dbo.v_product_onhand"
        return self.query(sql if warehouse_id is None else sql+" WHERE warehouse_id=?", [warehouse_id] if warehouse_id is not None else [])

    def material_moves(self, material_code: str | None = None, warehouse_id: int | None = None, top: int = 500):
        where, p = [], []
        if material_code:
            where.append("m2.material_code=?"); p.append(material_code)
        if warehouse_id:
            where.append("mv.warehouse_id=?"); p.append(warehouse_id)
        sql = f"""
        SELECT TOP {top}
               mv.id,
               m2.material_code,
               m2.material_name,
               w.name AS warehouse_name,
               mv.warehouse_id,
               mv.qty,
               mv.unit_cost,
               mv.ref_type,
               mv.ref_id,
               mv.work_order_id,
               mv.note,
               mv.move_dt AS moved_at
        FROM dbo.material_moves mv
        JOIN dbo.materials m2   ON m2.id=mv.material_id
        JOIN dbo.warehouses w   ON w.id=mv.warehouse_id
        {"WHERE " + " AND ".join(where) if where else ""}
        ORDER BY mv.move_dt DESC, mv.id DESC
        """
        return self.query(sql, p)

    def product_moves(self, product_code: str | None = None, warehouse_id: int | None = None, top: int = 500):
        where, p = [], []
        if product_code:
            where.append("p.product_code=?"); p.append(product_code)
        if warehouse_id:
            where.append("mv.warehouse_id=?"); p.append(warehouse_id)
        sql = f"""
        SELECT TOP {top}
               mv.id,
               p.product_code,
               p.product_name,
               w.name AS warehouse_name,
               mv.warehouse_id,
               mv.qty,
               mv.unit_price,
               mv.ref_type,
               mv.ref_id,
               mv.work_order_id,
               mv.note,
               mv.move_dt AS moved_at
        FROM dbo.product_moves mv
        JOIN dbo.products   p ON p.id=mv.product_id
        JOIN dbo.warehouses w ON w.id=mv.warehouse_id
        {"WHERE " + " AND ".join(where) if where else ""}
        ORDER BY mv.move_dt DESC, mv.id DESC
        """
        return self.query(sql, p)

    def list_products_basic(self):
        return self.query("SELECT id, product_code, product_name FROM dbo.products ORDER BY product_code")

    def list_materials(self):
        return self.query("""
          SELECT id, material_code, material_name, material_type, unit, default_supplier_id
          FROM dbo.materials ORDER BY material_name
        """)

    def list_product_boms(self, product_code: str):
        sql = """
        SELECT b.id AS bom_id, b.version_no, b.is_active, b.supplier_id, s.supplier_name,
               COALESCE(b.note,'') AS note, COUNT(bl.id) AS line_count
        FROM dbo.products p
        JOIN dbo.product_boms b ON b.product_id=p.id
        LEFT JOIN dbo.suppliers s ON s.id=b.supplier_id
        LEFT JOIN dbo.product_bom_lines bl ON bl.bom_id=b.id
        WHERE p.product_code=?
        GROUP BY b.id,b.version_no,b.is_active,b.supplier_id,s.supplier_name,b.note
        ORDER BY b.is_active DESC, b.version_no DESC
        """
        return self.query(sql, [product_code])

    def get_active_bom_for_supplier(self, product_code: str, supplier_id: int | None):
        sql = """
        SELECT TOP(1) b.id AS bom_id, b.version_no, b.supplier_id, s.supplier_name, b.note
        FROM dbo.products p
        JOIN dbo.product_boms b ON b.product_id=p.id AND b.is_active=1
        LEFT JOIN dbo.suppliers s ON s.id=b.supplier_id
        WHERE p.product_code=? AND ( (b.supplier_id IS NULL AND ? IS NULL) OR b.supplier_id=? )
        ORDER BY b.version_no DESC
        """
        return self._first(sql, [product_code, supplier_id, supplier_id])

    def product_bom_with_supplier(self, product_code: str, supplier_id: int | None):
        sql = """
        SELECT m.material_code, m.material_name, m.material_type, m.unit,
               bl.per_unit_qty, bl.wastage_pct, bl.is_main_fabric
        FROM dbo.products p
        JOIN dbo.product_boms b ON b.product_id=p.id AND b.is_active=1
        JOIN dbo.product_bom_lines bl ON bl.bom_id=b.id
        JOIN dbo.materials m ON m.id=bl.material_id
        WHERE p.product_code=? AND ( (b.supplier_id IS NULL AND ? IS NULL) OR b.supplier_id=? )
        ORDER BY bl.is_main_fabric DESC, m.material_name
        """
        return self.query(sql, [product_code, supplier_id, supplier_id])

    def list_fabrics_of_supplier(self, supplier_id: int):
        return self.query("""
          SELECT material_code, material_name, unit
          FROM dbo.materials WHERE default_supplier_id=? ORDER BY material_code
        """, [int(supplier_id)])

    def set_material_supplier(self, material_code: str, supplier_id: int | None):
        self.execute("UPDATE dbo.materials SET default_supplier_id=? WHERE material_code=?",
                     [supplier_id, material_code])

    def active_bom_lines_of(self, product_code: str):
        sql = """
        SELECT m.material_code, bl.per_unit_qty, bl.wastage_pct, bl.is_main_fabric
        FROM dbo.products p
        JOIN dbo.product_boms b ON b.product_id=p.id AND b.is_active=1
        JOIN dbo.product_bom_lines bl ON bl.bom_id=b.id
        JOIN dbo.materials m ON m.id=bl.material_id
        WHERE p.product_code=?
        ORDER BY bl.is_main_fabric DESC, m.material_name
        """
        return self.query(sql, [product_code])

    def bom_upsert(self, product_code: str, version_no: int,
                   supplier_id: int | None, note: str | None, lines: list[dict]):
        import json
        payload = json.dumps(lines, ensure_ascii=False)
        # SP mới: (@product_code, @version_no, @supplier_id, @note, @lines_json)
        self.exec_proc("sp_bom_upsert", [product_code, version_no, supplier_id, note, payload])

    def upsert_product(self, code: str, name: str, sku: str | None, status: str,
                       collection_id: int | None = None, sprint_id: int | None = None, progress: int | None = None) -> None:
        try:
            self.exec_proc("sp_upsert_product", [code, name, sku, status, collection_id, sprint_id, progress])
        except Exception:
            self.exec_proc("sp_upsert_product", [code, name, sku, status])
        pid_row = self.query("SELECT TOP 1 id FROM dbo.products WHERE product_code= ?", [code])
        if pid_row:
            notify_product_change("products", "upsert", [int(pid_row[0]["id"])], {"code": code})

    def set_product_status_by_id(self, product_id: int, new_status: str) -> None:
        self.execute("UPDATE dbo.products SET status=? WHERE id=?", [new_status, product_id])
        notify_product_change("status_changed", [product_id], {"status": new_status})

    def update_product_field(self, product_id: int, field: str, value):
        allowed = {'product_name', 'sku'}
        if field not in allowed:
            raise ValueError('Field không được phép')
        self.execute(f"UPDATE dbo.products SET {field}=? WHERE id=?", [value, product_id])
        notify('products', 'update', [product_id], {field: value})

    def delete_product_by_id(self, product_id: int):
        self.execute('DELETE FROM dbo.products WHERE id=?', [product_id])
        notify('products', 'delete', [product_id], {})

    def insert_primary_image(self, product_id: int, image_bytes: bytes | None, mime: str | None = None, thumb_bytes: bytes | None = None) -> None:
        if not image_bytes:
            return
        import pyodbc
        mime = mime or "image/jpeg"
        with self.connect() as cn:
            cur = cn.cursor()
            cur.execute("DELETE FROM dbo.product_images WHERE product_id=?", product_id)
            cur.execute(
                """
                INSERT INTO dbo.product_images(product_id, is_primary, mime, bytes, thumb)
                VALUES(?, 1, ?, ?, ?)
                """,
                (product_id, mime, pyodbc.Binary(image_bytes), pyodbc.Binary(thumb_bytes or image_bytes)),
            )

    def list_unassigned_products(self):
        return self.query(
            "SELECT id, product_code, product_name FROM dbo.products WHERE collection_id IS NULL ORDER BY product_code"
        )

    def list_products_in_collection(self, collection_id: int):
        return self.query(
            "SELECT id, product_code, product_name, collection_order "
            "FROM dbo.products WHERE collection_id=? ORDER BY collection_order, product_code",
            [collection_id],
        )

    def assign_products_to_collection(self, collection_id: int, product_ids: List[int]):
        if not product_ids: return
        cur = self._ensure_cursor()
        base = cur.execute(
            "SELECT COALESCE(MAX(collection_order), 0) FROM dbo.products WHERE collection_id=?",
            (collection_id,)
        ).fetchval() or 0
        for i, pid in enumerate(product_ids, start=1):
            cur.execute(
                "UPDATE dbo.products SET collection_id=?, collection_order=? WHERE id=?",
                (collection_id, base + i, pid)
            )
        self.cnxn.commit()
        notify("products", "collection_assigned", product_ids, {"collection_id": collection_id})

    def remove_products_from_collection(self, product_ids: List[int]):
        if not product_ids: return
        marks = ",".join("?" * len(product_ids))
        cur = self._ensure_cursor()
        cur.execute(
            f"UPDATE dbo.products SET collection_id=NULL, collection_order=NULL WHERE id IN ({marks})",
            product_ids
        )
        self.cnxn.commit()
        notify("products", "collection_removed", product_ids, {})

    def reorder_collection(self, collection_id: int, ordered_product_ids: List[int]):
        if not ordered_product_ids: return
        cur = self._ensure_cursor()
        for idx, pid in enumerate(ordered_product_ids, start=1):
            cur.execute(
                "UPDATE dbo.products SET collection_order=? WHERE id=? AND collection_id=?",
                (idx, pid, collection_id)
            )
        self.cnxn.commit()
        notify("products", "collection_reordered", ordered_product_ids, {"collection_id": collection_id})

    def list_status(self):
        return [{"code": k, "name": k} for k in [
            "REJECTED","IDEATION","APPROVED","PATTERN_MAKING","SAMPLE_SEWING",
            "COUNTER_SAMPLE","WAITING_PRODUCTION","MANUFACTURING","ON_SALE","DISCONTINUED"
        ]]

    def list_collections(self):
        return self.query("SELECT id, code, name FROM dbo.collections ORDER BY name")

    def list_sprints(self):
        try:
            return self.query("SELECT id, code, name FROM dbo.sprints ORDER BY created_at DESC")
        except Exception:
            return []

    def add_product_image(self, product_id: int, path: str, is_primary: int = 0):
        import os, hashlib, pyodbc
        from PySide6.QtGui import QImage
        from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt

        img = QImage(path)
        if img.isNull():
            raise ValueError("Ảnh không hợp lệ")

        # full bytes
        ba_full = QByteArray()
        bf = QBuffer(ba_full); bf.open(QIODevice.WriteOnly)
        ext = os.path.splitext(path)[1].lower()
        fmt = "PNG" if ext == ".png" else "JPEG"
        mime = "image/png" if fmt == "PNG" else "image/jpeg"
        img.save(bf, fmt)
        data_full = bytes(ba_full)

        # thumbnail 256px
        timg = img.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        ba_th = QByteArray()
        bt = QBuffer(ba_th); bt.open(QIODevice.WriteOnly)
        timg.save(bt, "JPEG")
        data_th = bytes(ba_th)

        sha1 = hashlib.sha1(data_full).digest()
        w, h = img.width(), img.height()

        sql = """
        INSERT INTO dbo.product_images
          (product_id, is_primary, mime, bytes, thumb, width, height, sha1)
        VALUES
          (?,?,?,?,?,?,?,?)
        """
        self.execute(sql, [
            int(product_id), int(is_primary), mime,
            pyodbc.Binary(data_full), pyodbc.Binary(data_th),
            int(w), int(h), pyodbc.Binary(sha1)
        ])

        from common import notify
        notify("products", "image_added", [int(product_id)], {})

    def delete_product_image(self, image_id: int):
        return self.execute("DELETE FROM dbo.product_images WHERE id=?", [int(image_id)])

    def product_primary_image(self, product_id: int):
        candidates = ["image_url", "url", "image_path", "file_path", "path"]
        for col in candidates:
            try:
                rows = self.query(
                    f"SELECT TOP 1 {col} AS v FROM dbo.product_images WHERE product_id=? ORDER BY is_primary DESC, id DESC",
                    [int(product_id)]
                )
                if rows and rows[0].get("v"):
                    return rows[0]["v"]
            except Exception:
                continue
        return None

    def product_primary_image_blob(self, product_id: int):
        r = self.query(
            "SELECT TOP 1 COALESCE(thumb, bytes) AS blob "
            "FROM dbo.product_images WHERE product_id=? "
            "ORDER BY is_primary DESC, id DESC", [int(product_id)]
        )
        return r[0]["blob"] if r else None

    def _conn(self):
        return pyodbc.connect(self.connection_string, autocommit=False)

    def product_detail_by_id(self, pid: int):
        return self.query("""
            SELECT p.*, c.name AS collection_name, sp.name AS sprint_name, 
                   COALESCE(v.progress_pct,0) AS progress_pct
            FROM dbo.products p
            LEFT JOIN dbo.collections c ON c.id=p.collection_id
            LEFT JOIN dbo.sprints sp ON sp.id=p.sprint_id
            LEFT JOIN dbo.v_products_with_progress v ON v.id=p.id
            WHERE p.id=?
        """, [int(pid)])

    def product_onhand_by_product(self, pid: int):
        return self.query("""
            SELECT warehouse_id, qty_on_hand 
            FROM dbo.v_product_onhand WHERE product_id=? 
            ORDER BY warehouse_id
        """, [int(pid)])

    def material_onhand_by_warehouse(self, warehouse_id: int | None = None):
        where, p = "", []
        if warehouse_id is not None:
            where, p = "WHERE v.warehouse_id=?", [int(warehouse_id)]
        sql = f"""
        SELECT w.name AS warehouse_name,
               m.material_code, m.material_name, m.unit,
               SUM(v.qty_on_hand) AS onhand_qty
        FROM dbo.v_material_onhand v
        JOIN dbo.materials  m ON m.id = v.material_id
        JOIN dbo.warehouses w ON w.id = v.warehouse_id
        {where}
        GROUP BY w.name, m.material_code, m.material_name, m.unit
        ORDER BY m.material_code
        """
        return self.query(sql, p)

    def product_onhand_by_warehouse(self, warehouse_id: int | None = None):
        where, p = "", []
        if warehouse_id is not None:
            where, p = "WHERE v.warehouse_id=?", [int(warehouse_id)]
        sql = f"""
        SELECT w.name AS warehouse_name,
               p.product_code, p.product_name,
               SUM(v.qty_on_hand) AS onhand_qty
        FROM dbo.v_product_onhand v
        JOIN dbo.products   p ON p.id = v.product_id
        JOIN dbo.warehouses w ON w.id = v.warehouse_id
        {where}
        GROUP BY w.name, p.product_code, p.product_name
        ORDER BY p.product_code
        """
        return self.query(sql, p)

    def product_work_orders(self, product_code: str):
        return self.query("""
            SELECT id, wo_no, status, planned_qty, planned_start, planned_end,
                   factory_code, factory_name
            FROM dbo.v_work_orders
            WHERE product_code=?
            ORDER BY planned_start DESC, id DESC
        """, [str(product_code)])

    def product_main_fabric(self, product_id: int):
        return self.query("""
            SELECT material_code, material_name, fabric_supplier_name
            FROM dbo.v_product_main_fabric WHERE product_id=?
        """, [int(product_id)])


    def work_orders_for_timeline(self, factory_id: int | None = None,
                                 date_from: str | None = None,
                                 date_to: str | None = None) -> list[dict]:
        where, p = [], []
        if factory_id:
            where.append("w.factory_id = ?"); p.append(int(factory_id))
        if date_from:
            where.append("ISNULL(w.planned_end, w.planned_start) >= ?"); p.append(date_from)
        if date_to:
            where.append("ISNULL(w.planned_start, w.planned_end) <= ?"); p.append(date_to)
        where_sql = "WHERE " + " AND ".join(where) if where else ""
        sql = f"""
            SELECT w.id            AS wo_id,
                   w.wo_no,
                   w.product_id,
                   p.product_code, p.product_name,
                   w.factory_id,   f.factory_name,
                   w.planned_qty,
                   w.planned_start, w.planned_end,
                   w.status
            FROM dbo.work_orders w
            JOIN dbo.products  p ON p.id = w.product_id
            JOIN dbo.factories f ON f.id = w.factory_id
            {where_sql}
            ORDER BY f.factory_name, ISNULL(w.planned_start, w.planned_end), p.product_code
        """
        return self.query(sql, p)

    def update_work_order_dates(self, wo_id: int, planned_start: str | None, planned_end: str | None) -> None:
        self.execute("UPDATE dbo.work_orders SET planned_start=?, planned_end=? WHERE id=?",
                     [planned_start, planned_end, int(wo_id)])

    def set_work_order_status(self, wo_id: int, status: str) -> None:
        self.execute("UPDATE dbo.work_orders SET status=? WHERE id=?", [status, int(wo_id)])

    def update_work_order_qty(self, wo_id: int, qty: float) -> None:
        self.execute("UPDATE dbo.work_orders SET planned_qty=? WHERE id=?", [qty, int(wo_id)])

    def try_update_product_plan_qty(self, product_id: int):
        """
        Cập nhật cột planned_qty của products = tổng qty của tất cả work_orders cùng product_id.
        Nếu DB chưa có cột này thì chỉ log cảnh báo, KHÔNG làm app crash.
        """
        sql = """
        UPDATE p
        SET planned_qty = ISNULL(q.total_qty, 0)
        FROM dbo.products AS p
        LEFT JOIN (
            SELECT product_id, SUM(planned_qty) AS total_qty
            FROM dbo.work_orders
            GROUP BY product_id
        ) AS q
            ON q.product_id = p.id
        WHERE p.id = ?
        """
        try:
            self.execute(sql, [int(product_id)])
        except Exception as e:
            print("WARN planned_qty update failed:", e)

    def auto_update_work_order_statuses(self) -> int:
        """
        Update work_orders.status based on current date.
        Rules (evaluated in order):
          - DONE: if planned_end <= today
          - IN_PROGRESS: if planned_start <= today <= planned_end
          - PLANNED: if planned_start > today
          - LATE: if planned_end < today (and not DONE)

        Returns number of rows affected.
        """
        cur = self._ensure_cursor()
        # Use CAST(... AS date) to ignore time portion
        sql = r"""
        UPDATE dbo.work_orders
        SET status = CASE
            WHEN planned_end IS NOT NULL AND CAST(planned_end AS date) <= CAST(GETDATE() AS date) THEN 'DONE'
            WHEN planned_start IS NOT NULL AND planned_end IS NOT NULL
                 AND CAST(planned_start AS date) <= CAST(GETDATE() AS date)
                 AND CAST(planned_end AS date) >= CAST(GETDATE() AS date) THEN 'IN_PROGRESS'
            WHEN planned_start IS NOT NULL AND CAST(planned_start AS date) > CAST(GETDATE() AS date) THEN 'PLANNED'
            WHEN planned_end IS NOT NULL AND CAST(planned_end AS date) < CAST(GETDATE() AS date) THEN 'LATE'
            ELSE status
        END
        """
        cur.execute(sql)
        n = cur.rowcount if hasattr(cur, 'rowcount') else 0
        try:
            self.cnxn.commit()
        except Exception:
            pass
        return int(n or 0)

    def dedupe_collections(self):
        sql = r"""
        ;WITH C AS (
          SELECT c.id, c.name,
                 CASE
                   WHEN RIGHT(LTRIM(RTRIM(c.name)),1) BETWEEN '0' AND '9'
                        AND CHARINDEX('_', REVERSE(LTRIM(RTRIM(c.name)))) > 0
                        AND TRY_CONVERT(int, RIGHT(LTRIM(RTRIM(c.name)), CHARINDEX('_', REVERSE(LTRIM(RTRIM(c.name)))) - 1)) IS NOT NULL
                   THEN LEFT(LTRIM(RTRIM(c.name)), LEN(LTRIM(RTRIM(c.name))) - CHARINDEX('_', REVERSE(LTRIM(RTRIM(c.name)))))
                   ELSE LTRIM(RTRIM(c.name))
                 END AS base_name
          FROM dbo.collections c
        ),
        G AS (
          SELECT id, name, base_name,
                 MIN(id) OVER (PARTITION BY LOWER(base_name COLLATE Latin1_General_CI_AI)) AS keep_id
          FROM C
        )
        UPDATE p SET p.collection_id = g.keep_id
        FROM dbo.products p
        JOIN G g ON g.id = p.collection_id
        WHERE g.id <> g.keep_id;

        DELETE c
        FROM dbo.collections c
        JOIN G g ON g.id = c.id
        WHERE g.id <> g.keep_id
          AND NOT EXISTS (SELECT 1 FROM dbo.products p WHERE p.collection_id = c.id);
        """
        self.execute(sql)

    def dedupe_sprints(self):
        sql = r"""
        ;WITH C AS (
          SELECT sp.id, sp.name,
                 CASE
                   WHEN RIGHT(LTRIM(RTRIM(sp.name)),1) BETWEEN '0' AND '9'
                        AND CHARINDEX('_', REVERSE(LTRIM(RTRIM(sp.name)))) > 0
                        AND TRY_CONVERT(int, RIGHT(LTRIM(RTRIM(sp.name)), CHARINDEX('_', REVERSE(LTRIM(RTRIM(sp.name)))) - 1)) IS NOT NULL
                   THEN LEFT(LTRIM(RTRIM(sp.name)), LEN(LTRIM(RTRIM(sp.name))) - CHARINDEX('_', REVERSE(LTRIM(RTRIM(sp.name)))))
                   ELSE LTRIM(RTRIM(sp.name))
                 END AS base_name
          FROM dbo.sprints sp
        ),
        G AS (
          SELECT id, name, base_name,
                 MIN(id) OVER (PARTITION BY LOWER(base_name COLLATE Latin1_General_CI_AI)) AS keep_id
          FROM C
        )
        UPDATE p SET p.sprint_id = g.keep_id
        FROM dbo.products p
        JOIN G g ON g.id = p.sprint_id
        WHERE g.id <> g.keep_id;

        DELETE sp
        FROM dbo.sprints sp
        JOIN G g ON g.id = sp.id
        WHERE g.id <> g.keep_id
          AND NOT EXISTS (SELECT 1 FROM dbo.products p WHERE p.sprint_id = sp.id);
        """
        self.execute(sql)

    def upsert_main_fabric_from_staging(self):
        sql_materials = """
        ;WITH M AS (
            SELECT DISTINCT
               COALESCE(NULLIF(LTRIM(RTRIM(material_code)),''),
                        NULLIF(LTRIM(RTRIM(material_name)),'')
               ) AS mcode,
               NULLIF(LTRIM(RTRIM(material_name)),'') AS mname,
               COALESCE(NULLIF(LTRIM(RTRIM(material_type)),''),'FABRIC') AS mtype,
               COALESCE(NULLIF(LTRIM(RTRIM(unit)),'')      ,'m') AS unit
            FROM dbo.stg_products
            WHERE COALESCE(NULLIF(LTRIM(RTRIM(material_code)),''),
                           NULLIF(LTRIM(RTRIM(material_name)),'')
                  ) IS NOT NULL
        )
        MERGE dbo.materials AS t
        USING (SELECT mcode, mname, mtype, unit FROM M) AS s
          ON t.material_code = s.mcode
        WHEN MATCHED THEN
          UPDATE SET
            t.material_name = COALESCE(s.mname, t.material_name),
            t.material_type = COALESCE(s.mtype, t.material_type),
            t.unit          = COALESCE(s.unit,  t.unit)
        WHEN NOT MATCHED BY TARGET THEN
          INSERT(material_code, material_name, material_type, unit)
          VALUES(s.mcode, COALESCE(s.mname, s.mcode), s.mtype, s.unit);
        """
        self.execute(sql_materials)

        rows = self.query("""
            SELECT DISTINCT
                p.product_code,
                COALESCE(NULLIF(LTRIM(RTRIM(s.material_code)),''),
                         NULLIF(LTRIM(RTRIM(s.material_name)),'')
                ) AS mcode
            FROM dbo.stg_products s
            JOIN dbo.products p ON p.product_code = LTRIM(RTRIM(s.product_code))
            WHERE COALESCE(NULLIF(LTRIM(RTRIM(s.material_code)),''),
                           NULLIF(LTRIM(RTRIM(s.material_name)),'')
                  ) IS NOT NULL
        """)
        if not rows:
            return
        with self._conn() as cn:
            cur = cn.cursor()
            for r in rows:
                lines = json.dumps([{"material_code": r["mcode"], "per_unit_qty": None,
                                     "wastage_pct": None, "is_main_fabric": 1}], ensure_ascii=False)
                cur.execute("EXEC dbo.sp_bom_upsert ?, ?, ?, ?", r["product_code"], 1, None, lines)
            cn.commit()

    def product_full_table(
        self,
        kw: str | None = None,
        status: str | None = None,
        coll_id: int | None = None,
        sprint_id: int | None = None,
        prog_min: int = 0,
        prog_max: int = 100,
        created_from: str | None = None,
        created_to: str | None = None,
        limit: int = 1000,
    ) -> list[dict]:
        has_prog    = self._obj_exists("dbo.v_products_with_progress")
        has_mf      = self._obj_exists("dbo.v_product_main_fabric")
        has_pf      = self._col_exists("dbo.products", "factory_id")
        has_created = self._col_exists("dbo.products", "created_at")
        has_updated = self._col_exists("dbo.products", "updated_at")
        has_collcode = self._col_exists("dbo.collections", "code")

        sel = [
            "p.id",
            "p.product_code",
            "p.product_name",
            "p.sku",
            "p.status",
            ("c.code AS collection_code" if has_collcode else "NULL AS collection_code"),
            "c.name AS collection_name",
            "sp.name AS sprint_name",
        ]
        if has_prog:
            sel += ["COALESCE(v.progress_pct,0) AS progress",
                    "COALESCE(v.progress_pct,0) AS progress_pct"]
        else:
            sel += ["CAST(0 AS INT) AS progress",
                    "CAST(0 AS INT) AS progress_pct"]
        sel += [
            ("mf.material_name AS main_fabric" if has_mf else "NULL AS main_fabric"),
            ("mf.fabric_supplier_name" if has_mf else "NULL AS fabric_supplier_name"),
            "CAST(ISNULL(wo_planned.total_qty,0) AS INT) AS planned_qty",
            ("fprod.factory_name AS factory_name" if has_pf else "NULL AS factory_name"),
            ("p.created_at" if has_created else "NULL AS created_at"),
            ("p.updated_at" if has_updated else "NULL AS updated_at"),
        ]

        sql = [
            f"SELECT TOP ({int(limit)}) " + ", ".join(sel),
            "FROM dbo.products p",
            "OUTER APPLY (",
            "  SELECT SUM(CAST(w.planned_qty AS BIGINT)) AS total_qty",
            "  FROM dbo.work_orders w",
            "  WHERE w.product_id = p.id",
            ") AS wo_planned",
            "LEFT JOIN dbo.collections c ON c.id = p.collection_id",
            "LEFT JOIN dbo.sprints sp ON sp.id = p.sprint_id",
        ]
        if has_pf:
            sql.append("LEFT JOIN dbo.factories fprod ON fprod.id = p.factory_id")
        if has_prog:
            sql.append("LEFT JOIN dbo.v_products_with_progress v ON v.id = p.id")
        if has_mf:
            sql.append("LEFT JOIN dbo.v_product_main_fabric mf ON mf.product_id = p.id")

        where, args = ["1=1"], []
        frag, kw_params = self._vn_like_clause(
            [
                "p.product_code",
                "p.product_name",
                "p.sku",
                "c.name",
                "sp.name",
            ],
            kw,
        )
        if frag:
            where.append(frag[5:])
            args.extend(kw_params)
        if status:
            where.append("p.status = ?"); args.append(status)
        if coll_id:
            where.append("p.collection_id = ?"); args.append(int(coll_id))
        if sprint_id:
            where.append("p.sprint_id = ?"); args.append(int(sprint_id))
        if has_prog:
            where.append("COALESCE(v.progress_pct,0) BETWEEN ? AND ?")
            args += [int(prog_min), int(prog_max)]
        if created_from:
            where.append("p.created_at >= CAST(? AS date)"); args.append(created_from)
        if created_to:
            where.append("p.created_at < DATEADD(day, 1, CAST(? AS date))"); args.append(created_to)

        sql.append("WHERE " + " AND ".join(where))
        sql.append("ORDER BY " + ("p.created_at DESC, p.id DESC" if has_created else "p.id DESC"))
        return self.query("\n".join(sql), args)

    def apply_main_fabric_from_staging(self) -> int:
        sql = r"""
        SET NOCOUNT ON; DECLARE @n int = 0;

        ------------------------------------------------------------
        -- 1) Thu gom staging vào bảng biến @R
        ------------------------------------------------------------
        DECLARE @R TABLE(
            rid int IDENTITY(1,1) PRIMARY KEY,
            pid int NOT NULL,
            product_code nvarchar(128) NULL,
            mcode nvarchar(128) NULL,
            mbase nvarchar(128) NULL,
            mname nvarchar(255) NULL,
            supname nvarchar(255) NULL,
            sbase nvarchar(128) NULL
        );

        INSERT INTO @R(pid, product_code, mcode, mbase, mname, supname, sbase)
        SELECT
            p.id,
            NULLIF(LTRIM(RTRIM(s.product_code)),''),
            NULLIF(LTRIM(RTRIM(s.material_code)),''),
            LEFT(REPLACE(REPLACE(REPLACE(UPPER(LTRIM(RTRIM(s.material_name))),' ', '_'),'(', ''),')',''), 64),
            NULLIF(LTRIM(RTRIM(s.material_name)),''),
            NULLIF(LTRIM(RTRIM(s.supplier_name)),''),
            LEFT(REPLACE(REPLACE(REPLACE(UPPER(LTRIM(RTRIM(s.supplier_name))),' ', '_'),'(', ''),')',''), 64)
        FROM dbo.stg_products s
        JOIN dbo.products p
          ON p.product_code COLLATE Latin1_General_CI_AI = s.product_code COLLATE Latin1_General_CI_AI
        WHERE COALESCE(NULLIF(LTRIM(RTRIM(s.material_code)),''),
                       NULLIF(LTRIM(RTRIM(s.material_name)),'')
              ) IS NOT NULL;

        -- Tự sinh mcode nếu thiếu
        UPDATE r SET r.mcode = CASE WHEN r.mbase IS NOT NULL AND r.mbase <> '' THEN r.mbase ELSE 'MAT' END
        FROM @R r
        WHERE r.mcode IS NULL OR r.mcode = '';

        ------------------------------------------------------------
        -- 2) Thêm supplier mới (KHÔNG dùng UDF/EXEC)  ← fix phạm vi biến
        ------------------------------------------------------------
        ;WITH NewSup AS (
          SELECT DISTINCT r.sbase, r.supname
          FROM @R r
          WHERE r.supname IS NOT NULL
            AND NOT EXISTS (
              SELECT 1 FROM dbo.suppliers z
              WHERE z.supplier_name COLLATE Latin1_General_CI_AI = r.supname COLLATE Latin1_General_CI_AI
            )
        ),
        E_SUP AS (
          SELECT
            base = CASE
                     WHEN supplier_code LIKE '%[_]%' AND TRY_CONVERT(int, PARSENAME(REPLACE(supplier_code,'_','.'),1)) IS NOT NULL
                     THEN LEFT(supplier_code, LEN(supplier_code)-1-LEN(PARSENAME(REPLACE(supplier_code,'_','.'),1)))
                     ELSE supplier_code
                   END,
            max_suffix = MAX(CASE
                        WHEN supplier_code LIKE '%[_]%' AND TRY_CONVERT(int, PARSENAME(REPLACE(supplier_code,'_','.'),1)) IS NOT NULL
                        THEN TRY_CONVERT(int, PARSENAME(REPLACE(supplier_code,'_','.'),1))
                        ELSE 0 END)
          FROM dbo.suppliers
          GROUP BY CASE
                     WHEN supplier_code LIKE '%[_]%' AND TRY_CONVERT(int, PARSENAME(REPLACE(supplier_code,'_','.'),1)) IS NOT NULL
                     THEN LEFT(supplier_code, LEN(supplier_code)-1-LEN(PARSENAME(REPLACE(supplier_code,'_','.'),1)))
                     ELSE supplier_code
                   END
        ),
        SeqSup AS (
          SELECT ns.*, ISNULL(e.max_suffix,0) AS max_suffix,
                 ROW_NUMBER() OVER(PARTITION BY ns.sbase ORDER BY ns.supname) AS rn
          FROM NewSup ns
          LEFT JOIN E_SUP e ON e.base = ns.sbase
        )
        INSERT INTO dbo.suppliers(supplier_code, supplier_name)
        SELECT
          CASE WHEN max_suffix=0 AND rn=1 THEN sbase
               ELSE sbase + '_' + CAST(max_suffix + rn AS nvarchar(10)) END,
          supname
        FROM SeqSup;

        ------------------------------------------------------------
        -- 3) Thêm material mới + gán default supplier nếu có
        ------------------------------------------------------------
        ;WITH R1 AS (
          SELECT
            r.mcode,
            material_name = COALESCE(MAX(NULLIF(r.mname,'')), r.mcode),
            supplier_id   = MAX(s.id)
          FROM @R r
          LEFT JOIN dbo.suppliers s
            ON r.supname IS NOT NULL
           AND s.supplier_name COLLATE Latin1_General_CI_AI = r.supname COLLATE Latin1_General_CI_AI
          GROUP BY r.mcode
        )
        INSERT INTO dbo.materials(material_code, material_name, material_type, unit, default_supplier_id)
        SELECT r1.mcode, r1.material_name, N'FABRIC', N'm', r1.supplier_id
        FROM R1 r1
        WHERE NOT EXISTS (SELECT 1 FROM dbo.materials m WHERE m.material_code = r1.mcode);

        UPDATE m SET m.default_supplier_id = s.id
        FROM dbo.materials m
        JOIN @R r ON r.mcode = m.material_code
        JOIN dbo.suppliers s
          ON r.supname IS NOT NULL
         AND s.supplier_name COLLATE Latin1_General_CI_AI = r.supname COLLATE Latin1_General_CI_AI
        WHERE m.default_supplier_id IS NULL;

        ------------------------------------------------------------
        -- 4) Đảm bảo có BOM active và cắm vải chính
        ------------------------------------------------------------
        INSERT INTO dbo.product_boms(product_id, version_no, is_active, note)
        SELECT r.pid, 1, 1, N'Auto from Excel import'
        FROM @R r
        WHERE NOT EXISTS (SELECT 1 FROM dbo.product_boms b WHERE b.product_id = r.pid AND b.is_active = 1);

        DECLARE @RB TABLE(pid int, bom_id int, mid int);
        INSERT INTO @RB(pid, bom_id, mid)
        SELECT r.pid, b.id, m.id
        FROM @R r
        JOIN dbo.product_boms b ON b.product_id = r.pid AND b.is_active = 1
        JOIN dbo.materials m ON m.material_code = r.mcode;

        MERGE dbo.product_bom_lines AS t
        USING (SELECT DISTINCT bom_id, mid FROM @RB) AS s
          ON t.bom_id = s.bom_id AND t.material_id = s.mid
        WHEN MATCHED THEN
          UPDATE SET
            is_main_fabric = 1,
            per_unit_qty   = COALESCE(t.per_unit_qty, 1.0),  -- ép mặc định nếu đang NULL
            wastage_pct    = COALESCE(t.wastage_pct, 0)
        WHEN NOT MATCHED THEN
          INSERT(bom_id, material_id, per_unit_qty, wastage_pct, is_main_fabric)
          VALUES(s.bom_id, s.mid, 1.0, 0, 1);                -- thay NULL → 1.0

        -- Chỉ còn 1 vải chính mỗi BOM
        UPDATE x SET is_main_fabric = 0
        FROM dbo.product_bom_lines x
        JOIN @RB s ON s.bom_id = x.bom_id
        WHERE x.is_main_fabric = 1 AND x.material_id <> s.mid;

        SELECT @@ROWCOUNT;
        """
        cur = self._ensure_cursor()
        cur.execute(sql)
        n = self._fetch_scalar(cur); self.cnxn.commit(); return n

    def upsert_factories_from_staging(self) -> int:
        cur = self._ensure_cursor()
        cur.execute(r"""
          SET NOCOUNT ON;
          ;WITH S AS (
            SELECT DISTINCT fname = NULLIF(LTRIM(RTRIM(factory_name)),'')
            FROM dbo.stg_products
            WHERE factory_name IS NOT NULL AND LTRIM(RTRIM(factory_name))<>''
          ),
          X AS (
            SELECT fname,
                   -- sinh code: viết hoa, thay ký tự lạ, loại '*' và cắt số đuôi
                   code = LEFT(
                            REVERSE(SUBSTRING(
                              REVERSE(
                                UPPER(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(fname,' ','_'),'-','_'),'.',''),',',''),'/',''),'*',''))
                              ),
                              PATINDEX('%[^0-9]%', REVERSE(
                                UPPER(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(fname,' ','_'),'-','_'),'.',''),',',''),'/',''),'*',''))
                              )),
                              4000
                            )),
                          64)
            FROM S
          )
          INSERT INTO dbo.factories(factory_code, factory_name)
          SELECT x.code, x.fname
          FROM X x
          WHERE NOT EXISTS (
            SELECT 1 FROM dbo.factories f
            WHERE f.factory_name COLLATE Latin1_General_CI_AI = x.fname COLLATE Latin1_General_CI_AI
               OR f.factory_code = x.code
          );
          SELECT @@ROWCOUNT;
        """)
        n = self._fetch_scalar(cur); self.cnxn.commit(); return n

    def update_product_plan_factory_from_staging(self) -> tuple[int,int]:
        # planned_qty
        n_plan = 0; n_fac = 0
        if self._col_exists("dbo.products","planned_qty"):
            cur = self._ensure_cursor()
            cur.execute(r"""
              SET NOCOUNT ON;
              UPDATE p SET p.planned_qty = s.planned_qty
              FROM dbo.products p
              JOIN dbo.stg_products s
                ON p.product_code COLLATE Latin1_General_CI_AI = s.product_code COLLATE Latin1_General_CI_AI
              WHERE s.planned_qty IS NOT NULL;
              SELECT @@ROWCOUNT;
            """)
            n_plan = self._fetch_scalar(cur); self.cnxn.commit()
        # factory_id
        if self._col_exists("dbo.products","factory_id"):
            name_col = "name" if self._col_exists("dbo.factories","name") else \
                       ("factory_name" if self._col_exists("dbo.factories","factory_name") else None)
            if name_col:
                cur = self._ensure_cursor()
                cur.execute(f"""
                  SET NOCOUNT ON;
                  UPDATE p SET p.factory_id = f.id
                  FROM dbo.products p
                  JOIN dbo.stg_products s
                    ON p.product_code COLLATE Latin1_General_CI_AI = s.product_code COLLATE Latin1_General_CI_AI
                  JOIN dbo.factories f
                    ON f.{name_col} COLLATE Latin1_General_CI_AI = s.factory_name COLLATE Latin1_General_CI_AI
                  WHERE s.factory_name IS NOT NULL;
                  SELECT @@ROWCOUNT;
                """)
                n_fac = self._fetch_scalar(cur); self.cnxn.commit()
        return n_plan, n_fac

    def list_factories(self):
        return self.query("""
            SELECT f.id, f.factory_code, f.factory_name, f.supplier_id,
                   s.supplier_name, f.phone, f.email, f.address, f.contact
            FROM dbo.factories f
            LEFT JOIN dbo.suppliers s ON s.id = f.supplier_id
            ORDER BY f.factory_code
        """)

    def list_factories_min(self):
        # Chọn cột tồn tại, tránh 'name' không có
        cols = {r["name"] for r in self.query(
            "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('dbo.factories')"
        )}
        if "factory_name" in cols:
            return self.query(
                "SELECT id, factory_name AS nm FROM dbo.factories ORDER BY factory_name", []
            )
        else:
            # fallback tối thiểu
            return self.query(
                "SELECT id, factory_code AS nm FROM dbo.factories ORDER BY factory_code", []
            )

    def get_or_create_factory(self, name: str) -> int:
        import re
        nm = (name or "").strip()
        base = re.sub(r"\W+", "_", nm.upper()).strip("_") or "X"
        code = base
        i = 1
        while self.query("SELECT 1 FROM dbo.factories WHERE factory_code=?", [code]):
            i += 1
            code = f"{base[:max(1,32-len(f'_{i:02d}'))]}_{i:02d}"
            if i >= 99: raise RuntimeError("Không tạo được mã xưởng duy nhất")
        cur = self._ensure_cursor()
        cur.execute("INSERT INTO dbo.factories(factory_code,factory_name) VALUES(?,?)", (code, nm))
        self.cnxn.commit()
        return int(self.query("SELECT id FROM dbo.factories WHERE factory_code=?", [code])[0]["id"])

    def get_or_create_supplier(self, name: str) -> int:
        import re
        nm = (name or "").strip()
        base = re.sub(r"\W+", "_", nm.upper()).strip("_") or "NCC"
        code = base
        i = 0
        while self.query("SELECT 1 FROM dbo.suppliers WHERE supplier_code=?", [code]):
            i += 1
            code = f"{base[:max(1,32-len(f'_{i:02d}'))]}_{i:02d}"
            if i >= 99: raise RuntimeError("Không tạo được mã NCC duy nhất")
        cur = self._ensure_cursor()
        cur.execute("INSERT INTO dbo.suppliers(supplier_code,supplier_name) VALUES(?,?)", (code, nm))
        self.cnxn.commit()
        return int(self.query("SELECT id FROM dbo.suppliers WHERE supplier_code=?", [code])[0]["id"])

    def factory_upsert(self, factory_id, factory_code, factory_name, phone=None, email=None, address=None, contact_person=None):
        # Build column list dynamically
        cols = ["factory_code", "factory_name"]
        vals = [factory_code, factory_name]
        if self.has_col("dbo.factories", "phone"):
            cols.append("phone"); vals.append(phone)
        if self.has_col("dbo.factories", "email"):
            cols.append("email"); vals.append(email)
        if self.has_col("dbo.factories", "address"):
            cols.append("address"); vals.append(address)
        if self.has_col("dbo.factories", "contact_person"):
            cols.append("contact_person"); vals.append(contact_person)
        # UPDATE
        if factory_id:
            set_clause = ", ".join(f"{c}=?" for c in cols)
            self.execute(f"UPDATE dbo.factories SET {set_clause} WHERE id=?", [*vals, int(factory_id)])
            return int(factory_id)
        # INSERT with OUTPUT to get id reliably
        placeholders = ",".join("?" for _ in cols)
        sql = (
            f"DECLARE @t TABLE(id INT);"
            f"INSERT INTO dbo.factories ({','.join(cols)}) "
            f"OUTPUT INSERTED.id INTO @t "
            f"VALUES ({placeholders}); "
            f"SELECT TOP 1 id FROM @t;"
        )
        new_id = self.scalar(sql, vals)
        return int(new_id) if new_id is not None else None

    def factory_delete(self, factory_id: int):
        self.execute("DELETE FROM dbo.factories WHERE id=?", [factory_id])
        notify("factories", "delete", [factory_id], {})

    def list_factory_suppliers(self, factory_id: int):
        return self.query("""
          SELECT fs.supplier_id, s.supplier_code, s.supplier_name, fs.role, fs.is_primary
          FROM dbo.factory_suppliers fs
          JOIN dbo.suppliers s ON s.id = fs.supplier_id
          WHERE fs.factory_id=? ORDER BY fs.is_primary DESC, s.supplier_name
        """, [factory_id])

    def link_factory_supplier(self, factory_id: int, supplier_id: int, role: str | None = None, is_primary: int = 0):
        self.execute("""MERGE dbo.factory_suppliers AS t
                       USING (SELECT ? fid, ? sid) AS s(factory_id,supplier_id)
                       ON (t.factory_id=s.fid AND t.supplier_id=s.sid)
                       WHEN MATCHED THEN UPDATE SET role=?, is_primary=?
                       WHEN NOT MATCHED THEN INSERT(factory_id,supplier_id,role,is_primary) VALUES(s.fid,s.sid,?,?)
                    """, [factory_id, supplier_id, role, is_primary, role, is_primary])

    def unlink_factory_supplier(self, factory_id: int, supplier_id: int):
        self.execute("DELETE FROM dbo.factory_suppliers WHERE factory_id=? AND supplier_id=?",
                     [factory_id, supplier_id])

    def ensure_product_code_unique_constraint(self):
        """Đảm bảo có unique constraint trên product_code để chặn trùng do race-condition"""
        # Kiểm tra xem constraint đã tồn tại chưa
        exists = self.query("""
            SELECT 1 FROM sys.indexes 
            WHERE name = 'UQ_products_product_code' 
            AND object_id = OBJECT_ID('dbo.products')
        """)
        
        if not exists:
            try:
                self.execute("""
                    ALTER TABLE dbo.products
                    ADD CONSTRAINT UQ_products_product_code UNIQUE(product_code)
                """)
                print("Đã thêm unique constraint UQ_products_product_code")
            except Exception as e:
                print(f"Không thể thêm unique constraint: {e}")
                # Có thể do đã có dữ liệu trùng, cần xử lý trước