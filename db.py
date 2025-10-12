import pyodbc
from typing import Any, Dict, Iterable, List, Optional
import pandas as pd, json, re
from contextlib import contextmanager
from settings import build_connection_string
from common import notify_product_change, notify

class DatabaseManager:
    def __init__(self, conn_str: str):
        self.connection_string = conn_str
        self.cnxn: Optional[pyodbc.Connection] = None
        self.cursor: Optional[pyodbc.Cursor] = None

    # ----- kết nối ổn định -----
    def connect(self):
        if self.cnxn: return
        self.cnxn = pyodbc.connect(self.connection_string)
        self.cursor = self.cnxn.cursor()

    def close(self):
        try:
            if self.cursor: self.cursor.close()
        finally:
            if self.cnxn: self.cnxn.close()
        self.cursor = None; self.cnxn = None

    def _ensure_cursor(self) -> pyodbc.Cursor:
        if not getattr(self, "cnxn", None):
            self.connect()
        return self.cursor

    @contextmanager
    def tx(self):
        if not getattr(self, "cnxn", None):
            self.connect()
        cur = self.cnxn.cursor()
        cur.execute("BEGIN TRAN")
        try:
            yield cur
            self.cnxn.commit()
        except Exception:
            self.cnxn.rollback()
            raise
        finally:
            cur.close()

    # ----- low-level -----
    def query(self, sql: str, params: Optional[list] = None) -> List[Dict[str, Any]]:
        cur = self._ensure_cursor()
        cur.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def execute(self, sql: str, params: Optional[list] = None) -> None:
        cur = self._ensure_cursor(); cur.execute(sql, params or []); self.cnxn.commit()

    def exec_proc(self, name: str, params: Iterable[Any] | None = None) -> None:
        cur = self._ensure_cursor()
        plist = list(params or [])
        placeholders = ",".join(["?"] * len(plist))
        cur.execute(f"EXEC {name} {placeholders}" if placeholders else f"EXEC {name}", plist)
        self.cnxn.commit()

    def exec_proc_scalar(self, name: str, params: Iterable[Any] | None = None) -> int:
        cur = self._ensure_cursor()
        plist = list(params or [])
        placeholders = ",".join(["?"] * len(plist))
        sql = f"EXEC {name} {placeholders}" if placeholders else f"EXEC {name}"
        try:
            cur.execute(sql, plist)
            row = cur.fetchone()
        except pyodbc.ProgrammingError:
            # SP không trả resultset
            self.cnxn.commit()
            return 0
        self.cnxn.commit()
        return int(row[0]) if row and row[0] is not None else 0

    def _first(self, sql: str, params=None):
        rows = self.query(sql, params or []); return rows[0] if rows else None

    def _insert_and_get_id(self, sql: str, params: list) -> int:
        cur = self._ensure_cursor()
        cur.execute(sql, params)
        row = cur.fetchone()
        self.cnxn.commit()
        return int(row[0]) if row and row[0] is not None else 0

    def _sp_params(self, proc: str):
        """Trả về (set_param_names, set_output_names) theo sys.parameters"""
        rows = self.query("""
            SELECT LOWER(name) AS n, is_output AS o
            FROM sys.parameters
            WHERE object_id = OBJECT_ID(?)
        """, [proc])
        ps = set((r["n"] or "").lstrip("@") for r in rows)
        outs = set((r["n"] or "").lstrip("@") for r in rows if r["o"])
        return ps, outs

    def _slug_from_name(self, name: str) -> str:
        import re
        base = re.sub(r"[^A-Za-z0-9_]+", "_", (name or "").strip().upper()).strip("_")
        return base or "COLL"

    def _unique_code_2digits(self, base: str, table: str, col: str) -> str:
        base = (base or "").strip().upper()[:61]  # chừa chỗ "-99"
        if not self._first(f"SELECT 1 FROM {table} WHERE {col}=?", [base]):
            return base
        for i in range(1, 100):
            cand = f"{base}-{i:02d}"
            if not self._first(f"SELECT 1 FROM {table} WHERE {col}=?", [cand]):
                return cand
        return f"{base}-99"

    def _split_schema_obj(self, name: str) -> tuple[str, str]:
        p = name.strip().strip("[]").split(".", 1)
        return (p[0], p[1]) if len(p) == 2 else ("dbo", p[0])

    def _obj_exists(self, name: str, obj_type: str = "U") -> bool:
        sch, obj = self._split_schema_obj(name)
        return bool(self.query(
            "SELECT 1 FROM sys.objects WHERE name=? AND schema_id=SCHEMA_ID(?) AND type=?", [obj, sch, obj_type]
        ))

    def _col_exists(self, table: str, col: str) -> bool:
        sch, obj = self._split_schema_obj(table)
        return bool(self.query("""
            SELECT 1
            FROM sys.columns c
            JOIN sys.objects o ON o.object_id=c.object_id
            WHERE o.name=? AND o.schema_id=SCHEMA_ID(?) AND c.name=?
        """, [obj, sch, col]))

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
        code = (code or "").strip()
        if not code:
            return False
        if exclude_id is None:
            rows = self.query("SELECT 1 FROM dbo.products WHERE product_code = ?", [code])
        else:
            rows = self.query(
                "SELECT 1 FROM dbo.products WHERE product_code = ? AND id <> ?",
                [code, int(exclude_id)],
            )
        return bool(rows)

    def collection_create(self, name: str, code: str | None = None) -> int:
        name = (name or "").strip().upper()              # giữ dấu, chỉ upper
        code = (code.strip().upper() if code else name)  # không slug
        code = self._unique_code_2digits(code, "dbo.collections", "code")

        if self._obj_exists("dbo.sp_collection_create", "P"):
            ps, outs = self._sp_params("dbo.sp_collection_create")
            parts, args = [], []
            if "name" in ps: parts.append("@name=?"); args.append(name)
            if "code" in ps: parts.append("@code=?"); args.append(code)
            out_name = "id" if "id" in outs else ("collection_id" if "collection_id" in outs else None)
            if out_name:
                row = self._first(f"DECLARE @oid INT; EXEC dbo.sp_collection_create {', '.join(parts+[f'@{out_name}=@oid OUTPUT'])}; SELECT @oid AS id;", args)
                if row and row.get("id") is not None: return int(row["id"])
            else:
                self.execute(f"EXEC dbo.sp_collection_create {', '.join(parts)}", args)
                row = self._first("SELECT TOP 1 id FROM dbo.collections WHERE code=? ORDER BY id DESC", [code])
                if row: return int(row["id"])
        return self._insert_and_get_id("INSERT INTO dbo.collections(name,code) OUTPUT inserted.id VALUES(?,?)",
                                       [name or code, code])

    def assign_products_to_collection(self, collection_id: int, product_ids: list[int]) -> int:
        if not product_ids: return 0
        CHUNK = 500
        for i in range(0, len(product_ids), CHUNK):
            chunk = [int(x) for x in product_ids[i:i+CHUNK]]
            q = ",".join("?" * len(chunk))
            self.execute(f"UPDATE dbo.products SET collection_id=? WHERE id IN ({q})",
                         [int(collection_id)] + chunk)
        return len(product_ids)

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
                p.created_at, p.updated_at
            FROM dbo.products p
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
        sql.append("ORDER BY p.updated_at DESC, p.id DESC")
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

    def supplier_upsert(self, supplier_id: int | None, code: str, name: str, phone: str | None = None, email: str | None = None, address: str | None = None):
        cols = {r["name"] for r in self.query(
            "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('dbo.suppliers')"
        )}
        if supplier_id:
            sets, params = ["supplier_code=?", "supplier_name=?"], [code, name]
            if "phone" in cols:   sets.append("phone=?");   params.append(phone)
            if "email" in cols:   sets.append("email=?");   params.append(email)
            if "address" in cols: sets.append("address=?"); params.append(address)
            params.append(supplier_id)
            self.execute(f"UPDATE dbo.suppliers SET {', '.join(sets)} WHERE id=?", params)
        else:
            fields = ["supplier_code", "supplier_name"]; q = ["?", "?"]; params = [code, name]
            if "phone" in cols:   fields.append("phone");   q.append("?"); params.append(phone)
            if "email" in cols:   fields.append("email");   q.append("?"); params.append(email)
            if "address" in cols: fields.append("address"); q.append("?"); params.append(address)
            self.execute(f"INSERT INTO dbo.suppliers({', '.join(fields)}) VALUES ({', '.join(q)})", params)
        notify("suppliers", "upsert", [], {"code": code})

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
        return self.query("SELECT id, material_code, material_name FROM dbo.materials ORDER BY material_name")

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

    def bom_upsert(self, product_code: str, version_no: int, note: str | None, lines: list[dict]):
        import json
        self.exec_proc("sp_bom_upsert", [product_code, version_no, note, json.dumps(lines, ensure_ascii=False)])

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
        self.connect()
        cur = self.cursor
        cur.execute("DELETE FROM dbo.product_images WHERE product_id=?", product_id)
        cur.execute(
            """
            INSERT INTO dbo.product_images(product_id, is_primary, mime, bytes, thumb)
            VALUES(?, 1, ?, ?, ?)
            """,
            (product_id, mime, pyodbc.Binary(image_bytes), pyodbc.Binary(thumb_bytes or image_bytes)),
        )
        self.cnxn.commit()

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


    def remove_products_from_collection(self, product_ids: List[int]):
        if not product_ids:
            return
        marks = ",".join("?" * len(product_ids))
        self.execute(
            f"UPDATE dbo.products SET collection_id=NULL, collection_order=NULL WHERE id IN ({marks})",
            product_ids
        )
        notify("products", "collection_removed", product_ids, {})

    def reorder_collection(self, collection_id: int, ordered_product_ids: List[int]):
        if not ordered_product_ids:
            return
        for idx, pid in enumerate(ordered_product_ids, start=1):
            self.execute(
                "UPDATE dbo.products SET collection_order=? WHERE id=? AND collection_id=?",
                (idx, pid, collection_id)
            )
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

    def set_main_fabric(self, product_code: str, material_code: str):
        sql = """
        UPDATE bl
        SET bl.is_main_fabric = CASE WHEN m.material_code = ? THEN 1 ELSE 0 END
        FROM dbo.product_bom_lines bl
        JOIN dbo.product_boms b  ON b.id = bl.bom_id AND b.is_active = 1
        JOIN dbo.products p      ON p.id = b.product_id
        JOIN dbo.materials m     ON m.id = bl.material_id
        WHERE p.product_code = ?
        """
        self.execute(sql, [str(material_code), str(product_code)])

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
        has_wo      = self._obj_exists("dbo.v_work_orders")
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
        # Fallback expressions cho main fabric và fabric supplier
        main_fabric_expr = ("COALESCE(mf.material_name, m2.material_name)"
                            if has_mf else "m2.material_name")
        fabric_supplier_expr = ("COALESCE(mf.fabric_supplier_name, s2.supplier_name)"
                                if has_mf else "s2.supplier_name")

        sel += [
            f"{main_fabric_expr} AS main_fabric",
            f"{fabric_supplier_expr} AS fabric_supplier_name",
            ("wo.planned_qty" if has_wo else "NULL AS planned_qty"),
            ("COALESCE(wo.factory_name, fprod.factory_name) AS factory_name" if (has_wo and has_pf)
             else "wo.factory_name AS factory_name" if has_wo
             else "fprod.factory_name AS factory_name" if has_pf
             else "NULL AS factory_name"),
            ("p.created_at" if has_created else "NULL AS created_at"),
            ("p.updated_at" if has_updated else "NULL AS updated_at"),
        ]

        sql = [
            f"SELECT TOP ({int(limit)}) " + ", ".join(sel),
            "FROM dbo.products p",
            "LEFT JOIN dbo.collections c ON c.id = p.collection_id",
            "LEFT JOIN dbo.sprints sp ON sp.id = p.sprint_id",
        ]
        if has_pf:
            sql.append("LEFT JOIN dbo.factories fprod ON fprod.id = p.factory_id")
        if has_prog:
            sql.append("LEFT JOIN dbo.v_products_with_progress v ON v.id = p.id")
        # Fallback từ BOM -> NVL -> NCC (luôn có)
        sql += [
            "LEFT JOIN dbo.product_boms b2 ON b2.product_id=p.id AND b2.is_active=1",
            "LEFT JOIN dbo.product_bom_lines bl2 ON bl2.bom_id=b2.id AND bl2.is_main_fabric=1",
            "LEFT JOIN dbo.materials m2 ON m2.id=bl2.material_id",
            "LEFT JOIN dbo.suppliers s2 ON s2.id=m2.default_supplier_id",
        ]
        # View (nếu tồn tại) vẫn JOIN bình thường
        if has_mf:
            sql.append("LEFT JOIN dbo.v_product_main_fabric mf ON mf.product_id = p.id")
        if has_wo:
            # v_work_orders KHÔNG có product_id; lấy TOP 1 WO theo product_code
            sql.append(
                "OUTER APPLY ("
                "  SELECT TOP (1) planned_qty, factory_name, planned_start "
                "  FROM dbo.v_work_orders w "
                "  WHERE w.product_code = p.product_code "
                "  ORDER BY w.planned_start DESC"
                ") wo"
            )

        where, args = ["1=1"], []
        if kw and kw.strip():
            like = f"%{kw.strip()}%"
            where.append("(p.product_code LIKE ? OR p.product_name LIKE ? OR p.sku LIKE ?)")
            args += [like, like, like]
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
        sql.append("ORDER BY " + ("p.updated_at DESC" if has_updated else "p.product_code"))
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

        SELECT @n = COUNT(DISTINCT pid) FROM @RB;
        SELECT @n;
        """
        cur = self._ensure_cursor()
        cur.execute(sql)
        n = int((cur.fetchone() or [0])[0])
        self.cnxn.commit()
        return n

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
                 base = LEFT(
                   UPPER(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(fname,' ','_'),'-','_'),'.',''),',',''),'/',''))
                 ,61)
          FROM S
        ),
        N AS (SELECT 0 AS n UNION ALL SELECT n+1 FROM N WHERE n < 99),
        C AS (
          SELECT x.fname,
                 cand = CASE WHEN n=0 THEN x.base
                             ELSE x.base + '-' + RIGHT('00'+CONVERT(varchar(2),n),2) END,
                 ord = n
          FROM X x
          CROSS JOIN N
        ),
        PICK AS (
          SELECT c.fname, c.cand,
                 ROW_NUMBER() OVER (PARTITION BY c.fname ORDER BY c.ord) rn
          FROM C c
          LEFT JOIN dbo.factories f ON f.factory_code = c.cand
          WHERE f.id IS NULL
        )
        INSERT INTO dbo.factories(factory_code, factory_name)
        SELECT p.cand, p.fname
        FROM PICK p
        WHERE p.rn = 1
        OPTION (MAXRECURSION 100);
        SELECT @@ROWCOUNT;
        """)
        n = int((cur.fetchone() or [0])[0]); self.cnxn.commit(); return n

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
            n_plan = int((cur.fetchone() or [0])[0]); self.cnxn.commit()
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
                n_fac = int((cur.fetchone() or [0])[0]); self.cnxn.commit()
        return n_plan, n_fac

    def get_or_create_factory(self, name: str) -> int | None:
        if not name: return None
        row = self._first("SELECT id FROM dbo.factories WHERE factory_name COLLATE Latin1_General_CI_AI = ? COLLATE Latin1_General_CI_AI", [name.strip()])
        if row: return int(row["id"])
        base = self._slug_from_name(name)[:61]
        code = self._unique_code_2digits(base, "dbo.factories", "factory_code")
        return self._insert_and_get_id(
            "INSERT INTO dbo.factories(factory_code,factory_name) OUTPUT inserted.id VALUES(?,?)",
            [code, name.strip()]
        )

    def list_factories(self):
        return self.query("""
            SELECT f.id, f.factory_code, f.factory_name, f.supplier_id,
                   s.supplier_name, f.phone, f.email, f.address, f.contact
            FROM dbo.factories f
            LEFT JOIN dbo.suppliers s ON s.id = f.supplier_id
            ORDER BY f.factory_code
        """)

    def factory_upsert(self, factory_id: int | None, code: str, name: str, phone: str = "", email: str = "", address: str = "", contact: str = "", supplier_id: int | None = None):
        if factory_id:
            self.execute("""UPDATE dbo.factories
                            SET factory_code=?, factory_name=?,
                                phone=?, email=?, address=?, contact=?, supplier_id=?
                            WHERE id=?""",
                         [code, name, phone, email, address, contact, supplier_id, factory_id])
        else:
            self.execute("""INSERT INTO dbo.factories(factory_code,factory_name,phone,email,address,contact,supplier_id)
                            VALUES (?,?,?,?,?,?,?)""",
                         [code, name, phone, email, address, contact, supplier_id])
        notify("factories", "upsert", [], {"code": code})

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