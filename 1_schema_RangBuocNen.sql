/* Reset DB */
USE master;
IF DB_ID(N'FashionDB') IS NOT NULL
BEGIN
  ALTER DATABASE FashionDB SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
  DROP DATABASE FashionDB;
END;
GO
CREATE DATABASE FashionDB;
ALTER DATABASE FashionDB SET RECOVERY SIMPLE;
ALTER DATABASE FashionDB SET READ_COMMITTED_SNAPSHOT ON;
GO
USE FashionDB;
GO

/* Danh mục nền */
CREATE TABLE dbo.suppliers(
  id INT IDENTITY PRIMARY KEY,
  supplier_code NVARCHAR(64) NOT NULL UNIQUE,
  supplier_name NVARCHAR(255) NOT NULL
);

CREATE TABLE dbo.warehouses(
  id INT IDENTITY PRIMARY KEY,
  name NVARCHAR(128) NOT NULL UNIQUE,
  location NVARCHAR(255) NULL
);

CREATE TABLE dbo.materials(
  id INT IDENTITY PRIMARY KEY,
  material_code NVARCHAR(64) NOT NULL UNIQUE,
  material_name NVARCHAR(255) NOT NULL,
  material_type NVARCHAR(64) NOT NULL,   -- vải, chỉ, nút...
  unit NVARCHAR(16) NOT NULL,            -- m, yard, cuộn...
  std_cost DECIMAL(18,4) NULL,
  default_supplier_id INT NULL REFERENCES dbo.suppliers(id)
);
-- PATCH: defaults cho materials (đặt NGAY SAU khi tạo bảng materials)
USE FashionDB;
GO
IF OBJECT_ID('dbo.materials','U') IS NOT NULL
BEGIN
  -- material_type: mặc định 'FABRIC'
  IF NOT EXISTS (
    SELECT 1
    FROM sys.default_constraints dc
    JOIN sys.columns c
      ON dc.parent_object_id=c.object_id AND dc.parent_column_id=c.column_id
    WHERE dc.parent_object_id = OBJECT_ID('dbo.materials')
      AND c.name = 'material_type'
  )
    ALTER TABLE dbo.materials
      ADD CONSTRAINT DF_materials_material_type DEFAULT(N'FABRIC') FOR material_type;

  -- unit: mặc định 'm'
  IF NOT EXISTS (
    SELECT 1
    FROM sys.default_constraints dc
    JOIN sys.columns c
      ON dc.parent_object_id=c.object_id AND dc.parent_column_id=c.column_id
    WHERE dc.parent_object_id = OBJECT_ID('dbo.materials')
      AND c.name = 'unit'
  )
    ALTER TABLE dbo.materials
      ADD CONSTRAINT DF_materials_unit DEFAULT(N'm') FOR unit;
END
GO

/* Xưởng */
CREATE TABLE dbo.factories(
  id INT IDENTITY PRIMARY KEY,
  factory_code NVARCHAR(64) NOT NULL UNIQUE,
  factory_name NVARCHAR(255) NOT NULL,
  supplier_id INT NULL REFERENCES dbo.suppliers(id)
);

/* Sản phẩm + temporal */
CREATE TABLE dbo.products(
  id             INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_products PRIMARY KEY,
  product_code   NVARCHAR(64)  NOT NULL CONSTRAINT UQ_products_code UNIQUE,
  product_name   NVARCHAR(255) NOT NULL,
  sku            NVARCHAR(64)  NULL,
  status         NVARCHAR(64)  NOT NULL CONSTRAINT DF_products_status DEFAULT('IDEATION'),
  created_at     DATETIME2      NOT NULL CONSTRAINT DF_products_created DEFAULT SYSUTCDATETIME(),
  updated_at     DATETIME2      NOT NULL CONSTRAINT DF_products_updated DEFAULT SYSUTCDATETIME(),
  collection_id  INT NULL,
  collection_order INT NULL,
  sprint_id      INT NULL,
  sprint_order   INT NULL,
  valid_from     DATETIME2 GENERATED ALWAYS AS ROW START NOT NULL,
  valid_to       DATETIME2 GENERATED ALWAYS AS ROW END   NOT NULL,
  PERIOD FOR SYSTEM_TIME (valid_from, valid_to),
  CONSTRAINT CK_products_status CHECK (status IN (
    'REJECTED','IDEATION','APPROVED','PATTERN_MAKING','SAMPLE_SEWING',
    'COUNTER_SAMPLE','WAITING_PRODUCTION','MANUFACTURING','ON_SALE','DISCONTINUED'
  ))
) WITH (SYSTEM_VERSIONING = ON (HISTORY_TABLE = dbo.products_history));
CREATE INDEX IX_products_code ON dbo.products(product_code);

/* Ảnh sản phẩm */
CREATE TABLE dbo.product_images(
  id          INT IDENTITY PRIMARY KEY,
  product_id  INT NOT NULL REFERENCES dbo.products(id),
  is_primary  BIT NOT NULL CONSTRAINT DF_product_images_is_primary DEFAULT(0),
  mime        NVARCHAR(100) NOT NULL,
  bytes       VARBINARY(MAX) NOT NULL,
  thumb       VARBINARY(MAX) NULL,
  width       INT NULL,
  height      INT NULL,
  sha1        VARBINARY(20) NULL,
  created_at  DATETIME2 NOT NULL CONSTRAINT DF_product_images_created_at DEFAULT (SYSUTCDATETIME())
);
CREATE INDEX IX_product_images_pid ON dbo.product_images(product_id, is_primary DESC, created_at DESC);

/* BOM */
CREATE TABLE dbo.product_boms(
  id INT IDENTITY PRIMARY KEY,
  product_id INT NOT NULL REFERENCES dbo.products(id),
  version_no INT NOT NULL,
  is_active  BIT NOT NULL CONSTRAINT DF_bom_active DEFAULT(1),
  note NVARCHAR(255) NULL,
  created_at DATETIME2 NOT NULL CONSTRAINT DF_bom_created DEFAULT SYSUTCDATETIME(),
  CONSTRAINT UQ_bom UNIQUE(product_id, version_no)
);
CREATE UNIQUE INDEX UX_bom_active ON dbo.product_boms(product_id) WHERE is_active = 1;

CREATE TABLE dbo.product_bom_lines(
  id INT IDENTITY PRIMARY KEY,
  bom_id INT NOT NULL REFERENCES dbo.product_boms(id) ON DELETE CASCADE,
  material_id INT NOT NULL REFERENCES dbo.materials(id),
  per_unit_qty DECIMAL(18,4) NOT NULL,             -- Định mức x1
  wastage_pct  DECIMAL(5,2)  NOT NULL DEFAULT(0),  -- % hao hụt
  is_main_fabric BIT NOT NULL DEFAULT(0)
);
CREATE INDEX IX_bom_lines ON dbo.product_bom_lines(bom_id, material_id);

/* Lệnh sản xuất */
CREATE TABLE dbo.work_orders(
  id BIGINT IDENTITY PRIMARY KEY,
  wo_no NVARCHAR(64) NOT NULL UNIQUE,
  product_id INT NOT NULL REFERENCES dbo.products(id),
  factory_id INT NOT NULL REFERENCES dbo.factories(id),
  planned_qty DECIMAL(18,4) NOT NULL,
  planned_start DATE NULL,
  planned_end   DATE NULL,
  status NVARCHAR(32) NOT NULL CONSTRAINT DF_wo_status DEFAULT('PLANNED'),
  note NVARCHAR(255) NULL,
  created_at DATETIME2 NOT NULL CONSTRAINT DF_wo_created DEFAULT SYSUTCDATETIME()
);

/* Touch updated_at */
IF OBJECT_ID('dbo.tr_products_touch','TR') IS NOT NULL DROP TRIGGER dbo.tr_products_touch;
GO
CREATE TRIGGER dbo.tr_products_touch ON dbo.products
AFTER UPDATE AS
BEGIN
  SET NOCOUNT ON;
  UPDATE p SET updated_at = SYSUTCDATETIME()
  FROM dbo.products p JOIN inserted i ON i.id = p.id;
END;
GO

/* Tạo thực thể xưởng sản xuất ======================================================= */ 
USE FashionDB;
SET XACT_ABORT ON;
BEGIN TRAN;

-- 1) Tạo lại factories (idempotent)
IF OBJECT_ID('dbo.factories','U') IS NULL
BEGIN
  CREATE TABLE dbo.factories(
    id INT IDENTITY(1,1) PRIMARY KEY,
    factory_code NVARCHAR(64) NOT NULL UNIQUE,
    factory_name NVARCHAR(255) NOT NULL,
    supplier_id INT NULL
  );
END;
-- 2) FK factories -> suppliers
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_factories_suppliers')
  ALTER TABLE dbo.factories WITH CHECK
    ADD CONSTRAINT FK_factories_suppliers FOREIGN KEY(supplier_id) REFERENCES dbo.suppliers(id);


-- 2) FK factories -> suppliers (nếu có bảng suppliers)
IF OBJECT_ID('dbo.suppliers','U') IS NOT NULL
  ALTER TABLE dbo.factories WITH CHECK
    ADD CONSTRAINT FK_factories_suppliers FOREIGN KEY(supplier_id) REFERENCES dbo.suppliers(id);

-- 3) Bảo đảm products có cột factory_id (an toàn với temporal ON/OFF)
DECLARE @is_temporal bit =
  CASE WHEN EXISTS(SELECT 1 FROM sys.tables WHERE object_id=OBJECT_ID('dbo.products') AND temporal_type=2)
       THEN 1 ELSE 0 END;
DECLARE @hist_obj int = (SELECT history_table_id FROM sys.tables WHERE object_id=OBJECT_ID('dbo.products'));
DECLARE @hist_full nvarchar(776);

IF COL_LENGTH('dbo.products','factory_id') IS NULL
BEGIN
  IF @is_temporal = 1
    ALTER TABLE dbo.products SET (SYSTEM_VERSIONING = OFF);

  ALTER TABLE dbo.products ADD factory_id INT NULL;

  IF @hist_obj IS NOT NULL
  BEGIN
    SET @hist_full = QUOTENAME(OBJECT_SCHEMA_NAME(@hist_obj))+N'.'+QUOTENAME(OBJECT_NAME(@hist_obj));
    IF NOT EXISTS(SELECT 1 FROM sys.columns WHERE object_id=@hist_obj AND name='factory_id')
      EXEC(N'ALTER TABLE '+@hist_full+' ADD factory_id INT NULL;');
  END

  IF @is_temporal = 1 AND @hist_full IS NOT NULL
    EXEC(N'ALTER TABLE dbo.products SET (SYSTEM_VERSIONING = ON (HISTORY_TABLE='+@hist_full+', DATA_CONSISTENCY_CHECK=ON));');
END

-- 4) FK products -> factories + index
IF NOT EXISTS(SELECT 1 FROM sys.foreign_keys WHERE name='FK_products_factories')
  ALTER TABLE dbo.products WITH CHECK
    ADD CONSTRAINT FK_products_factories FOREIGN KEY(factory_id) REFERENCES dbo.factories(id);

IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE name='IX_products_factory_id' AND object_id=OBJECT_ID('dbo.products'))
  CREATE INDEX IX_products_factory_id ON dbo.products(factory_id);

-- 5) Đảm bảo staging có cột factory_name
IF OBJECT_ID('dbo.stg_products','U') IS NOT NULL
AND COL_LENGTH('dbo.stg_products','factory_name') IS NULL
  ALTER TABLE dbo.stg_products ADD factory_name nvarchar(255) NULL;

-- 6) Nạp factories từ staging (nếu có)
IF OBJECT_ID('dbo.stg_products','U') IS NOT NULL
AND COL_LENGTH('dbo.stg_products','factory_name') IS NOT NULL
BEGIN
  ;WITH S AS (
    SELECT DISTINCT fname = NULLIF(LTRIM(RTRIM(factory_name)),'')
    FROM dbo.stg_products
    WHERE factory_name IS NOT NULL AND LTRIM(RTRIM(factory_name))<>''
  ),
  X AS (
    SELECT fname,
           code = LEFT(
             UPPER(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(fname,' ','_'),'-','_'),'.',''),',',''),'/',''))
             + RIGHT(CONVERT(varchar(8), ABS(CHECKSUM(fname))),4), 64)
    FROM S
  )
  INSERT INTO dbo.factories(factory_code, factory_name)
  SELECT x.code, x.fname
  FROM X x
  WHERE NOT EXISTS (
    SELECT 1 FROM dbo.factories f
    WHERE f.factory_name COLLATE Latin1_General_CI_AI = x.fname COLLATE Latin1_General_CI_AI
       OR f.factory_code = x.code
  );
END

-- 7) Map products.factory_id từ staging
IF OBJECT_ID('dbo.stg_products','U') IS NOT NULL
AND COL_LENGTH('dbo.stg_products','factory_name') IS NOT NULL
AND COL_LENGTH('dbo.products','factory_id') IS NOT NULL
BEGIN
  DECLARE @sql nvarchar(max)=N'
    UPDATE p SET p.factory_id = f.id
    FROM dbo.products p
    JOIN dbo.stg_products s
      ON UPPER(LTRIM(RTRIM(p.product_code))) = UPPER(LTRIM(RTRIM(s.product_code)))
    JOIN dbo.factories f
      ON f.factory_name COLLATE Latin1_General_CI_AI = s.factory_name COLLATE Latin1_General_CI_AI
    WHERE s.factory_name IS NOT NULL AND LTRIM(RTRIM(s.factory_name))<>'''';';
  EXEC sp_executesql @sql;
END

COMMIT;

--Thêm cột liên hệ
ALTER TABLE dbo.factories
  ADD phone   nvarchar(50)  NULL,
      email   nvarchar(255) NULL,
      address nvarchar(255) NULL,
      contact nvarchar(255) NULL;  -- người liên hệ (tùy chọn)

-- (khuyến nghị) chỉ mục cho tra cứu nhanh
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_factories_email' AND object_id=OBJECT_ID('dbo.factories'))
  CREATE INDEX IX_factories_email ON dbo.factories(email);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_factories_phone' AND object_id=OBJECT_ID('dbo.factories'))
  CREATE INDEX IX_factories_phone ON dbo.factories(phone);

-- Thay mối quan hệ 1-1 giữa nhà xưởng <-> Nhà cung cấp thành N-N
-- Bảng liên kết nhiều-nhiều
IF OBJECT_ID('dbo.factory_suppliers','U') IS NULL
CREATE TABLE dbo.factory_suppliers(
  factory_id  int NOT NULL REFERENCES dbo.factories(id) ON DELETE CASCADE,
  supplier_id int NOT NULL REFERENCES dbo.suppliers(id) ON DELETE CASCADE,
  role        nvarchar(100) NULL,   -- ví dụ: "Vải chính", "Phụ liệu", "In/Thêu"
  is_primary  bit NOT NULL DEFAULT(0),
  note        nvarchar(255) NULL,
  created_at  datetime2(0) NOT NULL DEFAULT sysdatetime(),
  CONSTRAINT PK_factory_suppliers PRIMARY KEY(factory_id, supplier_id)
);

-- (tùy chọn) di trú dữ liệu cũ nếu bạn từng lưu suppliers trong factories.supplier_id
IF COL_LENGTH('dbo.factories','supplier_id') IS NOT NULL
INSERT INTO dbo.factory_suppliers(factory_id, supplier_id, is_primary, role)
SELECT f.id, f.supplier_id, 1, N'Mặc định'
FROM dbo.factories f
WHERE f.supplier_id IS NOT NULL;

-- (tùy chọn) giữ hay bỏ cột cũ
-- ALTER TABLE dbo.factories DROP COLUMN supplier_id;


-- Kiểm tra
SELECT 'factories' AS obj, COUNT(*) AS rows FROM dbo.factories
UNION ALL
SELECT 'products with factory_id', COUNT(*) FROM dbo.products WHERE factory_id IS NOT NULL;
