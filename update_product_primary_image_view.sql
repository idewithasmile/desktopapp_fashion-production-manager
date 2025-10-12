-- Cập nhật view v_product_primary_image để sử dụng COALESCE(thumb, bytes)
-- View này được sử dụng bởi Kanban và Products để hiển thị ảnh chính

CREATE OR ALTER VIEW dbo.v_product_primary_image AS
WITH r AS (
  SELECT product_id, mime, thumb, bytes,
         ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY is_primary DESC, id DESC) rn
  FROM dbo.product_images
)
SELECT product_id, mime, CAST(COALESCE(thumb, bytes) AS VARBINARY(MAX)) AS thumb
FROM r WHERE rn=1;

-- Kiểm tra view hoạt động
SELECT TOP 5 
    product_id, 
    mime,
    DATALENGTH(thumb) AS thumb_size
FROM dbo.v_product_primary_image
ORDER BY product_id DESC;

PRINT 'View v_product_primary_image updated successfully!'
