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

    def collection_create(self, code: str, name: str) -> None:
        code = (code or "").strip()
        name = (name or "").strip()
        if not code or not name:
            raise ValueError("Mã và Tên không được rỗng")

        try:
            if self._proc_exists("usp_collection_create"):
                self.exec_proc("usp_collection_create", [code, name]);
                notify("collections", "create", [], {"code": code});
                return
            if self._proc_exists("sp_collection_create"):
                self.exec_proc("sp_collection_create", [code, name]);
                notify("collections", "create", [], {"code": code});
                return

            # Fallback: INSERT trực tiếp
            cols = [r["name"] for r in self.query(
                "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('dbo.collections')")]
            with self.connect() as cn:
                cur = cn.cursor()
                if "active" in cols:
                    cur.execute("INSERT INTO dbo.collections(code,name,active) VALUES (?,?,1)", (code, name))
                else:
                    cur.execute("INSERT INTO dbo.collections(code,name) VALUES (?,?)", (code, name))
            notify("collections", "create", [], {"code": code})
        except pyodbc.IntegrityError as e:
            msg = str(e)
            if "2627" in msg or "2601" in msg or "UNIQUE" in msg.upper():
                raise RuntimeError("Mã bộ sưu tập đã tồn tại")
            raise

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

    def search_products(self, term: str) -> list[dict]:
        like = f"%{term}%" if term else "%"
        sql = (
            """
            SELECT 
                p.id, p.product_code, p.product_name, p.sku, p.status,
                c.code AS collection_code,
                mf.material_name AS main_fabric,
                mf.fabric_supplier_name,
                wo.planned_qty,
                f.factory_name,
                v.progress_pct
            FROM dbo.products p
            LEFT JOIN dbo.collections c ON c.id = p.collection_id
            LEFT JOIN dbo.v_product_main_fabric mf ON mf.product_id = p.id
            LEFT JOIN dbo.work_orders wo ON wo.product_id = p.id
            LEFT JOIN dbo.factories f ON f.id = wo.factory_id
            LEFT JOIN dbo.v_products_with_progress v ON v.id = p.id
            WHERE p.product_code LIKE ? OR p.product_name LIKE ?
            ORDER BY p.product_code
            """
        )
        return self.query(sql, [like, like])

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

    def material_onhand(self):
        sql = (
            """
            SELECT m.material_code, m.material_name, m.material_type, m.unit,
                   w.name AS warehouse_name,
                   COALESCE(inv.qty_on_hand, 0) AS qty_on_hand
            FROM dbo.materials m
            CROSS JOIN dbo.warehouses w
            LEFT JOIN dbo.v_material_onhand inv ON inv.material_id = m.id AND inv.warehouse_id = w.id
            WHERE COALESCE(inv.qty_on_hand, 0) <> 0
            ORDER BY m.material_code, w.name
            """
        )
        return self.query(sql)

    def product_onhand(self):
        sql = (
            """
            SELECT p.product_code, p.product_name, p.sku,
                   w.name AS warehouse_name,
                   COALESCE(inv.qty_on_hand, 0) AS qty_on_hand
            FROM dbo.products p
            CROSS JOIN dbo.warehouses w
            LEFT JOIN dbo.v_product_onhand inv ON inv.product_id = p.id AND inv.warehouse_id = w.id
            WHERE COALESCE(inv.qty_on_hand, 0) <> 0
            ORDER BY p.product_code, w.name
            """
        )
        return self.query(sql)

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

    def upsert_product(self, code: str, name: str, sku: str | None, status: str) -> None:
        """Tạo/cập nhật sản phẩm. Mặc định proc đặt status IDEATION khi tạo mới."""
        self.exec_proc("sp_upsert_product", [code, name, sku, status])
        pid_row = self.query("SELECT TOP 1 id FROM dbo.products WHERE product_code=?", [code])
        if pid_row:
            notify_product_change("products", "upsert", [int(pid_row[0]["id"])], {"code": code})

    def set_product_status_by_id(self, product_id: int, new_status: str) -> None:
        """Đổi trạng thái khi kéo-thả trên Kanban."""
        self.execute("UPDATE dbo.products SET status=? WHERE id=?", [new_status, product_id])
        notify_product_change("status_changed", [product_id], {"status": new_status})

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