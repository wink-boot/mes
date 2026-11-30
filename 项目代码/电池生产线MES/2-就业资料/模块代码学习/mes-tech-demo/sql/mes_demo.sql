-- ========================================
-- MES技术亮点演示项目 - 完整数据库脚本
-- ========================================

-- 创建数据库
CREATE DATABASE IF NOT EXISTS 2025_mes DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;

USE 2025_mes;

-- ========================================
-- 模块1：批次追溯图算法
-- ========================================

-- 批次关系表
DROP TABLE IF EXISTS `batch_trace_relation`;
CREATE TABLE `batch_trace_relation`
(
    `id`           BIGINT(20)  NOT NULL AUTO_INCREMENT COMMENT '主键',
    `parent_batch` VARCHAR(50) NOT NULL COMMENT '父批次(原料)',
    `child_batch`  VARCHAR(50) NOT NULL COMMENT '子批次(产出)',
    `operation_no` VARCHAR(20) NOT NULL COMMENT '工序编号',
    `qty`          DECIMAL(10, 2)       DEFAULT NULL COMMENT '使用数量',
    `create_time`  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`),
    KEY `idx_parent` (`parent_batch`),
    KEY `idx_child` (`child_batch`),
    KEY `idx_operation` (`operation_no`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='批次追溯关系表';

-- 批次信息表
DROP TABLE IF EXISTS `batch_info`;
CREATE TABLE `batch_info`
(
    `id`             BIGINT(20)  NOT NULL AUTO_INCREMENT COMMENT '主键',
    `batch_no`       VARCHAR(50) NOT NULL COMMENT '批次号',
    `operation_no`   VARCHAR(20) NOT NULL COMMENT '工序编号',
    `operation_name` VARCHAR(50)          DEFAULT NULL COMMENT '工序名称',
    `material_code`  VARCHAR(50)          DEFAULT NULL COMMENT '物料编码',
    `material_name`  VARCHAR(100)         DEFAULT NULL COMMENT '物料名称',
    `qty`            INT(11)              DEFAULT NULL COMMENT '数量',
    `create_time`    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_batch` (`batch_no`),
    KEY `idx_operation` (`operation_no`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='批次信息表';

-- ========================================
-- 模块2：设备数据采集容错机制
-- ========================================

-- 设备测试记录表
DROP TABLE IF EXISTS `device_test_record`;
CREATE TABLE `device_test_record`
(
    `id`            BIGINT(20)  NOT NULL AUTO_INCREMENT COMMENT '主键',
    `serial_no`     VARCHAR(50) NOT NULL COMMENT '产品序列号',
    `device_no`     VARCHAR(50)          DEFAULT NULL COMMENT '设备编号',
    `voltage`       DECIMAL(10, 3)       DEFAULT NULL COMMENT '电压(V)',
    `resistance`    DECIMAL(10, 3)       DEFAULT NULL COMMENT '内阻(mΩ)',
    `capacity`      DECIMAL(10, 3)       DEFAULT NULL COMMENT '容量(mAh)',
    `grade`         VARCHAR(20)          DEFAULT NULL COMMENT '档位：A品/B品/不良',
    `retry_times`   INT(11)              DEFAULT 0 COMMENT '重试次数',
    `test_duration` INT(11)              DEFAULT NULL COMMENT '测试耗时(ms)',
    `status`        VARCHAR(20)          DEFAULT 'SUCCESS' COMMENT '状态：SUCCESS/FAIL',
    `remark`        VARCHAR(500)         DEFAULT NULL COMMENT '备注',
    `create_time`   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`),
    KEY `idx_serial` (`serial_no`),
    KEY `idx_device` (`device_no`),
    KEY `idx_time` (`create_time`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='设备测试记录表';

-- 设备配置表
DROP TABLE IF EXISTS `device_config`;
CREATE TABLE `device_config`
(
    `id`              BIGINT(20)  NOT NULL AUTO_INCREMENT COMMENT '主键',
    `device_no`       VARCHAR(50) NOT NULL COMMENT '设备编号',
    `port_name`       VARCHAR(20)          DEFAULT NULL COMMENT '串口号',
    `baudrate`        INT(11)              DEFAULT 115200 COMMENT '波特率',
    `max_retry_times` INT(11)              DEFAULT 5 COMMENT '最大重试次数',
    `read_delay_time` DECIMAL(5, 2)        DEFAULT 0.8 COMMENT '初始延时(秒)',
    `retry_increment` DECIMAL(5, 2)        DEFAULT 0.4 COMMENT '重试递增(秒)',
    `enable_crc`      TINYINT(1)           DEFAULT 1 COMMENT '是否启用CRC校验',
    `create_time`     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time`     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_device` (`device_no`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='设备配置表';

-- ========================================
-- 模块3：立库WMS状态机对接
-- ========================================

-- 入库状态记录表
DROP TABLE IF EXISTS `wms_inbound_state`;
CREATE TABLE `wms_inbound_state`
(
    `id`             BIGINT(20)  NOT NULL AUTO_INCREMENT COMMENT '主键',
    `pallet_no`      VARCHAR(50) NOT NULL COMMENT '托盘号',
    `current_state`  VARCHAR(30) NOT NULL COMMENT '当前状态',
    `previous_state` VARCHAR(30)          DEFAULT NULL COMMENT '前一状态',
    `material_code`  VARCHAR(50)          DEFAULT NULL COMMENT '物料编码',
    `material_name`  VARCHAR(100)         DEFAULT NULL COMMENT '物料名称',
    `qty`            DECIMAL(10, 2)       DEFAULT NULL COMMENT '数量',
    `location`       VARCHAR(50)          DEFAULT NULL COMMENT '库位',
    `remark`         VARCHAR(500)         DEFAULT NULL COMMENT '备注',
    `create_time`    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time`    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_pallet` (`pallet_no`),
    KEY `idx_state` (`current_state`),
    KEY `idx_time` (`create_time`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='入库状态记录表';

-- 状态历史表
DROP TABLE IF EXISTS `wms_state_history`;
CREATE TABLE `wms_state_history`
(
    `id`          BIGINT(20)  NOT NULL AUTO_INCREMENT COMMENT '主键',
    `pallet_no`   VARCHAR(50) NOT NULL COMMENT '托盘号',
    `from_state`  VARCHAR(30)          DEFAULT NULL COMMENT '起始状态',
    `to_state`    VARCHAR(30) NOT NULL COMMENT '目标状态',
    `remark`      VARCHAR(500)         DEFAULT NULL COMMENT '备注',
    `create_time` DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`),
    KEY `idx_pallet` (`pallet_no`),
    KEY `idx_time` (`create_time`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='状态历史表';

-- ========================================
-- 模块4：卷料先进先出加权算法
-- ========================================

-- 卷料库存表
DROP TABLE IF EXISTS `coil_inventory`;
CREATE TABLE `coil_inventory`
(
    `id`            BIGINT(20)     NOT NULL AUTO_INCREMENT COMMENT '主键',
    `coil_no`       VARCHAR(50)    NOT NULL COMMENT '卷料编号',
    `material_type` VARCHAR(50)    NOT NULL COMMENT '物料型号',
    `material_name` VARCHAR(100)            DEFAULT NULL COMMENT '物料名称',
    `length`        DECIMAL(10, 2) NOT NULL COMMENT '长度(米)',
    `inbound_date`  DATE           NOT NULL COMMENT '入库日期',
    `status`        VARCHAR(20)             DEFAULT '正常' COMMENT '状态：正常/冻结/解冻/MK',
    `location`      VARCHAR(50)             DEFAULT NULL COMMENT '库位',
    `freeze_reason` VARCHAR(200)            DEFAULT NULL COMMENT '冻结原因',
    `create_time`   DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time`   DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_coil` (`coil_no`),
    KEY `idx_type` (`material_type`),
    KEY `idx_status` (`status`),
    KEY `idx_inbound` (`inbound_date`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='卷料库存表';

-- 卷料推荐记录表
DROP TABLE IF EXISTS `coil_recommend_log`;
CREATE TABLE `coil_recommend_log`
(
    `id`               BIGINT(20)     NOT NULL AUTO_INCREMENT COMMENT '主键',
    `material_type`    VARCHAR(50)    NOT NULL COMMENT '物料型号',
    `required_length`  DECIMAL(10, 2) NOT NULL COMMENT '需求长度',
    `machine_location` VARCHAR(50)             DEFAULT NULL COMMENT '机台位置',
    `recommended_coil` VARCHAR(50)    NOT NULL COMMENT '推荐卷料',
    `total_score`      DECIMAL(10, 2) NOT NULL COMMENT '总分',
    `time_score`       DECIMAL(10, 2)          DEFAULT NULL COMMENT '时间因子分数',
    `length_score`     DECIMAL(10, 2)          DEFAULT NULL COMMENT '长度因子分数',
    `status_score`     DECIMAL(10, 2)          DEFAULT NULL COMMENT '状态因子分数',
    `location_score`   DECIMAL(10, 2)          DEFAULT NULL COMMENT '位置因子分数',
    `is_selected`      TINYINT(1)              DEFAULT 0 COMMENT '是否被选中',
    `create_time`      DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`),
    KEY `idx_type` (`material_type`),
    KEY `idx_coil` (`recommended_coil`),
    KEY `idx_time` (`create_time`)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4 COMMENT ='卷料推荐记录表';

-- ========================================
-- 插入测试数据
-- ========================================

-- 批次追溯测试数据
INSERT INTO `batch_info` (`batch_no`, `operation_no`, `operation_name`, `material_code`, `material_name`, `qty`)
VALUES ('A001', 'QZ-0010', '配料', 'M001', '正极粉料NCM811', 1000),
       ('A002', 'QZ-0010', '配料', 'M002', '负极粉料石墨', 800),
       ('B001', 'QZ-0015', '浆料', 'M011', '正极浆料', 950),
       ('B002', 'QZ-0015', '浆料', 'M012', '负极浆料', 750),
       ('C001', 'QZ-0020', '涂布极片', 'M021', '正极片', 900),
       ('C002', 'QZ-0020', '涂布极片', 'M021', '正极片', 850),
       ('C003', 'QZ-0020', '涂布极片', 'M022', '负极片', 700),
       ('D001', 'QZ-0030', '模切卷料', 'M031', '正极卷料', 850),
       ('D002', 'QZ-0030', '模切卷料', 'M031', '正极卷料', 800),
       ('D003', 'QZ-0030', '模切卷料', 'M032', '负极卷料', 650),
       ('J001', 'QZ-0050', '卷绕卷芯', 'M051', '18650卷芯', 800),
       ('J002', 'QZ-0050', '卷绕卷芯', 'M051', '18650卷芯', 750),
       ('K001', 'QZ-0060', '装配电芯', 'M061', '18650电芯', 750),
       ('K002', 'QZ-0060', '装配电芯', 'M061', '18650电芯', 700);

INSERT INTO `batch_trace_relation` (`parent_batch`, `child_batch`, `operation_no`, `qty`)
VALUES ('A001', 'B001', 'QZ-0015', 950),
       ('A002', 'B002', 'QZ-0015', 750),
       ('B001', 'C001', 'QZ-0020', 900),
       ('B001', 'C002', 'QZ-0020', 50),
       ('B002', 'C003', 'QZ-0020', 700),
       ('C001', 'D001', 'QZ-0030', 850),
       ('C002', 'D002', 'QZ-0030', 800),
       ('C003', 'D003', 'QZ-0030', 650),
       ('D001', 'J001', 'QZ-0050', 800),
       ('D002', 'J002', 'QZ-0050', 750),
       ('D003', 'J001', 'QZ-0050', 800),
       ('D003', 'J002', 'QZ-0050', 750),
       ('J001', 'K001', 'QZ-0060', 750),
       ('J002', 'K002', 'QZ-0060', 700);

-- 设备配置测试数据
INSERT INTO `device_config` (`device_no`, `port_name`, `baudrate`, `max_retry_times`, `read_delay_time`,
                             `retry_increment`, `enable_crc`)
VALUES ('PACK-TEST-01', 'COM3', 115200, 5, 0.8, 0.4, 1),
       ('PACK-TEST-02', 'COM4', 115200, 5, 0.8, 0.4, 1),
       ('PACK-TEST-03', 'VIRTUAL', 115200, 3, 0.5, 0.3, 0);

-- 设备测试记录测试数据（近期数据）
INSERT INTO `device_test_record` (`serial_no`, `device_no`, `voltage`, `resistance`, `capacity`, `grade`, `retry_times`,
                                  `test_duration`, `status`)
VALUES ('SN202401010001', 'PACK-TEST-01', 3.65, 45.2, 2850, 'A品', 0, 5200, 'SUCCESS'),
       ('SN202401010002', 'PACK-TEST-01', 3.68, 42.8, 2920, 'A品', 1, 6800, 'SUCCESS'),
       ('SN202401010003', 'PACK-TEST-02', 3.55, 65.5, 2680, 'B品', 0, 5500, 'SUCCESS'),
       ('SN202401010004', 'PACK-TEST-01', 3.72, 38.9, 2980, 'A品', 2, 8200, 'SUCCESS'),
       ('SN202401010005', 'PACK-TEST-02', 2.85, 125.3, 1850, '不良', 5, 12000, 'FAIL');

-- 卷料库存测试数据（200卷）
INSERT INTO `coil_inventory` (`coil_no`, `material_type`, `material_name`, `length`, `inbound_date`, `status`,
                              `location`)
VALUES ('C20240101001', '正极片', '正极片NCM811-85μm', 1200.5, '2024-01-01', '正常', 'A-1-1-01'),
       ('C20240101002', '正极片', '正极片NCM811-85μm', 980.2, '2024-01-02', '正常', 'A-1-1-02'),
       ('C20240103001', '正极片', '正极片NCM811-85μm', 1500.8, '2024-01-03', '正常', 'A-1-2-01'),
       ('C20240105001', '正极片', '正极片NCM811-85μm', 850.3, '2024-01-05', '解冻', 'A-1-2-02'),
       ('C20240108001', '正极片', '正极片NCM811-85μm', 1100.0, '2024-01-08', '正常', 'A-2-1-01'),
       ('C20240110001', '正极片', '正极片NCM811-85μm', 750.5, '2024-01-10', '冻结', 'A-2-1-02'),
       ('C20240112001', '负极片', '负极片石墨-75μm', 920.8, '2024-01-12', '正常', 'B-1-1-01'),
       ('C20240115001', '负极片', '负极片石墨-75μm', 1350.2, '2024-01-15', '正常', 'B-1-1-02'),
       ('C20240118001', '正极片', '正极片NCM811-85μm', 1050.0, DATE_SUB(CURDATE(), INTERVAL 15 DAY), 'MK', 'A-3-1-01'),
       ('C20240120001', '正极片', '正极片NCM811-85μm', 990.5, DATE_SUB(CURDATE(), INTERVAL 12 DAY), '正常', 'A-1-3-01'),
       ('C20240122001', '正极片', '正极片NCM811-85μm', 1250.0, DATE_SUB(CURDATE(), INTERVAL 10 DAY), '正常',
        'A-1-3-02'),
       ('C20240125001', '正极片', '正极片NCM811-85μm', 880.5, DATE_SUB(CURDATE(), INTERVAL 8 DAY), '正常', 'A-2-2-01'),
       ('C20240128001', '正极片', '正极片NCM811-85μm', 1420.8, DATE_SUB(CURDATE(), INTERVAL 5 DAY), '正常', 'A-2-2-02'),
       ('C20240130001', '正极片', '正极片NCM811-85μm', 1100.0, DATE_SUB(CURDATE(), INTERVAL 3 DAY), '新入库',
        'A-2-3-01'),
       ('C20240131001', '负极片', '负极片石墨-75μm', 1300.5, DATE_SUB(CURDATE(), INTERVAL 2 DAY), '新入库', 'B-1-2-01');

-- 立库入库状态测试数据
INSERT INTO `wms_inbound_state` (`pallet_no`, `current_state`, `previous_state`, `material_code`, `material_name`,
                                 `qty`, `location`)
VALUES ('P20240101001', 'COMPLETED', 'PUTAWAY', 'M001', '正极粉料NCM811', 1000.00, 'W-A-1-1'),
       ('P20240101002', 'WAIT_IQC', 'SAVING_PALLET', 'M002', '负极粉料石墨', 800.00, NULL),
       ('P20240102001', 'PUTAWAY', 'INBOUNDING', 'M011', '正极浆料', 950.00, 'W-A-2-1'),
       ('P20240102002', 'VALIDATING', 'WAIT_SCAN', 'M012', '负极浆料', 750.00, NULL),
       ('P20240103001', 'COMPLETED', 'PUTAWAY', 'M021', '正极片', 900.00, 'W-B-1-1');

COMMIT;
