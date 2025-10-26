/* 3b_Materials_Import.sql — FIX v2 */
USE FashionDB;
GO

-- Bảng map (idempotent)
IF OBJECT_ID('dbo.material_type_map','U') IS NULL
CREATE TABLE dbo.material_type_map(
  canonical NVARCHAR(64) NOT NULL,
  synonym   NVARCHAR(64) NOT NULL UNIQUE
);

IF OBJECT_ID('dbo.unit_map','U') IS NULL
CREATE TABLE dbo.unit_map(
  canonical NVARCHAR(16) NOT NULL,
  synonym   NVARCHAR(32) NOT NULL UNIQUE
);

-- Seed material_type_map (idempotent, tránh trùng collation)
INSERT INTO dbo.material_type_map(canonical,synonym)
SELECT v.canonical, v.synonym
FROM (VALUES
 (N'FABRIC',N'VẢI'),(N'FABRIC',N'VAI'),(N'FABRIC',N'FABRIC'),
 (N'TRIM',N'PHỤ LIỆU'),(N'TRIM',N'PHU LIEU'),(N'TRIM',N'TRIM'),
 (N'THREAD',N'CHỈ'),(N'THREAD',N'CHI'),(N'THREAD',N'THREAD'),
 (N'BUTTON',N'NÚT'),(N'BUTTON',N'NUT'),(N'BUTTON',N'BUTTON'),
 (N'ZIPPER',N'KHÓA KÉO'),(N'ZIPPER',N'KHOA KEO'),(N'ZIPPER',N'ZIPPER'),
 (N'LABEL',N'NHÃN'),(N'LABEL',N'NHAN'),(N'LABEL',N'LABEL'),
 (N'LINING',N'LÓT'),(N'LINING',N'LOT'),(N'LINING',N'LINING'),
 (N'OTHER',N'KHÁC'),(N'OTHER',N'KHAC'),(N'OTHER',N'OTHER')
) AS v(canonical,synonym)
WHERE NOT EXISTS (
  SELECT 1 FROM dbo.material_type_map t WHERE UPPER(t.synonym)=UPPER(v.synonym)
);

-- Seed unit_map (idempotent, không chèn 'M' trùng 'm')
INSERT INTO dbo.unit_map(canonical,synonym)
SELECT v.canonical, v.synonym
FROM (VALUES
 (N'm',N'm'),(N'm',N'mét'),(N'm',N'met'),
 (N'yd',N'yard'),(N'yd',N'yd'),
 (N'kg',N'kg'),(N'g',N'g'),(N'g',N'gram'),
 (N'roll',N'roll'),(N'roll',N'cuộn'),(N'roll',N'cuon'),
 (N'cone',N'cone'),(N'cone',N'cuộn chỉ'),(N'cone',N'cuon chi'),
 (N'ea',N'ea'),(N'ea',N'cái'),(N'ea',N'cai')
) AS v(canonical,synonym)
WHERE NOT EXISTS (
  SELECT 1 FROM dbo.unit_map t WHERE UPPER(t.synonym)=UPPER(v.synonym)
);
GO

-- Proc import (giữ nguyên logic, bỏ OUTPUT r.*)
CREATE OR ALTER PROCEDURE dbo.sp_materials_upsert_from_json
  @rows_json NVARCHAR(MAX),
  @dry_run   BIT = 0
AS
BEGIN
  SET NOCOUNT ON; SET XACT_ABORT ON;

  DECLARE @rows TABLE(
    row_no INT IDENTITY(1,1),
    material_code     NVARCHAR(64)  NULL,
    material_name     NVARCHAR(255) NULL,
    material_type_raw NVARCHAR(100) NULL,
    unit_raw          NVARCHAR(32)  NULL,
    supplier_code     NVARCHAR(64)  NULL,
    canonical_type    NVARCHAR(64)  NULL,
    canonical_unit    NVARCHAR(16)  NULL,
    supplier_id       INT           NULL,
    exists_before     BIT           NULL,
    err               NVARCHAR(400) NULL
  );

  INSERT @rows(material_code,material_name,material_type_raw,unit_raw,supplier_code)
  SELECT NULLIF(LTRIM(RTRIM(j.material_code)),''), NULLIF(LTRIM(RTRIM(j.material_name)),''), 
         NULLIF(LTRIM(RTRIM(j.material_type)),''), NULLIF(LTRIM(RTRIM(j.unit)),''), 
         NULLIF(LTRIM(RTRIM(j.supplier_code)),'')
  FROM OPENJSON(@rows_json) WITH(
    material_code NVARCHAR(64)  '$.material_code',
    material_name NVARCHAR(255) '$.material_name',
    material_type NVARCHAR(100) '$.material_type',
    unit          NVARCHAR(32)  '$.unit',
    supplier_code NVARCHAR(64)  '$.supplier_code'
  ) j;

  UPDATE r
    SET canonical_type = COALESCE(mt.canonical,
                                  CASE WHEN r.material_type_raw IS NULL OR LTRIM(RTRIM(r.material_type_raw))=N'' THEN N'FABRIC' ELSE r.material_type_raw END)
  FROM @rows r
  LEFT JOIN dbo.material_type_map mt ON UPPER(mt.synonym)=UPPER(r.material_type_raw);

  UPDATE r SET canonical_type =
    CASE WHEN UPPER(canonical_type) IN (N'FABRIC',N'TRIM',N'THREAD',N'BUTTON',N'ZIPPER',N'LABEL',N'LINING') THEN UPPER(canonical_type)
         WHEN canonical_type IS NULL OR LTRIM(RTRIM(canonical_type))=N'' THEN N'FABRIC'
         ELSE N'OTHER' END
  FROM @rows r;

  UPDATE r
    SET canonical_unit = COALESCE(um.canonical,
                                  CASE WHEN r.unit_raw IS NULL OR LTRIM(RTRIM(r.unit_raw))=N'' THEN N'm' ELSE LOWER(r.unit_raw) END)
  FROM @rows r
  LEFT JOIN dbo.unit_map um ON UPPER(um.synonym)=UPPER(r.unit_raw);

  UPDATE r SET supplier_id = s.id
  FROM @rows r LEFT JOIN dbo.suppliers s ON s.supplier_code = r.supplier_code;

  UPDATE r SET err = CONCAT_WS(N'; ',
      CASE WHEN material_code IS NULL THEN N'material_code thiếu' END,
      CASE WHEN material_name IS NULL THEN N'material_name thiếu' END
  ) FROM @rows r;

  UPDATE r SET exists_before =
      CASE WHEN EXISTS(SELECT 1 FROM dbo.materials m WHERE m.material_code=r.material_code) THEN 1 ELSE 0 END
  FROM @rows r;

  IF @dry_run=1
  BEGIN
    SELECT row_no, material_code, material_name,
           material_type_suggested=canonical_type, unit_suggested=canonical_unit,
           supplier_code, supplier_id, err,
           action = CASE WHEN err IS NOT NULL THEN N'ERROR'
                         WHEN exists_before=1 THEN N'UPDATE'
                         ELSE N'INSERT' END
    FROM @rows ORDER BY row_no;
    RETURN;
  END

  BEGIN TRAN;
    UPDATE m
      SET m.material_name = r.material_name,
          m.material_type = r.canonical_type,
          m.unit = r.canonical_unit,
          m.default_supplier_id = COALESCE(r.supplier_id, m.default_supplier_id)
    FROM dbo.materials m
    JOIN @rows r ON r.material_code = m.material_code
    WHERE r.err IS NULL AND r.exists_before=1;

    INSERT dbo.materials(material_code,material_name,material_type,unit,default_supplier_id,std_cost)
    SELECT r.material_code, r.material_name, r.canonical_type, r.canonical_unit, r.supplier_id, NULL
    FROM @rows r
    WHERE r.err IS NULL AND r.exists_before=0;
  COMMIT;

  SELECT row_no,
         material_code,
         action = CASE WHEN err IS NOT NULL THEN N'ERROR'
                       WHEN exists_before=1 THEN N'UPDATE' ELSE N'INSERT' END,
         msg = err
  FROM @rows
  ORDER BY row_no;
END
GO
