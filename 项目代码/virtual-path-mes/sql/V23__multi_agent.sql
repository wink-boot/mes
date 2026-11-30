-- ============================================================
-- V23 多 Agent 协同基础表
--   1) ai_agent_checkpoints        LangGraph 检查点（续跑 / 审计）
--   2) ai_agent_checkpoint_writes  检查点待写缓冲（fan-in 中间态）
--   3) ai_agent_session_memory     会话语义记忆（跨轮指代）
--   4) ai_drawings                 图纸库（图号 + 版本 + 结构化字段）
--   5) ai_kb_images                手册图片索引（PDF 内嵌图 + 页面图注）
--
-- 全部 IF NOT EXISTS，可重复执行；与 AI 服务启动时的建表逻辑一致。
-- ============================================================

CREATE TABLE IF NOT EXISTS `ai_agent_checkpoints` (
  `thread_id` varchar(64) NOT NULL COMMENT '会话线程 ID（通常为 session_id）',
  `checkpoint_ns` varchar(255) NOT NULL DEFAULT '' COMMENT '图命名空间（子图为空）',
  `checkpoint_id` varchar(36) NOT NULL COMMENT '检查点 ID（uuid6，字符串单调）',
  `parent_checkpoint_id` varchar(36) DEFAULT NULL COMMENT '父检查点',
  `checkpoint_type` varchar(16) NOT NULL DEFAULT 'msgpack' COMMENT '序列化类型',
  `checkpoint` longblob NOT NULL COMMENT '检查点数据',
  `metadata_type` varchar(16) NOT NULL DEFAULT 'msgpack' COMMENT '元数据序列化类型',
  `metadata` longblob NOT NULL COMMENT '检查点元数据',
  `step` int DEFAULT 0 COMMENT '图步数',
  `source` varchar(16) DEFAULT '' COMMENT '来源：input/loop/update',
  `create_time` datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (`thread_id`, `checkpoint_ns`, `checkpoint_id`),
  KEY `idx_ckpt_time` (`create_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Agent 检查点';

CREATE TABLE IF NOT EXISTS `ai_agent_checkpoint_writes` (
  `thread_id` varchar(64) NOT NULL,
  `checkpoint_ns` varchar(255) NOT NULL DEFAULT '',
  `checkpoint_id` varchar(36) NOT NULL,
  `task_id` varchar(36) NOT NULL COMMENT '节点任务 ID',
  `idx` int NOT NULL COMMENT '写入序号（负值为 错误/调度/中断 等特殊通道）',
  `channel` varchar(255) NOT NULL COMMENT '写入通道名',
  `type` varchar(16) NOT NULL DEFAULT 'msgpack' COMMENT '序列化类型',
  `value` longblob NOT NULL,
  `task_path` varchar(255) NOT NULL DEFAULT '' COMMENT '任务路径（排序依据）',
  `create_time` datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (`thread_id`, `checkpoint_ns`, `checkpoint_id`, `task_id`, `idx`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Agent 检查点写入缓冲';

CREATE TABLE IF NOT EXISTS `ai_agent_session_memory` (
  `session_id` varchar(64) NOT NULL COMMENT '会话 ID',
  `user_id` varchar(50) NOT NULL DEFAULT 'default' COMMENT '用户 ID（取自 JWT）',
  `turn_count` int NOT NULL DEFAULT 0 COMMENT '累计轮次',
  `summary_text` varchar(2000) NOT NULL DEFAULT '' COMMENT '上一版摘要正文',
  `devices` json DEFAULT NULL COMMENT '设备记忆 [{code,name,status,health,turn}]',
  `anomalies` json DEFAULT NULL COMMENT '异常记忆 [{device,kind,detail,turn}]',
  `work_orders` json DEFAULT NULL COMMENT '工单记忆 [{code,device,status,turn}]',
  `conclusions` json DEFAULT NULL COMMENT '结论记忆 [{turn,intent,text}]',
  `last_intent` varchar(32) DEFAULT NULL COMMENT '上轮意图',
  `last_agents` varchar(255) DEFAULT NULL COMMENT '上轮参与的写智能体',
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `expire_time` datetime DEFAULT NULL COMMENT '过期时间（默认 7 天）',
  PRIMARY KEY (`session_id`),
  KEY `idx_mem_expire` (`expire_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Agent 会话语义记忆';

CREATE TABLE IF NOT EXISTS `ai_drawings` (
  `id` varchar(64) NOT NULL COMMENT '图纸记录 ID',
  `drawing_no` varchar(64) NOT NULL COMMENT '图号',
  `version` varchar(32) NOT NULL DEFAULT 'A' COMMENT '版本',
  `title` varchar(255) NOT NULL DEFAULT '' COMMENT '图纸名称',
  `product_model` varchar(64) DEFAULT NULL COMMENT '产品型号',
  `part_no` varchar(64) DEFAULT NULL COMMENT '零件号',
  `file_name` varchar(255) DEFAULT '' COMMENT '原始文件名',
  `storage_path` varchar(512) DEFAULT '' COMMENT '原文存储路径',
  `fields` json DEFAULT NULL COMMENT '结构化字段（材质/公差/关键尺寸等）',
  `extract_state` varchar(16) NOT NULL DEFAULT 'pending' COMMENT '字段抽取状态 pending/ready/failed',
  `uploaded_by` varchar(50) DEFAULT 'default',
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_drawing_ver` (`drawing_no`, `version`),
  KEY `idx_drawing_model` (`product_model`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='图纸知识库';

CREATE TABLE IF NOT EXISTS `ai_kb_images` (
  `id` varchar(64) NOT NULL COMMENT '图片 ID',
  `doc_id` varchar(36) NOT NULL DEFAULT '' COMMENT '所属文档 ID',
  `doc_title` varchar(255) NOT NULL DEFAULT '' COMMENT '所属文档标题',
  `category` varchar(64) NOT NULL DEFAULT '' COMMENT '知识分类',
  `page` int DEFAULT NULL COMMENT '页码',
  `image_index` int NOT NULL DEFAULT 0 COMMENT '页内序号',
  `storage_path` varchar(512) NOT NULL DEFAULT '' COMMENT '图片文件路径',
  `caption` text COMMENT '图注（所在页正文摘要）',
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_img_doc` (`doc_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='手册图片索引';
