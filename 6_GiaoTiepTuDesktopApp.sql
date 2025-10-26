USE FashionDB;
GO

/* SEED danh mục tối thiểu */
MERGE dbo.suppliers AS t
USING (VALUES (N'NCC001', N'Công ty Vải ABC')) AS s(supplier_code,supplier_name)
ON t.supplier_code=s.supplier_code
WHEN MATCHED THEN UPDATE SET t.supplier_name=s.supplier_name
WHEN NOT MATCHED THEN INSERT(supplier_code,supplier_name) VALUES(s.supplier_code,s.supplier_name);

MERGE dbo.warehouses AS t
USING (VALUES (N'Kho Tổng', N'Khu A')) AS s(name,location)
ON t.name=s.name
WHEN MATCHED THEN UPDATE SET t.location=s.location
WHEN NOT MATCHED THEN INSERT(name,location) VALUES(s.name,s.location);

MERGE dbo.materials AS t
USING (VALUES
 (N'VAI-01', N'Vải cotton 40s', N'vải', N'm', 45000, 1),
 (N'CHI-TRANG-40', N'Chỉ trắng #40', N'chỉ', N'cuộn', 5000,  NULL)
) AS s(material_code,material_name,material_type,unit,std_cost,default_supplier_id)
ON t.material_code=s.material_code
WHEN MATCHED THEN UPDATE SET material_name=s.material_name, material_type=s.material_type, unit=s.unit, std_cost=s.std_cost, default_supplier_id=s.default_supplier_id
WHEN NOT MATCHED THEN INSERT(material_code,material_name,material_type,unit,std_cost,default_supplier_id)
VALUES(s.material_code,s.material_name,s.material_type,s.unit,s.std_cost,s.default_supplier_id);

MERGE dbo.factories AS t
USING (VALUES (N'XUONG01', N'Xưởng May Minh Long', 1)) AS s(code,name,sup_id)
ON t.factory_code=s.code
WHEN MATCHED THEN UPDATE SET t.factory_name=s.name, t.supplier_id=s.sup_id
WHEN NOT MATCHED THEN INSERT(factory_code,factory_name,supplier_id) VALUES(s.code,s.name,s.sup_id);
GO

/* DEMO FLOW: 1 batch, không dùng GO để giữ biến */
DECLARE @start DATE = CONVERT(date, SYSDATETIME());
DECLARE @end   DATE = DATEADD(DAY, 7, @start);

EXEC dbo.sp_upsert_product
  @product_code=N'P-TSHIRT-001',
  @product_name=N'Áo thun Basic',
  @sku=N'TS-001',
  @status='APPROVED';

DECLARE @bom_lines NVARCHAR(MAX)=N'[
  {"material_code":"VAI-01","per_unit_qty":1.6,"wastage_pct":3,"is_main_fabric":1},
  {"material_code":"CHI-TRANG-40","per_unit_qty":0.02,"wastage_pct":2,"is_main_fabric":0}
]';

EXEC dbo.sp_bom_upsert
  @product_code=N'P-TSHIRT-001',
  @version_no=1,
  @note=N'BOM v1',
  @lines_json=@bom_lines;

DECLARE @wo NVARCHAR(64);
EXEC dbo.sp_work_order_create
  @product_code=N'P-TSHIRT-001',
  @factory_code=N'XUONG01',
  @planned_qty=500,
  @planned_start=@start,
  @planned_end=@end,
  @note=N'Đợt 1',
  @wo_no=@wo OUTPUT;

SELECT @wo AS wo_no;

DECLARE @doc NVARCHAR(64), @doc2 NVARCHAR(64), @doc3 NVARCHAR(64);

EXEC dbo.sp_post_grn
  @supplier_code=N'NCC001',
  @warehouse_name=N'Kho Tổng',
  @doc_dt=@start,
  @note=N'Nhập đầu kỳ',
  @lines_json=N'[{"material_code":"VAI-01","qty":120,"unit_cost":45000},{"material_code":"CHI-TRANG-40","qty":50,"unit_cost":5000}]',
  @doc_no=@doc OUTPUT;

EXEC dbo.sp_issue_materials_for_wo
  @warehouse_name=N'Kho Tổng',
  @work_order_no=@wo,
  @doc_dt=@start,
  @note=N'Gửi vải cho xưởng',
  @lines_json=N'[{"material_code":"VAI-01","qty":800},{"material_code":"CHI-TRANG-40","qty":10}]',
  @doc_no=@doc2 OUTPUT;

EXEC dbo.sp_post_production_receipt
  @warehouse_name=N'Kho Tổng',
  @work_order_no=@wo,
  @doc_dt=@start,
  @note=N'Nhập thành phẩm đợt 1',
  @lines_json=N'[{"product_code":"P-TSHIRT-001","qty":200}]',
  @doc_no=@doc3 OUTPUT;

/* Kiểm tra nhanh */
SELECT TOP 10 * FROM dbo.v_work_orders;
SELECT TOP 10 * FROM dbo.v_product_main_fabric;
SELECT TOP 10 * FROM dbo.v_work_order_material_req;
SELECT TOP 10 * FROM dbo.v_material_onhand;
SELECT TOP 10 * FROM dbo.v_product_onhand;
