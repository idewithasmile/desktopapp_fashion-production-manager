USE FashionDB;
SET NOCOUNT ON;

/* ===== 1) Suppliers ===== */
MERGE dbo.suppliers AS t
USING (VALUES
  (N'NCC001',N'Công ty Vải ABC'),
  (N'NCC002',N'Công ty Phụ liệu Minh Phát'),
  (N'NCC003',N'Chi nhánh Dệt May Đông Á'),
  (N'NCC004',N'Bao bì & Đóng gói Việt'),
  (N'NCC005',N'Chỉ May Hồng Hà'),
  (N'NCC006',N'Dệt Nhuộm Toàn Cầu'),
  (N'NCC007',N'Nguyên liệu Phương Nam'),
  (N'NCC008',N'Zipper King Việt Nam')
) AS s(supplier_code,supplier_name)
ON t.supplier_code=s.supplier_code
WHEN MATCHED THEN UPDATE SET t.supplier_name=s.supplier_name
WHEN NOT MATCHED THEN INSERT(supplier_code,supplier_name) VALUES(s.supplier_code,s.supplier_name);

/* ===== 2) Warehouses ===== */
MERGE dbo.warehouses AS t
USING (VALUES
  (N'Kho Tổng',         N'Khu A'),
  (N'Kho Nguyên liệu',  N'Khu B'),
  (N'Kho Thành phẩm',   N'Khu C')
) AS s(name,location)
ON t.name=s.name
WHEN MATCHED THEN UPDATE SET t.location=s.location
WHEN NOT MATCHED THEN INSERT(name,location) VALUES(s.name,s.location);

/* ===== 3) Materials ===== */
DECLARE @mat TABLE(
  material_code NVARCHAR(64),
  material_name NVARCHAR(255),
  material_type NVARCHAR(64),
  unit NVARCHAR(16),
  std_cost DECIMAL(18,4),
  supplier_code NVARCHAR(64)
);
INSERT @mat VALUES
 (N'VAI-01',N'Vải cotton 30s', N'vải', N'm', 38000, N'NCC001'),
 (N'VAI-02',N'Vải cotton 40s', N'vải', N'm', 45000, N'NCC001'),
 (N'VAI-03',N'Vải poly trơn',  N'vải', N'm', 30000, N'NCC003'),
 (N'VAI-04',N'Vải thun lạnh',  N'vải', N'm', 52000, N'NCC006'),
 (N'VAI-05',N'Vải jeans 12oz', N'vải', N'm', 78000, N'NCC006'),
 (N'VAI-06',N'Vải nỉ 2 lớp',   N'vải', N'm', 69000, N'NCC003'),
 (N'CHI-TRANG-40',N'Chỉ trắng #40', N'chỉ', N'cuộn', 6000,  N'NCC005'),
 (N'CHI-DEN-40',  N'Chỉ đen #40',   N'chỉ', N'cuộn', 6000,  N'NCC005'),
 (N'NUT-11MM',    N'Nút 4 lỗ 11mm', N'nút', N'cái',  350,   N'NCC002'),
 (N'NUT-15MM',    N'Nút 4 lỗ 15mm', N'nút', N'cái',  500,   N'NCC002'),
 (N'DAYKEO-50CM', N'Dây kéo 50cm',  N'khóa',N'cái',  4500,  N'NCC008'),
 (N'DONGGOI-TUI', N'Túi PE 25x35',  N'bao', N'cái',  400,   N'NCC004');

MERGE dbo.materials AS tgt
USING (
  SELECT m.material_code,m.material_name,m.material_type,m.unit,m.std_cost,s.id AS default_supplier_id
  FROM @mat m LEFT JOIN dbo.suppliers s ON s.supplier_code=m.supplier_code
) AS src(material_code,material_name,material_type,unit,std_cost,default_supplier_id)
ON tgt.material_code=src.material_code
WHEN MATCHED THEN UPDATE SET
  tgt.material_name=src.material_name,
  tgt.material_type=src.material_type,
  tgt.unit=src.unit,
  tgt.std_cost=src.std_cost,
  tgt.default_supplier_id=src.default_supplier_id
WHEN NOT MATCHED THEN INSERT(material_code,material_name,material_type,unit,std_cost,default_supplier_id)
VALUES(src.material_code,src.material_name,src.material_type,src.unit,src.std_cost,src.default_supplier_id);

/* ===== 4) Factories ===== */
DECLARE @fac TABLE(factory_code NVARCHAR(64), factory_name NVARCHAR(255), supplier_code NVARCHAR(64));
INSERT @fac VALUES
 (N'XUONG01',N'Xưởng May Minh Long', N'NCC003'),
 (N'XUONG02',N'Xưởng May Bình Dương',N'NCC007'),
 (N'XUONG03',N'Xưởng May Quang Huy', N'NCC003');

MERGE dbo.factories AS t
USING (
  SELECT f.factory_code,f.factory_name,s.id AS supplier_id
  FROM @fac f LEFT JOIN dbo.suppliers s ON s.supplier_code=f.supplier_code
) AS s(factory_code,factory_name,supplier_id)
ON t.factory_code=s.factory_code
WHEN MATCHED THEN UPDATE SET t.factory_name=s.factory_name, t.supplier_id=s.supplier_id
WHEN NOT MATCHED THEN INSERT(factory_code,factory_name,supplier_id) VALUES(s.factory_code,s.factory_name,s.supplier_id);

/* ===== 5) Products ===== */
DECLARE @prod TABLE(product_code NVARCHAR(64), product_name NVARCHAR(255), sku NVARCHAR(64), status NVARCHAR(64));
INSERT @prod VALUES
 (N'P-TSHIRT-001', N'Áo thun Basic',        N'TS-001', N'APPROVED'),
 (N'P-TSHIRT-002', N'Áo thun Oversize',     N'TS-002', N'IDEATION'),
 (N'P-JEANS-001',  N'Quần jeans Slim',      N'JN-001', N'PATTERN_MAKING'),
 (N'P-JEANS-002',  N'Quần jeans Straight',  N'JN-002', N'SAMPLE_SEWING'),
 (N'P-HOODIE-001', N'Hoodie nỉ ấm',         N'HD-001', N'COUNTER_SAMPLE'),
 (N'P-SHIRT-001',  N'Áo sơ mi Regular',     N'SH-001', N'WAITING_PRODUCTION'),
 (N'P-DRESS-001',  N'Đầm cotton A-line',    N'DR-001', N'MANUFACTURING'),
 (N'P-SKIRT-001',  N'Chân váy chữ A',       N'SK-001', N'ON_SALE'),
 (N'P-SHORT-001',  N'Quần short kaki',      N'SR-001', N'APPROVED'),
 (N'P-POLO-001',   N'Áo polo Piqué',        N'PL-001', N'IDEATION'),
 (N'P-COAT-001',   N'Áo khoác dạ ngắn',     N'CT-001', N'APPROVED'),
 (N'P-BAG-001',    N'Túi tote vải',         N'BG-001', N'IDEATION');

DECLARE @p_code_init NVARCHAR(64), @p_name NVARCHAR(255), @p_sku NVARCHAR(64), @p_status NVARCHAR(64);
DECLARE cur_init CURSOR LOCAL FAST_FORWARD FOR SELECT product_code,product_name,sku,status FROM @prod;
OPEN cur_init;
FETCH NEXT FROM cur_init INTO @p_code_init,@p_name,@p_sku,@p_status;
WHILE @@FETCH_STATUS=0
BEGIN
  EXEC dbo.sp_upsert_product @product_code=@p_code_init, @product_name=@p_name, @sku=@p_sku, @status=@p_status;
  FETCH NEXT FROM cur_init INTO @p_code_init,@p_name,@p_sku,@p_status;
END
CLOSE cur_init; DEALLOCATE cur_init;

/* ===== 6) Sprints + Collections ===== */
DECLARE @sidA INT, @sidB INT, @sidC INT;
EXEC @sidA = dbo.usp_sprint_create @name=N'Sprint-2025-10A', @start='2025-10-01', @end='2025-10-15';
EXEC @sidB = dbo.usp_sprint_create @name=N'Sprint-2025-10B', @start='2025-10-16', @end='2025-10-31';
EXEC @sidC = dbo.usp_sprint_create @name=N'Sprint-2025-11A', @start='2025-11-01', @end='2025-11-15';
EXEC dbo.usp_sprint_start @sprint_id=@sidB;

EXEC dbo.sp_collection_create @code=N'COL-URBAN',   @name=N'Urban Street';
EXEC dbo.sp_collection_create @code=N'COL-SPORT',   @name=N'Sport Active';
EXEC dbo.sp_collection_create @code=N'COL-CLASSIC', @name=N'Classic Basics';

/* Assign products to active sprint */
DECLARE @jsonSprint NVARCHAR(MAX) =
(
  SELECT TOP 8 id, ROW_NUMBER() OVER(ORDER BY product_code)-1 AS [order]
  FROM dbo.products ORDER BY product_code
  FOR JSON PATH
);
EXEC dbo.sp_assign_products_to_sprint @sprint_id=@sidB, @json=@jsonSprint;

/* Collections split using variables for IDs (no subquery in EXEC) */
DECLARE @jsonUrban NVARCHAR(MAX), @jsonSport NVARCHAR(MAX), @jsonClassic NVARCHAR(MAX);
DECLARE @colUrbanID INT, @colSportID INT, @colClassicID INT;

SELECT @jsonUrban = (
  SELECT id, ROW_NUMBER() OVER(ORDER BY id)-1 AS [order]
  FROM dbo.products WHERE (ABS(CHECKSUM(product_code)) % 3)=0
  FOR JSON PATH
);
SELECT @jsonSport = (
  SELECT id, ROW_NUMBER() OVER(ORDER BY id)-1 AS [order]
  FROM dbo.products WHERE (ABS(CHECKSUM(product_code)) % 3)=1
  FOR JSON PATH
);
SELECT @jsonClassic = (
  SELECT id, ROW_NUMBER() OVER(ORDER BY id)-1 AS [order]
  FROM dbo.products WHERE (ABS(CHECKSUM(product_code)) % 3)=2
  FOR JSON PATH
);

SELECT @colUrbanID   = id FROM dbo.collections WHERE code=N'COL-URBAN';
SELECT @colSportID   = id FROM dbo.collections WHERE code=N'COL-SPORT';
SELECT @colClassicID = id FROM dbo.collections WHERE code=N'COL-CLASSIC';

EXEC dbo.sp_assign_products_to_collection @collection_id=@colUrbanID,   @json=@jsonUrban;
EXEC dbo.sp_assign_products_to_collection @collection_id=@colSportID,   @json=@jsonSport;
EXEC dbo.sp_assign_products_to_collection @collection_id=@colClassicID, @json=@jsonClassic;

/* ===== 7) BOM v1 (local variables) ===== */
DECLARE @idx_bom INT=0, @fabric NVARCHAR(64), @thread NVARCHAR(64), @acc NVARCHAR(64), @per DECIMAL(18,4), @lines NVARCHAR(MAX);
DECLARE @p_code_bom NVARCHAR(64);
DECLARE c_bom CURSOR LOCAL FAST_FORWARD FOR SELECT product_code FROM dbo.products ORDER BY id;
OPEN c_bom; FETCH NEXT FROM c_bom INTO @p_code_bom;
WHILE @@FETCH_STATUS=0
BEGIN
  SET @fabric = CONCAT(N'VAI-0', ((@idx_bom % 6)+1));
  SET @thread = CASE WHEN (@idx_bom % 2)=0 THEN N'CHI-TRANG-40' ELSE N'CHI-DEN-40' END;
  SET @acc = CASE
               WHEN @p_code_bom LIKE N'P-JEANS-%' OR @p_code_bom LIKE N'P-COAT-%' OR @p_code_bom LIKE N'P-BAG-%' THEN N'DAYKEO-50CM'
               WHEN @p_code_bom LIKE N'P-POLO-%' THEN N'NUT-15MM'
               ELSE N'NUT-11MM'
             END;
  SET @per = CASE
               WHEN @p_code_bom LIKE N'P-TSHIRT-%' THEN 1.55
               WHEN @p_code_bom LIKE N'P-HOODIE-%' THEN 1.85
               WHEN @p_code_bom LIKE N'P-COAT-%'   THEN 2.35
               WHEN @p_code_bom LIKE N'P-JEANS-%'  THEN 1.45
               WHEN @p_code_bom LIKE N'P-DRESS-%'  THEN 2.05
               ELSE 1.50
             END;

  SET @lines = N'[{"material_code":"'+@fabric+'","per_unit_qty":'+CONVERT(NVARCHAR(32),@per)+' ,"wastage_pct":3,"is_main_fabric":1},' +
               N' {"material_code":"'+@thread+'","per_unit_qty":0.035,"wastage_pct":2,"is_main_fabric":0},' +
               N' {"material_code":"'+@acc+'","per_unit_qty":'+CASE WHEN @acc LIKE N'NUT-%' THEN N'4' ELSE N'1' END+N',"wastage_pct":1,"is_main_fabric":0}]';

  EXEC dbo.sp_bom_upsert @product_code=@p_code_bom, @version_no=1, @note=N'BOM v1 seed thực tế', @lines_json=@lines;
  SET @idx_bom+=1;
  FETCH NEXT FROM c_bom INTO @p_code_bom;
END
CLOSE c_bom; DEALLOCATE c_bom;

/* ===== 8) Product images ===== */
DECLARE @png VARBINARY(MAX) = 0x89504E470D0A1A0A0000000D4948445200000010000000100802000000909148;
INSERT INTO dbo.product_images(product_id,is_primary,mime,bytes,thumb,width,height)
SELECT TOP 8 id, 1, N'image/png', @png, @png, 800, 800
FROM dbo.products
WHERE id NOT IN (SELECT product_id FROM dbo.product_images);

/* ===== 9) Work orders (use temp table) ===== */
IF OBJECT_ID('tempdb..#wo') IS NOT NULL DROP TABLE #wo;
CREATE TABLE #wo(product_code NVARCHAR(64) NOT NULL, wo_no NVARCHAR(64) NOT NULL);

DECLARE @idx_wo INT=0, @p_code_wo NVARCHAR(64), @fid NVARCHAR(64), @start DATE, @end DATE, @pq INT, @wo_no NVARCHAR(64);

DECLARE c_wo CURSOR LOCAL FAST_FORWARD FOR SELECT TOP 8 product_code FROM dbo.products ORDER BY product_code;
OPEN c_wo;
FETCH NEXT FROM c_wo INTO @p_code_wo;
WHILE @@FETCH_STATUS=0
BEGIN
  SET @fid   = CASE WHEN (@idx_wo % 3)=0 THEN N'XUONG01' WHEN (@idx_wo % 3)=1 THEN N'XUONG02' ELSE N'XUONG03' END;
  SET @pq    = 180 + (@idx_wo*40);
  SET @start = DATEADD(DAY, @idx_wo*2, DATEFROMPARTS(2025,10,1));
  SET @end   = DATEADD(DAY, 8 + (@idx_wo % 3), @start);

  DECLARE @note_wo NVARCHAR(255);
  SET @note_wo = N'KHSX ' + @p_code_wo;

  EXEC dbo.sp_work_order_create
    @product_code=@p_code_wo,
    @factory_code=@fid,
    @planned_qty = @pq,
    @planned_start = @start,
    @planned_end   = @end,
    @note = @note_wo,
    @wo_no=@wo_no OUTPUT;

  INSERT INTO #wo(product_code,wo_no) VALUES(@p_code_wo,@wo_no);
  SET @idx_wo+=1;
  FETCH NEXT FROM c_wo INTO @p_code_wo;
END
CLOSE c_wo; DEALLOCATE c_wo;

/* ===== 10) GRN receipts ===== */
DECLARE @doc NVARCHAR(64);

EXEC dbo.sp_post_grn
  @supplier_code=N'NCC001', @warehouse_name=N'Kho Nguyên liệu', @doc_dt='2025-10-02',
  @note=N'Nhập vải đầu kỳ', @lines_json=N'[
    {"material_code":"VAI-01","qty":1200,"unit_cost":38500},
    {"material_code":"VAI-02","qty":800,"unit_cost":45200}]',
  @doc_no=@doc OUTPUT;

EXEC dbo.sp_post_grn
  @supplier_code=N'NCC003', @warehouse_name=N'Kho Nguyên liệu', @doc_dt='2025-10-05',
  @note=N'Bổ sung nguồn vải', @lines_json=N'[
    {"material_code":"VAI-03","qty":700,"unit_cost":30500},
    {"material_code":"VAI-06","qty":500,"unit_cost":69500}]',
  @doc_no=@doc OUTPUT;

EXEC dbo.sp_post_grn
  @supplier_code=N'NCC006', @warehouse_name=N'Kho Nguyên liệu', @doc_dt='2025-10-08',
  @note=N'Đơn vải thun & jeans', @lines_json=N'[
    {"material_code":"VAI-04","qty":500,"unit_cost":52500},
    {"material_code":"VAI-05","qty":400,"unit_cost":78500}]',
  @doc_no=@doc OUTPUT;

EXEC dbo.sp_post_grn
  @supplier_code=N'NCC005', @warehouse_name=N'Kho Nguyên liệu', @doc_dt='2025-10-03',
  @note=N'Nhập chỉ', @lines_json=N'[
    {"material_code":"CHI-TRANG-40","qty":250,"unit_cost":6000},
    {"material_code":"CHI-DEN-40","qty":250,"unit_cost":6050}]',
  @doc_no=@doc OUTPUT;

EXEC dbo.sp_post_grn
  @supplier_code=N'NCC002', @warehouse_name=N'Kho Nguyên liệu', @doc_dt='2025-10-04',
  @note=N'Nút size 11/15mm', @lines_json=N'[
    {"material_code":"NUT-11MM","qty":5000,"unit_cost":355},
    {"material_code":"NUT-15MM","qty":3000,"unit_cost":505}]',
  @doc_no=@doc OUTPUT;

EXEC dbo.sp_post_grn
  @supplier_code=N'NCC008', @warehouse_name=N'Kho Nguyên liệu', @doc_dt='2025-10-06',
  @note=N'Zipper 50cm', @lines_json=N'[
    {"material_code":"DAYKEO-50CM","qty":900,"unit_cost":4480}]',
  @doc_no=@doc OUTPUT;

/* ===== 11) GI issues to 5 WOs ===== */
DECLARE @doc2 NVARCHAR(64), @w NVARCHAR(64), @idx_gi INT=0;
DECLARE c_gi CURSOR LOCAL FAST_FORWARD FOR SELECT TOP 5 wo_no FROM #wo ORDER BY wo_no;
OPEN c_gi; FETCH NEXT FROM c_gi INTO @w;
WHILE @@FETCH_STATUS=0
BEGIN
  DECLARE @doc_dt_gi DATE, @note_gi NVARCHAR(255);
  SET @doc_dt_gi = DATEADD(DAY, @idx_gi, DATEFROMPARTS(2025,10,10));
  SET @note_gi = N'Xuất NVL đợt 1 cho ' + @w;
  EXEC dbo.sp_issue_materials_for_wo
    @warehouse_name=N'Kho Nguyên liệu',
    @work_order_no=@w,
    @doc_dt=@doc_dt_gi,
    @note=@note_gi,
    @lines_json=N'[
      {"material_code":"VAI-01","qty":320},
      {"material_code":"CHI-TRANG-40","qty":12},
      {"material_code":"NUT-11MM","qty":240}]',
    @doc_no=@doc2 OUTPUT;
  SET @idx_gi+=1;
  FETCH NEXT FROM c_gi INTO @w;
END
CLOSE c_gi; DEALLOCATE c_gi;

/* ===== 12) PRD receipts for 3 WOs ===== */
DECLARE @doc3 NVARCHAR(64), @w2 NVARCHAR(64), @p NVARCHAR(64), @idx_prd INT=0;
DECLARE c_prd CURSOR LOCAL FAST_FORWARD FOR SELECT TOP 3 wo_no FROM #wo ORDER BY wo_no;
OPEN c_prd; FETCH NEXT FROM c_prd INTO @w2;
WHILE @@FETCH_STATUS=0
BEGIN
  SELECT TOP 1 @p = product_code FROM #wo WHERE wo_no=@w2;
  DECLARE @doc_dt_prd DATE, @note_prd NVARCHAR(255), @lines_json_prd NVARCHAR(MAX);
  SET @doc_dt_prd = DATEADD(DAY, @idx_prd, DATEFROMPARTS(2025,10,20));
  SET @note_prd = N'Nhập thành phẩm đợt 1 ' + @p;
  SET @lines_json_prd = N'[{"product_code":"' + @p + N'","qty":' + CONVERT(NVARCHAR(16), 110 + (@idx_prd*15)) + N'}]';
  EXEC dbo.sp_post_production_receipt
    @warehouse_name=N'Kho Thành phẩm',
    @work_order_no=@w2,
    @doc_dt=@doc_dt_prd,
    @note=@note_prd,
    @lines_json = @lines_json_prd,
    @doc_no=@doc3 OUTPUT;
  SET @idx_prd+=3;
  FETCH NEXT FROM c_prd INTO @w2;
END
CLOSE c_prd; DEALLOCATE c_prd;

IF OBJECT_ID('tempdb..#wo') IS NOT NULL DROP TABLE #wo;

/* ===== 13) Sanity ===== */
SELECT COUNT(*) AS n_suppliers   FROM dbo.suppliers;
SELECT COUNT(*) AS n_warehouses  FROM dbo.warehouses;
SELECT COUNT(*) AS n_materials   FROM dbo.materials;
SELECT COUNT(*) AS n_factories   FROM dbo.factories;
SELECT COUNT(*) AS n_products    FROM dbo.products;
SELECT COUNT(*) AS n_boms        FROM dbo.product_boms;
SELECT COUNT(*) AS n_bom_lines   FROM dbo.product_bom_lines;
SELECT COUNT(*) AS n_images      FROM dbo.product_images;
SELECT COUNT(*) AS n_work_orders FROM dbo.work_orders;




ALTER TABLE dbo.materials ADD CONSTRAINT DF_materials_type DEFAULT (N'FABRIC') FOR material_type;
ALTER TABLE dbo.materials ADD CONSTRAINT DF_materials_unit DEFAULT (N'm')      FOR unit;


-- Tìm hàng vi phạm CHECK của bảng products
DBCC CHECKCONSTRAINTS ('dbo.products') WITH ALL_CONSTRAINTS;


SELECT name, create_date FROM sys.objects WHERE name = 'stg_products' AND type = 'U'; -- 'U' = User Table

SELECT id, product_code, status, progress_pct
FROM dbo.v_products_with_progress
ORDER BY id;
