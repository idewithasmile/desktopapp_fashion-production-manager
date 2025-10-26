USE FashionDB;
GO
IF OBJECT_ID('dbo.audit_log','U') IS NULL
CREATE TABLE dbo.audit_log(
  id BIGINT IDENTITY PRIMARY KEY,
  tbl SYSNAME NOT NULL,
  pk NVARCHAR(128) NOT NULL,
  op CHAR(1) NOT NULL,                 -- I,U,D
  changed_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
  changed_by NVARCHAR(128) NULL,
  payload NVARCHAR(MAX) NULL
);
GO

IF OBJECT_ID('dbo.tr_products_audit','TR') IS NOT NULL DROP TRIGGER dbo.tr_products_audit;
GO
CREATE TRIGGER dbo.tr_products_audit ON dbo.products
AFTER INSERT, UPDATE, DELETE
AS
BEGIN
  SET NOCOUNT ON;

  INSERT dbo.audit_log(tbl, pk, op, changed_by, payload)
  SELECT
      'products' AS tbl,
      CAST(COALESCE(i.id, d.id) AS NVARCHAR(128)) AS pk,
      CASE
        WHEN i.id IS NOT NULL AND d.id IS NULL THEN 'I'
        WHEN i.id IS NOT NULL AND d.id IS NOT NULL THEN 'U'
        ELSE 'D'
      END AS op,
      SUSER_SNAME() AS changed_by,
      (
        SELECT
          (SELECT i.* FOR JSON PATH, WITHOUT_ARRAY_WRAPPER) AS [after],
          (SELECT d.* FOR JSON PATH, WITHOUT_ARRAY_WRAPPER) AS [before]
        FOR JSON PATH, WITHOUT_ARRAY_WRAPPER
      ) AS payload
  FROM inserted i
  FULL OUTER JOIN deleted d ON d.id = i.id;
END;
GO
