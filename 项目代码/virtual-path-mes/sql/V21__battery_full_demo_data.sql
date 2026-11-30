-- ============================================
-- V21: 储能锂电池场景「完整演示数据」（30 天 · 全链路）
-- ============================================
-- 目标
--   在 V20 已完成「语义切换」的基础上，把演示库补成一套
--   日期连续、上下游自洽、可用于答辩/演示的完整**储能锂电池** MES 数据。
--
-- 产品线（磷酸铁锂 LFP 储能体系，非三元/车用）
--   电芯：方形铝壳储能电芯 314Ah / 280Ah / 100Ah，长循环 314Ah，软包 60Ah
--   模组：1P52S（52 串 314Ah，166.4V / 52.3kWh）
--   PACK：液冷储能 PACK 1P52S（52.3kWh）
--   系统：储能电池簇 417kWh（1P416S，1500V）
--
-- 覆盖范围（17 道工序 / 5 套工艺模板）
--   模板 1 CELL-FRONT 前段：涂布 → 辊压 → 分切 → 极片检验
--   模板 2 CELL-MID   中段：卷绕 → 入壳焊接 → 电芯烘烤
--   模板 3 CELL-BACK  后段：注液 → 化成 → 分容 → 分选包装
--   模板 4 MOD-ASSY   模组：电芯配组 → 叠装焊接 → 模组测试
--   模板 5 PACK-ASSY  PACK：模组入箱 → BMS 装配 → 气密老化
--
-- 产出数据
--   产线     5 条（前段/中段/后段/模组/PACK，储能 LFP 体系）
--   工位     17 个（与 proc_step 一一对应）
--   设备     25 台（涂布/辊压/分切/卷绕/叠片/注液/化成/分容/焊接/测试/包装）
--   工单     24 张（19 张已完工/在制 + 2 张待检 + 3 张待排产）
--   报工     约 4500 条（近 30 天，08:00~15:50 每 10 分钟一个桶）
--   统计     dash_production_stats 按「日期 + 工单」聚合
--   OEE      dash_oee_data 按「设备 + 小时」聚合
--   质量     约 60 个 SN 的 IPQC/FQC/OQC 记录 + 完整工序追溯链
--   库存     30 天出入库流水（含齐套/缺料两种场景）
--   告警     20 条（活跃/已确认/已解决，与设备状态对齐）
--
-- 口径一致性（与代码保持同一套公式）
--   ProductionStatsAggregationServiceImpl:
--     run_time   = activeBuckets * 10 分钟（上限 1 小时）
--     available  = 1 小时
--     perf       = min(1, idealCycle 30s * total / run_time)
--     quality    = good / total
--     oee        = availability * performance * quality
--   TraceabilityWriterMapper / V19:
--     process_step = proc_step.step_name
--     param_snapshot = 报工快照 JSON
--
-- 幂等
--   1) 主数据：按业务编码 INSERT ... ON DUPLICATE KEY UPDATE
--   2) 工单：固定 id 1~24 + 固定 order_no，先删后插
--   3) 报工/统计/OEE/质检/追溯/告警：按 30 天窗口 + 编码前缀清理后重建
--   4) 可安全重复执行
--
-- 依赖：init.sql + V2~V13 + V16~V20
-- 用法：mysql -u root -p123455 --default-character-set=utf8mb4 mes_db < sql/V21__battery_full_demo_data.sql
-- ============================================

USE mes_db;
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

-- =====================================================
-- 0. 清理（仅清理本脚本负责的窗口与编码段，保留更早的历史）
-- =====================================================
DELETE FROM wo_work_report        WHERE report_time  >= CURDATE() - INTERVAL 29 DAY;
DELETE FROM dash_production_stats WHERE stat_date    >= DATE_FORMAT(CURDATE() - INTERVAL 29 DAY, '%Y-%m-%d');
DELETE FROM dash_oee_data         WHERE date_hour    >= CONCAT(DATE_FORMAT(CURDATE() - INTERVAL 29 DAY, '%Y-%m-%d'), '-');
DELETE FROM qms_quality_record    WHERE check_time   >= CURDATE() - INTERVAL 30 DAY;
DELETE FROM qms_traceability      WHERE create_time  >= CURDATE() - INTERVAL 30 DAY;
DELETE FROM wo_schedule           WHERE planned_start >= CURDATE() - INTERVAL 40 DAY;
DELETE FROM wo_schedule_log       WHERE create_time  >= CURDATE() - INTERVAL 40 DAY;
DELETE FROM dash_alarm_event      WHERE alarm_code LIKE 'ALM-BAT-%';
DELETE FROM inventory_transaction WHERE transaction_no LIKE 'TX-BAT-%';

-- 旧工单（V16/V17 遗留的非 WO-BAT 工单）整表重建前，先清掉挂在它们身上的明细，
-- 否则旧工单 id 被新工单复用时，会出现语义错乱的远古报工
DELETE r FROM wo_work_report r LEFT JOIN wo_work_order o ON o.id = r.work_order_id
    WHERE o.id IS NULL OR o.order_no NOT LIKE 'WO-BAT-%';
DELETE s FROM dash_production_stats s LEFT JOIN wo_work_order o ON o.id = s.work_order_id
    WHERE o.id IS NULL OR o.order_no NOT LIKE 'WO-BAT-%';
DELETE q FROM qms_quality_record q LEFT JOIN wo_work_order o ON o.id = q.work_order_id
    WHERE o.id IS NULL OR o.order_no NOT LIKE 'WO-BAT-%';
DELETE t FROM qms_traceability t LEFT JOIN wo_work_order o ON o.id = t.work_order_id
    WHERE o.id IS NULL OR o.order_no NOT LIKE 'WO-BAT-%';
DELETE FROM wo_work_order;

-- =====================================================
-- 1. 产线（5 条，覆盖电芯三段 + 模组 + PACK）
-- =====================================================
INSERT INTO mes_production_line (line_code, line_name, status) VALUES
('LINE-001', '电芯前段线（极片）',    'NORMAL'),
('LINE-002', '电芯中段线（装配）',    'NORMAL'),
('LINE-003', '电芯后段线（化成分容）', 'NORMAL'),
('LINE-004', '模组装配线',            'NORMAL'),
('LINE-005', 'PACK 总装线',           'NORMAL')
ON DUPLICATE KEY UPDATE line_name = VALUES(line_name), status = VALUES(status), deleted = 0;

-- =====================================================
-- 2. 工位（17 个 = 17 道工序，编码固定 WS-001~WS-017）
--    capacity_per_hour / is_bottleneck 用于排产看板的负载率与瓶颈识别
-- =====================================================
DROP TEMPORARY TABLE IF EXISTS tmp_bat_ws;
CREATE TEMPORARY TABLE tmp_bat_ws (
    ws_code    VARCHAR(50)  NOT NULL PRIMARY KEY,
    ws_name    VARCHAR(100) NOT NULL,
    line_code  VARCHAR(50)  NOT NULL,
    capacity   INT          NOT NULL,
    bottleneck TINYINT      NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_bat_ws (ws_code, ws_name, line_code, capacity, bottleneck) VALUES
('WS-001', '涂布工位',     'LINE-001', 300, 0),
('WS-002', '辊压工位',     'LINE-001', 420, 1),
('WS-003', '分切工位',     'LINE-001', 480, 0),
('WS-004', '极片检验工位', 'LINE-001', 600, 0),
('WS-005', '卷绕工位',     'LINE-002', 240, 1),
('WS-006', '入壳焊接工位', 'LINE-002', 260, 0),
('WS-007', '电芯烘烤工位', 'LINE-002', 180, 1),
('WS-008', '注液工位',     'LINE-003', 220, 0),
('WS-009', '化成工位',     'LINE-003', 160, 1),
('WS-010', '分容工位',     'LINE-003', 200, 0),
('WS-011', '分选包装工位', 'LINE-003', 400, 0),
('WS-012', '电芯配组工位', 'LINE-004', 300, 0),
('WS-013', '叠装焊接工位', 'LINE-004', 180, 1),
('WS-014', '模组测试工位', 'LINE-004', 240, 0),
('WS-015', '模组入箱工位', 'LINE-005', 120, 0),
('WS-016', 'BMS 装配工位', 'LINE-005', 140, 0),
('WS-017', '气密老化工位', 'LINE-005', 60,  1);

-- 先更新已存在的工位（WS-001~WS-004 来自 init.sql / V20），再补齐其余
UPDATE mes_workstation w
  JOIN tmp_bat_ws t ON t.ws_code = w.workstation_code
  JOIN mes_production_line l ON l.line_code = t.line_code
   SET w.workstation_name = t.ws_name,
       w.production_line_id = l.id,
       w.capacity_per_hour = t.capacity,
       w.is_bottleneck = t.bottleneck,
       w.deleted = 0;

INSERT INTO mes_workstation (workstation_code, workstation_name, production_line_id, status, capacity_per_hour, is_bottleneck)
SELECT t.ws_code, t.ws_name, l.id, 'IDLE', t.capacity, t.bottleneck
FROM tmp_bat_ws t
JOIN mes_production_line l ON l.line_code = t.line_code
WHERE NOT EXISTS (
    SELECT 1 FROM mes_workstation w WHERE w.workstation_code = t.ws_code
);

-- 清掉「测试」类产线/工位（UI 试建留下的脏数据，无业务引用）
DELETE FROM mes_workstation   WHERE workstation_code = 'test01';
DELETE FROM mes_production_line WHERE line_code = 'Test01'
  AND NOT EXISTS (SELECT 1 FROM mes_workstation w WHERE w.production_line_id = mes_production_line.id);

-- =====================================================
-- 3. 设备（25 台，全部挂到工位，供 OEE 与设备监控使用）
-- =====================================================
INSERT INTO dash_device_status
    (device_code, device_name, device_type, status, temperature, speed, last_heartbeat)
VALUES
('DEV-001', '涂布机 01',        'COATING',   'ONLINE', 42.5, 100, NOW()),
('DEV-002', '辊压机 01',        'CALENDER',  'ONLINE', 45.2,  86, NOW()),
('DEV-003', '分切机 01',        'SLITTING',  'ONLINE', 38.4, 120, NOW()),
('DEV-004', '卷绕机 01',        'WINDING',   'OFFLINE', 25.0,   0, NOW() - INTERVAL 12 MINUTE),
('DEV-005', '叠片机 01',        'STACKING',  'ONLINE', 36.8,  75, NOW()),
('DEV-006', '注液机 01',        'FILLING',   'ONLINE', 29.6,  45, NOW()),
('DEV-007', '化成柜 01',        'FORMATION', 'ONLINE', 35.0,  30, NOW()),
('DEV-008', '分容柜 01',        'GRADING',   'MAINTENANCE', 28.5, 0, NOW()),
('DEV-009', '激光焊接机 01',  'WELDING',   'ONLINE', 40.1,  55, NOW()),
('DEV-010', '涂布机 02',        'COATING',   'ONLINE', 43.7,  95, NOW()),
('DEV-011', '辊压机 02',        'CALENDER',  'ALARM',  55.2,   0, NOW()),
('DEV-012', '包装线 01',        'PACKING',   'ONLINE', 26.3, 180, NOW()),
('DEV-B001', '叠片机 02',       'STACKING',  'ONLINE', 37.2,  72, NOW()),
('DEV-B002', '叠片机 03',       'STACKING',  'ONLINE', 37.9,  70, NOW()),
('DEV-B003', '注液机 02',       'FILLING',   'ONLINE', 30.2,  44, NOW())
ON DUPLICATE KEY UPDATE
    device_name = VALUES(device_name),
    device_type = VALUES(device_type),
    workstation_id = NULL,
    deleted = 0;

-- 新增设备（模组段 + PACK 段原先没有设备，补齐）
INSERT INTO dash_device_status
    (device_code, device_name, device_type, status, temperature, speed, last_heartbeat)
SELECT * FROM (
    SELECT 'DEV-013' AS c, '模组激光焊接线 01' AS n, 'WELDING'  AS t, 'ONLINE' AS s, 41.5 AS temp, 60 AS spd, NOW() AS hb
    UNION ALL SELECT 'DEV-014', '模组测试台 01',   'TESTING',  'ONLINE', 31.0, 50, NOW()
    UNION ALL SELECT 'DEV-015', 'PACK 总装线 01',  'PACKING',  'ONLINE', 27.4, 40, NOW()
    UNION ALL SELECT 'DEV-016', 'BMS 装配台 01',   'ASSEMBLY', 'ONLINE', 28.8, 45, NOW()
    UNION ALL SELECT 'DEV-017', '气密检测台 01',   'TESTING',  'ONLINE', 30.5, 20, NOW()
    UNION ALL SELECT 'DEV-018', '分选机 01',       'SLITTING', 'ONLINE', 33.1, 150, NOW()
    UNION ALL SELECT 'DEV-019', '极片检验台 01',   'TESTING',  'ONLINE', 26.0, 400, NOW()
    UNION ALL SELECT 'DEV-020', '真空烘烤箱 01',   'OVEN',     'ONLINE', 85.0,  20, NOW()
    UNION ALL SELECT 'DEV-021', '电芯配组台 01',   'ASSEMBLY', 'ONLINE', 27.6, 300, NOW()
    UNION ALL SELECT 'DEV-022', '分容柜 02',       'GRADING',  'ONLINE', 29.1,  28, NOW()
) x
WHERE NOT EXISTS (SELECT 1 FROM dash_device_status d WHERE d.device_code = x.c);

-- 设备 → 工位 / 产线 绑定（按 device_code 落到对应工序工位）
DROP TEMPORARY TABLE IF EXISTS tmp_bat_dev_ws;
CREATE TEMPORARY TABLE tmp_bat_dev_ws (
    device_code VARCHAR(50) NOT NULL PRIMARY KEY,
    ws_code     VARCHAR(50) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_bat_dev_ws (device_code, ws_code) VALUES
('DEV-001','WS-001'), ('DEV-010','WS-001'),
('DEV-002','WS-002'), ('DEV-011','WS-002'),
('DEV-003','WS-003'), ('DEV-019','WS-004'),
('DEV-004','WS-005'), ('DEV-005','WS-005'), ('DEV-B001','WS-005'), ('DEV-B002','WS-005'),
('DEV-009','WS-006'), ('DEV-020','WS-007'),
('DEV-021','WS-012'),
('DEV-006','WS-008'), ('DEV-B003','WS-008'),
('DEV-007','WS-009'),
('DEV-008','WS-010'), ('DEV-022','WS-010'),
('DEV-012','WS-011'), ('DEV-018','WS-011'),
('DEV-013','WS-013'),
('DEV-014','WS-014'),
('DEV-015','WS-015'),
('DEV-016','WS-016'),
('DEV-017','WS-017');

UPDATE dash_device_status d
  JOIN tmp_bat_dev_ws m ON m.device_code = d.device_code
  JOIN mes_workstation w ON w.workstation_code = m.ws_code
   SET d.workstation_id = w.id,
       d.production_line_id = w.production_line_id;

-- =====================================================
-- 4. 物料（保留 V20 的 1~23，补 24~31：极片卷 / 结构件 / 测试耗材）
-- =====================================================
INSERT INTO material
    (id, material_code, material_name, material_type, unit, spec, default_price, min_stock, max_stock, status, description)
VALUES
(24, 'SEMI-AP-LFP',  '正极极片卷 LFP',    'SEMI',     '卷', 'LFP-AP',                 640.00,  20,  400, 'ACTIVE', '面密度18mg/cm² 宽960mm，涂布辊压分切后的 LFP 正极极卷'),
(25, 'SEMI-AP-GR',   '负极极片卷 石墨',   'SEMI',     '卷', 'GR-AP',                  520.00,  20,  400, 'ACTIVE', '面密度9.5mg/cm² 宽960mm，涂布辊压分切后的负极极卷'),
(26, 'SUP-SEAL-01',  '铝塑膜 封装材料',   'SUPPLY',   'm',  '113μm 三层复合',          18.00, 200, 5000, 'ACTIVE', '软包储能电芯封装'),
(27, 'SUP-BUS-01',   '铜铝复合汇流排',    'SUPPLY',   '件', '600A 激光焊',             38.00, 100, 2000, 'ACTIVE', '模组电连接'),
(28, 'SUP-BMS-01',   'BMS 主控板',        'SUPPLY',   '块', '52S 主动均衡 1500V',     1280.00,  20,  300, 'ACTIVE', 'PACK/簇级电池管理系统'),
(29, 'SUP-CASE-01',  '液冷 PACK 箱体',    'SUPPLY',   '套', 'IP67 铝合金 液冷板集成', 2600.00,  10,  120, 'ACTIVE', 'PACK 总装箱体（含液冷板）'),
(30, 'SUP-FIRE-01',  '防火隔热毯',        'SUPPLY',   '张', '耐1200℃/30min',           260.00,  20,  200, 'ACTIVE', '电芯间热失控隔离'),
(31, 'SUP-ELEC-01',  '电解液 LiPF6 注液', 'SUPPLY',   'kg', '水分<20ppm',               96.00,  50, 1000, 'ACTIVE', '注液工序用料')
ON DUPLICATE KEY UPDATE
    material_name = VALUES(material_name), unit = VALUES(unit), spec = VALUES(spec),
    min_stock = VALUES(min_stock), max_stock = VALUES(max_stock),
    status = 'ACTIVE', deleted = 0;

-- 极片卷 BOM（让前段工单也能过齐套校验）
INSERT INTO bom (id, bom_code, bom_name, product_id, product_quantity, version, status, description) VALUES
(9,  'BOM-APLFP-V1', '正极极片卷 LFP BOM',  24, 1, 'V1.0', 'PUBLISHED', '每卷极片投料配方'),
(10, 'BOM-APGR-V1',  '负极极片卷 石墨 BOM', 25, 1, 'V1.0', 'PUBLISHED', '每卷极片投料配方'),
(11, 'BOM-JR314-V1', '裸电芯（卷芯） JR-314Ah', 11, 1, 'V1.0', 'PUBLISHED', '卷绕后裸电芯配方')
ON DUPLICATE KEY UPDATE bom_name = VALUES(bom_name), status = 'PUBLISHED', deleted = 0;

-- BOM 明细：先删后插（bom_item 无唯一键，重复执行会叠加，必须整段重建）
-- 储能 LFP 配方：极片卷 → 储能电芯 → 1P52S 模组 → 液冷 PACK → 417kWh 电池簇
DELETE FROM bom_item WHERE bom_id BETWEEN 1 AND 11;

INSERT INTO bom_item (bom_id, material_id, quantity, unit, scrap_rate, sequence, remark, deleted) VALUES
-- 1. 方形铝壳储能电芯 314Ah
(1, 1,  0.6200, 'kg', 1.50, 10, 'LFP 正极活性物质', 0),
(1, 2,  0.3800, 'kg', 1.50, 20, '人造石墨负极', 0),
(1, 3,  2.4000, 'm²', 3.00, 30, '隔膜（按展开面积）', 0),
(1, 4,  0.4000, 'kg', 0.50, 40, '电解液 LiPF6', 0),
(1, 5,  9.0000, 'm',  2.00, 50, '正极集流体铝箔', 0),
(1, 6,  9.6000, 'm',  2.00, 60, '负极集流体铜箔', 0),
(1, 7,  1.0000, '个', 0.20, 70, '方形铝壳', 0),
(1, 8,  0.1800, 'm',  1.00, 80, '正极极耳铝带', 0),
-- 2. 方形铝壳储能电芯 280Ah
(2, 1,  0.5600, 'kg', 1.50, 10, 'LFP 正极活性物质', 0),
(2, 2,  0.3400, 'kg', 1.50, 20, '人造石墨负极', 0),
(2, 3,  2.2000, 'm²', 3.00, 30, '隔膜（按展开面积）', 0),
(2, 4,  0.3600, 'kg', 0.50, 40, '电解液 LiPF6', 0),
(2, 5,  8.2000, 'm',  2.00, 50, '正极集流体铝箔', 0),
(2, 6,  8.8000, 'm',  2.00, 60, '负极集流体铜箔', 0),
(2, 7,  1.0000, '个', 0.20, 70, '方形铝壳', 0),
(2, 8,  0.1800, 'm',  1.00, 80, '正极极耳铝带', 0),
-- 3. 户用储能电芯 100Ah
(3, 1,  0.2000, 'kg', 1.50, 10, 'LFP 正极活性物质', 0),
(3, 2,  0.1200, 'kg', 1.50, 20, '人造石墨负极', 0),
(3, 3,  0.8500, 'm²', 3.00, 30, '隔膜', 0),
(3, 4,  0.1300, 'kg', 0.50, 40, '电解液 LiPF6', 0),
(3, 5,  3.2000, 'm',  2.00, 50, '正极集流体铝箔', 0),
(3, 6,  3.4000, 'm',  2.00, 60, '负极集流体铜箔', 0),
(3, 7,  1.0000, '个', 0.20, 70, '方形铝壳', 0),
-- 4. 长循环储能电芯 314Ah
(4, 1,  0.6400, 'kg', 1.50, 10, '长循环 LFP 正极', 0),
(4, 2,  0.3900, 'kg', 1.50, 20, '长循环人造石墨', 0),
(4, 3,  2.4000, 'm²', 3.00, 30, '陶瓷涂覆隔膜', 0),
(4, 4,  0.4100, 'kg', 0.50, 40, '长循环电解液', 0),
(4, 5,  9.0000, 'm',  2.00, 50, '正极集流体铝箔', 0),
(4, 6,  9.6000, 'm',  2.00, 60, '负极集流体铜箔', 0),
(4, 7,  1.0000, '个', 0.20, 70, '方形铝壳', 0),
-- 5. 软包储能电芯 60Ah
(5, 1,  0.1200, 'kg', 1.50, 10, 'LFP 正极活性物质', 0),
(5, 2,  0.0730, 'kg', 1.50, 20, '人造石墨负极', 0),
(5, 3,  0.5200, 'm²', 3.00, 30, '隔膜', 0),
(5, 4,  0.0800, 'kg', 0.50, 40, '电解液 LiPF6', 0),
(5, 5,  2.0000, 'm',  2.00, 50, '正极集流体铝箔', 0),
(5, 6,  2.1000, 'm',  2.00, 60, '负极集流体铜箔', 0),
(5, 26, 0.6000, 'm',  2.00, 70, '铝塑膜封装', 0),
-- 6. 储能模组 1P52S（52 只 314Ah 电芯串接）
(6, 13, 52.0000, '个', 0.50, 10, '314Ah 储能电芯', 0),
(6, 27, 53.0000, '件', 1.00, 20, '铜铝复合汇流排', 0),
(6, 22, 6.2000,  'm',  2.00, 30, '绝缘蓝膜', 0),
(6, 30, 3.0000,  '张', 0.00, 40, '电芯间防火隔热毯', 0),
(6, 21, 0.4000,  '桶', 0.00, 50, '导热结构胶', 0),
-- 7. 液冷储能 PACK 1P52S
(7, 18, 1.0000,  '个', 0.00, 10, '1P52S 储能模组', 0),
(7, 29, 1.0000,  '套', 0.00, 20, '液冷 PACK 箱体', 0),
(7, 28, 1.0000,  '块', 0.00, 30, 'BMS 从控板', 0),
(7, 21, 2.0000,  '桶', 0.00, 40, '导热结构胶', 0),
(7, 27, 8.0000,  '件', 1.00, 50, '簇内高压汇流排', 0),
-- 8. 储能电池簇 417kWh（8 个 PACK）
(8, 19, 8.0000,  '套', 0.00, 10, '液冷储能 PACK', 0),
(8, 28, 1.0000,  '块', 0.00, 20, '簇级 BMS 主控', 0),
(8, 27, 8.0000,  '件', 1.00, 30, '簇内高压汇流排', 0),
(8, 30, 16.0000, '张', 0.00, 40, '簇级防火隔热', 0),
(8, 29, 8.0000,  '套', 0.00, 50, '电池簇框架箱体', 0),
-- 9. 正极极片卷 LFP
(9, 1,  14.0000, 'kg', 1.50, 10, 'LFP 正极粉料', 0),
(9, 5, 320.0000, 'm',  2.00, 20, '正极集流体铝箔', 0),
(9, 3, 120.0000, 'm²', 3.00, 30, '隔膜', 0),
-- 10. 负极极片卷 石墨
(10, 2,  9.5000, 'kg', 1.50, 10, '人造石墨负极粉料', 0),
(10, 6, 320.0000, 'm',  2.00, 20, '负极集流体铜箔', 0),
(10, 3, 120.0000, 'm²', 3.00, 30, '隔膜', 0),
-- 11. 裸电芯（卷芯）JR-314Ah
(11, 24, 1.0000, '卷', 0.00, 10, '正极极片卷', 0),
(11, 25, 1.0000, '卷', 0.00, 20, '负极极片卷', 0),
(11, 3,  2.4000, 'm²', 3.00, 30, '隔膜', 0),
(11, 8,  0.1800, 'm',  1.00, 40, '极耳铝带', 0);

-- =====================================================
-- 5. 工单（24 张，固定 id 1~24 + 固定 order_no WO-BAT-0001~0024）
--    id 与 order_no 同时固定，V16 的 inventory_transaction.reference_id
--    仍能指向合法工单，前端所有页面都能直接落到数据
-- =====================================================
DROP TEMPORARY TABLE IF EXISTS tmp_bat_order;
CREATE TEMPORARY TABLE tmp_bat_order (
    id            BIGINT       NOT NULL PRIMARY KEY,
    order_no      VARCHAR(50)  NOT NULL,
    product_name  VARCHAR(100) NOT NULL,
    product_model VARCHAR(100) NOT NULL,
    template_id   BIGINT       NOT NULL,
    ws_code       VARCHAR(50)  NOT NULL,
    rate_per_bucket INT        NOT NULL,   -- 每 10 分钟报工量
    start_offset  INT          NOT NULL,   -- 距今第几天开始（越大越早）
    days          INT          NOT NULL,
    fill_ratio    DECIMAL(4,2) NOT NULL,   -- 实际执行比例（<1 表示在制）
    status        VARCHAR(20)  NOT NULL,
    priority      VARCHAR(20)  NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_bat_order VALUES
-- 模板 1：电芯前段（极片卷）—— 卷材连续产出
( 1, 'WO-BAT-0001', '正极极片卷 LFP',    'LFP-AP',         1, 'WS-001', 16, 29, 6, 1.00, 'COMPLETED',     'MEDIUM'),
( 2, 'WO-BAT-0002', '负极极片卷 石墨',   'GR-AP',          1, 'WS-002', 15, 28, 5, 1.00, 'COMPLETED',     'MEDIUM'),
( 3, 'WO-BAT-0003', '正极极片卷 LFP',    'LFP-AP',         1, 'WS-001', 17, 21, 6, 1.00, 'COMPLETED',     'HIGH'),
( 4, 'WO-BAT-0004', '负极极片卷 石墨',   'GR-AP',          1, 'WS-002', 15, 15, 5, 1.00, 'COMPLETED',     'MEDIUM'),
( 5, 'WO-BAT-0005', '正极极片卷 LFP',    'LFP-AP',         1, 'WS-001', 16,  5, 5, 0.62, 'IN_PRODUCTION', 'HIGH'),
-- 模板 2：电芯中段（方形裸电芯）
( 6, 'WO-BAT-0006', '裸电芯（卷芯）',    'JR-314Ah',       2, 'WS-005', 18, 27, 5, 1.00, 'COMPLETED',     'MEDIUM'),
( 7, 'WO-BAT-0007', '裸电芯（卷芯）',    'JR-314Ah',       2, 'WS-005', 19, 20, 6, 1.00, 'COMPLETED',     'HIGH'),
( 8, 'WO-BAT-0008', '裸电芯（卷芯）',    'JR-314Ah',       2, 'WS-005', 17, 12, 5, 1.00, 'COMPLETED',     'MEDIUM'),
( 9, 'WO-BAT-0009', '裸电芯（卷芯）',    'JR-314Ah',       2, 'WS-005', 18,  3, 4, 0.58, 'IN_PRODUCTION', 'HIGH'),
-- 模板 3：电芯后段（成品储能电芯）
(10, 'WO-BAT-0010', '方形铝壳储能电芯 314Ah', '314Ah',          3, 'WS-009', 16, 26, 6, 1.00, 'COMPLETED',     'MEDIUM'),
(11, 'WO-BAT-0011', '方形铝壳储能电芯 280Ah', '280Ah',          3, 'WS-009', 16, 18, 6, 1.00, 'COMPLETED',     'HIGH'),
(12, 'WO-BAT-0012', '长循环储能电芯 314Ah',   '314Ah-12000cyc', 3, 'WS-010', 15, 24, 5, 1.00, 'COMPLETED',     'MEDIUM'),
(13, 'WO-BAT-0013', '户用储能电芯 100Ah',     '100Ah',          3, 'WS-010', 15, 10, 5, 1.00, 'COMPLETED',     'MEDIUM'),
(14, 'WO-BAT-0014', '方形铝壳储能电芯 314Ah', '314Ah',          3, 'WS-009', 16,  4, 4, 0.55, 'IN_PRODUCTION', 'HIGH'),
-- 模板 4：模组装配（1P52S）
(15, 'WO-BAT-0015', '储能模组 1P52S', '1P52S-314Ah',   4, 'WS-013', 14, 22, 4, 1.00, 'COMPLETED',     'MEDIUM'),
(16, 'WO-BAT-0016', '储能模组 1P52S', '1P52S-314Ah',   4, 'WS-013', 14, 14, 4, 1.00, 'COMPLETED',     'MEDIUM'),
(17, 'WO-BAT-0017', '储能模组 1P52S', '1P52S-314Ah',   4, 'WS-013', 14,  2, 3, 0.50, 'IN_PRODUCTION', 'HIGH'),
(18, 'WO-BAT-0018', '储能模组 1P52S', '1P52S-314Ah',   4, 'WS-012', 14,  0, 2, 0.00, 'PENDING_QC',    'MEDIUM'),
-- 模板 5：PACK 总装（液冷 PACK → 电池簇）
(19, 'WO-BAT-0019', '液冷储能 PACK 1P52S', '1P52S-52.3kWh',  5, 'WS-015', 11, 19, 4, 1.00, 'COMPLETED', 'HIGH'),
(20, 'WO-BAT-0020', '液冷储能 PACK 1P52S', '1P52S-52.3kWh',  5, 'WS-015', 11,  9, 4, 1.00, 'COMPLETED', 'MEDIUM'),
(21, 'WO-BAT-0021', '储能电池簇 417kWh',   '1P416S-417kWh',  5, 'WS-017', 10,  8, 5, 0.86, 'PENDING_QC','HIGH'),
-- 待排产/待下发（未来 3 天，排产看板「未分配」列）
(22, 'WO-BAT-0022', '储能模组 1P52S',       '1P52S-314Ah',    4, 'WS-012', 14, -1, 3, 0.00, 'CREATED',  'MEDIUM'),
(23, 'WO-BAT-0023', '方形铝壳储能电芯 314Ah','314Ah',         3, 'WS-009', 16, -2, 3, 0.00, 'CREATED',  'HIGH'),
(24, 'WO-BAT-0024', '液冷储能 PACK 1P52S',  '1P52S-52.3kWh',  5, 'WS-015', 11, -3, 3, 0.00, 'CREATED',  'MEDIUM');

INSERT INTO wo_work_order
    (id, order_no, product_name, product_model, plan_quantity, completed_quantity, status,
     workstation_id, process_template_id, priority, sort_order,
     planned_start_time, planned_end_time, actual_start_time, actual_end_time,
     remark, create_by, issue_by, deleted, version)
SELECT o.id,
       o.order_no,
       o.product_name,
       o.product_model,
       o.days * 48 * o.rate_per_bucket AS plan_quantity,
       0 AS completed_quantity,
       o.status,
       w.id,
       o.template_id,
       o.priority,
       o.id * 10,
       TIMESTAMP(CURDATE() - INTERVAL o.start_offset DAY, '08:00:00'),
       TIMESTAMP(CURDATE() - INTERVAL (o.start_offset - o.days) DAY, '18:00:00'),
       IF(o.status IN ('IN_PRODUCTION','PENDING_QC','COMPLETED'),
          TIMESTAMP(CURDATE() - INTERVAL o.start_offset DAY, '08:10:00'), NULL),
       IF(o.status = 'COMPLETED',
          TIMESTAMP(CURDATE() - INTERVAL (o.start_offset - o.days) DAY, '17:40:00'), NULL),
       'V21 演示工单',
       2, IF(o.status <> 'CREATED', 2, NULL),
       0, 0
FROM tmp_bat_order o
JOIN mes_workstation w ON w.workstation_code = o.ws_code;

-- 旧工单 id 被复用后，V17 遗留的远古明细会“挂靠”到新工单上。
-- 新工单插入后，再按窗口清一次（窗口外的报工/统计/质检/追溯一律不属于本次演示数据）
DELETE FROM wo_work_report
 WHERE work_order_id IN (SELECT id FROM wo_work_order WHERE order_no LIKE 'WO-BAT-%')
   AND report_time < CURDATE() - INTERVAL 29 DAY;
DELETE FROM dash_production_stats
 WHERE work_order_id IN (SELECT id FROM wo_work_order WHERE order_no LIKE 'WO-BAT-%')
   AND stat_date < DATE_FORMAT(CURDATE() - INTERVAL 29 DAY, '%Y-%m-%d');
DELETE FROM qms_quality_record
 WHERE work_order_id IN (SELECT id FROM wo_work_order WHERE order_no LIKE 'WO-BAT-%')
   AND check_time < CURDATE() - INTERVAL 30 DAY;
DELETE FROM qms_traceability
 WHERE work_order_id IN (SELECT id FROM wo_work_order WHERE order_no LIKE 'WO-BAT-%')
   AND create_time < CURDATE() - INTERVAL 30 DAY;

-- =====================================================
-- 6. 排产（wo_schedule）：每张工单按所属模板拆工序
--    status: PLANNED / FROZEN / RELEASED
-- =====================================================
-- wo_schedule.id 在表上是普通 BIGINT（MyBatis-Plus 雪花ID），必须显式给值
INSERT INTO wo_schedule
    (id, work_order_id, step_id, step_no, step_name, workstation_id, duration_min,
     planned_start, planned_end, sort_order, status, bottleneck, operator_id, deleted)
SELECT o.id * 100 + ps.step_no,
       o.id,
       ps.id,
       ps.step_no,
       ps.step_name,
       w.id,
       -- 串行排产：按本模板各工序标准工时比例压缩进 08:00~16:00 一个班次，
       -- 保证「前序结束 = 后序开始」且不跨夜，与同日的报工时段对齐
       ROUND((prior_min + ps.duration_min) * 480 / total_min)
           - ROUND(prior_min * 480 / total_min) AS duration_min,
       TIMESTAMP(CURDATE() - INTERVAL o.start_offset DAY, '08:00:00')
           + INTERVAL ROUND(prior_min * 480 / total_min) MINUTE,
       TIMESTAMP(CURDATE() - INTERVAL o.start_offset DAY, '08:00:00')
           + INTERVAL ROUND((prior_min + ps.duration_min) * 480 / total_min) MINUTE,
       ps.sequence,
       CASE WHEN o.status = 'CREATED'   THEN 'PLANNED'
            WHEN o.status = 'ISSUED'    THEN 'PLANNED'
            WHEN o.status = 'IN_PRODUCTION' AND ps.sequence = 1 THEN 'RELEASED'
            WHEN o.status = 'IN_PRODUCTION' THEN 'FROZEN'
            ELSE 'RELEASED' END,
       w.is_bottleneck,
       CASE WHEN o.status = 'CREATED' THEN NULL ELSE 3 + MOD(o.id + ps.step_no, 2) END,
       0
FROM tmp_bat_order o
JOIN proc_step ps ON ps.template_id = o.template_id AND ps.deleted = 0
-- 每道工序排到它自己的工位，而不是整单挂在主工位上
JOIN (
    SELECT a.id AS step_id,
           SUM(b.duration_min) - a.duration_min AS prior_min,
           (SELECT SUM(c.duration_min) FROM proc_step c
             WHERE c.template_id = a.template_id AND c.deleted = 0) AS total_min
    FROM proc_step a
    JOIN proc_step b ON b.template_id = a.template_id AND b.deleted = 0
                    AND b.sequence <= a.sequence
    WHERE a.deleted = 0
    GROUP BY a.id
) pm ON pm.step_id = ps.id
JOIN mes_workstation w ON w.workstation_code = CASE ps.step_name
        WHEN '涂布'     THEN 'WS-001' WHEN '辊压'     THEN 'WS-002'
        WHEN '分切'     THEN 'WS-003' WHEN '极片检验' THEN 'WS-004'
        WHEN '卷绕'     THEN 'WS-005' WHEN '入壳焊接' THEN 'WS-006'
        WHEN '电芯烘烤' THEN 'WS-007' WHEN '注液'     THEN 'WS-008'
        WHEN '化成'     THEN 'WS-009' WHEN '分容'     THEN 'WS-010'
        WHEN '分选包装' THEN 'WS-011' WHEN '电芯配组' THEN 'WS-012'
        WHEN '叠装焊接' THEN 'WS-013' WHEN '模组测试' THEN 'WS-014'
        WHEN '模组入箱' THEN 'WS-015' WHEN 'BMS 装配' THEN 'WS-016'
        WHEN '气密老化' THEN 'WS-017' ELSE o.ws_code END;

-- 排产变更日志（看板「撤销/移动」轨迹，便于演示）
INSERT INTO wo_schedule_log (work_order_id, schedule_id, action, action_desc, operator_id, create_time)
SELECT s.work_order_id, s.id, 'CREATE', 'APS 自动排产：按工艺模板展开工序', 2,
       TIMESTAMP(CURDATE() - INTERVAL 2 DAY, '09:20:00')
FROM wo_schedule s
WHERE s.work_order_id IN (22, 23, 24) AND s.step_no = 1;

INSERT INTO wo_schedule_log (work_order_id, schedule_id, action, action_desc, operator_id, create_time)
SELECT s.work_order_id, s.id, 'MOVE', '插单调整：前移至当班优先执行', 2,
       TIMESTAMP(CURDATE() - INTERVAL 1 DAY, '10:05:00')
FROM wo_schedule s
WHERE s.work_order_id = 23 AND s.step_no = 1;

-- =====================================================
-- 7. 报工（近 30 天 · 08:00~15:50 每 10 分钟一个桶）
--    activeBuckets 与 Java 侧 FLOOR(MINUTE/10) 口径一致
-- =====================================================
DROP TEMPORARY TABLE IF EXISTS tmp_bat_slot;
CREATE TEMPORARY TABLE tmp_bat_slot (
    h  INT NOT NULL,   -- 小时
    b  INT NOT NULL,   -- 10 分钟桶序号 0~5
    PRIMARY KEY (h, b)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_bat_slot VALUES
(8,0),(8,1),(8,2),(8,3),(8,4),(8,5),
(9,0),(9,1),(9,2),(9,3),(9,4),(9,5),
(10,0),(10,1),(10,2),(10,3),(10,4),(10,5),
(11,0),(11,1),(11,2),(11,3),(11,4),(11,5),
(12,0),(12,1),(12,2),(12,3),(12,4),(12,5),
(13,0),(13,1),(13,2),(13,3),(13,4),(13,5),
(14,0),(14,1),(14,2),(14,3),(14,4),(14,5),
(15,0),(15,1),(15,2),(15,3),(15,4),(15,5);

DROP TEMPORARY TABLE IF EXISTS tmp_bat_day;
CREATE TEMPORARY TABLE tmp_bat_day (
    order_id BIGINT NOT NULL,
    day_offset INT NOT NULL,
    PRIMARY KEY (order_id, day_offset)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 每张工单生成 days 个生产日；在制工单按 fill_ratio 截断（只到已执行为止）
-- day_offset = 该工单开场日距今天数 - 第几天（n=0 为开场当天）
INSERT INTO tmp_bat_day (order_id, day_offset)
WITH RECURSIVE seq AS (SELECT 0 AS n UNION ALL SELECT n + 1 FROM seq WHERE n < 39)
SELECT o.id, o.start_offset - d.n
FROM tmp_bat_order o
JOIN seq d
  ON d.n <= o.days
 AND d.n < (CASE
        WHEN o.status IN ('CREATED','ISSUED') THEN 0
        WHEN o.fill_ratio >= 1 THEN o.days
        ELSE CEIL(o.days * o.fill_ratio) + 1 END)
WHERE o.start_offset >= 0
  AND o.start_offset - d.n >= 0;

INSERT INTO wo_work_report
    (work_order_id, device_id, operator_id, report_quantity, qualified_quantity, defective_quantity,
     report_time, sn_start, sn_end, remark, deleted, version)
SELECT d.order_id,
       dev.device_id,
       3 + MOD(d.order_id + s.h, 2) AS operator_id,
       o.rate_per_bucket AS report_quantity,
       o.rate_per_bucket - IF(MOD(d.order_id * 7 + d.day_offset * 13 + s.h * 5 + s.b, 41) = 0, 1, 0) AS qualified_quantity,
       IF(MOD(d.order_id * 7 + d.day_offset * 13 + s.h * 5 + s.b, 41) = 0, 1, 0) AS defective_quantity,
       TIMESTAMP(CURDATE() - INTERVAL d.day_offset DAY, MAKETIME(s.h, s.b * 10, 0)),
       CONCAT('BAT', LPAD(d.order_id, 4, '0'), DATE_FORMAT(CURDATE() - INTERVAL d.day_offset DAY, '%y%m%d'),
              LPAD(s.h * 6 + s.b + 1, 4, '0'), '0001'),
       NULL,
       'DEMO-BAT-REPORT',
       0, 0
FROM tmp_bat_day d
JOIN tmp_bat_order o ON o.id = d.order_id
JOIN tmp_bat_slot s
-- 报工设备必须落在该模板的工序工位上，且只挑在线设备（停机的桶由 WHERE 制造，不是挂在离线设备上）
JOIN (
    SELECT t.id AS template_id,
           dd.id AS device_id,
           ROW_NUMBER() OVER (PARTITION BY t.id ORDER BY dd.device_code) AS rn,
           COUNT(*)     OVER (PARTITION BY t.id)                         AS cnt
    FROM proc_template t
    JOIN proc_step ps ON ps.template_id = t.id AND ps.deleted = 0
    JOIN mes_workstation w ON w.workstation_code = CASE ps.step_name
            WHEN '涂布'     THEN 'WS-001' WHEN '辊压'     THEN 'WS-002'
            WHEN '分切'     THEN 'WS-003' WHEN '极片检验' THEN 'WS-004'
            WHEN '卷绕'     THEN 'WS-005' WHEN '入壳焊接' THEN 'WS-006'
            WHEN '电芯烘烤' THEN 'WS-007' WHEN '注液'     THEN 'WS-008'
            WHEN '化成'     THEN 'WS-009' WHEN '分容'     THEN 'WS-010'
            WHEN '分选包装' THEN 'WS-011' WHEN '电芯配组' THEN 'WS-012'
            WHEN '叠装焊接' THEN 'WS-013' WHEN '模组测试' THEN 'WS-014'
            WHEN '模组入箱' THEN 'WS-015' WHEN 'BMS 装配' THEN 'WS-016'
            WHEN '气密老化' THEN 'WS-017' END
    JOIN dash_device_status dd ON dd.workstation_id = w.id
                             AND dd.status = 'ONLINE' AND dd.deleted = 0
    GROUP BY t.id, dd.id, dd.device_code
) dev ON dev.template_id = o.template_id
     AND dev.rn = 1 + MOD(d.day_offset * 3 + d.order_id, dev.cnt)
-- 约 7% 的桶停机（设备待机 / 换卷），使 OEE 可用率低于 100%
WHERE MOD(d.order_id * 3 + d.day_offset * 17 + s.h * 11 + s.b, 14) <> 0
  -- 当天已完成的部分不生成未来数据
  AND TIMESTAMP(CURDATE() - INTERVAL d.day_offset DAY, MAKETIME(s.h, s.b * 10, 0)) <= NOW();

-- 工单完成量 = 报工累计
--   已完工：计划量回写为报工累计（报工含 7% 停机桶，必然略低于标称产能），
--           使 plan = completed = Σ报工，三条链路互相印证
--   在制/待检：计划量保持标称产能，完成量 = 已报工累计（天然 < 计划）
UPDATE wo_work_order wo
  JOIN (SELECT work_order_id, SUM(report_quantity) AS qty
        FROM wo_work_report WHERE remark = 'DEMO-BAT-REPORT'
        GROUP BY work_order_id) r ON r.work_order_id = wo.id
   SET wo.plan_quantity      = CASE wo.status WHEN 'COMPLETED' THEN r.qty ELSE wo.plan_quantity END,
       wo.completed_quantity = CASE wo.status
        WHEN 'COMPLETED' THEN r.qty
        ELSE LEAST(wo.plan_quantity, r.qty) END;

-- =====================================================
-- 8. OEE（设备 + 小时），公式与 ProductionStatsAggregationServiceImpl 一致
-- =====================================================
INSERT INTO dash_oee_data
    (device_id, date_hour, available_time, run_time, downtime,
     total_products, good_products, defective_products, ideal_cycle_time,
     availability, performance, quality, oee, deleted, version)
SELECT a.device_id,
       a.date_hour,
       3600000,
       a.run_ms,
       3600000 - a.run_ms,
       a.total,
       a.good,
       a.bad,
       30000,
       ROUND(a.run_ms / 3600000, 4),
       ROUND(LEAST(1, 30000 * a.total / a.run_ms), 4),
       ROUND(a.good / a.total, 4),
       ROUND((a.run_ms / 3600000) * LEAST(1, 30000 * a.total / a.run_ms) * (a.good / a.total), 4),
       0, 0
FROM (
    SELECT r.device_id,
           DATE_FORMAT(r.report_time, '%Y-%m-%d-%H') AS date_hour,
           LEAST(3600000, COUNT(DISTINCT FLOOR(MINUTE(r.report_time) / 10)) * 600000) AS run_ms,
           SUM(r.report_quantity)                          AS total,
           SUM(r.qualified_quantity)                       AS good,
           SUM(r.defective_quantity)                       AS bad
    FROM wo_work_report r
    WHERE r.remark = 'DEMO-BAT-REPORT' AND r.device_id IS NOT NULL
    GROUP BY r.device_id, DATE_FORMAT(r.report_time, '%Y-%m-%d-%H')
    HAVING SUM(r.report_quantity) > 0
) a;

-- init.sql 内置了 2026-04 的远古 OEE 种子（device_id 1~3，无对应报工）。
-- 它们在 30 天窗口之外，会让「OEE 全部可由报工复算」失效，这里一并清掉。
DELETE FROM dash_oee_data
 WHERE date_hour < DATE_FORMAT(CURDATE() - INTERVAL 29 DAY, '%Y-%m-%d');

-- =====================================================
-- 9. 生产统计（日期 + 工单），口径与 Java 聚合服务一致
-- =====================================================
INSERT INTO dash_production_stats
    (stat_date, workstation_id, work_order_id, plan_quantity,
     completed_quantity, qualified_quantity, defective_quantity,
     oee_rate, availability_rate, performance_rate, quality_rate, deleted, version)
SELECT p.stat_date,
       wo.workstation_id,
       p.work_order_id,
       wo.plan_quantity,
       p.completed,
       p.qualified,
       p.defective,
       ROUND(IFNULL(o.av, 0) * IFNULL(o.pf, 0) * IFNULL(o.qu, 0), 4),
       IFNULL(o.av, 0),
       IFNULL(o.pf, 0),
       IFNULL(o.qu, 0),
       0, 0
FROM (
    SELECT work_order_id,
           DATE_FORMAT(report_time, '%Y-%m-%d') AS stat_date,
           SUM(report_quantity)                 AS completed,
           SUM(qualified_quantity)              AS qualified,
           SUM(defective_quantity)              AS defective
    FROM wo_work_report
    WHERE remark = 'DEMO-BAT-REPORT'
    GROUP BY work_order_id, DATE_FORMAT(report_time, '%Y-%m-%d')
) p
JOIN wo_work_order wo ON wo.id = p.work_order_id
LEFT JOIN (
    SELECT x.order_id, x.stat_date,
           ROUND(SUM(d.run_time) / SUM(d.available_time), 4)                    AS av,
           ROUND(LEAST(1, 30000 * SUM(d.total_products) / SUM(d.run_time)), 4) AS pf,
           ROUND(SUM(d.good_products) / SUM(d.total_products), 4)              AS qu
    FROM (
        SELECT DISTINCT r.work_order_id AS order_id,
                        DATE_FORMAT(r.report_time, '%Y-%m-%d') AS stat_date,
                        r.device_id
        FROM wo_work_report r
        WHERE r.remark = 'DEMO-BAT-REPORT' AND r.device_id IS NOT NULL
    ) x
    JOIN dash_oee_data d
      ON d.device_id = x.device_id
     AND d.date_hour LIKE CONCAT(x.stat_date, '-%')
    GROUP BY x.order_id, x.stat_date
) o ON o.order_id = p.work_order_id AND o.stat_date = p.stat_date;

-- =====================================================
-- 10. 质量记录（每张完工工单抽 3 个 SN，覆盖 PASSED / FAILED / REWORK / PENDING）
-- =====================================================
DROP TEMPORARY TABLE IF EXISTS tmp_bat_sn;
CREATE TEMPORARY TABLE tmp_bat_sn (
    work_order_id BIGINT       NOT NULL,
    sn            VARCHAR(100) NOT NULL PRIMARY KEY,
    sn_idx        INT          NOT NULL,
    day_offset    INT          NOT NULL,
    check_type    VARCHAR(20)  NOT NULL,
    check_result  VARCHAR(20)  NOT NULL,
    defect_type   VARCHAR(50)  DEFAULT NULL,
    defect_desc   VARCHAR(500) DEFAULT NULL,
    remark        VARCHAR(500) DEFAULT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_bat_sn
SELECT o.id,
       CONCAT('SN', LPAD(o.id, 4, '0'), LPAD(n, 4, '0')),
       n,
       GREATEST(0, o.start_offset - o.days + 1),
       CASE o.template_id
            WHEN 1 THEN 'IPQC' WHEN 2 THEN 'IPQC'
            WHEN 3 THEN 'FQC'  WHEN 4 THEN 'FQC' ELSE 'OQC' END,
       CASE
            WHEN MOD(o.id + n, 17) = 0 THEN 'FAILED'
            WHEN MOD(o.id + n, 11) = 0 THEN 'REWORK'
            WHEN MOD(o.id + n, 7)  = 0 THEN 'PENDING'
            ELSE 'PASSED' END,
       CASE
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 1 THEN '面密度超差'
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 2 THEN '焊接虚焊'
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 3 THEN '容量分档异常'
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 4 THEN '模组电压不一致'
            WHEN MOD(o.id + n, 17) = 0 THEN '气密性不合格'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 1 THEN '极片毛刺超标'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 2 THEN '入壳划伤'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 3 THEN '自放电偏大'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 4 THEN '绝缘耐压不合格'
            WHEN MOD(o.id + n, 11) = 0 THEN 'BMS 通讯异常'
            ELSE NULL END,
       CASE
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 1 THEN '涂布面密度 20.9mg/cm²，超出上限 20.0mg/cm²'
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 2 THEN '极耳激光焊接拉力 120N，低于下限 200N'
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 3 THEN '分容容量 305.2Ah，低于下限 310.0Ah'
            WHEN MOD(o.id + n, 17) = 0 AND o.template_id = 4 THEN '模组内单芯压差 58mV，超出 30mV 要求'
            WHEN MOD(o.id + n, 17) = 0 THEN '气密测试泄漏率 1.8mL/min，超出上限 1.0mL/min'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 1 THEN '分切毛刺高度 0.026mm，超出上限 0.020mm'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 2 THEN '入壳划伤长度 8mm，返修后复检合格'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 3 THEN 'OCV 自放电 3.4mV/d，超出 2.5mV/d 要求'
            WHEN MOD(o.id + n, 11) = 0 AND o.template_id = 4 THEN '绝缘耐压 3000V 击穿'
            WHEN MOD(o.id + n, 11) = 0 THEN 'BMS 采样线束阻抗异常'
            ELSE NULL END,
       CASE
            WHEN MOD(o.id + n, 17) = 0 THEN '已隔离待返工'
            WHEN MOD(o.id + n, 11) = 0 THEN '返工后复检合格'
            WHEN MOD(o.id + n, 7)  = 0 THEN '待检'
            ELSE '常规抽检' END
FROM tmp_bat_order o
JOIN (SELECT 1 AS n UNION ALL SELECT 2 UNION ALL SELECT 3) t
WHERE o.status IN ('COMPLETED', 'IN_PRODUCTION', 'PENDING_QC')
  AND o.fill_ratio > 0.4;

INSERT INTO qms_quality_record
    (work_order_id, work_order_no, sn, device_id, workstation_id, operator_id,
     check_type, check_result, defect_type, defect_desc, check_time, remark, deleted, version)
SELECT s.work_order_id,
       wo.order_no,
       s.sn,
       dev.id,
       wo.workstation_id,
       4,
       s.check_type,
       s.check_result,
       s.defect_type,
       s.defect_desc,
       TIMESTAMP(CURDATE() - INTERVAL s.day_offset DAY, MAKETIME(16, 10 * s.sn_idx, 0)),
       s.remark,
       0, 0
FROM tmp_bat_sn s
JOIN wo_work_order wo ON wo.id = s.work_order_id
LEFT JOIN (
    SELECT workstation_id, MIN(id) AS id
    FROM dash_device_status
    WHERE deleted = 0 AND workstation_id IS NOT NULL
    GROUP BY workstation_id
) dev ON dev.workstation_id = wo.workstation_id;

-- =====================================================
-- 11. 追溯（每 SN 一条完整工序链，process_step = proc_step.step_name）
--     param_snapshot 与报工链路一致：工序参数 + 数量 + 报工时间
-- =====================================================
INSERT INTO qms_traceability
    (sn, work_order_id, process_step, material_batch_no, equipment_id, operator_id,
     param_snapshot, quality_result, create_time, deleted, version)
SELECT s.sn,
       s.work_order_id,
       ps.step_name,
       CASE ps.step_no
            WHEN 1 THEN CONCAT('LOT-', DATE_FORMAT(CURDATE() - INTERVAL s.day_offset DAY, '%Y%m%d'), '-A')
            WHEN 2 THEN CONCAT('LOT-', DATE_FORMAT(CURDATE() - INTERVAL s.day_offset DAY, '%Y%m%d'), '-B')
            ELSE NULL END,
       dev.id,
       4,
       JSON_OBJECT(
           'step', ps.step_name,
           'params', CASE ps.step_name
               WHEN '涂布' THEN JSON_OBJECT(
                    'arealDensity',      ROUND(17.5 + MOD(s.sn_idx + ps.step_no, 12) * 0.11, 2),
                    'coatingSpeed',      ROUND(26 + MOD(s.sn_idx * 3, 5), 1),
                    'ovenTemp',          95 + MOD(s.sn_idx, 6))
               WHEN '辊压' THEN JSON_OBJECT(
                    'compactionDensity', ROUND(2.50 + MOD(s.sn_idx + ps.step_no, 6) * 0.012, 3),
                    'rollPressure',      ROUND(45 + MOD(s.sn_idx * 2, 9) * 0.8, 1))
               WHEN '分切' THEN JSON_OBJECT(
                    'slitWidth',         ROUND(958.0 + MOD(s.sn_idx, 8) * 0.6, 1),
                    'burrHeight',        ROUND(0.006 + MOD(s.sn_idx, 5) * 0.0012, 4))
               WHEN '极片检验' THEN JSON_OBJECT(
                    'sampleQty',         5,
                    'checkItems',        '面密度/压实密度/毛刺高度/外观')
               WHEN '卷绕' THEN JSON_OBJECT(
                    'windingTension',    ROUND(9.8 + MOD(s.sn_idx, 7) * 0.35, 1),
                    'alignmentDev',      ROUND(0.08 + MOD(s.sn_idx, 5) * 0.01, 3))
               WHEN '入壳焊接' THEN JSON_OBJECT(
                    'weldPower',         2200 + MOD(s.sn_idx, 6) * 25,
                    'weldTime',          ROUND(0.42 + MOD(s.sn_idx, 4) * 0.01, 3),
                    'pullForce',         215 + MOD(s.sn_idx, 9) * 3)
               WHEN '电芯烘烤' THEN JSON_OBJECT(
                    'moisture',          90 + MOD(s.sn_idx, 9) * 12,
                    'vacuumDegree',      ROUND(-0.092 + MOD(s.sn_idx, 5) * 0.001, 4))
               WHEN '注液' THEN JSON_OBJECT(
                    'electrolyteWeight', ROUND(398.0 + MOD(s.sn_idx, 5) * 1.2, 1),
                    'dewPoint',          -42 + MOD(s.sn_idx, 6))
               WHEN '化成' THEN JSON_OBJECT(
                    'formationCurrent',  ROUND(0.08 + MOD(s.sn_idx, 4) * 0.01, 2),
                    'formationTemp',     32 + MOD(s.sn_idx, 7),
                    'capacity',          ROUND(312.0 + MOD(s.sn_idx, 6) * 1.1, 1))
               WHEN '分容' THEN JSON_OBJECT(
                    'capacity',          ROUND(315.0 + MOD(s.sn_idx, 8) * 0.9, 1),
                    'chargeDischargeEff', ROUND(0.972 + MOD(s.sn_idx, 5) * 0.001, 4))
               WHEN '分选包装' THEN JSON_OBJECT(
                    'ocv',               ROUND(3.318 + MOD(s.sn_idx, 6) * 0.001, 3),
                    'ir',                ROUND(0.18 + MOD(s.sn_idx, 7) * 0.008, 3),
                    'grade',             CONCAT('BIN-', 1 + MOD(s.sn_idx, 3)))
               WHEN '电芯配组' THEN JSON_OBJECT(
                    'groupResistance',   ROUND(0.18 + MOD(s.sn_idx, 5) * 0.004, 3),
                    'voltageDiff',       ROUND(6 + MOD(s.sn_idx, 9) * 0.8, 1))
               WHEN '叠装焊接' THEN JSON_OBJECT(
                    'busbarTorque',      ROUND(8.2 + MOD(s.sn_idx, 4) * 0.1, 1),
                    'laserPower',        2400 + MOD(s.sn_idx, 7) * 25)
               WHEN '模组测试' THEN JSON_OBJECT(
                    'insulationResistance', 520 + MOD(s.sn_idx, 9) * 7,
                    'moduleVoltage',     ROUND(166.4 + MOD(s.sn_idx, 4) * 0.2, 2))
               WHEN '模组入箱' THEN JSON_OBJECT(
                    'glueStrength',      ROUND(11.8 + MOD(s.sn_idx, 4) * 0.1, 1),
                    'glueWeight',        ROUND(1850 + MOD(s.sn_idx, 6) * 25, 0))
               WHEN 'BMS 装配' THEN JSON_OBJECT(
                    'bmsVoltage',        ROUND(166.4 + MOD(s.sn_idx, 3) * 0.3, 2),
                    'samplingError',     ROUND(0.004 + MOD(s.sn_idx, 5) * 0.001, 4))
               WHEN '气密老化' THEN JSON_OBJECT(
                    'leakRate',          ROUND(0.35 + MOD(s.sn_idx, 5) * 0.05, 2),
                    'agingHours',        24,
                    'agingTemp',         45)
               ELSE JSON_OBJECT()
           END,
           'quantity', 1,
           'reportTime', DATE_FORMAT(TIMESTAMP(CURDATE() - INTERVAL s.day_offset DAY,
                                               MAKETIME(8 + ps.step_no, 10, 0)), '%Y-%m-%d %H:%i:%s')
       ),
       CASE
           WHEN s.check_result = 'FAILED' AND ps.step_no >= 3 THEN 'FAILED'
           WHEN s.check_result = 'FAILED' THEN 'PASSED'
           ELSE 'PASSED' END,
       TIMESTAMP(CURDATE() - INTERVAL s.day_offset DAY, MAKETIME(8 + ps.step_no, 10, 0)),
       0, 0
FROM tmp_bat_sn s
JOIN tmp_bat_order o ON o.id = s.work_order_id
JOIN proc_step ps ON ps.template_id = o.template_id AND ps.deleted = 0
-- 工序 → 工位：让每个追溯节点落在该工序真实工位的设备上
JOIN mes_workstation w ON w.workstation_code = CASE ps.step_name
        WHEN '涂布'      THEN 'WS-001' WHEN '辊压'      THEN 'WS-002'
        WHEN '分切'      THEN 'WS-003' WHEN '极片检验'  THEN 'WS-004'
        WHEN '卷绕'      THEN 'WS-005' WHEN '入壳焊接'  THEN 'WS-006'
        WHEN '电芯烘烤'  THEN 'WS-007' WHEN '注液'      THEN 'WS-008'
        WHEN '化成'      THEN 'WS-009' WHEN '分容'      THEN 'WS-010'
        WHEN '分选包装'  THEN 'WS-011' WHEN '电芯配组'  THEN 'WS-012'
        WHEN '叠装焊接'  THEN 'WS-013' WHEN '模组测试'  THEN 'WS-014'
        WHEN '模组入箱'  THEN 'WS-015' WHEN 'BMS 装配'  THEN 'WS-016'
        WHEN '气密老化'  THEN 'WS-017' ELSE o.ws_code END
LEFT JOIN (
    SELECT workstation_id, MIN(id) AS id
    FROM dash_device_status
    WHERE deleted = 0 AND workstation_id IS NOT NULL
    GROUP BY workstation_id
) dev ON dev.workstation_id = w.id;

-- =====================================================
-- 12. 库存（覆盖 BOM 全部物料，齐套/缺料两种场景并存）
-- =====================================================
-- available_quantity 是 STORED GENERATED 列（quantity - locked_quantity），不可写入
INSERT INTO inventory (material_id, warehouse, batch_no, quantity, locked_quantity, last_transaction_time)
SELECT m.id,
       CASE WHEN MOD(m.id, 3) = 0 THEN '线边仓' ELSE '主仓库' END,
       CONCAT('LOT-', DATE_FORMAT(CURDATE() - INTERVAL (MOD(m.id, 21) + 1) DAY, '%Y%m%d')),
       CASE m.material_type
            WHEN 'RAW'    THEN 3000 + MOD(m.id, 9) * 260
            WHEN 'SEMI'   THEN 300 + MOD(m.id, 7) * 40
            WHEN 'SUPPLY' THEN 200 + MOD(m.id, 6) * 30
            ELSE 40 + MOD(m.id, 5) * 12 END,
       CASE WHEN MOD(m.id, 4) = 0 THEN 20 ELSE 0 END,
       NOW() - INTERVAL (MOD(m.id, 5) + 1) HOUR
FROM material m
WHERE m.deleted = 0
  AND NOT EXISTS (
      SELECT 1 FROM inventory i
      WHERE i.material_id = m.id
        AND i.warehouse = CASE WHEN MOD(m.id, 3) = 0 THEN '线边仓' ELSE '主仓库' END);

-- 故意让 2 个关键物料库存不足，演示「下发前齐套校验阻断」
UPDATE inventory SET quantity = 60, locked_quantity = 0
 WHERE material_id = 28 AND warehouse = '主仓库';   -- BMS 主控板
UPDATE inventory SET quantity = 1500, locked_quantity = 0
 WHERE material_id = 1  AND warehouse = '主仓库';   -- LFP 正极材料

-- =====================================================
-- 13. 出入库流水（30 天，收料 / 领料 / 退料 / 报废）
-- =====================================================
DROP TEMPORARY TABLE IF EXISTS tmp_bat_tx;
CREATE TEMPORARY TABLE tmp_bat_tx (
    n INT NOT NULL PRIMARY KEY
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_bat_tx VALUES (0),(1),(2),(3),(4),(5),(6),(7),(8),(9),
                              (10),(11),(12),(13),(14),(15),(16),(17),(18),(19),
                              (20),(21),(22),(23),(24),(25),(26),(27),(28),(29);

INSERT INTO inventory_transaction
    (transaction_no, material_id, transaction_type, quantity, balance_after, batch_no,
     reference_type, reference_id, remark, create_by, create_time, deleted)
SELECT CONCAT('TX-BAT-', DATE_FORMAT(CURDATE() - INTERVAL t.n DAY, '%Y%m%d'), '-',
              LPAD(t.n * 30 + m.id * 3 + kk.k, 4, '0')),
       m.id,
       CASE WHEN MOD(t.n + m.id, 3) = 0 THEN 'ISSUE' ELSE 'RECEIVE' END,
       CASE WHEN MOD(t.n + m.id, 3) = 0 THEN -1 ELSE 1 END *
       CASE m.material_type
            WHEN 'RAW'    THEN 120 + MOD(t.n * 7 + m.id, 8) * 30
            WHEN 'SEMI'   THEN 24 + MOD(t.n * 5 + m.id, 6) * 6
            WHEN 'SUPPLY' THEN 20 + MOD(t.n * 3 + m.id, 5) * 5
            ELSE 4 + MOD(t.n + m.id, 4) END,
       0,
       CONCAT('LOT-', DATE_FORMAT(CURDATE() - INTERVAL t.n DAY, '%Y%m%d')),
       CASE WHEN MOD(t.n + m.id, 3) = 0 THEN 'WORK_ORDER' ELSE NULL END,
       CASE WHEN MOD(t.n + m.id, 3) = 0 THEN 1 + MOD(t.n + m.id, 14) ELSE NULL END,
       'V21 演示出入库流水',
       2,
       TIMESTAMP(CURDATE() - INTERVAL t.n DAY, MAKETIME(8 + MOD(t.n + m.id, 8), MOD(t.n * 13 + m.id, 60), 0)),
       0
FROM tmp_bat_tx t
JOIN material m ON m.id BETWEEN 1 AND 31
JOIN (SELECT 0 AS k UNION ALL SELECT 1 UNION ALL SELECT 2) kk
WHERE MOD(t.n * 31 + m.id * 7 + kk.k, 11) < 2;

-- 修正流水余额：按物料累计累加，保证 balance_after 与流水方向一致
UPDATE inventory_transaction it
  JOIN (
      SELECT id, SUM(quantity) OVER (PARTITION BY material_id ORDER BY create_time, id) AS running
      FROM inventory_transaction
      WHERE transaction_no LIKE 'TX-BAT-%'
  ) r ON r.id = it.id
   SET it.balance_after = 2000 + r.running
 WHERE it.transaction_no LIKE 'TX-BAT-%';

-- =====================================================
-- 14. 告警（20 条，覆盖 ACTIVE / ACKNOWLEDGED / RESOLVED，与设备状态对齐）
-- =====================================================
INSERT INTO dash_alarm_event
    (alarm_code, message, level, alarm_type, device_code, device_name, status,
     occurrence_time, ack_time, ack_user, resolve_time, resolve_user, remarks, deleted)
VALUES
('ALM-BAT-0001', '辊压机 02 辊缝压力波动 8%，超出 ±5% 控制要求', 'CRITICAL', 'PRESSURE_FLUCTUATION',
 'DEV-011', '辊压机 02', 'ACTIVE', NOW() - INTERVAL 40 MINUTE, NULL, NULL, NULL, NULL, '当前设备状态 ALARM', 0),
('ALM-BAT-0002', '卷绕机 01 与网关心跳中断超过 5 分钟', 'WARNING', 'COMMUNICATION_LOSS',
 'DEV-004', '卷绕机 01', 'ACTIVE', NOW() - INTERVAL 12 MINUTE, NULL, NULL, NULL, NULL, '当前设备状态 OFFLINE', 0),
('ALM-BAT-0003', '分容柜 01 进入维护模式，测量程序已锁定', 'INFO', 'MAINTENANCE_MODE',
 'DEV-008', '分容柜 01', 'ACKNOWLEDGED', NOW() - INTERVAL 3 HOUR, NOW() - INTERVAL 2 HOUR, 'zhaoliu',
 NULL, NULL, '当前设备状态 MAINTENANCE', 0),
('ALM-BAT-0004', '涂布机 01 涂布面密度连续 5 点偏离中心线，疑似浆料粘度变化', 'CRITICAL', 'PROCESS_DEVIATION',
 'DEV-001', '涂布机 01', 'RESOLVED', NOW() - INTERVAL 6 DAY, NOW() - INTERVAL 6 DAY + INTERVAL 8 MINUTE,
 'zhangsan', NOW() - INTERVAL 6 DAY + INTERVAL 55 MINUTE, 'zhangsan', '调整匀浆粘度后复测正常', 0),
('ALM-BAT-0005', '辊压机 01 压实密度 2.36g/cm³，低于下限 2.40g/cm³', 'WARNING', 'PROCESS_DEVIATION',
 'DEV-002', '辊压机 01', 'RESOLVED', NOW() - INTERVAL 5 DAY, NOW() - INTERVAL 5 DAY + INTERVAL 5 MINUTE,
 'zhangsan', NOW() - INTERVAL 5 DAY + INTERVAL 40 MINUTE, 'zhangsan', '重新标定辊缝压力', 0),
('ALM-BAT-0006', '分切机 01 极片毛刺高度 0.028mm，超出上限 0.020mm', 'WARNING', 'BURR_EXCEED',
 'DEV-003', '分切机 01', 'RESOLVED', NOW() - INTERVAL 12 DAY, NOW() - INTERVAL 12 DAY + INTERVAL 10 MINUTE,
 'zhangsan', NOW() - INTERVAL 12 DAY + INTERVAL 70 MINUTE, 'zhangsan', '更换分切刀片', 0),
('ALM-BAT-0007', '激光焊接机 01 焊接功率衰减至 1720W，低于 1800W 下限', 'CRITICAL', 'WELD_POWER_LOW',
 'DEV-009', '激光焊接机 01', 'RESOLVED', NOW() - INTERVAL 9 DAY, NOW() - INTERVAL 9 DAY + INTERVAL 4 MINUTE,
 'zhangsan', NOW() - INTERVAL 9 DAY + INTERVAL 32 MINUTE, 'zhangsan', '更换焊头并重新调机', 0),
('ALM-BAT-0008', '注液机 01 单只注液节拍 58s，超出标准 45s 约 29%', 'INFO', 'CYCLE_TIME_EXCEED',
 'DEV-006', '注液机 01', 'RESOLVED', NOW() - INTERVAL 16 DAY, NULL, NULL,
 NOW() - INTERVAL 16 DAY + INTERVAL 45 MINUTE, 'lisi', '清洗注液嘴后恢复', 0),
('ALM-BAT-0009', '化成柜 01 化成温度 48℃，超出上限 45℃', 'CRITICAL', 'TEMPERATURE_HIGH',
 'DEV-007', '化成柜 01', 'RESOLVED', NOW() - INTERVAL 18 DAY, NOW() - INTERVAL 18 DAY + INTERVAL 3 MINUTE,
 'zhaoliu', NOW() - INTERVAL 18 DAY + INTERVAL 25 MINUTE, 'zhaoliu', '冷媒压力不足，补冷媒后恢复', 0),
('ALM-BAT-0010', '化成柜 01 电压采样异常，通道 12 读数跳变', 'WARNING', 'SENSOR_ABNORMAL',
 'DEV-007', '化成柜 01', 'RESOLVED', NOW() - INTERVAL 22 DAY, NOW() - INTERVAL 22 DAY + INTERVAL 6 MINUTE,
 'zhaoliu', NOW() - INTERVAL 22 DAY + INTERVAL 90 MINUTE, 'zhaoliu', '更换采样线束', 0),
('ALM-BAT-0011', '分容柜 01 容量分档结果与 OCV 不一致，疑似设备漂移', 'WARNING', 'PROCESS_DEVIATION',
 'DEV-008', '分容柜 01', 'RESOLVED', NOW() - INTERVAL 11 DAY, NULL, NULL,
 NOW() - INTERVAL 11 DAY + INTERVAL 120 MINUTE, 'zhaoliu', '重新标定', 0),
('ALM-BAT-0012', '涂布机 02 烘箱温度分区偏差 7℃，超出 ±3℃ 要求（LFP 烘箱 95℃）', 'WARNING', 'TEMPERATURE_HIGH',
 'DEV-010', '涂布机 02', 'RESOLVED', NOW() - INTERVAL 8 DAY, NOW() - INTERVAL 8 DAY + INTERVAL 2 MINUTE,
 'zhangsan', NOW() - INTERVAL 8 DAY + INTERVAL 50 MINUTE, 'zhangsan', '更换热电偶', 0),
('ALM-BAT-0013', '包装线 01 视觉检测连续 3 件 NG，自动停线', 'CRITICAL', 'AUTO_STOP',
 'DEV-012', '包装线 01', 'RESOLVED', NOW() - INTERVAL 14 DAY, NOW() - INTERVAL 14 DAY + INTERVAL 1 MINUTE,
 'zhangsan', NOW() - INTERVAL 14 DAY + INTERVAL 18 MINUTE, 'zhangsan', '光源老化，更换后恢复', 0),
('ALM-BAT-0014', '模组激光焊接线 01 焊缝气孔率 1.2%，超出 0.5% 上限', 'CRITICAL', 'WELD_DEFECT',
 'DEV-013', '模组激光焊接线 01', 'RESOLVED', NOW() - INTERVAL 7 DAY, NOW() - INTERVAL 7 DAY + INTERVAL 5 MINUTE,
 'zhangsan', NOW() - INTERVAL 7 DAY + INTERVAL 75 MINUTE, 'zhangsan', '保护气流量不足', 0),
('ALM-BAT-0015', '气密检测台 01 泄漏率 1.8mL/min，超出上限 1.0mL/min', 'WARNING', 'LEAK_RATE_HIGH',
 'DEV-017', '气密检测台 01', 'RESOLVED', NOW() - INTERVAL 4 DAY, NOW() - INTERVAL 4 DAY + INTERVAL 7 MINUTE,
 'zhaoliu', NOW() - INTERVAL 4 DAY + INTERVAL 65 MINUTE, 'zhaoliu', '密封圈更换', 0),
('ALM-BAT-0016', '叠片机 02 Z 轴伺服过载，已触发急停', 'CRITICAL', 'SERVO_OVERLOAD',
 'DEV-B001', '叠片机 02', 'RESOLVED', NOW() - INTERVAL 20 DAY, NOW() - INTERVAL 20 DAY + INTERVAL 2 MINUTE,
 'lisi', NOW() - INTERVAL 20 DAY + INTERVAL 55 MINUTE, 'lisi', '导轨润滑不足', 0),
('ALM-BAT-0017', '注液机 02 注液量偏差 12g，超出 ±8g 要求（314Ah 标称 400g）', 'WARNING', 'PROCESS_DEVIATION',
 'DEV-B003', '注液机 02', 'RESOLVED', NOW() - INTERVAL 25 DAY, NULL, NULL,
 NOW() - INTERVAL 25 DAY + INTERVAL 100 MINUTE, 'lisi', '校准计量泵', 0),
('ALM-BAT-0018', '分选机 01 OCV 分档阈值漂移，判定结果需复核', 'INFO', 'CALIBRATION_DUE',
 'DEV-018', '分选机 01', 'RESOLVED', NOW() - INTERVAL 27 DAY, NULL, NULL,
 NOW() - INTERVAL 27 DAY + INTERVAL 2 HOUR, 'zhaoliu', '周期校准完成', 0),
('ALM-BAT-0019', 'BMS 装配台 01 采样线束阻抗偏高，疑似压接不良', 'WARNING', 'PROCESS_DEVIATION',
 'DEV-016', 'BMS 装配台 01', 'RESOLVED', NOW() - INTERVAL 3 DAY, NOW() - INTERVAL 3 DAY + INTERVAL 9 MINUTE,
 'lisi', NOW() - INTERVAL 3 DAY + INTERVAL 44 MINUTE, 'lisi', '重新压接', 0),
('ALM-BAT-0020', '模组测试台 01 绝缘耐压测试失败，耐压值 480V 击穿', 'CRITICAL', 'INSULATION_FAIL',
 'DEV-014', '模组测试台 01', 'RESOLVED', NOW() - INTERVAL 10 DAY, NOW() - INTERVAL 10 DAY + INTERVAL 6 MINUTE,
 'zhaoliu', NOW() - INTERVAL 10 DAY + INTERVAL 130 MINUTE, 'zhaoliu', '排查为蓝膜破损，返工重装', 0);

-- 把 3 条已解决告警的定位信息补全到工单（便于追溯联动演示）
UPDATE dash_alarm_event
   SET remarks = CONCAT(remarks, '；关联工单 WO-BAT-00', LPAD(1 + MOD(id, 20), 2, '0'))
 WHERE alarm_code LIKE 'ALM-BAT-%' AND status = 'RESOLVED';

-- =====================================================
-- 15. 收尾：清理临时表
-- =====================================================
DROP TEMPORARY TABLE IF EXISTS tmp_bat_ws;
DROP TEMPORARY TABLE IF EXISTS tmp_bat_order;
DROP TEMPORARY TABLE IF EXISTS tmp_bat_day;
DROP TEMPORARY TABLE IF EXISTS tmp_bat_slot;
DROP TEMPORARY TABLE IF EXISTS tmp_bat_sn;
DROP TEMPORARY TABLE IF EXISTS tmp_bat_tx;

-- =====================================================
-- 16. 自检输出（执行完可直接核对规模）
-- =====================================================
SELECT '产线'     AS 指标, COUNT(*) AS 数量 FROM mes_production_line  WHERE deleted = 0
UNION ALL SELECT '工位',      COUNT(*) FROM mes_workstation       WHERE deleted = 0
UNION ALL SELECT '设备',      COUNT(*) FROM dash_device_status     WHERE deleted = 0
UNION ALL SELECT '物料',      COUNT(*) FROM material               WHERE deleted = 0
UNION ALL SELECT 'BOM',       COUNT(*) FROM bom                    WHERE deleted = 0
UNION ALL SELECT '工艺模板',  COUNT(*) FROM proc_template          WHERE deleted = 0
UNION ALL SELECT '工序',      COUNT(*) FROM proc_step              WHERE deleted = 0
UNION ALL SELECT '工单',      COUNT(*) FROM wo_work_order          WHERE deleted = 0
UNION ALL SELECT '排产工序',  COUNT(*) FROM wo_schedule            WHERE deleted = 0
UNION ALL SELECT '报工',      COUNT(*) FROM wo_work_report         WHERE deleted = 0
UNION ALL SELECT '生产统计',  COUNT(*) FROM dash_production_stats   WHERE deleted = 0
UNION ALL SELECT 'OEE',       COUNT(*) FROM dash_oee_data          WHERE deleted = 0
UNION ALL SELECT '质检记录',  COUNT(*) FROM qms_quality_record     WHERE deleted = 0
UNION ALL SELECT '追溯节点',  COUNT(*) FROM qms_traceability       WHERE deleted = 0
UNION ALL SELECT '库存批次',  COUNT(*) FROM inventory              WHERE deleted = 0
UNION ALL SELECT '出入库流水',COUNT(*) FROM inventory_transaction   WHERE deleted = 0
UNION ALL SELECT '告警',      COUNT(*) FROM dash_alarm_event       WHERE deleted = 0;
