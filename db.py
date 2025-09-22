import pyodbc
from typing import Any, Dict, Iterable, List, Optional
from settings import build_connection_string
from common import notify_product_change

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
        placeholders = ",".join(["?" for _ in (params or [])])
        sql = f"EXEC dbo.{name} {placeholders}" if placeholders else f"EXEC dbo.{name}"
        self.execute(sql, params)

    # --------------------- domain helpers ----------------
    def get_collections(self) -> List[Dict[str, Any]]:
        return self.query("SELECT id, code, name FROM dbo.collections WHERE active=1 ORDER BY code")

    def upsert_product(self, code: str, name: str, sku: str | None, status: str) -> None:
        self.exec_proc("sp_upsert_product", [code, name, sku, status])

    def get_product_by_id(self, product_id: int) -> Dict[str, Any] | None:
        rows = self.query("SELECT * FROM dbo.products WHERE id=?", [product_id])
        return rows[0] if rows else None

    def set_product_status_by_id(self, product_id: int, new_status: str) -> None:
        self.execute("UPDATE dbo.products SET status=? WHERE id=?", [new_status, product_id])
        notify_product_change("status_changed", [product_id], {"status": new_status})

    def update_product_field(self, product_id: int, field: str, value):
        self.execute(f"UPDATE dbo.products SET {field}=? WHERE id=?", [value, product_id])
        notify_product_change("updated", [product_id], {field: value})

    def delete_product_by_id(self, product_id: int) -> None:
        # Xoá cứng. Nếu có ràng buộc khoá ngoại, SQL sẽ báo lỗi -> UI sẽ hiển thị.
        self.execute("DELETE FROM dbo.products WHERE id=?", [product_id])
        notify_product_change("deleted", [product_id])

    def insert_primary_image(self, product_id: int, image_bytes: bytes) -> None:
        self.execute(
            """
            DELETE FROM dbo.product_images WHERE product_id=?;
            INSERT INTO dbo.product_images(product_id, is_primary, mime, bytes, thumb)
            VALUES(?, 1, 'image/jpeg', ?, ?);
            """,
            [product_id, product_id, image_bytes, image_bytes],
        )

    def kanban_products(self) -> List[Dict[str, Any]]:
        sql = (
            """
            SELECT DISTINCT 
                p.id, p.product_code, p.product_name, p.sku, p.status,
                p.progress_pct, p.collection_id,
                c.code AS collection_code, c.name AS collection_name,
                mf.material_name AS main_fabric,
                mf.fabric_supplier_name,
                bl.per_unit_qty,
                '' AS production_qty,
                f.factory_name,
                img.thumb AS image_data
            FROM dbo.v_products_with_progress p
            LEFT JOIN dbo.collections c ON c.id = p.collection_id
            LEFT JOIN dbo.v_product_main_fabric mf ON mf.product_id = p.id
            LEFT JOIN dbo.product_boms b ON b.product_id = p.id AND b.is_active = 1
            LEFT JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id AND bl.is_main_fabric = 1
            LEFT JOIN dbo.work_orders wo ON wo.product_id = p.id
            LEFT JOIN dbo.factories f ON f.id = wo.factory_id
            LEFT JOIN dbo.v_product_primary_image img ON img.product_id = p.id
            ORDER BY p.product_code
            """
        )
        return self.query(sql)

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
        sql = (
            """
            SELECT m.material_code, m.material_name, m.material_type, m.unit,
                   bl.per_unit_qty, bl.wastage_pct, bl.is_main_fabric
            FROM dbo.products p
            JOIN dbo.product_boms b ON b.product_id = p.id AND b.is_active = 1
            JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id
            JOIN dbo.materials m ON m.id = bl.material_id
            WHERE p.product_code = ?
            ORDER BY bl.is_main_fabric DESC, m.material_name
            """
        )
        return self.query(sql, [product_code])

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

    def create_collection(self, code: str, name: str):
        self.exec_proc("usp_collection_create", [code, name])