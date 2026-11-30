-- ========================================
-- V19: 质量管理演示数据（质检记录 + SN 追溯链路）
-- 日期: 2026-11-15
-- 说明: 质量页面「卡片列表 + 追溯时间线」的样本数据。
--
--   1. qms_quality_record  —— 每条 SN 一条检验记录（IPQC/FQC/OQC），
--      check_result 使用前端识别的 PASSED/FAILED/REWORK/PENDING；
--      check_type 使用 IPQC/FQC/OQC（init.sql 里的「巡检/首检」旧种子
--      在下方「3. 存量数据归一化」中被一并修正）。
--   2. qms_traceability   —— 每个 SN 一条完整工序链路，字段口径与
--      报工写链路的 TraceabilityWriterMapper 一致：
--      process_step = proc_step.step_name，param_snapshot 为报工快照 JSON，
--      quality_result 在失败工序及之后为 FAILED。
--
-- 数据对齐:
--   工单 1/3/4/6/7/8 与 init.sql 种子一致（产品、工位、工艺模板）；
--   物料批次取自 V16 的 inventory.batch_no；设备编码取自 dash_device_status；
--   操作员取 sys_user（3=lisi 生产员工，4=wangwu 质检员）；
--   时间落在近 7 天 08:00~16:00，与 V17 报工数据的班次一致。
--
-- 幂等: 所有 SN 定义在临时表 tmp_demo_sn 中，按 SN 先删后插，
--       可安全重复执行，不影响手工创建的其他记录。
-- 用法: mysql -u root -p --default-character-set=utf8mb4 mes_db < V19__demo_quality_trace_data.sql
-- ========================================

USE mes_db;
SET NAMES utf8mb4;

-- -----------------------------------------------------
-- 0. 演示 SN 清单（唯一数据源）
--    stop_seq: 该 SN 实际完成的工序数（不合格即停在失败工序，返工则继续走完）
--    fail_seq: 首次不合格的工序序号，NULL 表示全链路合格
-- -----------------------------------------------------
DROP TEMPORARY TABLE IF EXISTS tmp_demo_sn;
CREATE TEMPORARY TABLE tmp_demo_sn (
    work_order_id BIGINT       NOT NULL,
    sn            VARCHAR(100) NOT NULL,
    sn_idx        INT          NOT NULL,
    day_offset    INT          NOT NULL,
    stop_seq      INT          NOT NULL,
    fail_seq      INT          DEFAULT NULL,
    check_type    VARCHAR(20)  NOT NULL,
    check_result  VARCHAR(20)  NOT NULL,
    defect_type   VARCHAR(50)  DEFAULT NULL,
    defect_desc   VARCHAR(500) DEFAULT NULL,
    remark        VARCHAR(500) DEFAULT NULL,
    PRIMARY KEY (sn)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_demo_sn
    (work_order_id, sn, sn_idx, day_offset, stop_seq, fail_seq,
     check_type, check_result, defect_type, defect_desc, remark)
VALUES
-- WO-20260405001 智能手机外壳（CNC精密加工工艺，4 道工序）
(1, 'SN0010010101', 0, 0, 4, NULL, 'IPQC', 'PASSED', NULL, NULL, '常规抽检'),
(1, 'SN0010010102', 1, 0, 4, NULL, 'FQC',  'PASSED', NULL, NULL, '常规抽检'),
(1, 'SN0010010103', 2, 0, 4, 4,    'FQC',  'FAILED', '外观缺陷', '表面划痕长度 12mm，超出 AQL 判定标准', '已隔离待返工'),
-- WO-20260405003 平板电脑外壳（CNC精密加工工艺，已完工）
(3, 'SN0030010001', 0, 2, 4, NULL, 'FQC', 'PASSED', NULL, NULL, '完工检验'),
(3, 'SN0030010002', 1, 2, 4, NULL, 'OQC', 'PASSED', NULL, NULL, '出货检验'),
(3, 'SN0030010003', 2, 2, 4, NULL, 'OQC', 'PASSED', NULL, NULL, '出货检验'),
-- WO-20260405004 蓝牙耳机外壳（组装工艺标准，4 道工序）
(4, 'SN0040010101', 0, 1, 4, NULL, 'IPQC', 'PASSED', NULL, NULL, '首件确认合格'),
(4, 'SN0040010102', 1, 1, 2, 2,    'IPQC', 'FAILED', '尺寸超差', '装配间隙 0.35mm，超出上限 0.20mm', '转入返修区'),
(4, 'SN0040010103', 2, 1, 4, NULL, 'FQC',  'PASSED', NULL, NULL, '常规抽检'),
-- WO-20260405006 智能音箱外壳（组装工艺标准，已完工）
(6, 'SN0060010001', 0, 3, 4, NULL, 'OQC', 'PASSED', NULL, NULL, '出货检验'),
(6, 'SN0060010002', 1, 3, 4, NULL, 'OQC', 'PASSED', NULL, NULL, '出货检验'),
-- WO-20260405007 无线充电器（CNC精密加工工艺）
(7, 'SN0070011001', 0, 0, 4, NULL, 'IPQC', 'PASSED', NULL, NULL, '常规抽检'),
(7, 'SN0070011002', 1, 0, 4, 3,    'IPQC', 'REWORK', '尺寸超差', '外壳平面度 0.12mm 超差，返修后复检合格', '返工完成，待复检放行'),
-- WO-20260405008 VR头盔外壳（CNC标准工艺，3 道工序，待质检）
(8, 'SN0080010001', 0, 0, 3, NULL, 'FQC', 'PENDING', NULL, NULL, '等待 FQC 检验'),
(8, 'SN0080010002', 1, 0, 3, 3,    'FQC', 'FAILED', '外观缺陷', '去毛刺不彻底，边缘毛刺高度 0.08mm', '已隔离');

-- -----------------------------------------------------
-- 1. 工序链路定义（工单 -> 工序 -> 物料批次 / 设备 / 操作员 / 工艺参数）
--    device_code 关联 dash_device_status，避免硬编码自增设备ID
-- -----------------------------------------------------
DROP TEMPORARY TABLE IF EXISTS tmp_demo_step;
CREATE TEMPORARY TABLE tmp_demo_step (
    work_order_id    BIGINT       NOT NULL,
    seq              INT          NOT NULL,
    step_name        VARCHAR(100) NOT NULL,
    material_batch_no VARCHAR(50) DEFAULT NULL,
    device_code      VARCHAR(20)  NOT NULL,
    operator_id      BIGINT       NOT NULL,
    param_json       VARCHAR(300) NOT NULL,
    PRIMARY KEY (work_order_id, seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_demo_step
    (work_order_id, seq, step_name, material_batch_no, device_code, operator_id, param_json)
VALUES
-- WO1 智能手机外壳（工艺模板 1）
(1, 1, 'CNC粗加工', 'B20260901', 'DEV-001', 3, ',"spindleSpeed":9800,"feedRate":1200,"cutDepth":0.8'),
(1, 2, 'CNC精加工', 'B20261001', 'DEV-001', 3, ',"spindleSpeed":14000,"feedRate":800,"cutDepth":0.15'),
(1, 3, '表面处理',   'B20261002', 'DEV-009', 3, ',"bathTemp":62.5,"phValue":1.9,"durationMin":120'),
(1, 4, '成品检验',   NULL,        'DEV-007', 4, ',"checkItems":["外观","尺寸"],"sampleQty":5'),
-- WO3 平板电脑外壳（工艺模板 1）
(3, 1, 'CNC粗加工', 'B20260901', 'DEV-003', 3, ',"spindleSpeed":10200,"feedRate":1100,"cutDepth":0.9'),
(3, 2, 'CNC精加工', 'B20261001', 'DEV-003', 3, ',"spindleSpeed":13500,"feedRate":760,"cutDepth":0.12'),
(3, 3, '表面处理',   'B20261002', 'DEV-009', 3, ',"bathTemp":61.0,"phValue":1.8,"durationMin":110'),
(3, 4, '成品检验',   NULL,        'DEV-007', 4, ',"checkItems":["外观","尺寸","平面度"],"sampleQty":8'),
-- WO4 蓝牙耳机外壳（工艺模板 3）
(4, 1, '预组装',   'B20261005', 'DEV-005', 3, ',"assemblyPressure":48,"torque":2.0'),
(4, 2, '整机装配', 'B20261008', 'DEV-005', 3, ',"assemblyPressure":52,"torque":2.2,"gapLimitMm":0.2'),
(4, 3, '功能测试', NULL,        'DEV-007', 4, ',"testItems":["蓝牙配对","充电","按键"],"passCount":3'),
(4, 4, '包装入库', NULL,        'DEV-012', 3, ',"packingType":"吸塑+彩盒","cartonQty":200'),
-- WO6 智能音箱外壳（工艺模板 3）
(6, 1, '预组装',   'B20261008', 'DEV-006', 3, ',"assemblyPressure":45,"torque":1.8'),
(6, 2, '整机装配', 'B20260820', 'DEV-006', 3, ',"assemblyPressure":50,"torque":2.0'),
(6, 3, '功能测试', NULL,        'DEV-007', 4, ',"testItems":["音频","蓝牙","电源"],"passCount":3'),
(6, 4, '包装入库', NULL,        'DEV-012', 3, ',"packingType":"彩盒","cartonQty":120'),
-- WO7 无线充电器（工艺模板 1）
(7, 1, 'CNC粗加工', 'B20260801', 'DEV-002', 3, ',"spindleSpeed":9000,"feedRate":1300,"cutDepth":0.6'),
(7, 2, 'CNC精加工', 'B20260905', 'DEV-002', 3, ',"spindleSpeed":12800,"feedRate":900,"cutDepth":0.1'),
(7, 3, '表面处理',   'B20260905', 'DEV-009', 3, ',"bathTemp":60.0,"phValue":1.9,"durationMin":90'),
(7, 4, '成品检验',   NULL,        'DEV-007', 4, ',"checkItems":["外观","磁吸力","尺寸"],"sampleQty":10'),
-- WO8 VR头盔外壳（工艺模板 2）
(8, 1, '下料',    'B20260901', 'DEV-003', 3, ',"cutLengthMm":1200,"cutQty":40'),
(8, 2, 'CNC加工', 'B20261001', 'DEV-003', 3, ',"spindleSpeed":11000,"feedRate":1000,"cutDepth":0.4'),
(8, 3, '去毛刺',  NULL,        'DEV-003', 3, ',"burrLimitMm":0.05,"polishMin":8');

-- -----------------------------------------------------
-- 2.1 清理旧演示数据（按 SN 精确删除，可重复执行）
-- -----------------------------------------------------
DELETE FROM qms_traceability WHERE sn IN (SELECT sn FROM tmp_demo_sn);
DELETE FROM qms_quality_record WHERE sn IN (SELECT sn FROM tmp_demo_sn);

-- -----------------------------------------------------
-- 2.2 追溯链路：每个 SN x 已完成工序 各一行
--     时间：08:00 起，每个 SN 错开 35 分钟，每道工序间隔 80 分钟
-- -----------------------------------------------------
INSERT INTO qms_traceability
    (sn, work_order_id, process_step, material_batch_no, equipment_id, operator_id,
     param_snapshot, quality_result, create_time, deleted)
SELECT x.sn,
       x.work_order_id,
       x.step_name,
       x.material_batch_no,
       (SELECT d.id FROM dash_device_status d WHERE d.device_code = x.device_code),
       x.operator_id,
       CONCAT('{"step":"', x.step_name,
              '","materialBatchNo":"', COALESCE(x.material_batch_no, ''),
              '","quantity":1', x.param_json,
              ',"equipmentCode":"', x.device_code,
              '","reportTime":"', DATE_FORMAT(x.step_time, '%Y-%m-%d %H:%i:%s'), '"}'),
       -- 返工：仅失败工序本身不合格，返修后后续工序合格
       -- 报废/拦截：失败工序及之后链路均不合格
       CASE
           WHEN x.fail_seq IS NULL OR x.seq < x.fail_seq THEN 'PASSED'
           WHEN x.check_result = 'REWORK' AND x.seq > x.fail_seq THEN 'PASSED'
           ELSE 'FAILED'
       END,
       x.step_time,
       0
FROM (
    SELECT s.sn,
           s.work_order_id,
           s.fail_seq,
           s.check_result,
           st.seq,
           st.step_name,
           st.material_batch_no,
           st.device_code,
           st.operator_id,
           st.param_json,
           TIMESTAMP(
               DATE_SUB(CURDATE(), INTERVAL s.day_offset DAY),
               SEC_TO_TIME((480 + s.sn_idx * 35 + st.seq * 80) * 60)
           ) AS step_time
    FROM tmp_demo_sn s
    JOIN tmp_demo_step st
      ON st.work_order_id = s.work_order_id
     AND st.seq <= s.stop_seq
) x;

-- -----------------------------------------------------
-- 2.3 质检记录：每个 SN 一条，检验时间取末道工序后 45 分钟
-- -----------------------------------------------------
-- create_time 与 check_time 对齐，避免列表按 create_time 倒序时全挤在同一时刻
INSERT INTO qms_quality_record
    (work_order_id, work_order_no, sn, device_id, workstation_id, operator_id,
     check_type, check_result, defect_type, defect_desc, check_time, remark,
     create_time, update_time, deleted, version)
SELECT x.work_order_id,
       x.order_no,
       x.sn,
       x.device_id,
       x.workstation_id,
       4,
       x.check_type,
       x.check_result,
       x.defect_type,
       x.defect_desc,
       x.check_time,
       x.remark,
       x.check_time,
       x.check_time,
       0,
       0
FROM (
    SELECT s.work_order_id,
           o.order_no,
           o.workstation_id,
           s.sn,
           (SELECT t.equipment_id
              FROM qms_traceability t
             WHERE t.sn = s.sn AND t.deleted = 0
             ORDER BY t.create_time DESC
             LIMIT 1) AS device_id,
           s.check_type,
           s.check_result,
           s.defect_type,
           s.defect_desc,
           s.remark,
           TIMESTAMP(
               DATE_SUB(CURDATE(), INTERVAL s.day_offset DAY),
               SEC_TO_TIME((480 + s.sn_idx * 35 + s.stop_seq * 80 + 45) * 60)
           ) AS check_time
    FROM tmp_demo_sn s
    JOIN wo_work_order o ON o.id = s.work_order_id
) x;

-- -----------------------------------------------------
-- 3. 存量数据归一化（init.sql 的旧种子）
--    - check_type: 巡检/首检 -> IPQC
--    - check_result: PASS/FAIL -> PASSED/FAILED
--    - work_order_no 为空时按 work_order_id 回填
-- -----------------------------------------------------
UPDATE qms_quality_record
   SET check_type = 'IPQC'
 WHERE check_type IN ('巡检', '首检');

UPDATE qms_quality_record
   SET check_result = CASE check_result
                          WHEN 'PASS' THEN 'PASSED'
                          WHEN 'FAIL' THEN 'FAILED'
                          ELSE check_result
                      END
 WHERE check_result IN ('PASS', 'FAIL');

UPDATE qms_quality_record r
  JOIN wo_work_order o ON o.id = r.work_order_id
   SET r.work_order_no = o.order_no
 WHERE r.work_order_no IS NULL;

-- -----------------------------------------------------
-- 4. 结果核对
-- -----------------------------------------------------
-- 临时表在同一语句中被多次引用会触发 MySQL 1137，故先落到普通变量
SELECT COUNT(*) INTO @demo_sn_cnt FROM tmp_demo_sn;
SELECT COUNT(*) INTO @demo_trace_cnt FROM qms_traceability
 WHERE sn IN (SELECT sn FROM tmp_demo_sn);
SELECT COUNT(*) INTO @demo_qc_cnt FROM qms_quality_record
 WHERE sn IN (SELECT sn FROM tmp_demo_sn);
SELECT COUNT(*) INTO @demo_fail_cnt FROM qms_traceability
 WHERE sn IN (SELECT sn FROM tmp_demo_sn) AND quality_result = 'FAILED';

SELECT '演示SN数' AS item, @demo_sn_cnt AS cnt
UNION ALL SELECT '追溯节点数', @demo_trace_cnt
UNION ALL SELECT '质检记录数', @demo_qc_cnt
UNION ALL SELECT '失败节点数', @demo_fail_cnt;

DROP TEMPORARY TABLE IF EXISTS tmp_demo_sn;
DROP TEMPORARY TABLE IF EXISTS tmp_demo_step;
