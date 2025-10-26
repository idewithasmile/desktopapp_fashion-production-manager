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


