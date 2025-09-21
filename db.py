import pyodbc
from typing import Any, Dict, Iterable, List
from settings import build_connection_string

class DatabaseManager:
    def __init__(self, connection_string: str | None = None) -> None:
        self.connection_string = connection_string or build_connection_string()

    def connect(self) -> pyodbc.Connection:
        cn = pyodbc.connect(self.connection_string)
        cn.autocommit = True
        return cn

    # --------------------- low level ---------------------
    def query(self, sql: str, params: Iterable[Any] | None = None) -> List[Dict[str, Any]]:
        with self.connect() as cn:
            cur = cn.cursor()
            cur.execute(sql, tuple(params or ()))
            cols = [c[0] for c in cur.description]
            out: List[Dict[str, Any]] = []
            for r in cur.fetchall():
                d = {cols[i]: (bytes(r[i]) if isinstance(r[i], memoryview) else r[i]) for i in range(len(cols))}
                out.append(d)
            return out

    def execute(self, sql: str, params: Iterable[Any] | None = None) -> None:
        with self.connect() as cn:
            cur = cn.cursor(); cur.execute(sql, tuple(params or ()))
            cn.commit()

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
        row = self.query("SELECT product_code, product_name, sku FROM dbo.products WHERE id=?", [product_id])
        if not row:
            return
        p = row[0]
        self.upsert_product(p["product_code"], p["product_name"], p.get("sku"), new_status)

    def delete_product_by_id(self, product_id: int) -> None:
        # Xoá cứng. Nếu có ràng buộc khoá ngoại, SQL sẽ báo lỗi -> UI sẽ hiển thị.
        self.execute("DELETE FROM dbo.products WHERE id=?", [product_id])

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

    def search_products(self, term: str) -> List[Dict[str, Any]]:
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