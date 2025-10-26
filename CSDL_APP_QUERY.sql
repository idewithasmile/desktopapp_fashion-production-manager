SELECT name FROM sys.server_principals WHERE name = 'production_manager_desktopapp';

--===========================================================================================
USE FashionDB;
CREATE USER [production_manager_desktopapp] FOR LOGIN [production_manager_desktopapp];

--===========================================================================================
ALTER ROLE db_owner ADD MEMBER [production_manager_desktopapp];

--===========================================================================================
SELECT name, state_desc FROM sys.databases WHERE name = 'FashionDB';

--===========================================================================================
BEGIN TRAN;

DECLARE @fk  sysname,
        @sql nvarchar(max);

-- 1) product_images -> products  (DROP FK hiện có rồi tạo lại với CASCADE)
SELECT @fk = name
FROM sys.foreign_keys
WHERE parent_object_id = OBJECT_ID(N'dbo.product_images')
  AND referenced_object_id = OBJECT_ID(N'dbo.products');

IF @fk IS NOT NULL
BEGIN
  SET @sql = N'ALTER TABLE dbo.product_images DROP CONSTRAINT ' + QUOTENAME(@fk) + N';';
  EXEC sys.sp_executesql @sql;  -- chạy dynamic SQL
END;

IF OBJECT_ID(N'FK_product_images_products', N'F') IS NOT NULL
BEGIN
  ALTER TABLE dbo.product_images DROP CONSTRAINT FK_product_images_products;
END;

ALTER TABLE dbo.product_images
  WITH CHECK ADD CONSTRAINT FK_product_images_products
  FOREIGN KEY (product_id) REFERENCES dbo.products(id)
  ON DELETE CASCADE;

-- 2) pr_product_lines -> products
SELECT @fk = name
FROM sys.foreign_keys
WHERE parent_object_id = OBJECT_ID(N'dbo.pr_product_lines')
  AND referenced_object_id = OBJECT_ID(N'dbo.products');

IF @fk IS NOT NULL
BEGIN
  SET @sql = N'ALTER TABLE dbo.pr_product_lines DROP CONSTRAINT ' + QUOTENAME(@fk) + N';';
  EXEC sys.sp_executesql @sql;
END;

IF OBJECT_ID(N'FK_pr_product_lines_products', N'F') IS NOT NULL
BEGIN
  ALTER TABLE dbo.pr_product_lines DROP CONSTRAINT FK_pr_product_lines_products;
END;

ALTER TABLE dbo.pr_product_lines
  WITH CHECK ADD CONSTRAINT FK_pr_product_lines_products
  FOREIGN KEY (product_id) REFERENCES dbo.products(id)
  ON DELETE CASCADE;

COMMIT;


--===========================================================================================
SELECT fk.name, OBJECT_NAME(fk.parent_object_id) AS child_table,
       fk.delete_referential_action_desc
FROM sys.foreign_keys AS fk
WHERE fk.referenced_object_id = OBJECT_ID(N'dbo.products');

--===========================================================================================
BEGIN TRAN;

-------------------- product_boms -> products
DECLARE @fk sysname, @fk_id int, @child_cols nvarchar(max), @parent_cols nvarchar(max), @sql nvarchar(max);

SELECT TOP (1) @fk=fk.name, @fk_id=fk.object_id
FROM sys.foreign_keys fk
WHERE fk.parent_object_id=OBJECT_ID(N'dbo.product_boms')
  AND fk.referenced_object_id=OBJECT_ID(N'dbo.products');

IF @fk IS NOT NULL
BEGIN
  -- cột con
  SELECT @child_cols = STUFF((
    SELECT ','+QUOTENAME(c.name)
    FROM sys.foreign_key_columns fkc
    JOIN sys.columns c ON c.object_id=fkc.parent_object_id AND c.column_id=fkc.parent_column_id
    WHERE fkc.constraint_object_id=@fk_id
    ORDER BY fkc.constraint_column_id
    FOR XML PATH(''),TYPE).value('.','nvarchar(max)'),1,1,'');
  -- cột cha
  SELECT @parent_cols = STUFF((
    SELECT ','+QUOTENAME(c.name)
    FROM sys.foreign_key_columns fkc
    JOIN sys.columns c ON c.object_id=fkc.referenced_object_id AND c.column_id=fkc.referenced_column_id
    WHERE fkc.constraint_object_id=@fk_id
    ORDER BY fkc.constraint_column_id
    FOR XML PATH(''),TYPE).value('.','nvarchar(max)'),1,1,'');

  SET @sql = N'ALTER TABLE dbo.product_boms DROP CONSTRAINT ' + QUOTENAME(@fk) + N';
               IF OBJECT_ID(N''FK_product_boms_products'', N''F'') IS NOT NULL
                 ALTER TABLE dbo.product_boms DROP CONSTRAINT FK_product_boms_products;
               ALTER TABLE dbo.product_boms WITH CHECK ADD CONSTRAINT FK_product_boms_products
                 FOREIGN KEY ('+@child_cols+N') REFERENCES dbo.products('+@parent_cols+N') ON DELETE CASCADE;';
  EXEC sys.sp_executesql @sql;
END;

-------------------- work_orders -> products
SELECT TOP (1) @fk=fk.name, @fk_id=fk.object_id
FROM sys.foreign_keys fk
WHERE fk.parent_object_id=OBJECT_ID(N'dbo.work_orders')
  AND fk.referenced_object_id=OBJECT_ID(N'dbo.products');

IF @fk IS NOT NULL
BEGIN
  SELECT @child_cols = STUFF((
    SELECT ','+QUOTENAME(c.name)
    FROM sys.foreign_key_columns fkc
    JOIN sys.columns c ON c.object_id=fkc.parent_object_id AND c.column_id=fkc.parent_column_id
    WHERE fkc.constraint_object_id=@fk_id
    ORDER BY fkc.constraint_column_id
    FOR XML PATH(''),TYPE).value('.','nvarchar(max)'),1,1,'');

  SELECT @parent_cols = STUFF((
    SELECT ','+QUOTENAME(c.name)
    FROM sys.foreign_key_columns fkc
    JOIN sys.columns c ON c.object_id=fkc.referenced_object_id AND c.column_id=fkc.referenced_column_id
    WHERE fkc.constraint_object_id=@fk_id
    ORDER BY fkc.constraint_column_id
    FOR XML PATH(''),TYPE).value('.','nvarchar(max)'),1,1,'');

  SET @sql = N'ALTER TABLE dbo.work_orders DROP CONSTRAINT ' + QUOTENAME(@fk) + N';
               IF OBJECT_ID(N''FK_work_orders_products'', N''F'') IS NOT NULL
                 ALTER TABLE dbo.work_orders DROP CONSTRAINT FK_work_orders_products;
               ALTER TABLE dbo.work_orders WITH CHECK ADD CONSTRAINT FK_work_orders_products
                 FOREIGN KEY ('+@child_cols+N') REFERENCES dbo.products('+@parent_cols+N') ON DELETE CASCADE;';
  EXEC sys.sp_executesql @sql;
END;

-------------------- product_moves -> products
SELECT TOP (1) @fk=fk.name, @fk_id=fk.object_id
FROM sys.foreign_keys fk
WHERE fk.parent_object_id=OBJECT_ID(N'dbo.product_moves')
  AND fk.referenced_object_id=OBJECT_ID(N'dbo.products');

IF @fk IS NOT NULL
BEGIN
  SELECT @child_cols = STUFF((
    SELECT ','+QUOTENAME(c.name)
    FROM sys.foreign_key_columns fkc
    JOIN sys.columns c ON c.object_id=fkc.parent_object_id AND c.column_id=fkc.parent_column_id
    WHERE fkc.constraint_object_id=@fk_id
    ORDER BY fkc.constraint_column_id
    FOR XML PATH(''),TYPE).value('.','nvarchar(max)'),1,1,'');
  SELECT @parent_cols = STUFF((
    SELECT ','+QUOTENAME(c.name)
    FROM sys.foreign_key_columns fkc
    JOIN sys.columns c ON c.object_id=fkc.referenced_object_id AND c.column_id=fkc.referenced_column_id
    WHERE fkc.constraint_object_id=@fk_id
    ORDER BY fkc.constraint_column_id
    FOR XML PATH(''),TYPE).value('.','nvarchar(max)'),1,1,'');

  SET @sql = N'ALTER TABLE dbo.product_moves DROP CONSTRAINT ' + QUOTENAME(@fk) + N';
               IF OBJECT_ID(N''FK_product_moves_products'', N''F'') IS NOT NULL
                 ALTER TABLE dbo.product_moves DROP CONSTRAINT FK_product_moves_products;
               ALTER TABLE dbo.product_moves WITH CHECK ADD CONSTRAINT FK_product_moves_products
                 FOREIGN KEY ('+@child_cols+N') REFERENCES dbo.products('+@parent_cols+N') ON DELETE CASCADE;';
  EXEC sys.sp_executesql @sql;
END;

COMMIT;

-- Kiểm chứng
SELECT fk.name, OBJECT_NAME(fk.parent_object_id) AS child_table,
       fk.delete_referential_action_desc
FROM sys.foreign_keys AS fk
WHERE fk.referenced_object_id=OBJECT_ID(N'dbo.products');

--===========================================================================================
-- Cách trực tiếp theo đúng tên FK từ thông báo lỗi
ALTER TABLE dbo.gi_material_issues
  DROP CONSTRAINT [FK__gi_materi__work___0D7A0286];

ALTER TABLE dbo.gi_material_issues
  WITH CHECK ADD CONSTRAINT FK_gi_material_issues_work_orders
  FOREIGN KEY (work_order_id) REFERENCES dbo.work_orders(id)
  ON DELETE CASCADE;


SELECT fk.name, OBJECT_NAME(fk.parent_object_id) AS child_table,
       fk.delete_referential_action_desc
FROM sys.foreign_keys AS fk
WHERE fk.parent_object_id = OBJECT_ID(N'dbo.gi_material_issues');
-- delete_referential_action_desc phải là CASCADE



--===========================================================================================

--===========================================================================================
--Xóa sản phẩm demo:
USE FashionDB;
GO
CREATE OR ALTER PROCEDURE dbo.usp_product_hard_delete
  @product_code NVARCHAR(64)
AS
BEGIN
  SET NOCOUNT ON;
  BEGIN TRY
    BEGIN TRAN;

    DECLARE @pid INT = (SELECT id FROM dbo.products WHERE product_code=@product_code);
    IF @pid IS NULL
    BEGIN
      ROLLBACK TRAN;
      RETURN;
    END

    DECLARE @wo TABLE(id BIGINT);
    INSERT @wo
    SELECT id FROM dbo.work_orders WHERE product_id=@pid;

    -- Xóa theo sản phẩm
    DELETE FROM dbo.product_moves      WHERE product_id=@pid;
    DELETE FROM dbo.pr_product_lines   WHERE product_id=@pid;
    DELETE FROM dbo.product_boms       WHERE product_id=@pid;
    DELETE FROM dbo.product_images     WHERE product_id=@pid;

    -- Xóa theo WO (phải trước khi xóa work_orders)
    DELETE FROM dbo.material_moves         WHERE work_order_id IN (SELECT id FROM @wo);  -- FIX
    DELETE FROM dbo.gi_material_issues     WHERE work_order_id IN (SELECT id FROM @wo);
    DELETE FROM dbo.pr_product_receipts    WHERE work_order_id IN (SELECT id FROM @wo);

    -- Xóa WO và cuối cùng xóa sản phẩm
    DELETE FROM dbo.work_orders WHERE id IN (SELECT id FROM @wo);
    DELETE FROM dbo.products    WHERE id=@pid;

    COMMIT TRAN;
  END TRY
  BEGIN CATCH
    IF @@TRANCOUNT>0 ROLLBACK TRAN;
    THROW;
  END CATCH
END;
GO

-- Ví dụ chạy:
EXEC dbo.usp_product_hard_delete N'P-TSHIRT-001';



-- có factory_id sau import chưa?
SELECT TOP 20 product_code, factory_id FROM dbo.products ORDER BY product_code;

-- tên xưởng ra đúng chưa?
SELECT p.product_code, f.factory_name
FROM dbo.products p LEFT JOIN dbo.factories f ON f.id = p.factory_id
WHERE p.factory_id IS NOT NULL;



SELECT TOP 20 product_code, factory_id FROM dbo.products ORDER BY product_code;
SELECT p.product_code, f.factory_name FROM dbo.products p LEFT JOIN dbo.factories f ON f.id=p.factory_id WHERE p.factory_id IS NOT NULL;


SELECT TOP 20 p.product_code, m.material_name, s.supplier_name
FROM dbo.products p
LEFT JOIN dbo.product_boms b2 ON b2.product_id=p.id AND b2.is_active=1
LEFT JOIN dbo.product_bom_lines bl2 ON bl2.bom_id=b2.id AND bl2.is_main_fabric=1
LEFT JOIN dbo.materials m ON m.id=bl2.material_id
LEFT JOIN dbo.suppliers s ON s.id=m.default_supplier_id
ORDER BY p.product_code;