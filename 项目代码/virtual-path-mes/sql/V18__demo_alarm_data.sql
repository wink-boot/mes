-- ========================================
-- V18: 报警中心演示数据（与设备状态对齐）
-- 日期: 2026-11-15
-- 说明: 为前端「报警管理中心」提供少量样本告警，设备编码 / 设备名称
--       全部取自 dash_device_status，且开放中的告警只挂在当前状态异常的设备上：
--
--         设备            当前状态      开放告警
--         DEV-011 激光刻蚀机      ALARM        ACTIVE      (INFO)
--         DEV-004 CNC加工中心B2   OFFLINE      ACTIVE      (WARNING)
--         DEV-008 质量检测台B     MAINTENANCE  ACKNOWLEDGED(INFO)
--
--       其余设备当前均为 ONLINE，只保留 RESOLVED 历史告警（发生过故障、
--       现已恢复），与「告警解决后设备恢复正常」的业务语义一致。
--
-- 级别口径:
--       由设备遥测派生的告警（alarm_type = DEVICE_STATUS）按
--       KafkaDeviceDataConsumer.resolveLevel 的规则定级：
--       温度 > 85℃ → CRITICAL，> 70℃ → WARNING，其余 → INFO。
--       DEV-011 当前温度 55.2℃，故其告警为 INFO，消息中的温度与设备表一致。
--       其它告警类型（通讯中断、刀具磨损等）按故障影响自行定级。
--
-- 幂等: 先按 alarm_code 前缀 ALM-DEMO- 删除旧演示数据再插入，
--       不会影响手工创建的告警；DEV-011 的历史遗留活跃告警
--       （服务启动时兜底扫描生成，重启会自动重建）一并清理，避免重复。
-- 用法: mysql -u root -p --default-character-set=utf8mb4 mes_db < V18__demo_alarm_data.sql
-- ========================================

USE mes_db;

-- -----------------------------------------------------
-- 0. 清理旧演示数据（保证可重复执行）
-- -----------------------------------------------------
DELETE FROM dash_alarm_event WHERE alarm_code LIKE 'ALM-DEMO-%';

-- DEV-011 仍处于 ALARM，服务启动时的兜底扫描会重建活跃告警；
-- 清掉 1 天前的旧记录，避免同设备出现两条重复的活跃告警
DELETE FROM dash_alarm_event
 WHERE device_code = 'DEV-011'
   AND status = 'ACTIVE'
   AND occurrence_time < NOW() - INTERVAL 1 DAY;

-- -----------------------------------------------------
-- 1. 开放中的告警：只挂在状态异常的设备上
-- -----------------------------------------------------
INSERT INTO dash_alarm_event
    (id, alarm_code, message, level, alarm_type, device_code, device_name, status,
     occurrence_time, ack_time, ack_user, resolve_time, resolve_user, remarks, create_time, deleted)
VALUES
-- DEV-011：ALARM，温度 55.2℃ → 按规则为 INFO
(9001, 'ALM-DEMO-0001', '激光刻蚀机状态变更为 ALARM，当前腔体温度 55.2℃', 'INFO', 'DEVICE_STATUS', 'DEV-011', '激光刻蚀机', 'ACTIVE',
 NOW() - INTERVAL 8 MINUTE, NULL, NULL, NULL, NULL, NULL, NOW() - INTERVAL 8 MINUTE, 0),

-- DEV-004：OFFLINE，通讯中断
(9002, 'ALM-DEMO-0002', 'CNC加工中心B2 设备离线，与网关心跳中断超过 5 分钟', 'WARNING', 'COMMUNICATION_LOSS', 'DEV-004', 'CNC加工中心B2', 'ACTIVE',
 NOW() - INTERVAL 2 HOUR, NULL, NULL, NULL, NULL, NULL, NOW() - INTERVAL 2 HOUR, 0),

-- DEV-008：MAINTENANCE，维护中已确认、待解决
(9003, 'ALM-DEMO-0003', '质量检测台B 进入维护模式，测量程序已锁定，产线待恢复', 'INFO', 'MAINTENANCE_MODE', 'DEV-008', '质量检测台B', 'ACKNOWLEDGED',
 NOW() - INTERVAL 5 HOUR, NOW() - INTERVAL 4 HOUR - INTERVAL 41 MINUTE, 'lisi', NULL, NULL,
 '已通知计量室到场，预计 4 小时内完成年度标定并恢复', NOW() - INTERVAL 5 HOUR, 0);

-- -----------------------------------------------------
-- 2. 历史告警（RESOLVED）：发生过的故障已处理，设备当前均已恢复 ONLINE
-- -----------------------------------------------------
INSERT INTO dash_alarm_event
    (id, alarm_code, message, level, alarm_type, device_code, device_name, status,
     occurrence_time, ack_time, ack_user, resolve_time, resolve_user, remarks, create_time, deleted)
VALUES
-- DEV-001（ONLINE）CNC加工中心A1 主轴过载
(9004, 'ALM-DEMO-0004', 'CNC加工中心A1 主轴负载 112%，超过额定值 105%，疑似刀具磨损', 'CRITICAL', 'SPINDLE_OVERLOAD', 'DEV-001', 'CNC加工中心A1', 'RESOLVED',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '09:12:00'),
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '09:18:00'), 'admin',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '09:46:00'), 'admin', '更换磨损立铣刀并降低进给，负载回落至 92%',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '09:12:00'), 0),

-- DEV-002（ONLINE）CNC加工中心A2 刀具寿命预警
(9005, 'ALM-DEMO-0005', 'CNC加工中心A2 刀具寿命剩余 8%，建议更换', 'WARNING', 'TOOL_WEAR', 'DEV-002', 'CNC加工中心A2', 'RESOLVED',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 2 DAY), '10:35:00'),
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 2 DAY), '10:41:00'), 'zhangsan',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 2 DAY), '11:20:00'), 'zhangsan', '已更换 T12 立铣刀并复位寿命计数',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 2 DAY), '10:35:00'), 0),

-- DEV-003（ONLINE）CNC加工中心B1 切削液浓度偏低
(9006, 'ALM-DEMO-0006', 'CNC加工中心B1 切削液浓度 4.2%，低于 5%~8% 工艺范围', 'WARNING', 'COOLANT_CONCENTRATION', 'DEV-003', 'CNC加工中心B1', 'RESOLVED',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 3 DAY), '08:55:00'),
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 3 DAY), '09:03:00'), 'wangwu',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 3 DAY), '09:30:00'), 'wangwu', '补加原液并搅拌均匀，浓度恢复 6.5%',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 3 DAY), '08:55:00'), 0),

-- DEV-009（ONLINE）阳极氧化线槽液超温
(9007, 'ALM-DEMO-0007', '阳极氧化线槽液温度 68℃ 高于工艺上限 65℃', 'CRITICAL', 'TEMPERATURE_HIGH', 'DEV-009', '阳极氧化线', 'RESOLVED',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 4 DAY), '11:14:00'),
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 4 DAY), '11:22:00'), 'admin',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 4 DAY), '12:05:00'), 'admin', '循环泵故障导致换热不足，更换泵体后温度恢复正常',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 4 DAY), '11:14:00'), 0),

-- DEV-B001（ONLINE）立式加工中心 01 节拍超时
(9008, 'ALM-DEMO-0008', '立式加工中心 01 周期时间 92s，超出标准 75s 约 22%', 'INFO', 'CYCLE_TIME_EXCEED', 'DEV-B001', '立式加工中心 01', 'RESOLVED',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 5 DAY), '14:02:00'),
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 5 DAY), '14:06:00'), 'lisi',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 5 DAY), '14:30:00'), 'lisi', '程序进给倍率被改为 80%，已恢复 100%',
 TIMESTAMP(DATE_SUB(CURDATE(), INTERVAL 5 DAY), '14:02:00'), 0);
