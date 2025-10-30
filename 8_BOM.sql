--1) Unique index đảm bảo 1 BOM active/SP+NCC
USE FashionDB;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UQ_product_boms_active_per_supplier' AND object_id=OBJECT_ID('dbo.product_boms'))
CREATE UNIQUE INDEX UQ_product_boms_active_per_supplier
  ON dbo.product_boms(product_id, supplier_id, is_active)
  WHERE is_active = 1 AND supplier_id IS NOT NULL;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UQ_product_boms_active_null_supplier' AND object_id=OBJECT_ID('dbo.product_boms'))
CREATE UNIQUE INDEX UQ_product_boms_active_null_supplier
  ON dbo.product_boms(product_id, is_active)
  WHERE is_active = 1 AND supplier_id IS NULL;
GO




--2) SP: danh sách BOM theo NCC
USE FashionDB;
GO
CREATE OR ALTER PROCEDURE dbo.sp_product_boms_by_supplier
  @product_code NVARCHAR(64)
AS
BEGIN
  SET NOCOUNT ON;
  SELECT 
    b.id AS bom_id,
    b.version_no,
    b.is_active,
    b.supplier_id,
    s.supplier_name,
    b.note,
    b.created_at,
    COUNT(bl.id) AS line_count
  FROM dbo.products p
  JOIN dbo.product_boms b ON b.product_id = p.id
  LEFT JOIN dbo.suppliers s ON s.id = b.supplier_id
  LEFT JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id
  WHERE p.product_code = @product_code
  GROUP BY b.id, b.version_no, b.is_active, b.supplier_id, s.supplier_name, b.note, b.created_at
  ORDER BY s.supplier_name, b.version_no DESC;
END;
GO

--3) SP: đặt active BOM
USE FashionDB;
GO
CREATE OR ALTER PROCEDURE dbo.sp_bom_set_active
  @bom_id INT
AS
BEGIN
  SET NOCOUNT ON; SET XACT_ABORT ON;
  BEGIN TRAN;
  DECLARE @pid INT, @sid INT;
  SELECT @pid = product_id, @sid = supplier_id 
  FROM dbo.product_boms WHERE id = @bom_id;
  IF @pid IS NULL THROW 50100, 'BOM not found', 1;

  UPDATE dbo.product_boms 
    SET is_active = 0 
  WHERE product_id = @pid 
    AND ((@sid IS NULL AND supplier_id IS NULL) OR supplier_id = @sid)
    AND id <> @bom_id;

  UPDATE dbo.product_boms SET is_active = 1 WHERE id = @bom_id;
  COMMIT;
END;
GO


--4) SP: xóa BOM (không cho xóa active)
USE FashionDB;
GO
CREATE OR ALTER PROCEDURE dbo.sp_bom_delete
  @bom_id INT
AS
BEGIN
  SET NOCOUNT ON;
  IF EXISTS(SELECT 1 FROM dbo.product_boms WHERE id=@bom_id AND is_active=1)
    THROW 50101, 'Cannot delete active BOM', 1;
  DELETE FROM dbo.product_boms WHERE id=@bom_id;
END;
GO

--5) SP: upsert BOM (có supplier_id)
USE FashionDB;
GO
CREATE OR ALTER PROCEDURE dbo.sp_bom_upsert
  @product_code NVARCHAR(64),
  @version_no   INT,
  @supplier_id  INT = NULL,
  @note         NVARCHAR(255) = NULL,
  @lines_json   NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON; SET XACT_ABORT ON;
  BEGIN TRAN;

  DECLARE @pid INT = (SELECT id FROM dbo.products WHERE product_code=@product_code);
  IF @pid IS NULL THROW 50010, 'Product not found', 1;

  IF @supplier_id IS NOT NULL AND EXISTS (
    SELECT 1
    FROM OPENJSON(@lines_json) WITH(material_code NVARCHAR(64) '$.material_code') j
    JOIN dbo.materials m ON m.material_code=j.material_code
    WHERE COALESCE(m.default_supplier_id,0) <> @supplier_id
  )
    THROW 50011, 'All materials must belong to selected supplier', 1;

  DECLARE @bom_id INT =
    (SELECT id FROM dbo.product_boms 
      WHERE product_id=@pid AND version_no=@version_no
        AND ((@supplier_id IS NULL AND supplier_id IS NULL) OR supplier_id=@supplier_id));

  IF @bom_id IS NULL
  BEGIN
    UPDATE dbo.product_boms SET is_active=0
      WHERE product_id=@pid
        AND ((@supplier_id IS NULL AND supplier_id IS NULL) OR supplier_id=@supplier_id)
        AND is_active=1;

    INSERT dbo.product_boms(product_id, version_no, supplier_id, is_active, note)
    VALUES(@pid, @version_no, @supplier_id, 1, @note);
    SET @bom_id = SCOPE_IDENTITY();
  END
  ELSE
  BEGIN
    UPDATE dbo.product_boms SET is_active=1, note=@note WHERE id=@bom_id;
    DELETE dbo.product_bom_lines WHERE bom_id=@bom_id;
  END

  INSERT dbo.product_bom_lines(bom_id, material_id, per_unit_qty, wastage_pct, is_main_fabric)
  SELECT @bom_id, m.id,
         COALESCE(TRY_CONVERT(DECIMAL(18,4), j.per_unit_qty), 1),
         COALESCE(TRY_CONVERT(DECIMAL(5,2),  j.wastage_pct), 0),
         COALESCE(TRY_CONVERT(BIT, j.is_main_fabric), 0)
  FROM OPENJSON(@lines_json) WITH(
    material_code NVARCHAR(64) '$.material_code',
    per_unit_qty  NVARCHAR(64) '$.per_unit_qty',
    wastage_pct   NVARCHAR(64) '$.wastage_pct',
    is_main_fabric NVARCHAR(5) '$.is_main_fabric'
  ) j
  JOIN dbo.materials m ON m.material_code=j.material_code;

  IF (SELECT COUNT(*) FROM dbo.product_bom_lines WHERE bom_id=@bom_id AND is_main_fabric=1) <> 1
    THROW 50012, 'BOM must have exactly one main fabric', 1;

  COMMIT;
END;
GO

GRANT EXECUTE ON dbo.sp_product_boms_by_supplier TO app_executor;
GRANT EXECUTE ON dbo.sp_bom_set_active      TO app_executor;
GRANT EXECUTE ON dbo.sp_bom_delete          TO app_executor;
GRANT EXECUTE ON dbo.sp_bom_upsert          TO app_executor;
GO



/* A) CỘT VÀ FK */
IF COL_LENGTH('dbo.products','main_fabric_id') IS NULL
    ALTER TABLE dbo.products ADD main_fabric_id INT NULL;
IF COL_LENGTH('dbo.products','main_supplier_id') IS NULL
    ALTER TABLE dbo.products ADD main_supplier_id INT NULL;
GO

IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = 'FK_products_main_fabric')
    ALTER TABLE dbo.products 
      ADD CONSTRAINT FK_products_main_fabric FOREIGN KEY (main_fabric_id) REFERENCES dbo.materials(id);
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = 'FK_products_main_supplier')
    ALTER TABLE dbo.products 
      ADD CONSTRAINT FK_products_main_supplier FOREIGN KEY (main_supplier_id) REFERENCES dbo.suppliers(id);
GO

/* B) VIEW: CHỈ tạo/ALTER khi đúng loại; nếu tên đã bị table/synonym chiếm thì BỎ QUA */
SET ANSI_NULLS ON; 
GO
SET QUOTED_IDENTIFIER ON;
GO

IF EXISTS (SELECT 1 FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.bom_lines') AND type = 'V')
BEGIN
    EXEC(N'
    ALTER VIEW dbo.bom_lines AS
    SELECT bl.id, b.product_id, bl.material_id, bl.per_unit_qty, bl.wastage_pct, bl.is_main_fabric
    FROM dbo.product_bom_lines bl
    JOIN dbo.product_boms b ON b.id = bl.bom_id
    WHERE b.is_active = 1;
    ');
END
ELSE IF NOT EXISTS (SELECT 1 FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.bom_lines'))
BEGIN
    EXEC(N'
    CREATE VIEW dbo.bom_lines AS
    SELECT bl.id, b.product_id, bl.material_id, bl.per_unit_qty, bl.wastage_pct, bl.is_main_fabric
    FROM dbo.product_bom_lines bl
    JOIN dbo.product_boms b ON b.id = bl.bom_id
    WHERE b.is_active = 1;
    ');
END
-- nếu dbo.bom_lines tồn tại nhưng KHÔNG phải VIEW => bỏ qua
GO

SET ANSI_NULLS ON; 
GO
SET QUOTED_IDENTIFIER ON;
GO

IF EXISTS (SELECT 1 FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.boms') AND type = 'V')
BEGIN
    EXEC(N'
    ALTER VIEW dbo.boms AS
    SELECT id AS bom_id, product_id, version_no, supplier_id, is_active, note
    FROM dbo.product_boms;
    ');
END
ELSE IF NOT EXISTS (SELECT 1 FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.boms'))
BEGIN
    EXEC(N'
    CREATE VIEW dbo.boms AS
    SELECT id AS bom_id, product_id, version_no, supplier_id, is_active, note
    FROM dbo.product_boms;
    ');
END
-- nếu dbo.boms tồn tại nhưng KHÔNG phải VIEW => bỏ qua
GO

/* C) STAGING CỘT THIẾU */
IF COL_LENGTH('dbo.stg_products','factory_name') IS NULL
    ALTER TABLE dbo.stg_products ADD factory_name NVARCHAR(255) NULL;
IF COL_LENGTH('dbo.stg_products','planned_qty') IS NULL
    ALTER TABLE dbo.stg_products ADD planned_qty DECIMAL(18,4) NULL;
GO

/* D) UNIQUE CHO product_code: chỉ thêm nếu chưa có */
IF NOT EXISTS (
    SELECT 1
    FROM sys.key_constraints
    WHERE name = 'UQ_products_product_code'
      AND parent_object_id = OBJECT_ID('dbo.products')
)
BEGIN
    ALTER TABLE dbo.products
      ADD CONSTRAINT UQ_products_product_code UNIQUE(product_code);
END
GO



/* ===== View cho BOM lines (idempotent) ===== */
SET ANSI_NULLS ON;
GO
SET QUOTED_IDENTIFIER ON;
GO

IF EXISTS (SELECT 1 FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.v_product_bom_lines') AND type = 'V')
BEGIN
    EXEC(N'
    ALTER VIEW dbo.v_product_bom_lines AS
    SELECT
        p.product_code,
        p.product_name,
        b.id              AS bom_id,
        b.version_no,
        b.is_active,
        b.supplier_id,
        s.supplier_name,
        bl.per_unit_qty,
        bl.wastage_pct,
        bl.is_main_fabric,
        m.material_code,
        m.material_name,
        m.material_type,
        m.unit
    FROM dbo.product_boms b
    JOIN dbo.products p        ON p.id = b.product_id
    JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id
    JOIN dbo.materials m       ON m.id = bl.material_id
    LEFT JOIN dbo.suppliers s  ON s.id = b.supplier_id;
    ');
END
ELSE IF NOT EXISTS (SELECT 1 FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.v_product_bom_lines'))
BEGIN
    EXEC(N'
    CREATE VIEW dbo.v_product_bom_lines AS
    SELECT
        p.product_code,
        p.product_name,
        b.id              AS bom_id,
        b.version_no,
        b.is_active,
        b.supplier_id,
        s.supplier_name,
        bl.per_unit_qty,
        bl.wastage_pct,
        bl.is_main_fabric,
        m.material_code,
        m.material_name,
        m.material_type,
        m.unit
    FROM dbo.product_boms b
    JOIN dbo.products p        ON p.id = b.product_id
    JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id
    JOIN dbo.materials m       ON m.id = bl.material_id
    LEFT JOIN dbo.suppliers s  ON s.id = b.supplier_id;
    ');
END
GO

/* ===== Backfill 2 cột nếu CHÚNG ĐÃ TỒN TẠI (an toàn) ===== */
IF COL_LENGTH('dbo.products','main_fabric_id') IS NOT NULL
BEGIN
    ;WITH mf AS (
      SELECT p.id AS product_id,
             MAX(CASE WHEN bl.is_main_fabric = 1 THEN m.id END) AS main_fabric_id
      FROM dbo.product_boms b
      JOIN dbo.product_bom_lines bl ON bl.bom_id = b.id
      JOIN dbo.materials m ON m.id = bl.material_id
      JOIN dbo.products p ON p.id = b.product_id
      WHERE b.is_active = 1
      GROUP BY p.id
    )
    UPDATE p
    SET p.main_fabric_id = mf.main_fabric_id
    FROM dbo.products p
    JOIN mf ON mf.product_id = p.id
    WHERE p.main_fabric_id IS NULL AND mf.main_fabric_id IS NOT NULL;
END
GO

IF COL_LENGTH('dbo.products','main_supplier_id') IS NOT NULL
BEGIN
    UPDATE p
    SET p.main_supplier_id = m.default_supplier_id
    FROM dbo.products p
    JOIN dbo.materials m ON m.id = p.main_fabric_id
    WHERE p.main_supplier_id IS NULL AND m.default_supplier_id IS NOT NULL;
END
GO


-- Đặt ở ngay đầu mỗi stored procedure import hoặc script batch import
SET NOCOUNT ON;


--====================================================================================================


/* 1) Chuẩn hoá dbo.bom_lines -> VIEW */
IF OBJECT_ID('dbo.bom_lines') IS NOT NULL
BEGIN
    DECLARE @t NVARCHAR(2) = (SELECT type FROM sys.objects WHERE object_id = OBJECT_ID('dbo.bom_lines'));
    IF @t = 'V' DROP VIEW dbo.bom_lines;
    ELSE IF @t = 'U' DROP TABLE dbo.bom_lines;
    ELSE IF @t IN ('P','PC') DROP PROCEDURE dbo.bom_lines;
    ELSE IF @t IN ('FN','IF','TF') DROP FUNCTION dbo.bom_lines;
END
GO
CREATE VIEW dbo.bom_lines
AS
SELECT 
    bl.id,
    b.product_id,
    bl.material_id,
    bl.per_unit_qty,
    bl.wastage_pct,
    bl.is_main_fabric
FROM dbo.product_bom_lines bl
JOIN dbo.product_boms b ON b.id = bl.bom_id
WHERE b.is_active = 1;
GO

/* 2) Chuẩn hoá dbo.boms -> VIEW */
IF OBJECT_ID('dbo.boms') IS NOT NULL
BEGIN
    DECLARE @t NVARCHAR(2) = (SELECT type FROM sys.objects WHERE object_id = OBJECT_ID('dbo.boms'));
    IF @t = 'V' DROP VIEW dbo.boms;
    ELSE IF @t = 'U' DROP TABLE dbo.boms;
    ELSE IF @t IN ('P','PC') DROP PROCEDURE dbo.boms;
    ELSE IF @t IN ('FN','IF','TF') DROP FUNCTION dbo.boms;
END
GO
CREATE VIEW dbo.boms
AS
SELECT 
    id AS bom_id,
    product_id,
    version_no,
    supplier_id,
    is_active,
    note
FROM dbo.product_boms;
GO

