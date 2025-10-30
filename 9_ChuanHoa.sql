--Chuẩn hóa cơ sở dữ liệu cuối cùng:

USE FashionDB;
GO
/* --- A. Bổ sung cột và FK an toàn cho products --- */
IF COL_LENGTH('dbo.products','main_fabric_id') IS NULL
  ALTER TABLE dbo.products ADD main_fabric_id INT NULL;
IF COL_LENGTH('dbo.products','main_supplier_id') IS NULL
  ALTER TABLE dbo.products ADD main_supplier_id INT NULL;
GO
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_main_fabric')
AND COL_LENGTH('dbo.products','main_fabric_id') IS NOT NULL
  ALTER TABLE dbo.products
  ADD CONSTRAINT FK_products_main_fabric FOREIGN KEY(main_fabric_id) REFERENCES dbo.materials(id);
GO
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_main_supplier')
AND COL_LENGTH('dbo.products','main_supplier_id') IS NOT NULL
  ALTER TABLE dbo.products
  ADD CONSTRAINT FK_products_main_supplier FOREIGN KEY(main_supplier_id) REFERENCES dbo.suppliers(id);
GO

/* --- B. Bổ sung supplier_id cho product_boms nếu thiếu --- */
IF COL_LENGTH('dbo.product_boms','supplier_id') IS NULL
  ALTER TABLE dbo.product_boms ADD supplier_id INT NULL;
GO
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_product_boms_supplier')
AND COL_LENGTH('dbo.product_boms','supplier_id') IS NOT NULL
  ALTER TABLE dbo.product_boms
  ADD CONSTRAINT FK_product_boms_supplier FOREIGN KEY (supplier_id) REFERENCES dbo.suppliers(id);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_product_boms_prod_sup_ver' AND object_id=OBJECT_ID('dbo.product_boms'))
  CREATE INDEX IX_product_boms_prod_sup_ver ON dbo.product_boms(product_id, supplier_id, version_no);
GO
/* (Tùy chọn) Unique active mỗi SP-NCC — bỏ comment nếu cần
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UQ_product_boms_active_per_supplier' AND object_id=OBJECT_ID('dbo.product_boms'))
  CREATE UNIQUE INDEX UQ_product_boms_active_per_supplier ON dbo.product_boms(product_id, supplier_id, is_active)
  WHERE is_active=1 AND supplier_id IS NOT NULL;
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UQ_product_boms_active_null_supplier' AND object_id=OBJECT_ID('dbo.product_boms'))
  CREATE UNIQUE INDEX UQ_product_boms_active_null_supplier ON dbo.product_boms(product_id, is_active)
  WHERE is_active=1 AND supplier_id IS NULL;
*/
GO

/* --- C. View chuẩn cho BOM (không đụng tới dbo.bom_lines để tránh xung đột) --- */
CREATE OR ALTER VIEW dbo.v_product_bom_lines AS
SELECT
  p.product_code,
  b.version_no,
  b.is_active,
  b.supplier_id,
  s.supplier_name,
  m.id             AS material_id,
  m.material_code,
  m.material_name,
  m.material_type,
  m.unit,
  bl.per_unit_qty,
  bl.wastage_pct,
  bl.is_main_fabric
FROM dbo.product_boms       AS b
JOIN dbo.products           AS p ON p.id = b.product_id
JOIN dbo.product_bom_lines  AS bl ON bl.bom_id = b.id
JOIN dbo.materials          AS m  ON m.id = bl.material_id
LEFT JOIN dbo.suppliers     AS s  ON s.id = b.supplier_id
WHERE b.is_active = 1;
GO
GRANT SELECT ON dbo.v_product_bom_lines TO app_executor;
GO

/* --- D. Đồng bộ lại main_fabric_id và main_supplier_id từ BOM active --- */
;WITH x AS (
  SELECT p.id AS product_id,
         MAX(CASE WHEN bl.is_main_fabric=1 THEN m.id END) AS main_fabric_id,
         MAX(CASE WHEN bl.is_main_fabric=1 THEN COALESCE(b.supplier_id, m.default_supplier_id) END) AS main_supplier_id
  FROM dbo.products p
  LEFT JOIN dbo.product_boms b ON b.product_id=p.id AND b.is_active=1
  LEFT JOIN dbo.product_bom_lines bl ON bl.bom_id=b.id
  LEFT JOIN dbo.materials m ON m.id=bl.material_id
  GROUP BY p.id
)
UPDATE p
SET p.main_fabric_id = x.main_fabric_id,
    p.main_supplier_id = x.main_supplier_id
FROM dbo.products p
JOIN x ON x.product_id=p.id
WHERE (p.main_fabric_id IS NULL AND x.main_fabric_id IS NOT NULL)
   OR (p.main_supplier_id IS NULL AND x.main_supplier_id IS NOT NULL);
GO

/* --- E. Staging sản phẩm: bảo đảm cột cần thiết tồn tại --- */
IF OBJECT_ID('dbo.stg_products','U') IS NULL
BEGIN
  CREATE TABLE dbo.stg_products(
    row_id INT IDENTITY(1,1) PRIMARY KEY,
    product_code NVARCHAR(64) NULL,
    product_name NVARCHAR(255) NULL,
    sku NVARCHAR(64) NULL,
    status VARCHAR(32) NULL,
    collection_code NVARCHAR(64) NULL,
    factory_code NVARCHAR(64) NULL,
    planned_qty DECIMAL(18,4) NULL
  );
END
ELSE
BEGIN
  IF COL_LENGTH('dbo.stg_products','factory_code') IS NULL ALTER TABLE dbo.stg_products ADD factory_code NVARCHAR(64) NULL;
  IF COL_LENGTH('dbo.stg_products','planned_qty')  IS NULL ALTER TABLE dbo.stg_products ADD planned_qty DECIMAL(18,4) NULL;
END
GO

/* --- F. Ràng buộc chống trùng product_code (an toàn nếu đã có) --- */
IF NOT EXISTS (SELECT 1 FROM sys.key_constraints WHERE name='UQ_products_product_code' AND parent_object_id=OBJECT_ID('dbo.products'))
AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UQ_products_product_code' AND object_id=OBJECT_ID('dbo.products'))
BEGIN
  BEGIN TRY
    ALTER TABLE dbo.products ADD CONSTRAINT UQ_products_product_code UNIQUE(product_code);
  END TRY
  BEGIN CATCH
    PRINT 'Bỏ qua: đã tồn tại unique cho product_code hoặc có dữ liệu trùng cần xử lý trước.';
  END CATCH
END
GO

/* --- G. Seed tối thiểu để UI không trắng (tùy chọn, chạy nếu DB rỗng) --- */
IF NOT EXISTS (SELECT 1 FROM dbo.suppliers) INSERT dbo.suppliers(supplier_code,supplier_name) VALUES(N'NCC001',N'Công ty Vải ABC');
IF NOT EXISTS (SELECT 1 FROM dbo.materials) INSERT dbo.materials(material_code,material_name,material_type,unit,std_cost,default_supplier_id)
VALUES (N'VAI-01',N'Vải cotton 40s',N'vải',N'm',45000,(SELECT TOP 1 id FROM dbo.suppliers ORDER BY id));
IF NOT EXISTS (SELECT 1 FROM dbo.factories) INSERT dbo.factories(factory_code,factory_name,supplier_id)
VALUES (N'XUONG01',N'Xưởng May Minh Long',(SELECT TOP 1 id FROM dbo.suppliers ORDER BY id));
GO




--Soát lỗi để không lỗi=========================================================================================================================
/* B1) Bổ sung cột còn thiếu (an toàn, chỉ thêm khi chưa có) */
IF COL_LENGTH('dbo.products','main_fabric_id')   IS NULL ALTER TABLE dbo.products ADD main_fabric_id   INT NULL;
IF COL_LENGTH('dbo.products','main_supplier_id') IS NULL ALTER TABLE dbo.products ADD main_supplier_id INT NULL;
IF COL_LENGTH('dbo.products','factory_id')       IS NULL ALTER TABLE dbo.products ADD factory_id       INT NULL;
IF COL_LENGTH('dbo.products','planned_qty')      IS NULL ALTER TABLE dbo.products ADD planned_qty      DECIMAL(18,2) NULL;
GO

/* B2) (tuỳ chọn) FK nếu chưa có */
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_main_fabric')
    ALTER TABLE dbo.products  WITH NOCHECK ADD CONSTRAINT FK_products_main_fabric  FOREIGN KEY(main_fabric_id)   REFERENCES dbo.materials(id);
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_main_supplier')
    ALTER TABLE dbo.products  WITH NOCHECK ADD CONSTRAINT FK_products_main_supplier FOREIGN KEY(main_supplier_id) REFERENCES dbo.suppliers(id);
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_factory')
    ALTER TABLE dbo.products  WITH NOCHECK ADD CONSTRAINT FK_products_factory       FOREIGN KEY(factory_id)       REFERENCES dbo.factories(id);
GO

/* B3) Re-create proc để compile lại (chạy lại nguyên khối CREATE OR ALTER của sp_products_import_staging_apply) */
CREATE OR ALTER PROCEDURE dbo.sp_products_import_staging_apply
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    BEGIN TRAN;

    ;WITH norm AS (
        SELECT
            UPPER(REPLACE(LTRIM(RTRIM(product_code)), ' ', '')) AS product_code,
            LTRIM(RTRIM(product_name))                           AS product_name,
            NULLIF(LTRIM(RTRIM(main_supplier_code)), '')         AS main_supplier_code,
            NULLIF(LTRIM(RTRIM(main_supplier_name)), '')         AS main_supplier_name,
            NULLIF(LTRIM(RTRIM(main_fabric_code)), '')           AS main_fabric_code,
            NULLIF(LTRIM(RTRIM(main_fabric_name)), '')           AS main_fabric_name,
            NULLIF(LTRIM(RTRIM(factory_code)), '')               AS factory_code,
            NULLIF(LTRIM(RTRIM(factory_name)), '')               AS factory_name,
            TRY_CONVERT(DECIMAL(18,2), NULLIF(LTRIM(RTRIM(planned_qty)), '')) AS planned_qty
        FROM dbo.stg_products
    ),
    sup AS ( SELECT id, supplier_code, supplier_name FROM dbo.suppliers ),
    fac AS ( SELECT id, factory_code,  factory_name  FROM dbo.factories ),
    mat AS ( SELECT id, material_code, material_name FROM dbo.materials ),
    src AS (
        SELECT
            n.product_code,
            n.product_name,
            COALESCE(s1.id, s2.id) AS main_supplier_id,
            COALESCE(f1.id, f2.id) AS factory_id,
            COALESCE(m1.id, m2.id) AS main_fabric_id,
            n.planned_qty
        FROM norm n
        LEFT JOIN sup s1 ON s1.supplier_code = n.main_supplier_code
        LEFT JOIN sup s2 ON s2.supplier_name = n.main_supplier_name
        LEFT JOIN fac f1 ON f1.factory_code  = n.factory_code
        LEFT JOIN fac f2 ON f2.factory_name  = n.factory_name
        LEFT JOIN mat m1 ON m1.material_code = n.main_fabric_code
        LEFT JOIN mat m2 ON m2.material_name = n.main_fabric_name
    )
    MERGE dbo.products AS tgt
    USING src
      ON tgt.product_code = src.product_code
    WHEN MATCHED THEN
        UPDATE SET
            tgt.product_name     = COALESCE(src.product_name, tgt.product_name),
            tgt.main_supplier_id = src.main_supplier_id,
            tgt.factory_id       = src.factory_id,
            tgt.main_fabric_id   = src.main_fabric_id,
            tgt.planned_qty      = COALESCE(src.planned_qty, tgt.planned_qty)
    WHEN NOT MATCHED BY TARGET THEN
        INSERT (product_code, product_name, main_supplier_id, factory_id, main_fabric_id, planned_qty)
        VALUES (src.product_code, src.product_name, src.main_supplier_id, src.factory_id, src.main_fabric_id, src.planned_qty);

    TRUNCATE TABLE dbo.stg_products;
    COMMIT;
END;
GO



--Khắc phục lỗi No results====================================================================================
