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
USE FashionDB;
GO

/* A. Gỡ xung đột VIEW bom_lines (nếu ai đó từng tạo VIEW trùng tên) */
IF OBJECT_ID('dbo.bom_lines','V') IS NOT NULL
  DROP VIEW dbo.bom_lines;
GO

/* B. Bổ sung cột/FK còn thiếu cho products (idempotent) */
IF COL_LENGTH('dbo.products','main_fabric_id') IS NULL
  ALTER TABLE dbo.products ADD main_fabric_id INT NULL;
IF COL_LENGTH('dbo.products','main_supplier_id') IS NULL
  ALTER TABLE dbo.products ADD main_supplier_id INT NULL;

IF COL_LENGTH('dbo.products','main_fabric_id') IS NOT NULL
AND OBJECT_ID('dbo.materials') IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_main_fabric')
  ALTER TABLE dbo.products
    ADD CONSTRAINT FK_products_main_fabric FOREIGN KEY(main_fabric_id) REFERENCES dbo.materials(id);

IF COL_LENGTH('dbo.products','main_supplier_id') IS NOT NULL
AND OBJECT_ID('dbo.suppliers') IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_main_supplier')
  ALTER TABLE dbo.products
    ADD CONSTRAINT FK_products_main_supplier FOREIGN KEY(main_supplier_id) REFERENCES dbo.suppliers(id);
GO

/* C. Bổ sung supplier_id cho product_boms + index lọc (idempotent) */
IF OBJECT_ID('dbo.product_boms','U') IS NOT NULL
BEGIN
  IF COL_LENGTH('dbo.product_boms','supplier_id') IS NULL
    ALTER TABLE dbo.product_boms ADD supplier_id INT NULL;

  IF COL_LENGTH('dbo.product_boms','supplier_id') IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_product_boms_supplier')
    ALTER TABLE dbo.product_boms
      ADD CONSTRAINT FK_product_boms_supplier FOREIGN KEY (supplier_id) REFERENCES dbo.suppliers(id);

  IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_product_boms_prod_sup_ver' AND object_id=OBJECT_ID('dbo.product_boms'))
    CREATE INDEX IX_product_boms_prod_sup_ver ON dbo.product_boms(product_id, supplier_id, version_no);

  IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UQ_product_boms_active_per_supplier' AND object_id=OBJECT_ID('dbo.product_boms'))
    CREATE UNIQUE INDEX UQ_product_boms_active_per_supplier
      ON dbo.product_boms(product_id, supplier_id, is_active)
      WHERE is_active = 1 AND supplier_id IS NOT NULL;

  IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UQ_product_boms_active_null_supplier' AND object_id=OBJECT_ID('dbo.product_boms'))
    CREATE UNIQUE INDEX UQ_product_boms_active_null_supplier
      ON dbo.product_boms(product_id, is_active)
      WHERE is_active = 1 AND supplier_id IS NULL;
END
GO

/* D. Tạo bảng bom_lines nếu chưa có (alias dòng BOM hoạt động) */
IF OBJECT_ID('dbo.bom_lines','U') IS NULL
BEGIN
  CREATE TABLE dbo.bom_lines(
    id             INT IDENTITY(1,1) PRIMARY KEY,
    product_id     INT NOT NULL,
    material_id    INT NOT NULL,
    per_unit_qty   DECIMAL(18,4) NOT NULL CONSTRAINT DF_bom_lines_qty   DEFAULT(1),
    wastage_pct    DECIMAL(9,4)  NOT NULL CONSTRAINT DF_bom_lines_waste DEFAULT(0),
    is_main_fabric BIT           NOT NULL CONSTRAINT DF_bom_lines_main  DEFAULT(0)
  );
  ALTER TABLE dbo.bom_lines
    ADD CONSTRAINT FK_bom_lines_products  FOREIGN KEY(product_id)  REFERENCES dbo.products(id),
        CONSTRAINT FK_bom_lines_materials FOREIGN KEY(material_id) REFERENCES dbo.materials(id);
  IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UX_bom_lines_prod_mat' AND object_id=OBJECT_ID('dbo.bom_lines'))
    CREATE UNIQUE INDEX UX_bom_lines_prod_mat ON dbo.bom_lines(product_id, material_id);
  IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_bom_lines_product' AND object_id=OBJECT_ID('dbo.bom_lines'))
    CREATE INDEX IX_bom_lines_product ON dbo.bom_lines(product_id, is_main_fabric);
END
GO

/* E. (Re)build VIEW v_product_bom_lines an toàn theo hiện trạng */
DECLARE @sql NVARCHAR(MAX);
IF OBJECT_ID('dbo.product_boms','U') IS NOT NULL
BEGIN
  SET @sql = N'
  CREATE OR ALTER VIEW dbo.v_product_bom_lines AS
  SELECT
    p.product_code,
    bx.version_no,
    bx.is_active,
    bx.supplier_id,
    s.supplier_name,
    m.id             AS material_id,
    m.material_code,
    m.material_name,
    m.material_type,
    m.unit,
    l.per_unit_qty,
    l.wastage_pct,
    l.is_main_fabric
  FROM dbo.bom_lines   AS l
  JOIN dbo.products    AS p ON p.id = l.product_id
  JOIN dbo.materials   AS m ON m.id = l.material_id
  OUTER APPLY (
    SELECT TOP(1) b.version_no, b.is_active, b.supplier_id
    FROM dbo.product_boms b
    WHERE b.product_id = p.id
    ORDER BY b.is_active DESC, b.version_no DESC
  ) AS bx
  LEFT JOIN dbo.suppliers AS s ON s.id = bx.supplier_id;';
END
ELSE
BEGIN
  SET @sql = N'
  CREATE OR ALTER VIEW dbo.v_product_bom_lines AS
  SELECT
    p.product_code,
    CAST(NULL AS INT) AS version_no,
    CAST(1 AS BIT)    AS is_active,
    m.default_supplier_id AS supplier_id,
    s.supplier_name,
    m.id             AS material_id,
    m.material_code,
    m.material_name,
    m.material_type,
    m.unit,
    l.per_unit_qty,
    l.wastage_pct,
    l.is_main_fabric
  FROM dbo.bom_lines   AS l
  JOIN dbo.products    AS p ON p.id = l.product_id
  JOIN dbo.materials   AS m ON m.id = l.material_id
  LEFT JOIN dbo.suppliers AS s ON s.id = m.default_supplier_id;';
END
EXEC sp_executesql @sql;
GO
GRANT SELECT ON dbo.v_product_bom_lines TO app_executor;
GO

/* F. Chuẩn hoá bảng STAGING cho import Excel */
IF OBJECT_ID('dbo.stg_products','U') IS NULL
BEGIN
  CREATE TABLE dbo.stg_products(
    product_code   NVARCHAR(64)  NOT NULL,
    product_name   NVARCHAR(255) NULL,
    sku            NVARCHAR(64)  NULL,
    status         VARCHAR(32)   NULL,
    collection_code NVARCHAR(64) NULL,
    collection_name NVARCHAR(128) NULL,
    factory_code   NVARCHAR(64)  NULL,
    factory_name   NVARCHAR(128) NULL,
    supplier_code  NVARCHAR(64)  NULL,
    supplier_name  NVARCHAR(128) NULL,
    planned_qty    DECIMAL(18,4) NULL,
    planned_start  NVARCHAR(32)  NULL,
    planned_end    NVARCHAR(32)  NULL
  );
END
ELSE
BEGIN
  IF COL_LENGTH('dbo.stg_products','collection_code') IS NULL  ALTER TABLE dbo.stg_products ADD collection_code  NVARCHAR(64)  NULL;
  IF COL_LENGTH('dbo.stg_products','collection_name') IS NULL  ALTER TABLE dbo.stg_products ADD collection_name  NVARCHAR(128) NULL;
  IF COL_LENGTH('dbo.stg_products','factory_code') IS NULL     ALTER TABLE dbo.stg_products ADD factory_code     NVARCHAR(64)  NULL;
  IF COL_LENGTH('dbo.stg_products','factory_name') IS NULL     ALTER TABLE dbo.stg_products ADD factory_name     NVARCHAR(128) NULL;
  IF COL_LENGTH('dbo.stg_products','supplier_code') IS NULL    ALTER TABLE dbo.stg_products ADD supplier_code    NVARCHAR(64)  NULL;
  IF COL_LENGTH('dbo.stg_products','supplier_name') IS NULL    ALTER TABLE dbo.stg_products ADD supplier_name    NVARCHAR(128) NULL;
  IF COL_LENGTH('dbo.stg_products','planned_qty') IS NULL      ALTER TABLE dbo.stg_products ADD planned_qty      DECIMAL(18,4) NULL;
  IF COL_LENGTH('dbo.stg_products','planned_start') IS NULL    ALTER TABLE dbo.stg_products ADD planned_start    NVARCHAR(32)  NULL;
  IF COL_LENGTH('dbo.stg_products','planned_end') IS NULL      ALTER TABLE dbo.stg_products ADD planned_end      NVARCHAR(32)  NULL;
END
GO

/* G. Proc áp dụng staging theo MÃ, an toàn CREATE/ALTER đầu batch */
CREATE OR ALTER PROCEDURE dbo.sp_products_import_staging_apply
AS
BEGIN
  SET NOCOUNT ON;

  /* 1) Collections */
  MERGE dbo.collections AS t
  USING (SELECT DISTINCT collection_code, collection_name FROM dbo.stg_products WHERE collection_code IS NOT NULL) s
  ON t.code = s.collection_code
  WHEN MATCHED THEN UPDATE SET t.name = COALESCE(s.collection_name, t.name), t.active=1
  WHEN NOT MATCHED THEN INSERT(code,name) VALUES(s.collection_code, COALESCE(s.collection_name, s.collection_code));

  /* 2) Suppliers */
  MERGE dbo.suppliers AS t
  USING (SELECT DISTINCT supplier_code, supplier_name FROM dbo.stg_products WHERE supplier_code IS NOT NULL) s
  ON t.supplier_code = s.supplier_code
  WHEN MATCHED THEN UPDATE SET t.supplier_name = COALESCE(s.supplier_name, t.supplier_name)
  WHEN NOT MATCHED THEN INSERT(supplier_code,supplier_name) VALUES(s.supplier_code, COALESCE(s.supplier_name, s.supplier_code));

  /* 3) Factories (link supplier theo mã nếu có) */
  MERGE dbo.factories AS t
  USING (
    SELECT DISTINCT sp.factory_code, sp.factory_name, s2.id AS supplier_id
    FROM dbo.stg_products sp
    LEFT JOIN dbo.suppliers s2 ON s2.supplier_code = sp.supplier_code
    WHERE sp.factory_code IS NOT NULL
  ) s
  ON t.factory_code = s.factory_code
  WHEN MATCHED THEN UPDATE SET t.factory_name = COALESCE(s.factory_name, t.factory_name), t.supplier_id = COALESCE(s.supplier_id, t.supplier_id)
  WHEN NOT MATCHED THEN INSERT(factory_code,factory_name,supplier_id) VALUES(s.factory_code, COALESCE(s.factory_name, s.factory_code), s.supplier_id);

  /* 4) Products (map theo mã, KHÔNG ép kiểu int vào mã) */
  MERGE dbo.products AS t
  USING (
    SELECT
      sp.product_code,
      sp.product_name,
      sp.sku,
      sp.status,
      c.id  AS collection_id,
      f.id  AS factory_id,
      sup.id AS main_supplier_id
    FROM dbo.stg_products sp
    LEFT JOIN dbo.collections c ON c.code = sp.collection_code
    LEFT JOIN dbo.factories  f ON f.factory_code = sp.factory_code
    LEFT JOIN dbo.suppliers sup ON sup.supplier_code = sp.supplier_code
  ) s
  ON t.product_code = s.product_code
  WHEN MATCHED THEN UPDATE SET
    t.product_name     = COALESCE(s.product_name, t.product_name),
    t.sku              = COALESCE(s.sku, t.sku),
    t.status           = COALESCE(s.status, t.status),
    t.collection_id    = COALESCE(s.collection_id, t.collection_id),
    t.factory_id       = COALESCE(s.factory_id, t.factory_id),
    t.main_supplier_id = COALESCE(s.main_supplier_id, t.main_supplier_id)
  WHEN NOT MATCHED THEN INSERT(product_code, product_name, sku, status, collection_id, factory_id, main_supplier_id)
    VALUES(s.product_code, COALESCE(s.product_name, s.product_code), s.sku, COALESCE(s.status,'DRAFT'), s.collection_id, s.factory_id, s.main_supplier_id);

  /* 5) Tuỳ chọn: tạo WO nếu có planned_qty + factory_code (bỏ qua lỗi) */
  DECLARE @pcode NVARCHAR(64), @fcode NVARCHAR(64), @qty DECIMAL(18,4), @start DATE, @end DATE, @wo NVARCHAR(64);
  DECLARE cur CURSOR LOCAL FAST_FORWARD FOR
    SELECT sp.product_code, sp.factory_code,
           TRY_CONVERT(DECIMAL(18,4), sp.planned_qty),
           TRY_CONVERT(DATE, sp.planned_start, 105),
           TRY_CONVERT(DATE, sp.planned_end,   105)
    FROM dbo.stg_products sp
    WHERE sp.planned_qty IS NOT NULL AND TRY_CONVERT(DECIMAL(18,4), sp.planned_qty) > 0;

  OPEN cur; FETCH NEXT FROM cur INTO @pcode,@fcode,@qty,@start,@end;
  WHILE @@FETCH_STATUS = 0
  BEGIN
    IF @qty > 0 AND @fcode IS NOT NULL
    BEGIN
      BEGIN TRY
        EXEC dbo.sp_work_order_create
          @product_code=@pcode, @factory_code=@fcode,
          @planned_qty=@qty, @planned_start=@start, @planned_end=@end,
          @note=N'Imported from staging', @wo_no=@wo OUTPUT;
      END TRY
      BEGIN CATCH
        -- bỏ qua lỗi tạo WO để không chặn toàn batch
      END CATCH
    END
    FETCH NEXT FROM cur INTO @pcode,@fcode,@qty,@start,@end;
  END
  CLOSE cur; DEALLOCATE cur;
END
GO
GRANT EXECUTE ON dbo.sp_products_import_staging_apply TO app_executor;
GO

/* H. Proc dọn staging (tuỳ chọn) */
CREATE OR ALTER PROCEDURE dbo.sp_products_import_staging_clear
AS
BEGIN
  SET NOCOUNT ON; DELETE FROM dbo.stg_products;
END
GO
GRANT EXECUTE ON dbo.sp_products_import_staging_clear TO app_executor;
GO
