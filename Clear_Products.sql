SET XACT_ABORT ON;
BEGIN TRAN;

-- ===== 1) Xoá dữ liệu con trước =====
IF OBJECT_ID('dbo.product_moves','U')       IS NOT NULL DELETE FROM dbo.product_moves;
IF OBJECT_ID('dbo.material_moves','U')      IS NOT NULL DELETE FROM dbo.material_moves;
IF OBJECT_ID('dbo.product_bom_lines','U')   IS NOT NULL DELETE FROM dbo.product_bom_lines;
IF OBJECT_ID('dbo.product_boms','U')        IS NOT NULL DELETE FROM dbo.product_boms;
IF OBJECT_ID('dbo.product_images','U')      IS NOT NULL DELETE FROM dbo.product_images;
IF OBJECT_ID('dbo.work_orders','U')         IS NOT NULL DELETE FROM dbo.work_orders;

-- ===== 2) Xoá dữ liệu cha =====
IF OBJECT_ID('dbo.products','U')            IS NOT NULL DELETE FROM dbo.products;
IF OBJECT_ID('dbo.collections','U')         IS NOT NULL DELETE FROM dbo.collections;
IF OBJECT_ID('dbo.sprints','U')             IS NOT NULL DELETE FROM dbo.sprints;
IF OBJECT_ID('dbo.materials','U')           IS NOT NULL DELETE FROM dbo.materials;

-- factories phụ thuộc suppliers ⇒ xoá trước suppliers
IF OBJECT_ID('dbo.factories','U')           IS NOT NULL DELETE FROM dbo.factories;

IF OBJECT_ID('dbo.suppliers','U')           IS NOT NULL DELETE FROM dbo.suppliers;

-- (tuỳ DB có bảng audit/log thì xoá thêm)
IF OBJECT_ID('dbo.audit_log','U')           IS NOT NULL DELETE FROM dbo.audit_log;

-- ===== 3) Truncate staging (nếu có) =====
IF OBJECT_ID('dbo.stg_products','U')        IS NOT NULL TRUNCATE TABLE dbo.stg_products;

-- ===== 4) Reseed IDENTITY (chỉ chạy nếu bảng có identity) =====
DECLARE @t TABLE(name sysname);
INSERT @t(name)
SELECT n FROM (VALUES
  ('dbo.product_moves'),('dbo.material_moves'),
  ('dbo.product_bom_lines'),('dbo.product_boms'),
  ('dbo.product_images'),('dbo.work_orders'),
  ('dbo.products'),('dbo.collections'),('dbo.sprints'),
  ('dbo.materials'),
  ('dbo.factories'),           -- thêm reseed factories
  ('dbo.suppliers'),('dbo.audit_log')
) v(n)
WHERE OBJECT_ID(n,'U') IS NOT NULL;

DECLARE @name sysname, @sql nvarchar(400);
DECLARE c CURSOR LOCAL FAST_FORWARD FOR SELECT name FROM @t;
OPEN c; FETCH NEXT FROM c INTO @name;
WHILE @@FETCH_STATUS = 0
BEGIN
  IF EXISTS (SELECT 1 FROM sys.identity_columns WHERE object_id = OBJECT_ID(@name))
  BEGIN
    SET @sql = N'DBCC CHECKIDENT ('+QUOTENAME(@name,'''')+N', RESEED, 0);';
    EXEC (@sql);
  END
  FETCH NEXT FROM c INTO @name;
END
CLOSE c; DEALLOCATE c;

COMMIT;

-- ===== 5) Xóa factories =====
USE FashionDB;
SET XACT_ABORT ON;
BEGIN TRAN;

-- 1) Gỡ tham chiếu tới factories
IF COL_LENGTH('dbo.products','factory_id') IS NOT NULL
  UPDATE dbo.products SET factory_id = NULL WHERE factory_id IS NOT NULL;

-- nếu còn bảng khác có FK tới factories và cột cho phép NULL, tự động set NULL
DECLARE @sql nvarchar(max) = N'';
;WITH R AS (
  SELECT
    parent_schema = SCHEMA_NAME(o.schema_id),
    parent_table  = o.name,
    col_name      = c.name
  FROM sys.foreign_keys fk
  JOIN sys.objects o ON o.object_id = fk.parent_object_id
  JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id
  JOIN sys.columns c ON c.object_id = fk.parent_object_id AND c.column_id = fkc.parent_column_id
  WHERE fk.referenced_object_id = OBJECT_ID('dbo.factories')
    AND c.is_nullable = 1
)
SELECT @sql = @sql + N'UPDATE '
  + QUOTENAME(parent_schema) + N'.' + QUOTENAME(parent_table)
  + N' SET ' + QUOTENAME(col_name) + N' = NULL WHERE '
  + QUOTENAME(col_name) + N' IS NOT NULL;' + CHAR(10)
FROM R;

IF LEN(@sql) > 0 EXEC sp_executesql @sql;

-- 2) Xóa dữ liệu factories
IF OBJECT_ID('dbo.factories','U') IS NOT NULL
  DELETE FROM dbo.factories;

-- 3) Reseed IDENTITY
IF EXISTS (SELECT 1 FROM sys.identity_columns WHERE object_id = OBJECT_ID('dbo.factories'))
  DBCC CHECKIDENT ('dbo.factories', RESEED, 0);

COMMIT;


---==============================================================================
USE FashionDB;
SET NOCOUNT ON;
SET XACT_ABORT ON;
BEGIN TRAN;

------------------------------------------------------------
-- 0) Tắt FK + trigger để xoá sạch an toàn
------------------------------------------------------------
DECLARE @sql nvarchar(max) = N'';

-- FK
SELECT @sql = STRING_AGG(
  N'ALTER TABLE ' + QUOTENAME(s.name)+'.'+QUOTENAME(t.name)+
  N' NOCHECK CONSTRAINT ' + QUOTENAME(fk.name) + N';', CHAR(10))
FROM sys.foreign_keys fk
JOIN sys.tables t  ON fk.parent_object_id=t.object_id
JOIN sys.schemas s ON t.schema_id=s.schema_id
WHERE s.name='dbo';
IF @sql IS NOT NULL EXEC sp_executesql @sql;

-- Triggers
SET @sql = N'';
SELECT @sql = STRING_AGG(
  N'DISABLE TRIGGER ALL ON ' + QUOTENAME(s.name)+'.'+QUOTENAME(t.name)+N';', CHAR(10))
FROM sys.tables t
JOIN sys.schemas s ON t.schema_id=s.schema_id
WHERE s.name='dbo';
IF @sql IS NOT NULL EXEC sp_executesql @sql;

------------------------------------------------------------
-- 1) TẮT SYSTEM_VERSIONING cho tất cả bảng temporal (current)
------------------------------------------------------------
SET @sql = N'';
SELECT @sql = STRING_AGG(
  N'ALTER TABLE ' + QUOTENAME(SCHEMA_NAME(t.schema_id))+'.'+QUOTENAME(t.name)+
  N' SET (SYSTEM_VERSIONING = OFF);', CHAR(10))
FROM sys.tables t
WHERE t.temporal_type = 2  -- current system-versioned table
  AND SCHEMA_NAME(t.schema_id)='dbo';
IF @sql <> N'' EXEC sp_executesql @sql;

------------------------------------------------------------
-- 2) XÓA dữ liệu trong tất cả bảng HISTORY
------------------------------------------------------------
SET @sql = N'';
SELECT @sql = STRING_AGG(
  N'DELETE FROM ' + QUOTENAME(SCHEMA_NAME(h.schema_id))+'.'+QUOTENAME(h.name)+N';', CHAR(10))
FROM sys.tables c
JOIN sys.tables h ON h.object_id = c.history_table_id
WHERE c.temporal_type = 2
  AND SCHEMA_NAME(c.schema_id)='dbo';
IF @sql <> N'' EXEC sp_executesql @sql;

------------------------------------------------------------
-- 3) XÓA dữ liệu trong toàn bộ bảng thường + bảng temporal CURRENT
--    (loại trừ history vì đã xoá ở bước 2)
------------------------------------------------------------
SET @sql = N'';
SELECT @sql = STRING_AGG(
  N'DELETE FROM ' + QUOTENAME(SCHEMA_NAME(t.schema_id))+'.'+QUOTENAME(t.name)+N';', CHAR(10))
FROM sys.tables t
WHERE SCHEMA_NAME(t.schema_id)='dbo'
  AND t.is_ms_shipped = 0
  AND t.temporal_type IN (0,2);   -- 0: thường, 2: current temporal
IF @sql <> N'' EXEC sp_executesql @sql;

------------------------------------------------------------
-- 4) RESEED IDENTITY cho bảng thường + current temporal
------------------------------------------------------------
DECLARE @name sysname, @cmd nvarchar(400);
DECLARE c CURSOR LOCAL FAST_FORWARD FOR
SELECT QUOTENAME(SCHEMA_NAME(t.schema_id))+'.'+QUOTENAME(t.name)
FROM sys.tables t
WHERE SCHEMA_NAME(t.schema_id)='dbo'
  AND t.temporal_type IN (0,2)
  AND EXISTS (SELECT 1 FROM sys.identity_columns i WHERE i.object_id=t.object_id);
OPEN c; FETCH NEXT FROM c INTO @name;
WHILE @@FETCH_STATUS = 0
BEGIN
  SET @cmd = N'DBCC CHECKIDENT ('+QUOTENAME(@name,'''')+N', RESEED, 0);';
  EXEC (@cmd);
  FETCH NEXT FROM c INTO @name;
END
CLOSE c; DEALLOCATE c;

------------------------------------------------------------
-- 5) BẬT LẠI SYSTEM_VERSIONING, trỏ về history cũ
------------------------------------------------------------
SET @sql = N'';
SELECT @sql = STRING_AGG(
  N'ALTER TABLE ' + QUOTENAME(SCHEMA_NAME(c.schema_id))+'.'+QUOTENAME(c.name) +
  N' SET (SYSTEM_VERSIONING = ON (HISTORY_TABLE=' +
  QUOTENAME(SCHEMA_NAME(h.schema_id))+'.'+QUOTENAME(h.name) +
  N', DATA_CONSISTENCY_CHECK=OFF));', CHAR(10))
FROM sys.tables c
JOIN sys.tables h ON h.object_id = c.history_table_id
WHERE c.temporal_type IN (1,2)     -- cần cấu hình lại cho current (2); (1) là history meta giữ để an toàn
  AND SCHEMA_NAME(c.schema_id)='dbo';
IF @sql <> N'' EXEC sp_executesql @sql;

------------------------------------------------------------
-- 6) Bật lại TRIGGER + FK và CHECK lại
------------------------------------------------------------
-- Triggers
SET @sql = N'';
SELECT @sql = STRING_AGG(
  N'ENABLE TRIGGER ALL ON ' + QUOTENAME(s.name)+'.'+QUOTENAME(t.name)+N';', CHAR(10))
FROM sys.tables t
JOIN sys.schemas s ON t.schema_id=s.schema_id
WHERE s.name='dbo';
IF @sql IS NOT NULL EXEC sp_executesql @sql;

-- FK
SET @sql = N'';
SELECT @sql = STRING_AGG(
  N'ALTER TABLE ' + QUOTENAME(s.name)+'.'+QUOTENAME(t.name) +
  N' WITH CHECK CHECK CONSTRAINT ' + QUOTENAME(fk.name) + N';', CHAR(10))
FROM sys.foreign_keys fk
JOIN sys.tables t  ON fk.parent_object_id=t.object_id
JOIN sys.schemas s ON t.schema_id=s.schema_id
WHERE s.name='dbo';
IF @sql IS NOT NULL EXEC sp_executesql @sql;

COMMIT;

-- Kiểm tra còn dữ liệu không
SELECT t.name, SUM(p.rows) AS rows_count
FROM sys.tables t
JOIN sys.schemas s ON t.schema_id=s.schema_id
JOIN sys.partitions p ON p.object_id=t.object_id AND p.index_id IN (0,1)
WHERE s.name='dbo'
GROUP BY t.name
HAVING SUM(p.rows) > 0
ORDER BY t.name;


--===========================================================================================================
CREATE OR ALTER VIEW dbo.v_product_primary_image AS
SELECT product_id,
       id AS image_id,
       mime,
       CAST(COALESCE(thumb, bytes) AS VARBINARY(MAX)) AS thumb
FROM (
  SELECT pi.*,
         ROW_NUMBER() OVER(PARTITION BY product_id ORDER BY is_primary DESC, created_at DESC) rn
  FROM dbo.product_images pi
) s
WHERE rn = 1;
