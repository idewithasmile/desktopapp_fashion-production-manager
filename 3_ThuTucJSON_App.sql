USE FashionDB;
GO
/* Sequences */
IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name='seq_doc_grn' AND schema_id=SCHEMA_ID('dbo'))
  CREATE SEQUENCE dbo.seq_doc_grn AS BIGINT START WITH 1000 INCREMENT BY 1;
IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name='seq_doc_gi' AND schema_id=SCHEMA_ID('dbo'))
  CREATE SEQUENCE dbo.seq_doc_gi  AS BIGINT START WITH 1000 INCREMENT BY 1;
IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name='seq_doc_pr' AND schema_id=SCHEMA_ID('dbo'))
  CREATE SEQUENCE dbo.seq_doc_pr  AS BIGINT START WITH 1000 INCREMENT BY 1;
IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name='seq_doc_wo' AND schema_id=SCHEMA_ID('dbo'))
  CREATE SEQUENCE dbo.seq_doc_wo  AS BIGINT START WITH 1000 INCREMENT BY 1;
IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name='seq_doc_so' AND schema_id=SCHEMA_ID('dbo'))
  CREATE SEQUENCE dbo.seq_doc_so  AS BIGINT START WITH 1000 INCREMENT BY 1;
GO

/* Upsert sản phẩm */
CREATE OR ALTER PROCEDURE dbo.sp_upsert_product
  @product_code NVARCHAR(64),
  @product_name NVARCHAR(255),
  @sku NVARCHAR(64) = NULL,
  @status NVARCHAR(64) = 'IDEATION'
AS
BEGIN
  SET NOCOUNT ON;
  IF EXISTS (SELECT 1 FROM dbo.products WHERE product_code=@product_code)
    UPDATE dbo.products SET product_name=@product_name, sku=@sku, status=@status
    WHERE product_code=@product_code;
  ELSE
    INSERT dbo.products(product_code,product_name,sku,status) VALUES(@product_code,@product_name,@sku,@status);
END;
GO

/* GRN */
CREATE OR ALTER PROCEDURE dbo.sp_post_grn
  @supplier_code NVARCHAR(64),
  @warehouse_name NVARCHAR(128),
  @doc_dt DATE,
  @note NVARCHAR(255) = NULL,
  @lines_json NVARCHAR(MAX),       -- [{material_code, qty, unit_cost}]
  @doc_no NVARCHAR(64) OUTPUT
AS
BEGIN
  SET NOCOUNT ON; BEGIN TRAN;
  DECLARE @supplier_id INT = (SELECT id FROM dbo.suppliers WHERE supplier_code=@supplier_code);
  IF @supplier_id IS NULL THROW 50001, 'Supplier not found', 1;
  DECLARE @warehouse_id INT = (SELECT id FROM dbo.warehouses WHERE name=@warehouse_name);
  IF @warehouse_id IS NULL THROW 50002, 'Warehouse not found', 1;

  SET @doc_no = 'GRN'+FORMAT(SYSDATETIME(),'yyyyMMdd')+RIGHT('000000'+CAST(NEXT VALUE FOR dbo.seq_doc_grn AS NVARCHAR(12)),6);
  INSERT dbo.grn_material_receipts(doc_no,supplier_id,warehouse_id,doc_dt,note)
  VALUES(@doc_no,@supplier_id,@warehouse_id,@doc_dt,@note);
  DECLARE @rid BIGINT = SCOPE_IDENTITY();

  INSERT dbo.grn_material_lines(receipt_id,material_id,qty,unit_cost)
  SELECT @rid, m.id, TRY_CONVERT(DECIMAL(18,4),j.qty), TRY_CONVERT(DECIMAL(18,4),j.unit_cost)
  FROM OPENJSON(@lines_json) WITH(material_code NVARCHAR(64) '$.material_code', qty NVARCHAR(64) '$.qty', unit_cost NVARCHAR(64) '$.unit_cost') j
  JOIN dbo.materials m ON m.material_code=j.material_code;
  COMMIT;
END;
GO

/* Xuất NVL cho WO */
CREATE OR ALTER PROCEDURE dbo.sp_issue_materials_for_wo
  @warehouse_name NVARCHAR(128),
  @work_order_no NVARCHAR(64),
  @doc_dt DATE,
  @note NVARCHAR(255) = NULL,
  @lines_json NVARCHAR(MAX),       -- [{material_code, qty}]
  @doc_no NVARCHAR(64) OUTPUT
AS
BEGIN
  SET NOCOUNT ON; BEGIN TRAN;
  DECLARE @warehouse_id INT = (SELECT id FROM dbo.warehouses WHERE name=@warehouse_name);
  IF @warehouse_id IS NULL THROW 50002, 'Warehouse not found', 1;
  DECLARE @wo_id BIGINT = (SELECT id FROM dbo.work_orders WHERE wo_no=@work_order_no);
  IF @wo_id IS NULL THROW 50004, 'Work order not found', 1;

  SET @doc_no = 'GIM'+FORMAT(SYSDATETIME(),'yyyyMMdd')+RIGHT('000000'+CAST(NEXT VALUE FOR dbo.seq_doc_gi AS NVARCHAR(12)),6);
  INSERT dbo.gi_material_issues(doc_no,warehouse_id,work_order_id,doc_dt,note)
  VALUES(@doc_no,@warehouse_id,@wo_id,@doc_dt,@note);
  DECLARE @iid BIGINT = SCOPE_IDENTITY();

  INSERT dbo.gi_material_lines(issue_id,material_id,qty)
  SELECT @iid, m.id, TRY_CONVERT(DECIMAL(18,4),j.qty)
  FROM OPENJSON(@lines_json) WITH(material_code NVARCHAR(64) '$.material_code', qty NVARCHAR(64) '$.qty') j
  JOIN dbo.materials m ON m.material_code=j.material_code;
  COMMIT;
END;
GO

/* Nhập thành phẩm */
CREATE OR ALTER PROCEDURE dbo.sp_post_production_receipt
  @warehouse_name NVARCHAR(128),
  @work_order_no NVARCHAR(64),
  @doc_dt DATE,
  @note NVARCHAR(255) = NULL,
  @lines_json NVARCHAR(MAX),       -- [{product_code, qty}]
  @doc_no NVARCHAR(64) OUTPUT
AS
BEGIN
  SET NOCOUNT ON; BEGIN TRAN;
  DECLARE @warehouse_id INT = (SELECT id FROM dbo.warehouses WHERE name=@warehouse_name);
  IF @warehouse_id IS NULL THROW 50002, 'Warehouse not found', 1;
  DECLARE @wo_id BIGINT = (SELECT id FROM dbo.work_orders WHERE wo_no=@work_order_no);

  SET @doc_no = 'PRD'+FORMAT(SYSDATETIME(),'yyyyMMdd')+RIGHT('000000'+CAST(NEXT VALUE FOR dbo.seq_doc_pr AS NVARCHAR(12)),6);
  INSERT dbo.pr_product_receipts(doc_no,warehouse_id,work_order_id,doc_dt,note)
  VALUES(@doc_no,@warehouse_id,@wo_id,@doc_dt,@note);
  DECLARE @rid BIGINT = SCOPE_IDENTITY();

  INSERT dbo.pr_product_lines(receipt_id,product_id,qty)
  SELECT @rid, p.id, TRY_CONVERT(DECIMAL(18,4),j.qty)
  FROM OPENJSON(@lines_json) WITH(product_code NVARCHAR(64) '$.product_code', qty NVARCHAR(64) '$.qty') j
  JOIN dbo.products p ON p.product_code=j.product_code;

  IF @wo_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM dbo.pr_product_lines WHERE receipt_id=@rid AND qty>0)
    THROW 50005, 'Empty production receipt', 1;

  COMMIT;
END;
GO

/* BOM upsert */
CREATE OR ALTER PROCEDURE dbo.sp_bom_upsert
  @product_code NVARCHAR(64),
  @version_no INT,
  @note NVARCHAR(255) = NULL,
  @lines_json NVARCHAR(MAX)
AS
BEGIN
  SET NOCOUNT ON; BEGIN TRAN;
  DECLARE @pid INT = (SELECT id FROM dbo.products WHERE product_code=@product_code);
  IF @pid IS NULL THROW 50010, 'Product not found', 1;

  DECLARE @bom_id INT = (SELECT id FROM dbo.product_boms WHERE product_id=@pid AND version_no=@version_no);
  IF @bom_id IS NULL
  BEGIN
    UPDATE dbo.product_boms SET is_active=0 WHERE product_id=@pid AND is_active=1;
    INSERT dbo.product_boms(product_id,version_no,is_active,note) VALUES(@pid,@version_no,1,@note);
    SET @bom_id = SCOPE_IDENTITY();
  END
  ELSE
  BEGIN
    UPDATE dbo.product_boms SET is_active=1, note=@note WHERE id=@bom_id;
    DELETE dbo.product_bom_lines WHERE bom_id=@bom_id;
  END

  INSERT dbo.product_bom_lines(bom_id,material_id,per_unit_qty,wastage_pct,is_main_fabric)
  SELECT @bom_id, m.id,
         TRY_CONVERT(DECIMAL(18,4),j.per_unit_qty),
         COALESCE(TRY_CONVERT(DECIMAL(5,2),j.wastage_pct),0),
         COALESCE(TRY_CONVERT(BIT,j.is_main_fabric),0)
  FROM OPENJSON(@lines_json) WITH(
    material_code NVARCHAR(64) '$.material_code',
    per_unit_qty NVARCHAR(64) '$.per_unit_qty',
    wastage_pct  NVARCHAR(64) '$.wastage_pct',
    is_main_fabric NVARCHAR(5) '$.is_main_fabric'
  ) j
  JOIN dbo.materials m ON m.material_code=j.material_code;

  COMMIT;
END;
GO

/* Tạo WO */
CREATE OR ALTER PROCEDURE dbo.sp_work_order_create
  @product_code NVARCHAR(64),
  @factory_code NVARCHAR(64),
  @planned_qty DECIMAL(18,4),
  @planned_start DATE = NULL,
  @planned_end   DATE = NULL,
  @note NVARCHAR(255) = NULL,
  @wo_no NVARCHAR(64) OUTPUT
AS
BEGIN
  SET NOCOUNT ON; BEGIN TRAN;
  DECLARE @pid INT = (SELECT id FROM dbo.products WHERE product_code=@product_code);
  IF @pid IS NULL THROW 50020, 'Product not found', 1;
  DECLARE @fid INT = (SELECT id FROM dbo.factories WHERE factory_code=@factory_code);
  IF @fid IS NULL THROW 50021, 'Factory not found', 1;

  SET @wo_no = 'WO'+FORMAT(SYSDATETIME(),'yyyyMMdd')+RIGHT('000000'+CAST(NEXT VALUE FOR dbo.seq_doc_wo AS NVARCHAR(12)),6);
  INSERT dbo.work_orders(wo_no,product_id,factory_id,planned_qty,planned_start,planned_end,note)
  VALUES(@wo_no,@pid,@fid,@planned_qty,@planned_start,@planned_end,@note);
  COMMIT;
END;
GO

/* View nhu cầu NVL theo WO */
CREATE OR ALTER VIEW dbo.v_work_order_material_req AS
SELECT w.id AS work_order_id, w.wo_no, w.planned_qty,
       p.product_code, p.product_name,
       m.material_code, m.material_name, m.unit,
       bl.per_unit_qty, bl.wastage_pct,
       (w.planned_qty * bl.per_unit_qty * (1 + bl.wastage_pct/100.0)) AS required_qty
FROM dbo.work_orders w
JOIN dbo.products p ON p.id=w.product_id
JOIN dbo.product_boms b ON b.product_id=p.id AND b.is_active=1
JOIN dbo.product_bom_lines bl ON bl.bom_id=b.id
JOIN dbo.materials m ON m.id=bl.material_id;
GO
