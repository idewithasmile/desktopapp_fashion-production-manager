import pyodbc
from typing import Any, Dict, Iterable, List, Optional
from settings import build_connection_string
from common import notify_product_change, notify
import json

class DatabaseManager:
    def __init__(self, conn_str: str):
        self.connection_string = conn_str  # FIX

    def connect(self):
        return pyodbc.connect(self.connection_string, autocommit=True)

    # --------------------- low level ---------------------
    def query(self, sql: str, params: Optional[list] = None) -> List[Dict[str, Any]]:
        with self.connect() as cn:
            cur = cn.cursor()
            cur.execute(sql, params or [])
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def execute(self, sql: str, params: Optional[list] = None) -> None:
        with self.connect() as cn:
            cn.cursor().execute(sql, params or [])

    def exec_proc(self, name: str, params: Iterable[Any] | None = None) -> None:
        plist = list(params or [])
        placeholders = ",".join(["?" for _ in plist])
        sql = f"EXEC {name} {placeholders}" if placeholders else f"EXEC {name}"
        with self.connect() as cn:
            cn.autocommit = True
            cur = cn.cursor()
            cur.execute(sql, plist)

    # --------------------- domain helpers ----------------
    def get_collections(self):
        sql = "SELECT id, code, name FROM dbo.collections WHERE active=1 ORDER BY code"
        return self.query(sql)

    def _proc_exists(self, name: str) -> bool:
        rows = self.query("SELECT 1 FROM sys.objects WHERE type='P' AND name=?", [name])
        return bool(rows)

    # ---- Products helpers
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

    def collection_create(self, code: str, name: str) -> None:
        code = (code or "").strip().upper()
        name = (name or "").strip()
        if not code or not name:
            raise ValueError("Mã/Tên bộ sưu tập không được rỗng")
        # uniqueness
        if self.query("SELECT 1 FROM dbo.collections WHERE code=?", [code]):
            raise RuntimeError("Mã bộ sưu tập đã tồn tại")

        with self.connect() as cn:
            cur = cn.cursor()
            try:
                if self._proc_exists("usp_collection_create"):
                    cur.execute("EXEC usp_collection_create ?, ?", (code, name))
                else:
                    cols = {r["name"] for r in self.query(
                        "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('dbo.collections')"
                    )}
                    if "active" in cols:
                        cur.execute("INSERT INTO dbo.collections(code,name,active) VALUES (?,?,1)", (code, name))
                    else:
                        cur.execute("INSERT INTO dbo.collections(code,name) VALUES (?,?)", (code, name))
                cn.commit()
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
        # TOP không dùng placeholder để tránh lệch tham số
        sql = [
            f"""
            SELECT TOP ({int(limit)})
                p.id, p.product_code, p.product_name, p.sku, p.status,
                COALESCE(v.progress_pct, 0) AS progress,
                p.collection_id, c.name AS collection_name,
                p.sprint_id, sp.name AS sprint_name,
                img.thumb AS thumb,
                p.created_at, p.updated_at
            FROM dbo.products p
            LEFT JOIN dbo.collections c ON c.id = p.collection_id
            LEFT JOIN dbo.sprints sp     ON sp.id = p.sprint_id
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
        # Không lọc theo created_from/created_to ở đây để tránh clash kiểu nếu cột là bigint trong dữ liệu seed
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

    # --- Suppliers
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

    # --- Warehouses
    def list_warehouses(self):
        # bảng dbo.warehouses chỉ có: id, name, location
        return self.query(
            "SELECT id, name AS warehouse_name, name AS warehouse_code, location "
            "FROM dbo.warehouses ORDER BY name"
        )

    # --- Inventory views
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
        """Tạo/cập nhật sản phẩm (mở rộng hỗ trợ collection/sprint/progress nếu proc nhận)."""
        try:
            self.exec_proc("sp_upsert_product", [code, name, sku, status, collection_id, sprint_id, progress])
        except Exception:
            # fallback proc 4 tham số
            self.exec_proc("sp_upsert_product", [code, name, sku, status])
        pid_row = self.query("SELECT TOP 1 id FROM dbo.products WHERE product_code= ?", [code])
        if pid_row:
            notify_product_change("products", "upsert", [int(pid_row[0]["id"])], {"code": code})

    def set_product_status_by_id(self, product_id: int, new_status: str) -> None:
        """Đổi trạng thái khi kéo-thả trên Kanban."""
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
        if not product_ids:
            return
        with self.connect() as cn:
            cur = cn.cursor()
            base = cur.execute(
                "SELECT COALESCE(MAX(collection_order), 0) FROM dbo.products WHERE collection_id=?",
                (collection_id,)
            ).fetchval() or 0
            for i, pid in enumerate(product_ids, start=1):
                cur.execute(
                    "UPDATE dbo.products SET collection_id=?, collection_order=? WHERE id=?",
                    (collection_id, base + i, pid)
                )
            cn.commit()
        notify("products", "collection_assigned", product_ids, {"collection_id": collection_id})

    def remove_products_from_collection(self, product_ids: List[int]):
        if not product_ids:
            return
        marks = ",".join("?" * len(product_ids))
        with self.connect() as cn:
            cur = cn.cursor()
            cur.execute(
                f"UPDATE dbo.products SET collection_id=NULL, collection_order=NULL WHERE id IN ({marks})",
                product_ids
            )
            cn.commit()
        notify("products", "collection_removed", product_ids, {})

    def reorder_collection(self, collection_id: int, ordered_product_ids: List[int]):
        if not ordered_product_ids:
            return
        with self.connect() as cn:
            cur = cn.cursor()
            for idx, pid in enumerate(ordered_product_ids, start=1):
                cur.execute(
                    "UPDATE dbo.products SET collection_order=? WHERE id=? AND collection_id=?",
                    (idx, pid, collection_id)
                )
            cn.commit()
        notify("products", "collection_reordered", ordered_product_ids, {"collection_id": collection_id})

    # ===== New helpers for product management =====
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
        return self.execute(
            "INSERT INTO dbo.product_images(product_id,image_url,is_primary) VALUES(?,?,?)",
            [int(product_id), path, int(is_primary)]
        )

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
        """Helper to get a connection for transaction management"""
        return pyodbc.connect(self.connection_string, autocommit=False)

    # --- BOM Methods ---
    def product_id_by_code(self, code: str):
        r = self.query("SELECT TOP 1 id FROM dbo.products WHERE product_code=?", [code])
        return int(r[0]["id"]) if r else None

    def list_materials(self):
        return self.query("""
            SELECT material_code, material_name, material_type, unit
            FROM dbo.materials ORDER BY material_code
        """)

    def material_by_code(self, code: str):
        r = self.query("""
            SELECT TOP 1 material_code, material_name, material_type, unit, id
            FROM dbo.materials WHERE material_code=?
        """, [code])
        return r[0] if r else None

    def product_bom(self, product_code: str):
        return self.query("""
            SELECT m.material_code, m.material_name, m.material_type, m.unit,
                   bl.per_unit_qty, bl.wastage_pct, bl.is_main_fabric
            FROM dbo.products p
            JOIN dbo.product_boms b   ON b.product_id = p.id AND b.is_active = 1
            JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id
            JOIN dbo.materials m      ON m.id = bl.material_id
            WHERE p.product_code = ?
            ORDER BY bl.is_main_fabric DESC, m.material_code
        """, [product_code])

    def active_bom_lines_of(self, product_code: str):
        # dùng để "Sao chép từ sản phẩm…"
        return self.product_bom(product_code)

    def get_max_bom_version(self, product_code: str) -> int:
        r = self.query("""
            SELECT ISNULL(MAX(b.version_no), 0) AS v
            FROM dbo.product_boms b
            JOIN dbo.products p ON p.id = b.product_id
            WHERE p.product_code = ?
        """, [product_code])
        return int(r[0]["v"]) if r else 0

    def bom_upsert(self, product_code: str, version_no: int | None, notes: str | None, lines: list[dict]):
        """
        lines: [{material_code, per_unit_qty, wastage_pct, is_main_fabric}, ...]
        Ưu tiên gọi proc JSON nếu có. Fallback chèn tay trong 1 transaction.
        """
        # 1) Thử proc JSON (mới)
        payload = json.dumps(lines, ensure_ascii=False)
        for proc in ("usp_bom_upsert", "sp_bom_upsert"):
            try:
                self.exec_proc(proc, [product_code, int(version_no or 0), notes, payload])
                return
            except Exception:
                pass

        # 2) Fallback: chèn tay
        pid = self.product_id_by_code(product_code)
        if not pid:
            raise RuntimeError(f"Không tìm thấy sản phẩm '{product_code}'")

        # chọn version
        v = int(version_no) if version_no else (self.get_max_bom_version(product_code) + 1)

        cn = self._conn()   # giả định DatabaseManager có _conn() trả pyodbc.Connection
        cur = cn.cursor()
        try:
            # bỏ active hiện tại
            cur.execute("UPDATE dbo.product_boms SET is_active=0 WHERE product_id=?", pid)
            # tạo bom mới
            cur.execute("""
                INSERT INTO dbo.product_boms(product_id, version_no, is_active, notes)
                OUTPUT INSERTED.id
                VALUES (?, ?, 1, ?)
            """, pid, v, notes)
            bom_id = cur.fetchone()[0]

            # chèn dòng
            for ln in lines:
                mc = (ln.get("material_code") or "").strip()
                if not mc:
                    continue
                cur.execute("SELECT TOP 1 id FROM dbo.materials WHERE material_code=?", mc)
                row = cur.fetchone()
                if not row:
                    raise RuntimeError(f"NVL không tồn tại: {mc}")
                mid = int(row[0])
                per = float(ln.get("per_unit_qty") or 0.0)
                wast = float(ln.get("wastage_pct") or 0.0)
                main = 1 if ln.get("is_main_fabric") else 0
                cur.execute("""
                    INSERT INTO dbo.product_bom_lines(bom_id, material_id, per_unit_qty, wastage_pct, is_main_fabric)
                    VALUES (?, ?, ?, ?, ?)
                """, bom_id, mid, per, wast, main)

            cn.commit()
        except Exception:
            cn.rollback()
            raise

    # ==== helper: kiểm tra object tồn tại (view/bảng) ====
    def _obj_exists(self, name: str) -> bool:
        return bool(self.query("SELECT 1 FROM sys.objects WHERE object_id=OBJECT_ID(?)", [name]))

    def _col_exists(self, table: str, col: str) -> bool:
        return bool(self.query("SELECT 1 FROM sys.columns WHERE object_id=OBJECT_ID(?) AND name=?", [table, col]))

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

    def product_onhand(self, pid: int):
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

    def product_primary_image_blob(self, product_id: int):
        r = self.query("""
            SELECT TOP 1 COALESCE(thumb, bytes) AS blob
            FROM dbo.product_images
            WHERE product_id=?
            ORDER BY is_primary DESC, created_at DESC
        """, [int(product_id)])
        return r[0]["blob"] if r else None

    def set_main_fabric(self, product_code: str, material_code: str):
        """
        Đặt đúng 1 dòng is_main_fabric=1 trong BOM active của sản phẩm.
        Không tạo BOM mới.
        """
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

    def product_full_table(self, kw: str|None=None, status: str|None=None,
                           coll_id: int|None=None, sprint_id: int|None=None,
                           prog_min: int=0, prog_max: int=100,
                           created_from: str|None=None, created_to: str|None=None,
                           limit: int=1000) -> list[dict]:
        has_prog   = self._obj_exists('dbo.v_products_with_progress')
        has_mf     = self._obj_exists('dbo.v_product_main_fabric')
        has_onhand = self._obj_exists('dbo.v_product_onhand')
        has_wo     = self._obj_exists('dbo.v_work_orders')
        has_created= self._col_exists('dbo.products','created_at')
        has_updated= self._col_exists('dbo.products','updated_at')

        sel = [
            "p.id","p.product_code","p.product_name","p.sku","p.status",
            "c.name AS collection_name","sp.name AS sprint_name",
            ("COALESCE(v.progress_pct,0) AS progress" if has_prog else "CAST(0 AS INT) AS progress"),
            ("mf.material_name AS main_fabric" if has_mf else "NULL AS main_fabric"),
            ("mf.fabric_supplier_name"          if has_mf else "NULL AS fabric_supplier_name"),
            ("inv.onhand_qty"                   if has_onhand else "NULL AS onhand_qty"),
            ("wo.planned_qty"                   if has_wo else "NULL AS planned_qty"),
            ("wo.factory_name"                  if has_wo else "NULL AS factory_name"),
            ("p.created_at"                     if has_created else "NULL AS created_at"),
            ("p.updated_at"                     if has_updated else "NULL AS updated_at"),
        ]

        sql = [
            f"SELECT TOP ({int(limit)}) " + ", ".join(sel),
            "FROM dbo.products p",
            "LEFT JOIN dbo.collections c ON c.id=p.collection_id",
            "LEFT JOIN dbo.sprints sp ON sp.id=p.sprint_id",
        ]
        if has_prog:
            sql.append("LEFT JOIN dbo.v_products_with_progress v ON v.id=p.id")
        if has_mf:
            sql.append("LEFT JOIN dbo.v_product_main_fabric mf ON mf.product_id=p.id")
        if has_onhand:
            sql.append("""
            LEFT JOIN (
                SELECT product_id, SUM(qty_on_hand) AS onhand_qty
                FROM dbo.v_product_onhand
                GROUP BY product_id
            ) inv ON inv.product_id=p.id
            """)
        if has_wo:
            sql.append("""
            OUTER APPLY (
                SELECT TOP 1 planned_qty, factory_name
                FROM dbo.v_work_orders w
                WHERE w.product_code = p.product_code
                ORDER BY 
                    CASE WHEN w.planned_start IS NULL THEN 1 ELSE 0 END,  -- nulls last
                    w.planned_start DESC,
                    w.id DESC
            ) wo
            """)

        where, args = ["1=1"], []
        if kw:
            like = f"%{kw.strip()}%"; where.append("(p.product_code LIKE ? OR p.product_name LIKE ? OR p.sku LIKE ?)")
            args += [like, like, like]
        if status:
            where.append("p.status=?"); args.append(status)
        if coll_id:
            where.append("p.collection_id=?"); args.append(int(coll_id))
        if sprint_id:
            where.append("p.sprint_id=?"); args.append(int(sprint_id))
        if has_prog:
            where.append("COALESCE(v.progress_pct,0) BETWEEN ? AND ?"); args += [int(prog_min), int(prog_max)]
        # Áp dụng lọc created_from/created_to (inclusive end)
        if created_from:
            where.append("p.created_at >= CAST(? AS date)"); args.append(created_from)
        if created_to:
            where.append("p.created_at < DATEADD(day, 1, CAST(? AS date))"); args.append(created_to)

        sql.append("WHERE " + " AND ".join(where))
        sql.append("ORDER BY " + ("p.updated_at DESC" if has_updated else "p.product_code"))
        return self.query("\n".join(sql), args)

    # ---------- PROGRESS / TIMELINE ----------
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