USE FashionDB;
-- Sprint
GRANT EXECUTE ON dbo.usp_sprint_create TO app_executor;
GRANT EXECUTE ON dbo.usp_sprint_start TO app_executor;
GRANT EXECUTE ON dbo.usp_sprint_complete TO app_executor;
GRANT EXECUTE ON dbo.usp_assign_products_to_sprint TO app_executor;
GRANT EXECUTE ON dbo.usp_reorder_sprint TO app_executor;
GRANT EXECUTE ON dbo.usp_backlog_return TO app_executor;

-- Collections
GRANT EXECUTE ON dbo.usp_collection_create TO app_executor;
GRANT EXECUTE ON dbo.usp_collection_delete TO app_executor;
GRANT EXECUTE ON dbo.usp_assign_products_to_collection TO app_executor;
GRANT EXECUTE ON dbo.usp_move_products_between_collections TO app_executor;
GRANT EXECUTE ON dbo.usp_reorder_collection TO app_executor;

-- Nếu app đang gọi shim sp_* thì GRANT thêm:
GRANT EXECUTE ON dbo.sp_sprint_create TO app_executor;
GRANT EXECUTE ON dbo.sp_sprint_start TO app_executor;
GRANT EXECUTE ON dbo.sp_sprint_complete TO app_executor;
GRANT EXECUTE ON dbo.sp_assign_products_to_sprint TO app_executor;
GRANT EXECUTE ON dbo.sp_reorder_sprint TO app_executor;
GRANT EXECUTE ON dbo.sp_backlog_return TO app_executor;
GRANT EXECUTE ON dbo.sp_collection_create TO app_executor;
GRANT EXECUTE ON dbo.sp_collection_delete TO app_executor;
GRANT EXECUTE ON dbo.sp_assign_products_to_collection TO app_executor;
GRANT EXECUTE ON dbo.sp_move_products_between_collections TO app_executor;
GRANT EXECUTE ON dbo.sp_reorder_collection TO app_executor;
