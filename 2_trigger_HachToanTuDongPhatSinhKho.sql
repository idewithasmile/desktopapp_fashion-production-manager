USE FashionDB;
GO
/* Phát sinh tồn kho */
CREATE TABLE dbo.material_moves(
  id BIGINT IDENTITY PRIMARY KEY,
  material_id INT NOT NULL REFERENCES dbo.materials(id),
  warehouse_id INT NOT NULL REFERENCES dbo.warehouses(id),
  move_dt DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
  qty DECIMAL(18,4) NOT NULL,   -- nhập >0, xuất <0
  unit_cost DECIMAL(18,4) NULL,
  ref_type NVARCHAR(32) NOT NULL,  -- 'RECEIPT','ISSUE'
  ref_id BIGINT NULL,
  work_order_id BIGINT NULL REFERENCES dbo.work_orders(id),
  note NVARCHAR(255) NULL
);
CREATE INDEX IX_material_moves ON dbo.material_moves(material_id, warehouse_id, move_dt);

CREATE TABLE dbo.product_moves(
  id BIGINT IDENTITY PRIMARY KEY,
  product_id INT NOT NULL REFERENCES dbo.products(id),
  warehouse_id INT NOT NULL REFERENCES dbo.warehouses(id),
  move_dt DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
  qty DECIMAL(18,4) NOT NULL,
  unit_price DECIMAL(18,4) NULL,
  ref_type NVARCHAR(32) NOT NULL,   -- 'PROD_RECEIPT','SALE'
  ref_id BIGINT NULL,
  work_order_id BIGINT NULL REFERENCES dbo.work_orders(id),
  note NVARCHAR(255) NULL
);
CREATE INDEX IX_product_moves ON dbo.product_moves(product_id, warehouse_id, move_dt);

/* Chứng từ */
CREATE TABLE dbo.grn_material_receipts(
  id BIGINT IDENTITY PRIMARY KEY,
  doc_no NVARCHAR(64) NOT NULL UNIQUE,
  supplier_id INT NOT NULL REFERENCES dbo.suppliers(id),
  warehouse_id INT NOT NULL REFERENCES dbo.warehouses(id),
  doc_dt DATE NOT NULL,
  note NVARCHAR(255) NULL
);
CREATE TABLE dbo.grn_material_lines(
  id BIGINT IDENTITY PRIMARY KEY,
  receipt_id BIGINT NOT NULL REFERENCES dbo.grn_material_receipts(id) ON DELETE CASCADE,
  material_id INT NOT NULL REFERENCES dbo.materials(id),
  qty DECIMAL(18,4) NOT NULL,
  unit_cost DECIMAL(18,4) NOT NULL,
  CONSTRAINT CK_grn_qty_pos CHECK (qty > 0 AND unit_cost >= 0)
);

CREATE TABLE dbo.gi_material_issues(
  id BIGINT IDENTITY PRIMARY KEY,
  doc_no NVARCHAR(64) NOT NULL UNIQUE,
  warehouse_id INT NOT NULL REFERENCES dbo.warehouses(id),
  work_order_id BIGINT NULL REFERENCES dbo.work_orders(id),
  doc_dt DATE NOT NULL,
  note NVARCHAR(255) NULL
);
CREATE TABLE dbo.gi_material_lines(
  id BIGINT IDENTITY PRIMARY KEY,
  issue_id BIGINT NOT NULL REFERENCES dbo.gi_material_issues(id) ON DELETE CASCADE,
  material_id INT NOT NULL REFERENCES dbo.materials(id),
  qty DECIMAL(18,4) NOT NULL,
  CONSTRAINT CK_gi_qty_pos CHECK (qty > 0)
);

CREATE TABLE dbo.pr_product_receipts(
  id BIGINT IDENTITY PRIMARY KEY,
  doc_no NVARCHAR(64) NOT NULL UNIQUE,
  warehouse_id INT NOT NULL REFERENCES dbo.warehouses(id),
  work_order_id BIGINT NULL REFERENCES dbo.work_orders(id),
  doc_dt DATE NOT NULL,
  note NVARCHAR(255) NULL
);
CREATE TABLE dbo.pr_product_lines(
  id BIGINT IDENTITY PRIMARY KEY,
  receipt_id BIGINT NOT NULL REFERENCES dbo.pr_product_receipts(id) ON DELETE CASCADE,
  product_id INT NOT NULL REFERENCES dbo.products(id),
  qty DECIMAL(18,4) NOT NULL,
  CONSTRAINT CK_pr_qty_pos CHECK (qty > 0)
);

/* Trigger hạch toán */
IF OBJECT_ID('dbo.tr_grn_lines_ins','TR') IS NOT NULL DROP TRIGGER dbo.tr_grn_lines_ins;
GO
CREATE TRIGGER dbo.tr_grn_lines_ins ON dbo.grn_material_lines AFTER INSERT
AS
BEGIN
  SET NOCOUNT ON;
  INSERT dbo.material_moves(material_id, warehouse_id, move_dt, qty, unit_cost, ref_type, ref_id, note)
  SELECT i.material_id, r.warehouse_id, r.doc_dt, i.qty, i.unit_cost, 'RECEIPT', i.id, r.doc_no
  FROM inserted i JOIN dbo.grn_material_receipts r ON r.id=i.receipt_id
  WHERE NOT EXISTS (SELECT 1 FROM dbo.material_moves m WHERE m.ref_type='RECEIPT' AND m.ref_id=i.id);
END;
GO

IF OBJECT_ID('dbo.tr_gi_lines_ins','TR') IS NOT NULL DROP TRIGGER dbo.tr_gi_lines_ins;
GO
CREATE TRIGGER dbo.tr_gi_lines_ins ON dbo.gi_material_lines AFTER INSERT
AS
BEGIN
  SET NOCOUNT ON;
  INSERT dbo.material_moves(material_id, warehouse_id, move_dt, qty, unit_cost, ref_type, ref_id, work_order_id, note)
  SELECT i.material_id, g.warehouse_id, g.doc_dt, -i.qty, NULL, 'ISSUE', i.id, g.work_order_id, g.doc_no
  FROM inserted i JOIN dbo.gi_material_issues g ON g.id=i.issue_id
  WHERE NOT EXISTS (SELECT 1 FROM dbo.material_moves m WHERE m.ref_type='ISSUE' AND m.ref_id=i.id);
END;
GO

IF OBJECT_ID('dbo.tr_pr_lines_ins','TR') IS NOT NULL DROP TRIGGER dbo.tr_pr_lines_ins;
GO
CREATE TRIGGER dbo.tr_pr_lines_ins ON dbo.pr_product_lines AFTER INSERT
AS
BEGIN
  SET NOCOUNT ON;
  INSERT dbo.product_moves(product_id, warehouse_id, move_dt, qty, unit_price, ref_type, ref_id, work_order_id, note)
  SELECT i.product_id, r.warehouse_id, r.doc_dt, i.qty, NULL, 'PROD_RECEIPT', i.id, r.work_order_id, r.doc_no
  FROM inserted i JOIN dbo.pr_product_receipts r ON r.id=i.receipt_id
  WHERE NOT EXISTS (SELECT 1 FROM dbo.product_moves m WHERE m.ref_type='PROD_RECEIPT' AND m.ref_id=i.id);
END;
GO
