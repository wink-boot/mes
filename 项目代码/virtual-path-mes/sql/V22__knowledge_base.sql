-- =====================================================
-- V22: 知识库管理（上传文档 + 菜单/权限）
-- 1. ai_kb_documents —— 上传文档元数据（正文落盘，向量入 Milvus）
-- 2. sys_menu / sys_permission —— 「系统管理 > 知识库管理」入口
-- 幂等：可重复执行（CREATE IF NOT EXISTS / NOT EXISTS 防重）
-- =====================================================

-- ---------- 1. 文档元数据表 ----------
CREATE TABLE IF NOT EXISTS `ai_kb_documents` (
    `id` varchar(36) NOT NULL COMMENT '文档ID(UUID)',
    `file_name` varchar(255) NOT NULL COMMENT '原始文件名',
    `title` varchar(255) NOT NULL COMMENT '文档标题',
    `category` varchar(64) NOT NULL DEFAULT '通用文档' COMMENT '知识分类',
    `file_ext` varchar(16) NOT NULL DEFAULT '' COMMENT '扩展名',
    `file_size` bigint NOT NULL DEFAULT 0 COMMENT '文件字节数',
    `char_count` int NOT NULL DEFAULT 0 COMMENT '正文字符数',
    `chunk_count` int NOT NULL DEFAULT 0 COMMENT '向量分块数',
    `storage_path` varchar(512) NOT NULL DEFAULT '' COMMENT '原文存储路径',
    `vector_state` varchar(16) NOT NULL DEFAULT 'pending' COMMENT '向量状态: ready/pending/failed',
    `summary` text DEFAULT NULL COMMENT '正文摘要(前200字)',
    `uploaded_by` varchar(64) NOT NULL DEFAULT 'default' COMMENT '上传人',
    `create_time` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '上传时间',
    `deleted` int NOT NULL DEFAULT 0 COMMENT '逻辑删除: 0-正常 1-已删除',
    PRIMARY KEY (`id`),
    KEY `idx_create_time` (`create_time`),
    KEY `idx_deleted` (`deleted`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='知识库文档';

-- ---------- 2. 菜单入口（系统管理分组）----------
INSERT INTO `sys_menu` (`menu_name`, `menu_code`, `parent_id`, `path`, `component`, `icon`, `sort`)
SELECT '知识库管理', 'knowledge', 0, '/knowledge', 'knowledge/KnowledgeBaseView', 'Collection', 12
WHERE NOT EXISTS (SELECT 1 FROM sys_menu WHERE menu_code = 'knowledge');

-- ---------- 3. 权限码 ----------
INSERT INTO `sys_permission` (`permission_name`, `permission_code`, `permission_type`, `parent_id`, `path`, `sort`)
SELECT '知识库管理', 'knowledge', 'MENU', 0, '/knowledge', 12
WHERE NOT EXISTS (SELECT 1 FROM sys_permission WHERE permission_code = 'knowledge');

INSERT INTO `sys_permission` (`permission_name`, `permission_code`, `permission_type`, `parent_id`, `path`, `sort`)
SELECT '知识库上传', 'knowledge:upload', 'BUTTON',
       (SELECT id FROM sys_permission WHERE permission_code = 'knowledge' LIMIT 1), '', 1
WHERE NOT EXISTS (SELECT 1 FROM sys_permission WHERE permission_code = 'knowledge:upload');

INSERT INTO `sys_permission` (`permission_name`, `permission_code`, `permission_type`, `parent_id`, `path`, `sort`)
SELECT '知识库删除', 'knowledge:delete', 'BUTTON',
       (SELECT id FROM sys_permission WHERE permission_code = 'knowledge' LIMIT 1), '', 2
WHERE NOT EXISTS (SELECT 1 FROM sys_permission WHERE permission_code = 'knowledge:delete');

-- ---------- 4. 角色分配 ----------
-- ADMIN(1)：全部知识库权限
INSERT INTO `sys_role_permission` (`role_id`, `permission_id`)
SELECT 1, p.id FROM sys_permission p
WHERE p.permission_code IN ('knowledge', 'knowledge:upload', 'knowledge:delete')
  AND NOT EXISTS (SELECT 1 FROM sys_role_permission rp WHERE rp.role_id = 1 AND rp.permission_id = p.id);

-- MANAGER(2)：查看 + 上传
INSERT INTO `sys_role_permission` (`role_id`, `permission_id`)
SELECT 2, p.id FROM sys_permission p
WHERE p.permission_code IN ('knowledge', 'knowledge:upload')
  AND NOT EXISTS (SELECT 1 FROM sys_role_permission rp WHERE rp.role_id = 2 AND rp.permission_id = p.id);

-- ENGINEER(5)：查看
INSERT INTO `sys_role_permission` (`role_id`, `permission_id`)
SELECT 5, p.id FROM sys_permission p
WHERE p.permission_code IN ('knowledge')
  AND NOT EXISTS (SELECT 1 FROM sys_role_permission rp WHERE rp.role_id = 5 AND rp.permission_id = p.id);
