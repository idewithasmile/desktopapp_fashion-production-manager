USE FashionDB;
GO

/* ===== SPRINT ===== */
IF OBJECT_ID('dbo.sprints','U') IS NULL
CREATE TABLE dbo.sprints(
  id INT IDENTITY(1,1) PRIMARY KEY,
  name NVARCHAR(128) NOT NULL,
  start_date DATE NULL,
  end_date DATE NULL,
  state VARCHAR(16) NOT NULL CONSTRAINT DF_sprints_state DEFAULT('PLANNED'),
  created_at DATETIME2(0) NOT NULL CONSTRAINT DF_sprints_created_at DEFAULT (SYSUTCDATETIME())
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UX_sprints_active' AND object_id=OBJECT_ID('dbo.sprints'))
  CREATE UNIQUE INDEX UX_sprints_active ON dbo.sprints(state) WHERE state='ACTIVE';
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_products_sprint' AND object_id=OBJECT_ID('dbo.products'))
  CREATE INDEX IX_products_sprint ON dbo.products(sprint_id, sprint_order);
GO

/* ===== FUNCTION ===== */
CREATE OR ALTER FUNCTION dbo.udf_active_sprint_id() RETURNS INT
AS
BEGIN
  DECLARE @id INT;
  SELECT @id=id FROM dbo.sprints WHERE state='ACTIVE';
  RETURN @id;
END;
GO

/* ===== VIEWS ===== */
CREATE OR ALTER VIEW dbo.v_backlog_products AS
SELECT v.*
FROM dbo.v_products_with_progress v
JOIN dbo.products p ON p.id=v.id
WHERE p.sprint_id IS NULL;
GO

-- Không lặp cột sprint_order
CREATE OR ALTER VIEW dbo.v_board_products AS
SELECT v.*
FROM dbo.v_products_with_progress v
JOIN dbo.products p ON p.id=v.id
WHERE p.sprint_id = dbo.udf_active_sprint_id();
GO

/* ===== COLLECTIONS ===== */
IF OBJECT_ID('dbo.collections','U') IS NULL
BEGIN
  CREATE TABLE dbo.collections(
    id INT IDENTITY(1,1) PRIMARY KEY,
    code NVARCHAR(64) NOT NULL,
    name NVARCHAR(128) NOT NULL,
    active BIT NOT NULL CONSTRAINT DF_collections_active DEFAULT(1),
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_collections_created_at DEFAULT (SYSUTCDATETIME())
  );
  CREATE UNIQUE INDEX UX_collections_code ON dbo.collections(code);
END
GO

IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_collections')
  ALTER TABLE dbo.products WITH CHECK
  ADD CONSTRAINT FK_products_collections FOREIGN KEY(collection_id) REFERENCES dbo.collections(id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_products_collection' AND object_id=OBJECT_ID('dbo.products'))
  CREATE INDEX IX_products_collection ON dbo.products(collection_id, collection_order);
GO

CREATE OR ALTER VIEW dbo.v_backlog_by_collection AS
SELECT p.id, p.product_code, p.product_name, p.status,
       CAST(0 AS INT) AS priority,
       p.collection_id, p.collection_order,
       c.code AS collection_code, c.name AS collection_name
FROM dbo.products p
LEFT JOIN dbo.collections c ON c.id=p.collection_id
WHERE p.sprint_id IS NULL;
GO

/* ===== PROCS: USPs ===== */
CREATE OR ALTER PROCEDURE dbo.usp_sprint_create
  @name NVARCHAR(128), @start DATE = NULL, @end DATE = NULL
AS
BEGIN
  SET NOCOUNT ON;
  INSERT dbo.sprints(name,start_date,end_date) VALUES(@name,@start,@end);
  SELECT CAST(SCOPE_IDENTITY() AS INT) AS sprint_id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_sprint_start
  @sprint_id INT
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE dbo.sprints SET state='PLANNED' WHERE state='ACTIVE' AND id<>@sprint_id;
  UPDATE dbo.sprints SET state='ACTIVE'  WHERE id=@sprint_id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_sprint_complete
  @sprint_id INT
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE dbo.sprints SET state='CLOSED' WHERE id=@sprint_id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_assign_products_to_sprint
  @sprint_id INT, @json NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE p SET p.sprint_id=@sprint_id, p.sprint_order=j.[order]
  FROM dbo.products p
  JOIN OPENJSON(@json) WITH (id INT '$.id', [order] INT '$.order') j ON p.id=j.id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_reorder_sprint
  @sprint_id INT, @json NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE p SET p.sprint_order=j.[order]
  FROM dbo.products p
  JOIN OPENJSON(@json) WITH (id INT '$.id', [order] INT '$.order') j ON p.id=j.id
  WHERE p.sprint_id=@sprint_id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_backlog_return
  @json NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE p SET p.sprint_id=NULL, p.sprint_order=NULL
  FROM dbo.products p
  JOIN OPENJSON(@json) WITH (id INT '$') j ON p.id=j.id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_collection_create
  @code NVARCHAR(64), @name NVARCHAR(128)
AS
BEGIN
  SET NOCOUNT ON;
  IF EXISTS (SELECT 1 FROM dbo.collections WHERE code=@code)
    UPDATE dbo.collections SET name=@name, active=1 WHERE code=@code;
  ELSE
    INSERT dbo.collections(code,name) VALUES(@code,@name);
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_collection_delete
  @collection_id INT
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE dbo.products SET collection_id=NULL, collection_order=NULL WHERE collection_id=@collection_id;
  DELETE dbo.collections WHERE id=@collection_id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_assign_products_to_collection
  @collection_id INT, @json NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE p SET p.collection_id=@collection_id, p.collection_order=j.[order]
  FROM dbo.products p
  JOIN OPENJSON(@json) WITH (id INT '$.id', [order] INT '$.order') j ON p.id=j.id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_move_products_between_collections
  @from_collection_id INT, @to_collection_id INT, @json NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE p SET p.collection_id=@to_collection_id, p.collection_order=j.[order]
  FROM dbo.products p
  JOIN OPENJSON(@json) WITH (id INT '$.id', [order] INT '$.order') j ON p.id=j.id
  WHERE p.collection_id=@from_collection_id;
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_reorder_collection
  @collection_id INT, @json NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON;
  UPDATE p SET p.collection_order=j.[order]
  FROM dbo.products p
  JOIN OPENJSON(@json) WITH (id INT '$.id', [order] INT '$.order') j ON p.id=j.id
  WHERE (p.collection_id=@collection_id OR (@collection_id IS NULL AND p.collection_id IS NULL));
END;
GO

/* ===== SHIMS: giữ tên cũ sp_* nếu app gọi ===== */
IF OBJECT_ID('dbo.sp_sprint_create','P') IS NOT NULL DROP PROCEDURE dbo.sp_sprint_create;
GO
CREATE PROCEDURE dbo.sp_sprint_create @name NVARCHAR(128), @start DATE = NULL, @end DATE = NULL
AS BEGIN EXEC dbo.usp_sprint_create @name,@start,@end; END;
GO

IF OBJECT_ID('dbo.sp_sprint_start','P') IS NOT NULL DROP PROCEDURE dbo.sp_sprint_start;
GO
CREATE PROCEDURE dbo.sp_sprint_start @sprint_id INT
AS BEGIN EXEC dbo.usp_sprint_start @sprint_id; END;
GO

IF OBJECT_ID('dbo.sp_sprint_complete','P') IS NOT NULL DROP PROCEDURE dbo.sp_sprint_complete;
GO
CREATE PROCEDURE dbo.sp_sprint_complete @sprint_id INT
AS BEGIN EXEC dbo.usp_sprint_complete @sprint_id; END;
GO

IF OBJECT_ID('dbo.sp_assign_products_to_sprint','P') IS NOT NULL DROP PROCEDURE dbo.sp_assign_products_to_sprint;
GO
CREATE PROCEDURE dbo.sp_assign_products_to_sprint @sprint_id INT, @json NVARCHAR(MAX)
AS BEGIN EXEC dbo.usp_assign_products_to_sprint @sprint_id,@json; END;
GO

IF OBJECT_ID('dbo.sp_reorder_sprint','P') IS NOT NULL DROP PROCEDURE dbo.sp_reorder_sprint;
GO
CREATE PROCEDURE dbo.sp_reorder_sprint @sprint_id INT, @json NVARCHAR(MAX)
AS BEGIN EXEC dbo.usp_reorder_sprint @sprint_id,@json; END;
GO

IF OBJECT_ID('dbo.sp_backlog_return','P') IS NOT NULL DROP PROCEDURE dbo.sp_backlog_return;
GO
CREATE PROCEDURE dbo.sp_backlog_return @json NVARCHAR(MAX)
AS BEGIN EXEC dbo.usp_backlog_return @json; END;
GO

IF OBJECT_ID('dbo.sp_collection_create','P') IS NOT NULL DROP PROCEDURE dbo.sp_collection_create;
GO
CREATE PROCEDURE dbo.sp_collection_create @code NVARCHAR(64), @name NVARCHAR(128)
AS BEGIN EXEC dbo.usp_collection_create @code,@name; END;
GO

IF OBJECT_ID('dbo.sp_collection_delete','P') IS NOT NULL DROP PROCEDURE dbo.sp_collection_delete;
GO
CREATE PROCEDURE dbo.sp_collection_delete @collection_id INT
AS BEGIN EXEC dbo.usp_collection_delete @collection_id; END;
GO

IF OBJECT_ID('dbo.sp_assign_products_to_collection','P') IS NOT NULL DROP PROCEDURE dbo.sp_assign_products_to_collection;
GO
CREATE PROCEDURE dbo.sp_assign_products_to_collection @collection_id INT, @json NVARCHAR(MAX)
AS BEGIN EXEC dbo.usp_assign_products_to_collection @collection_id,@json; END;
GO

IF OBJECT_ID('dbo.sp_move_products_between_collections','P') IS NOT NULL DROP PROCEDURE dbo.sp_move_products_between_collections;
GO
CREATE PROCEDURE dbo.sp_move_products_between_collections @from_collection_id INT, @to_collection_id INT, @json NVARCHAR(MAX)
AS BEGIN EXEC dbo.usp_move_products_between_collections @from_collection_id,@to_collection_id,@json; END;
GO

IF OBJECT_ID('dbo.sp_reorder_collection','P') IS NOT NULL DROP PROCEDURE dbo.sp_reorder_collection;
GO
CREATE PROCEDURE dbo.sp_reorder_collection @collection_id INT, @json NVARCHAR(MAX)
AS BEGIN EXEC dbo.usp_reorder_collection @collection_id,@json; END;
GO


-- ===== SHIMS cho Collections (đặt sau block SHIMS sprint) =====
IF OBJECT_ID('dbo.sp_collection_create','P') IS NOT NULL DROP PROCEDURE dbo.sp_collection_create;
GO
CREATE PROCEDURE dbo.sp_collection_create @code NVARCHAR(64), @name NVARCHAR(128)
AS BEGIN SET NOCOUNT ON; EXEC dbo.usp_collection_create @code,@name; END;
GO

IF OBJECT_ID('dbo.sp_collection_delete','P') IS NOT NULL DROP PROCEDURE dbo.sp_collection_delete;
GO
CREATE PROCEDURE dbo.sp_collection_delete @collection_id INT
AS BEGIN SET NOCOUNT ON; EXEC dbo.usp_collection_delete @collection_id; END;
GO

IF OBJECT_ID('dbo.sp_assign_products_to_collection','P') IS NOT NULL DROP PROCEDURE dbo.sp_assign_products_to_collection;
GO
CREATE PROCEDURE dbo.sp_assign_products_to_collection @collection_id INT, @json NVARCHAR(MAX)
AS BEGIN SET NOCOUNT ON; EXEC dbo.usp_assign_products_to_collection @collection_id,@json; END;
GO

IF OBJECT_ID('dbo.sp_move_products_between_collections','P') IS NOT NULL DROP PROCEDURE dbo.sp_move_products_between_collections;
GO
CREATE PROCEDURE dbo.sp_move_products_between_collections @from_collection_id INT, @to_collection_id INT, @json NVARCHAR(MAX)
AS BEGIN SET NOCOUNT ON; EXEC dbo.usp_move_products_between_collections @from_collection_id,@to_collection_id,@json; END;
GO

IF OBJECT_ID('dbo.sp_reorder_collection','P') IS NOT NULL DROP PROCEDURE dbo.sp_reorder_collection;
GO
CREATE PROCEDURE dbo.sp_reorder_collection @collection_id INT, @json NVARCHAR(MAX)
AS BEGIN SET NOCOUNT ON; EXEC dbo.usp_reorder_collection @collection_id,@json; END;
GO




USE FashionDB;
-- thêm cột tham chiếu nếu chưa có
IF COL_LENGTH('dbo.products','main_fabric_id') IS NULL
  ALTER TABLE dbo.products ADD main_fabric_id INT NULL;
IF COL_LENGTH('dbo.products','main_supplier_id') IS NULL
  ALTER TABLE dbo.products ADD main_supplier_id INT NULL;

-- FK nếu tồn tại bảng đích và chưa có khóa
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


--Thêm supplier_id cho BOM header.
ALTER TABLE dbo.product_boms ADD supplier_id INT NULL;
ALTER TABLE dbo.product_boms
  ADD CONSTRAINT FK_product_boms_supplier
  FOREIGN KEY (supplier_id) REFERENCES dbo.suppliers(id);
CREATE INDEX IX_product_boms_prod_sup_ver 
  ON dbo.product_boms(product_id, supplier_id, version_no);

-- nếu muốn 1 BOM aktif mỗi NCC:
-- ALTER TABLE dbo.product_boms ADD CONSTRAINT UQ_product_boms_active UNIQUE(product_id, supplier_id, is_active) WHERE is_active=1;

-- Sửa/viết lại SP sp_bom_upsert (có @supplier_id)
USE FashionDB;
GO

/* 1) Tạo dbo.bom_lines nếu chưa có */
IF OBJECT_ID('dbo.bom_lines','U') IS NULL
BEGIN
  CREATE TABLE dbo.bom_lines(
    id             INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_bom_lines PRIMARY KEY,
    product_id     INT NOT NULL,
    material_id    INT NOT NULL,
    per_unit_qty   DECIMAL(18,4) NOT NULL CONSTRAINT DF_bom_lines_qty   DEFAULT(1),
    wastage_pct    DECIMAL(9,4)  NOT NULL CONSTRAINT DF_bom_lines_waste DEFAULT(0),
    is_main_fabric BIT           NOT NULL CONSTRAINT DF_bom_lines_main  DEFAULT(0)
  );

  ALTER TABLE dbo.bom_lines
    ADD CONSTRAINT FK_bom_lines_products  FOREIGN KEY(product_id)  REFERENCES dbo.products(id),
        CONSTRAINT FK_bom_lines_materials FOREIGN KEY(material_id) REFERENCES dbo.materials(id);

  CREATE UNIQUE INDEX UX_bom_lines_prod_mat ON dbo.bom_lines(product_id, material_id);
  CREATE INDEX IX_bom_lines_product ON dbo.bom_lines(product_id, is_main_fabric);
END
GO

/* 2) VIEW v_product_bom_lines (tự thích ứng có/không có product_boms) */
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

/* 3) Quyền */
GRANT SELECT ON dbo.v_product_bom_lines TO app_executor;
GO


USE FashionDB;
GO
GRANT EXECUTE ON dbo.sp_bom_upsert      TO app_executor;
GRANT SELECT  ON dbo.v_product_bom_lines TO app_executor;
