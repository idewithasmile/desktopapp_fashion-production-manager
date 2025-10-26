USE FashionDB;
GO

-- VIEWS
CREATE OR ALTER VIEW dbo.v_material_onhand AS
  SELECT material_id, warehouse_id, SUM(qty) AS qty_on_hand
  FROM dbo.material_moves GROUP BY material_id, warehouse_id;
GO

CREATE OR ALTER VIEW dbo.v_product_onhand AS
  SELECT product_id, warehouse_id, SUM(qty) AS qty_on_hand
  FROM dbo.product_moves GROUP BY product_id, warehouse_id;
GO

CREATE OR ALTER VIEW dbo.v_products_with_progress AS
  SELECT p.*,
         CASE p.status
           WHEN 'REJECTED' THEN 0 WHEN 'IDEATION' THEN 5 WHEN 'APPROVED' THEN 10
           WHEN 'PATTERN_MAKING' THEN 20 WHEN 'SAMPLE_SEWING' THEN 35 WHEN 'COUNTER_SAMPLE' THEN 45
           WHEN 'WAITING_PRODUCTION' THEN 50 WHEN 'MANUFACTURING' THEN 75
           WHEN 'ON_SALE' THEN 100 WHEN 'DISCONTINUED' THEN 100 ELSE 0 END AS progress_pct
  FROM dbo.products AS p;
GO

CREATE OR ALTER VIEW dbo.v_product_primary_image AS
SELECT product_id, id AS image_id, mime, thumb
FROM (
  SELECT pi.*, ROW_NUMBER() OVER(PARTITION BY product_id ORDER BY is_primary DESC, created_at DESC) rn
  FROM dbo.product_images pi
) s WHERE rn=1;
GO

CREATE OR ALTER VIEW dbo.v_product_main_fabric AS
SELECT p.id AS product_id, p.product_code, p.product_name,
       m.material_code, m.material_name,
       s.supplier_name AS fabric_supplier_name
FROM dbo.products p
JOIN dbo.product_boms b ON b.product_id=p.id AND b.is_active=1
JOIN dbo.product_bom_lines bl ON bl.bom_id=b.id AND bl.is_main_fabric=1
JOIN dbo.materials m ON m.id=bl.material_id
LEFT JOIN dbo.suppliers s ON s.id=m.default_supplier_id;
GO

CREATE OR ALTER VIEW dbo.v_work_orders AS
SELECT w.id, w.wo_no, w.status, w.planned_qty, w.planned_start, w.planned_end,
       p.product_code, p.product_name,
       f.factory_code, f.factory_name
FROM dbo.work_orders w
JOIN dbo.products p ON p.id=w.product_id
JOIN dbo.factories f ON f.id=w.factory_id;
GO

CREATE OR ALTER VIEW dbo.v_work_order_issued AS
SELECT g.work_order_id, l.material_id, SUM(l.qty) AS issued_qty
FROM dbo.gi_material_lines l
JOIN dbo.gi_material_issues g ON g.id=l.issue_id
GROUP BY g.work_order_id, l.material_id;
GO

-- ROLES
IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name='app_reader')  CREATE ROLE app_reader;
IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name='app_writer')  CREATE ROLE app_writer;
IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name='app_executor')CREATE ROLE app_executor;
GO

-- GRANTS
GRANT SELECT ON dbo.v_material_onhand TO app_reader;
GRANT SELECT ON dbo.v_product_onhand TO app_reader;
GRANT SELECT ON dbo.v_products_with_progress TO app_reader;
GRANT SELECT ON dbo.v_product_primary_image TO app_reader;
GRANT SELECT ON dbo.v_product_main_fabric TO app_reader;
GRANT SELECT ON dbo.v_work_orders TO app_reader;
GRANT SELECT ON dbo.v_work_order_issued TO app_reader;

GRANT SELECT ON dbo.products TO app_reader;
GRANT SELECT ON dbo.materials TO app_reader;
GRANT SELECT ON dbo.suppliers TO app_reader;
GRANT SELECT ON dbo.warehouses TO app_reader;
GRANT SELECT ON dbo.factories TO app_reader;
GRANT SELECT ON dbo.product_boms TO app_reader;
GRANT SELECT ON dbo.product_bom_lines TO app_reader;

GRANT SELECT,INSERT,UPDATE ON dbo.products TO app_writer;
GRANT SELECT,INSERT,UPDATE ON dbo.product_images TO app_writer;
GRANT SELECT,INSERT,UPDATE ON dbo.work_orders TO app_writer;

GRANT EXECUTE ON dbo.sp_upsert_product TO app_executor;
GRANT EXECUTE ON dbo.sp_bom_upsert TO app_executor;
GRANT EXECUTE ON dbo.sp_work_order_create TO app_executor;
GRANT EXECUTE ON dbo.sp_issue_materials_for_wo TO app_executor;
GRANT EXECUTE ON dbo.sp_post_grn TO app_executor;
GRANT EXECUTE ON dbo.sp_post_production_receipt TO app_executor;
GO
