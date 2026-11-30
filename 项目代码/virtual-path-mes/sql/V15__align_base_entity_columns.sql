-- ========================================
-- V15: 补齐 BaseEntity 公共字段（create_time / update_time / deleted）
-- 日期: 2026-11-15
-- 说明: 部分实体继承 BaseEntity，但对应表缺少公共列，导致查询报
--       "Unknown column 'create_time' in 'field list'"（如库存管理页）
-- 幂等: 通过 information_schema 判断列是否存在，可安全重复执行
-- 用法: mysql -u root -p --default-character-set=utf8mb4 mes_db < V15__align_base_entity_columns.sql
-- ========================================

USE mes_db;

DROP PROCEDURE IF EXISTS mes_add_column_v15;

DELIMITER //
CREATE PROCEDURE mes_add_column_v15(
    IN tbl_name VARCHAR(64),
    IN col_name VARCHAR(64),
    IN col_def TEXT
)
BEGIN
    DECLARE col_count INT DEFAULT 0;
    SELECT COUNT(*) INTO col_count FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = tbl_name AND COLUMN_NAME = col_name;
    IF col_count = 0 THEN
        SET @sql_text = CONCAT('ALTER TABLE ', tbl_name, ' ADD COLUMN ', col_name, ' ', col_def);
        PREPARE stmt FROM @sql_text;
        EXECUTE stmt;
        DEALLOCATE PREPARE stmt;
        SELECT CONCAT('[OK] Added ', col_name, ' to ', tbl_name) AS result;
    ELSE
        SELECT CONCAT('[SKIP] ', col_name, ' already exists in ', tbl_name) AS result;
    END IF;
END //
DELIMITER ;

-- inventory（Inventory extends BaseEntity）
CALL mes_add_column_v15('inventory', 'create_time', "DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间' AFTER last_transaction_time");
CALL mes_add_column_v15('inventory', 'deleted',     "TINYINT DEFAULT 0 COMMENT '逻辑删除: 0-未删除 1-已删除' AFTER update_time");

-- inventory_transaction（InventoryTransaction extends BaseEntity）
CALL mes_add_column_v15('inventory_transaction', 'update_time', "DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间' AFTER create_time");
CALL mes_add_column_v15('inventory_transaction', 'deleted',     "TINYINT DEFAULT 0 COMMENT '逻辑删除: 0-未删除 1-已删除' AFTER update_time");

-- bom_item（BomItem extends BaseEntity）
CALL mes_add_column_v15('bom_item', 'update_time', "DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间' AFTER create_time");
CALL mes_add_column_v15('bom_item', 'deleted',     "TINYINT DEFAULT 0 COMMENT '逻辑删除: 0-未删除 1-已删除' AFTER update_time");

-- sys_role_permission（RolePermission extends BaseEntity）
CALL mes_add_column_v15('sys_role_permission', 'update_time', "DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间' AFTER create_time");
CALL mes_add_column_v15('sys_role_permission', 'deleted',     "TINYINT DEFAULT 0 COMMENT '逻辑删除: 0-未删除 1-已删除' AFTER update_time");

DROP PROCEDURE IF EXISTS mes_add_column_v15;
