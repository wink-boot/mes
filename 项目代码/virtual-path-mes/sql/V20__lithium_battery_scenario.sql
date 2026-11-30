-- ========================================
-- V20: 锂电场景数据（把演示数据从「消费电子外壳」切换为「锂电池电芯/PACK」）
-- 日期: 2026-11-16
--
-- 设计原则:
--   1. **主键 / 编码一律不变**（物料 id、设备 code DEV-00x、工单 id、BOM id）
--      → V16~V19 的库存、流水、追溯、质检、告警全部保持引用有效，不破坏外键语义
--   2. **只改语义层**（名称、规格、单位、工序、参数、缺陷类型）
--      → 这是「同一套 MES 模型换到电池行业」的正确做法，不是重写
--   3. **工单 product_name 与成品物料 material_name 必须逐字一致**
--      → 否则 BomMatchMapper 的齐套校验匹配不到 BOM
--
-- 制造业态说明（面试口径）:
--   锂电池属于**混合制造**——前段（配料/涂布/辊压/分切）是卷状连续产出，
--   接近流程行业；中后段（卷绕/入壳/化成/分容/模组/PACK）按件离散。
--   因此追溯天然是**多跳谱系**：料批 → 极卷 → 电芯 → 模组 → PACK → 客户。
--
-- 幂等: 全部为 UPDATE / 临时映射表，可安全重复执行
-- 依赖: 需先执行 init.sql + V11 + V16 + V17 + V18 + V19
-- 用法: mysql -u root -p --default-character-set=utf8mb4 mes_db < V20__lithium_battery_scenario.sql
-- ========================================

USE mes_db;
SET NAMES utf8mb4;

-- =====================================================
-- 1. 生产线 / 工位（电池三段工艺）
-- =====================================================
UPDATE mes_production_line SET line_name = '电芯前段线（极片）' WHERE id = 1;
UPDATE mes_production_line SET line_name = '电芯后段线（化成分容）' WHERE id = 2;

UPDATE mes_workstation SET workstation_name = '涂布工位'     WHERE id = 1;
UPDATE mes_workstation SET workstation_name = '辊压分切工位' WHERE id = 2;
UPDATE mes_workstation SET workstation_name = '卷绕工位'     WHERE id = 3;
UPDATE mes_workstation SET workstation_name = '化成工位'     WHERE id = 4;

-- =====================================================
-- 2. 设备主数据（编码保持 DEV-00x，仅换名称/类型）
--    保持编码不变的原因：V18 告警、V19 追溯、WPF 模拟器订阅 topic 都按 code 关联
-- =====================================================
UPDATE dash_device_status SET device_name = '涂布机 01',      device_type = 'COATING'   WHERE device_code = 'DEV-001';
UPDATE dash_device_status SET device_name = '辊压机 01',      device_type = 'CALENDER'  WHERE device_code = 'DEV-002';
UPDATE dash_device_status SET device_name = '分切机 01',      device_type = 'SLITTING'  WHERE device_code = 'DEV-003';
UPDATE dash_device_status SET device_name = '卷绕机 01',      device_type = 'WINDING'   WHERE device_code = 'DEV-004';
UPDATE dash_device_status SET device_name = '叠片机 01',      device_type = 'STACKING'  WHERE device_code = 'DEV-005';
UPDATE dash_device_status SET device_name = '注液机 01',      device_type = 'FILLING'   WHERE device_code = 'DEV-006';
UPDATE dash_device_status SET device_name = '化成柜 01',      device_type = 'FORMATION' WHERE device_code = 'DEV-007';
UPDATE dash_device_status SET device_name = '分容柜 01',      device_type = 'GRADING'   WHERE device_code = 'DEV-008';
UPDATE dash_device_status SET device_name = '激光焊接机 01', device_type = 'WELDING'  WHERE device_code = 'DEV-009';
UPDATE dash_device_status SET device_name = '涂布机 02',      device_type = 'COATING'   WHERE device_code = 'DEV-010';
UPDATE dash_device_status SET device_name = '辊压机 02',      device_type = 'CALENDER'  WHERE device_code = 'DEV-011';
UPDATE dash_device_status SET device_name = '包装线 01',      device_type = 'PACKING'   WHERE device_code = 'DEV-012';

-- 兜底：其他来源（手工创建/旧演示）残留的 CNC 类设备一并换名
UPDATE dash_device_status SET device_name = '叠片机 02',  device_type = 'STACKING'  WHERE device_code = 'DEV-B001';
UPDATE dash_device_status SET device_name = '叠片机 03',  device_type = 'STACKING'  WHERE device_code = 'DEV-B002';
UPDATE dash_device_status SET device_name = '注液机 02',  device_type = 'FILLING'   WHERE device_code = 'DEV-B003';

-- =====================================================
-- =====================================================
-- 3. 物料主数据（储能磷酸铁锂体系）
--    RAW = 电池原材料，SEMI = 浆料/极片/裸电芯，FINISHED = 电芯/模组/PACK
--    产品线：314Ah / 280Ah 方形铝壳储能电芯 → 1P52S 模组 → 液冷 PACK → 417kWh 电池簇
-- =====================================================
-- 原材料
UPDATE material SET material_code='RAW-LFP-01', material_name='正极材料 磷酸铁锂 LFP', material_type='RAW', unit='kg',
       spec='碳包覆 LFP D50 1.2μm', default_price=42.00, min_stock=200, max_stock=5000,
       description='储能级 LFP，比容量约 155mAh/g，循环寿命 8000 次以上' WHERE id=1;

UPDATE material SET material_code='RAW-AG-GR', material_name='负极材料 人造石墨', material_type='RAW', unit='kg',
       spec='石墨化度 93% D50 12μm', default_price=58.00, min_stock=200, max_stock=5000,
       description='人造石墨负极，容量约 350mAh/g' WHERE id=2;

UPDATE material SET material_code='RAW-SEP-16', material_name='隔膜 湿法PE', material_type='RAW', unit='m²',
       spec='PE 16μm 陶瓷涂覆', default_price=3.80, min_stock=5000, max_stock=100000,
       description='湿法隔膜，单面陶瓷涂覆' WHERE id=3;

UPDATE material SET material_code='RAW-ELY-1M', material_name='电解液 LiPF6', material_type='RAW', unit='kg',
       spec='1.0mol/L EC:EMC:DMC=3:5:2', default_price=48.00, min_stock=100, max_stock=3000,
       description='六氟磷酸锂体系，含水量＜20ppm' WHERE id=4;

UPDATE material SET material_code='RAW-AL-FOIL', material_name='铝箔 集流体', material_type='RAW', unit='m',
       spec='12μm 电池级', default_price=2.10, min_stock=2000, max_stock=50000,
       description='正极集流体，抗拉强度≥180MPa' WHERE id=5;

UPDATE material SET material_code='RAW-CU-FOIL', material_name='铜箔 集流体', material_type='RAW', unit='m',
       spec='6μm 双面光', default_price=3.90, min_stock=1500, max_stock=40000,
       description='负极集流体' WHERE id=6;

UPDATE material SET material_code='RAW-CAN-314', material_name='方形铝壳 314Ah', material_type='RAW', unit='个',
       spec='铝合金 0.6mm 激光封口', default_price=12.50, min_stock=2000, max_stock=60000,
       description='方形储能电芯壳体' WHERE id=7;

UPDATE material SET material_code='RAW-TAB-AL', material_name='极耳 铝带', material_type='RAW', unit='m',
       spec='0.2×30mm 纯铝', default_price=1.60, min_stock=1000, max_stock=30000,
       description='正极极耳' WHERE id=8;

-- 半成品（电池三段工艺的中间形态）
UPDATE material SET material_code='SEMI-SLURRY-C', material_name='正极浆料 LFP', material_type='SEMI', unit='kg',
       spec='固含量 66% 粘度 3200mPa·s', default_price=96.00, min_stock=50, max_stock=1000,
       description='搅拌后待涂布的 LFP 浆料' WHERE id=9;

UPDATE material SET material_code='SEMI-SLURRY-A', material_name='负极浆料', material_type='SEMI', unit='kg',
       spec='固含量 52% 粘度 2600mPa·s', default_price=72.00, min_stock=50, max_stock=1000,
       description='搅拌后待涂布的石墨浆料' WHERE id=10;

UPDATE material SET material_code='SEMI-JR-01', material_name='裸电芯（卷芯）', material_type='SEMI', unit='个',
       spec='JR-314Ah', default_price=58.00, min_stock=200, max_stock=8000,
       description='卷绕后待入壳注液的裸电芯' WHERE id=11;

UPDATE material SET material_code='SEMI-CELL-F', material_name='化成电芯（未分容）', material_type='SEMI', unit='个',
       spec='注液化成完成 待分容', default_price=118.00, min_stock=200, max_stock=8000,
       description='化成后待分容的电芯' WHERE id=12;

-- 成品（material_name 必须与 wo_work_order.product_name 逐字一致）
UPDATE material SET material_code='FIN-CELL-314', material_name='方形铝壳储能电芯 314Ah', material_type='FINISHED', unit='个',
       spec='314Ah', default_price=165.00, min_stock=500, max_stock=20000,
       description='LFP 3.2V 314Ah 1004.8Wh 储能级，循环 8000 次' WHERE id=13;

UPDATE material SET material_code='FIN-CELL-280', material_name='方形铝壳储能电芯 280Ah', material_type='FINISHED', unit='个',
       spec='280Ah', default_price=152.00, min_stock=500, max_stock=20000,
       description='LFP 3.2V 280Ah 896Wh 储能级' WHERE id=14;

UPDATE material SET material_code='FIN-CELL-100', material_name='户用储能电芯 100Ah', material_type='FINISHED', unit='个',
       spec='100Ah', default_price=58.00, min_stock=500, max_stock=20000,
       description='LFP 3.2V 100Ah 320Wh 户用储能' WHERE id=15;

UPDATE material SET material_code='FIN-CELL-314L', material_name='长循环储能电芯 314Ah', material_type='FINISHED', unit='个',
       spec='314Ah-12000cyc', default_price=178.00, min_stock=300, max_stock=12000,
       description='LFP 3.2V 314Ah 循环 12000 次，工商业储能' WHERE id=16;

UPDATE material SET material_code='FIN-CELL-60P', material_name='软包储能电芯 60Ah', material_type='FINISHED', unit='个',
       spec='60Ah', default_price=44.00, min_stock=200, max_stock=6000,
       description='LFP 3.2V 60Ah 192Wh 便携储能' WHERE id=17;

UPDATE material SET material_code='FIN-MOD-1P52S', material_name='储能模组 1P52S', material_type='FINISHED', unit='个',
       spec='1P52S-314Ah', default_price=8900.00, min_stock=50, max_stock=2000,
       description='52 串 314Ah 模组 166.4V 52.3kWh' WHERE id=18;

UPDATE material SET material_code='FIN-PACK-52K', material_name='液冷储能 PACK 1P52S', material_type='FINISHED', unit='套',
       spec='1P52S-52.3kWh', default_price=11800.00, min_stock=20, max_stock=500,
       description='工商业液冷储能电池包 52.3kWh' WHERE id=19;

UPDATE material SET material_code='FIN-RACK-417K', material_name='储能电池簇 417kWh', material_type='FINISHED', unit='簇',
       spec='1P416S-417kWh', default_price=93000.00, min_stock=5, max_stock=100,
       description='8 个液冷 PACK 串接的 417kWh 电池簇，1500V 直流侧' WHERE id=20;

-- 辅助材料
UPDATE material SET material_code='SUP-GLUE-01', material_name='导热结构胶', material_type='SUPPLY', unit='桶',
       spec='5kg/桶 双组分 导热1.5W/mK', default_price=320.00, min_stock=10, max_stock=100,
       description='模组/PACK 导热固定' WHERE id=21;

UPDATE material SET material_code='SUP-FILM-01', material_name='绝缘蓝膜', material_type='SUPPLY', unit='m',
       spec='0.1mm PET 蓝膜', default_price=2.60, min_stock=1000, max_stock=30000,
       description='电芯外绝缘包覆' WHERE id=22;

UPDATE material SET material_code='SUP-GLOVE-01', material_name='防静电手套', material_type='SUPPLY', unit='双',
       spec='L码 无尘级', default_price=3.00, min_stock=500, max_stock=10000,
       description='车间劳保' WHERE id=23;

-- =====================================================
-- 4. BOM（储能 LFP 产品线；明细统一由 V21 按每张 BOM 重建）
-- =====================================================
UPDATE bom SET bom_code='BOM-CELL314-V1', bom_name='方形铝壳储能电芯 314Ah BOM',
       description='314Ah 储能电芯标准配方（LFP/石墨/隔膜/电解液/铝壳）' WHERE id=1;
UPDATE bom SET bom_code='BOM-CELL280-V1', bom_name='方形铝壳储能电芯 280Ah BOM',
       description='280Ah 储能电芯标准配方' WHERE id=2;
UPDATE bom SET bom_code='BOM-CELL100-V1', bom_name='户用储能电芯 100Ah BOM',
       description='100Ah 户用储能电芯配方' WHERE id=3;
UPDATE bom SET bom_code='BOM-CELL314L-V1', bom_name='长循环储能电芯 314Ah BOM',
       description='12000 次循环 314Ah 工商业储能电芯配方' WHERE id=4;
UPDATE bom SET bom_code='BOM-CELL60P-V1', bom_name='软包储能电芯 60Ah BOM',
       description='60Ah 软包储能电芯配方' WHERE id=5;
UPDATE bom SET bom_code='BOM-MOD52S-V1', bom_name='储能模组 1P52S BOM',
       description='52 只 314Ah 电芯 + 汇流排 + 绝缘件' WHERE id=6;
UPDATE bom SET bom_code='BOM-PACK52K-V1', bom_name='液冷储能 PACK 1P52S BOM',
       description='1 个模组 + 液冷板 + BMS 从控 + 箱体' WHERE id=7;
UPDATE bom SET bom_code='BOM-RACK417K-V1', bom_name='储能电池簇 417kWh BOM',
       description='8 个液冷 PACK + 簇级 BMS + 高压箱 + 消防' WHERE id=8;

-- =====================================================
-- 5. 工艺模板与工序
--    模板 id 与 wo_work_order.process_template_id 的引用保持一致
-- =====================================================
UPDATE proc_template SET template_name='电芯前段工艺（极片）', template_code='CELL-FRONT',
       product_model='314Ah', status='PUBLISHED',
       description='配料→涂布→辊压→分切，产出极片卷' WHERE id=1;
UPDATE proc_template SET template_name='电芯中段工艺（装配）', template_code='CELL-MID',
       product_model='通用方形', status='PUBLISHED',
       description='卷绕→入壳→焊接→烘烤，产出裸电芯' WHERE id=2;
UPDATE proc_template SET template_name='电芯后段工艺（化成）', template_code='CELL-BACK',
       product_model='通用', status='PUBLISHED',
       description='注液→化成→分容→分选，产出成品电芯' WHERE id=3;
UPDATE proc_template SET template_name='模组装配工艺', template_code='MOD-ASSY',
       product_model='1P52S', status='PUBLISHED',
       description='电芯配组→叠装焊接→模组测试' WHERE id=4;
UPDATE proc_template SET template_name='PACK 总装工艺', template_code='PACK-ASSY',
       product_model='1P52S', status='PUBLISHED',
       description='模组入箱→BMS 装配→气密老化' WHERE id=5;
UPDATE proc_template SET template_name='来料检验工艺', template_code='IQC-STD',
       product_model='通用', status='DRAFT',
       description='正负极材料/隔膜/电解液来料检验标准' WHERE id=6;

-- 工序：先删后插（proc_step 无唯一键，且 V11 可能未执行导致表为空；
-- 「先删后插」保证无论环境是哪种状态，结果都一致且可重复执行）
-- 只重建模板 1~5，模板 6（来料检验，DRAFT）和手工创建的模板不动
DELETE FROM proc_step WHERE template_id BETWEEN 1 AND 5;

INSERT INTO proc_step (template_id, step_no, step_name, step_desc, duration_min, sequence, deleted) VALUES
-- 模板 1：电芯前段（极片）
(1, 1, '涂布',     'LFP/石墨浆料涂覆于集流体，控制面密度与一致性', 480, 1, 0),
(1, 2, '辊压',     '压实极片至目标压实密度，控制厚度一致性',       240, 2, 0),
(1, 3, '分切',     '极片分切至目标宽度，控制毛刺高度',             180, 3, 0),
(1, 4, '极片检验', '面密度/压实密度/毛刺/外观检验',                60,  4, 0),
-- 模板 2：电芯中段（装配）
(2, 1, '卷绕',     '正负极片与隔膜卷绕成方形卷芯',                 180, 1, 0),
(2, 2, '入壳焊接', '卷芯入铝壳、极耳激光焊接、封口',               240, 2, 0),
(2, 3, '电芯烘烤', '真空烘烤除水分，控制水分＜300ppm',             90,  3, 0),
-- 模板 3：电芯后段（化成）
(3, 1, '注液',     '真空注液并称重，控制注液量偏差',               120, 1, 0),
(3, 2, '化成',     '小电流预充化成，形成 SEI 膜',                 240, 2, 0),
(3, 3, '分容',     '充放电测容量，按容量分档',                     90,  3, 0),
(3, 4, '分选包装', '按 OCV/IR/容量分选并包装入库',                 60,  4, 0),
-- 模板 4：模组装配
(4, 1, '电芯配组', '按内阻/容量配组，控制一致性',                  60,  1, 0),
(4, 2, '叠装焊接', '电芯叠装入支架、激光焊接汇流排',               120, 2, 0),
(4, 3, '模组测试', '模组电压/内阻/绝缘耐压测试',                   90,  3, 0),
-- 模板 5：PACK 总装
(5, 1, '模组入箱', '模组装入液冷箱体、导热胶灌封',                 90,  1, 0),
(5, 2, 'BMS 装配', 'BMS 从控安装、线束连接、绝缘检测',             120, 2, 0),
(5, 3, '气密老化', '气密性测试 + 高温老化 + 出货检验',             180, 3, 0);

-- =====================================================
-- 6. 工艺参数（质量判定与 SPC 规格限的来源；LFP 体系规格）
-- =====================================================
-- 模板 1：涂布/辊压/分切/检验
UPDATE proc_parameter SET param_name='涂布面密度',   param_code='areal_density',      min_value=16.0, max_value=20.0, param_value='18.0', unit='mg/cm²', sort_order=1 WHERE template_id=1 AND param_code IN ('spindle_speed','areal_density');
UPDATE proc_parameter SET param_name='涂布速度',     param_code='coating_speed',      min_value=15.0, max_value=45.0, param_value='25.0', unit='m/min',  sort_order=2 WHERE template_id=1 AND param_code IN ('feed_rate','coating_speed');
UPDATE proc_parameter SET param_name='压实密度',     param_code='compaction_density', min_value=2.40, max_value=2.70, param_value='2.55', unit='g/cm³',  sort_order=3 WHERE template_id=1 AND param_code IN ('cut_depth','compaction_density');
UPDATE proc_parameter SET param_name='极片毛刺高度', param_code='burr_height',        min_value=0.0,  max_value=0.02, param_value='0.010', unit='mm',    sort_order=4 WHERE template_id=1 AND param_code IN ('coolant_flow','burr_height');

-- 模板 2：中段
UPDATE proc_parameter SET param_name='卷绕张力', param_code='winding_tension', min_value=8.0,  max_value=15.0,  param_value='11.0', unit='N',   sort_order=1 WHERE template_id=2 AND param_code IN ('spindle_speed','winding_tension');
UPDATE proc_parameter SET param_name='焊接功率', param_code='weld_power',      min_value=1500, max_value=3000,  param_value='2200', unit='W',   sort_order=2 WHERE template_id=2 AND param_code IN ('feed_rate','weld_power');
UPDATE proc_parameter SET param_name='水分含量', param_code='moisture',        min_value=0.0,  max_value=300.0, param_value='180',  unit='ppm', sort_order=3 WHERE template_id=2 AND param_code IN ('cut_depth','moisture');

-- 模板 3：后段（314Ah 注液量约 400g）
UPDATE proc_parameter SET param_name='注液量',   param_code='electrolyte_weight', min_value=380.0, max_value=420.0, param_value='400.0', unit='g',  sort_order=1 WHERE template_id=3 AND param_code IN ('assembly_pressure','electrolyte_weight');
UPDATE proc_parameter SET param_name='化成电流', param_code='formation_current',  min_value=0.05,  max_value=0.20,  param_value='0.10',  unit='C',  sort_order=2 WHERE template_id=3 AND param_code IN ('torque','formation_current');
UPDATE proc_parameter SET param_name='化成温度', param_code='formation_temp',     min_value=25.0,  max_value=45.0,  param_value='35.0',  unit='℃', sort_order=3 WHERE template_id=3 AND param_code IN ('temperature','formation_temp');

-- =====================================================
-- 7. 工单（product_name 必须与 material.material_name 逐字一致）
-- =====================================================
UPDATE wo_work_order SET product_name='方形铝壳储能电芯 314Ah', product_model='314Ah'          WHERE id=1;
UPDATE wo_work_order SET product_name='方形铝壳储能电芯 280Ah', product_model='280Ah'          WHERE id=2;
UPDATE wo_work_order SET product_name='户用储能电芯 100Ah',     product_model='100Ah'          WHERE id=3;
UPDATE wo_work_order SET product_name='长循环储能电芯 314Ah',   product_model='314Ah-12000cyc' WHERE id=4;
UPDATE wo_work_order SET product_name='软包储能电芯 60Ah',      product_model='60Ah'           WHERE id=5;
UPDATE wo_work_order SET product_name='储能模组 1P52S',         product_model='1P52S-314Ah'    WHERE id=6;
UPDATE wo_work_order SET product_name='液冷储能 PACK 1P52S',    product_model='1P52S-52.3kWh'  WHERE id=7;
UPDATE wo_work_order SET product_name='储能电池簇 417kWh',      product_model='1P416S-417kWh'  WHERE id=8;

-- 兜底：手工创建/旧演示残留的电子外壳类工单（BOM 匹配会为 NULL，不影响追溯）
UPDATE wo_work_order SET product_name='方形铝壳储能电芯 314Ah', product_model='314Ah'
 WHERE product_name IN ('电脑壳', '手机壳', '智能手表表壳', '平板电脑外壳', '蓝牙耳机外壳',
                        '笔记本电脑外壳', '智能音箱外壳', '无线充电器', 'VR头盔外壳');

-- 8. 批次号重写
--    原则：**新批次号是旧批次号的纯函数**（同一个旧串必然映射到同一个新串）。
--    这样 inventory / inventory_transaction / qms_traceability 三张表
--    无论执行顺序如何，结果都一致，且天然可重复执行。
--      B20260901    → LOT-20260901     （原材料/半成品来料批）
--      FG-IP16-0920 → PACK-IP16-0920   （成品批）
-- =====================================================
UPDATE inventory SET batch_no = CASE
        WHEN batch_no LIKE 'FG-%' THEN CONCAT('PACK-', SUBSTRING(batch_no, 4))
        WHEN batch_no LIKE 'B%'   THEN CONCAT('LOT-',  SUBSTRING(batch_no, 2))
        ELSE batch_no END
 WHERE batch_no IS NOT NULL AND batch_no NOT LIKE 'LOT-%' AND batch_no NOT LIKE 'PACK-%';

UPDATE inventory_transaction SET batch_no = CASE
        WHEN batch_no LIKE 'FG-%' THEN CONCAT('PACK-', SUBSTRING(batch_no, 4))
        WHEN batch_no LIKE 'B%'   THEN CONCAT('LOT-',  SUBSTRING(batch_no, 2))
        ELSE batch_no END
 WHERE batch_no IS NOT NULL AND batch_no NOT LIKE 'LOT-%' AND batch_no NOT LIKE 'PACK-%';

UPDATE qms_traceability SET material_batch_no = CASE
        WHEN material_batch_no LIKE 'FG-%' THEN CONCAT('PACK-', SUBSTRING(material_batch_no, 4))
        WHEN material_batch_no LIKE 'B%'   THEN CONCAT('LOT-',  SUBSTRING(material_batch_no, 2))
        ELSE material_batch_no END
 WHERE material_batch_no IS NOT NULL
   AND material_batch_no NOT LIKE 'LOT-%' AND material_batch_no NOT LIKE 'PACK-%';

-- 追溯快照 JSON 里的批次号字段同步
UPDATE qms_traceability
   SET param_snapshot = REPLACE(param_snapshot, '"materialBatchNo":"B20', '"materialBatchNo":"LOT-20')
 WHERE param_snapshot LIKE '%"materialBatchNo":"B20%';

-- 流水备注里的工序名同步为电池口径
UPDATE inventory_transaction SET remark = REPLACE(remark, 'CNC 工序产出入库', '涂布工序产出入库') WHERE remark LIKE '%CNC 工序产出入库%';
UPDATE inventory_transaction SET remark = REPLACE(remark, '喷涂工序产出入库', '卷绕工序产出入库') WHERE remark LIKE '%喷涂工序产出入库%';
UPDATE inventory_transaction SET remark = REPLACE(remark, 'SMT 产线产出入库', '注液工序产出入库') WHERE remark LIKE '%SMT 产线产出入库%';
UPDATE inventory_transaction SET remark = REPLACE(remark, '组装线产出入库', '化成工序产出入库')   WHERE remark LIKE '%组装线产出入库%';

-- =====================================================
-- 9. 追溯链路：工序名按「工单所属工艺模板」精确映射
--    V19 播种时用的是旧工序名，这里按模板分批改，避免同名工序跨模板串味
-- =====================================================
-- 模板 1（电芯前段）：CNC粗加工/CNC精加工/表面处理/成品检验
UPDATE qms_traceability t
  JOIN wo_work_order o ON o.id = t.work_order_id
   SET t.process_step = CASE t.process_step
       WHEN 'CNC粗加工' THEN '涂布'
       WHEN 'CNC精加工' THEN '辊压'
       WHEN '表面处理'  THEN '分切'
       WHEN '成品检验'  THEN '极片检验'
       ELSE t.process_step END
 WHERE o.process_template_id = 1;

-- 模板 2（电芯中段）：下料/CNC加工/去毛刺
UPDATE qms_traceability t
  JOIN wo_work_order o ON o.id = t.work_order_id
   SET t.process_step = CASE t.process_step
       WHEN '下料'    THEN '卷绕'
       WHEN 'CNC加工' THEN '入壳焊接'
       WHEN '去毛刺'  THEN '电芯烘烤'
       ELSE t.process_step END
 WHERE o.process_template_id = 2;

-- 模板 3（电芯后段）：预组装/整机装配/功能测试/包装入库
UPDATE qms_traceability t
  JOIN wo_work_order o ON o.id = t.work_order_id
   SET t.process_step = CASE t.process_step
       WHEN '预组装'   THEN '注液'
       WHEN '整机装配' THEN '化成'
       WHEN '功能测试' THEN '分容'
       WHEN '包装入库' THEN '分选包装'
       ELSE t.process_step END
 WHERE o.process_template_id = 3;

-- 9.5 追溯节点的设备归属校正
--   V19 播种时按旧 CNC 工序挂设备（如「表面处理」挂阳极氧化线），
--   换成电池工序后会出现「涂布挂在分切机上」这类一眼错的对应关系。
--   按工序重新指定设备：每道工序只能落在真正执行它的设备上。
UPDATE qms_traceability t
   SET t.equipment_id = (
       SELECT d.id FROM dash_device_status d
        WHERE d.device_code = CASE t.process_step
                  WHEN '涂布'      THEN 'DEV-001'   -- 涂布机 01
                  WHEN '辊压'      THEN 'DEV-002'   -- 辊压机 01
                  WHEN '分切'      THEN 'DEV-003'   -- 分切机 01
                  WHEN '极片检验'  THEN 'DEV-003'   -- 分切后在线检验
                  WHEN '卷绕'      THEN 'DEV-004'   -- 卷绕机 01
                  WHEN '入壳焊接'  THEN 'DEV-009'   -- 激光焊接机 01
                  WHEN '电芯烘烤'  THEN 'DEV-006'   -- 注液机自带烘烤腔
                  WHEN '注液'      THEN 'DEV-006'   -- 注液机 01
                  WHEN '化成'      THEN 'DEV-007'   -- 化成柜 01
                  WHEN '分容'      THEN 'DEV-008'   -- 分容柜 01
                  WHEN '分选包装'  THEN 'DEV-012'   -- 包装线 01
                  WHEN '电芯配组'  THEN 'DEV-008'   -- 分容后配组
                  WHEN '叠装焊接'  THEN 'DEV-009'   -- 激光焊接机 01
                  WHEN '模组测试'  THEN 'DEV-012'   -- 测试工位并入包装线
                  WHEN '模组入箱'  THEN 'DEV-012'   -- 包装线 01
                  WHEN 'BMS 装配'  THEN 'DEV-012'   -- 包装线 01
                  WHEN '气密老化'  THEN 'DEV-012'   -- 包装线 01
                  ELSE 'DEV-001' END
        LIMIT 1)
 WHERE t.process_step IN ('涂布','辊压','分切','极片检验','卷绕','入壳焊接','电芯烘烤',
                          '注液','化成','分容','分选包装','电芯配组','叠装焊接',
                          '模组测试','模组入箱','BMS 装配','气密老化');

-- 参数快照：**整行重建**，而不是在旧 JSON 上打补丁。
--   理由：V19 的快照里混了 CNC 的键名/量级，逐个 REPLACE 会留下残留键和
--   JSON null；按「工序 → 该工序真正采集的参数」重建，结果唯一且幂等。
--   step 取同行 process_step（上面已按模板精确映射，避免「表面处理」歧义）。
UPDATE qms_traceability t
   SET t.param_snapshot = JSON_OBJECT(
           'step',            t.process_step,
           'quantity',        1,
           'materialBatchNo', COALESCE(t.material_batch_no, ''),
           'equipmentCode',   COALESCE((SELECT d.device_code FROM dash_device_status d WHERE d.id = t.equipment_id), ''),
           'reportTime',      DATE_FORMAT(t.create_time, '%Y-%m-%d %H:%i:%s'),
           'params', CASE t.process_step
               WHEN '涂布'     THEN JSON_OBJECT('arealDensity',      18.0 + ROUND((RAND()-0.5)*0.8, 2),
                                                'coatingSpeed',      26.0 + ROUND((RAND()-0.5)*4.0, 1))
               WHEN '辊压'     THEN JSON_OBJECT('compactionDensity', 2.55 + ROUND((RAND()-0.5)*0.06, 3),
                                                'rollPressure',      45.0 + ROUND((RAND()-0.5)*4.0, 1))
               WHEN '分切'     THEN JSON_OBJECT('burrHeight',        0.010 + ROUND((RAND()-0.5)*0.006, 4),
                                                'slitWidth',         82.0 + ROUND((RAND()-0.5)*0.6, 2))
               WHEN '极片检验' THEN JSON_OBJECT('checkItems', JSON_ARRAY('面密度','压实密度','毛刺高度','外观'),
                                                'sampleQty',  5)
               WHEN '卷绕'     THEN JSON_OBJECT('windingTension',    11.0 + ROUND((RAND()-0.5)*2.0, 1),
                                                'windingSpeed',      2.4 + ROUND((RAND()-0.5)*0.2, 2))
               WHEN '入壳焊接' THEN JSON_OBJECT('weldPower',       2200.0 + ROUND((RAND()-0.5)*90.0, 0),
                                                'weldDuration',      35.0 + ROUND((RAND()-0.5)*4.0, 1))
               WHEN '电芯烘烤' THEN JSON_OBJECT('moisture',        180.0 + ROUND((RAND()-0.5)*40.0, 0),
                                                'vacuumKPa',        -95.0 + ROUND((RAND()-0.5)*2.0, 1))
               WHEN '注液'     THEN JSON_OBJECT('electrolyteWeight', 400.0 + ROUND((RAND()-0.5)*8.0, 1),
                                                'fillTimeSec',       42.0 + ROUND((RAND()-0.5)*4.0, 1))
               WHEN '化成'     THEN JSON_OBJECT('formationCurrent',  0.10 + ROUND((RAND()-0.5)*0.04, 3),
                                                'formationTemp',    35.0 + ROUND((RAND()-0.5)*4.0, 1))
               WHEN '分容'     THEN JSON_OBJECT('dischargeCapacity', 314.0 + ROUND((RAND()-0.5)*6.0, 1),
                                                'internalResistance', 0.18 + ROUND((RAND()-0.5)*0.03, 3))
               WHEN '分选包装' THEN JSON_OBJECT('testItems', JSON_ARRAY('OCV','IR','容量'),
                                                'gradeCount', 3)
               WHEN '电芯配组' THEN JSON_OBJECT('irSpread',         0.05 + ROUND((RAND()-0.5)*0.01, 3),
                                                'capacitySpread',    1.5 + ROUND((RAND()-0.5)*0.2, 2))
               WHEN '叠装焊接' THEN JSON_OBJECT('laserPower',     1200.0 + ROUND((RAND()-0.5)*60.0, 0),
                                                'weldPullForce',    450.0 + ROUND((RAND()-0.5)*40.0, 0))
               WHEN '模组测试' THEN JSON_OBJECT('moduleVoltage',  166.4 + ROUND((RAND()-0.5)*0.6, 2),
                                                'insulationMΩ',    500.0 + ROUND((RAND()-0.5)*50.0, 0))
               WHEN '模组入箱' THEN JSON_OBJECT('glueWeight',       520.0 + ROUND((RAND()-0.5)*30.0, 0),
                                                'torqueNm',          8.0 + ROUND((RAND()-0.5)*0.6, 1))
               WHEN 'BMS 装配' THEN JSON_OBJECT('harnessCheck',     'PASS', 'insulationTest', 'PASS')
               WHEN '气密老化' THEN JSON_OBJECT('leakRate',        0.8 + ROUND((RAND()-0.5)*0.2, 2),
                                                'agingTemp',        45.0 + ROUND((RAND()-0.5)*2.0, 1))
               ELSE JSON_OBJECT()
           END)
 WHERE JSON_VALID(t.param_snapshot);

-- =====================================================
-- 10. 质检记录缺陷类型（外观缺陷/尺寸超差 → 电池缺陷）
-- =====================================================
UPDATE qms_quality_record SET defect_type='面密度超差', defect_desc='涂布面密度 20.9mg/cm²，超出上限 20.0mg/cm²'
 WHERE defect_type='尺寸超差' AND defect_desc LIKE '%孔径%';

UPDATE qms_quality_record SET defect_type='极片毛刺超标', defect_desc='分切毛刺高度 0.038mm，超出上限 0.020mm'
 WHERE defect_type='外观缺陷' AND defect_desc LIKE '%划痕%';

UPDATE qms_quality_record SET defect_type='焊接虚焊', defect_desc='极耳激光焊接拉力 120N，低于下限 200N'
 WHERE defect_type='尺寸超差' AND defect_desc LIKE '%装配间隙%';

UPDATE qms_quality_record SET defect_type='极片毛刺超标', defect_desc='分切边缘毛刺高度 0.026mm，超出上限 0.020mm'
 WHERE defect_type='外观缺陷' AND defect_desc LIKE '%毛刺%';

UPDATE qms_quality_record SET defect_type='压实密度超差', defect_desc='辊压压实密度 2.36g/cm³，低于下限 2.40g/cm³'
 WHERE defect_type='外观缺陷' AND defect_desc LIKE '%磕碰%';

UPDATE qms_quality_record SET defect_type='平面度超差', defect_desc='极片平面度 0.12mm 超差，返修后复检合格'
 WHERE defect_type='尺寸超差' AND defect_desc LIKE '%平面度%';

-- 工单号/产品名同步（质检记录冗余了工单号，本身不需改；这里只确保没有残留手机壳字样）
UPDATE qms_quality_record SET remark = REPLACE(remark, 'CNC', '涂布') WHERE remark LIKE '%CNC%';

-- =====================================================
-- 11. 告警（CNC 主轴/刀具 → 涂布/辊压/焊接/注液设备）
-- =====================================================
UPDATE dash_alarm_event SET device_name='辊压机 02' WHERE device_code='DEV-011';
UPDATE dash_alarm_event SET message=REPLACE(message, '激光刻蚀机', '辊压机 02') WHERE device_code='DEV-011';

UPDATE dash_alarm_event SET device_name='卷绕机 01' WHERE device_code='DEV-004';
UPDATE dash_alarm_event SET message=REPLACE(message, 'CNC加工中心B2', '卷绕机 01') WHERE device_code='DEV-004';

UPDATE dash_alarm_event SET device_name='分容柜 01' WHERE device_code='DEV-008';
UPDATE dash_alarm_event SET message=REPLACE(message, '质量检测台B', '分容柜 01') WHERE device_code='DEV-008';

UPDATE dash_alarm_event SET device_name='涂布机 01'         WHERE device_code='DEV-001';
UPDATE dash_alarm_event SET device_name='辊压机 01'         WHERE device_code='DEV-002';
UPDATE dash_alarm_event SET device_name='分切机 01'         WHERE device_code='DEV-003';
UPDATE dash_alarm_event SET device_name='激光焊接机 01'   WHERE device_code='DEV-009';

-- 告警消息按电池设备语义重写
UPDATE dash_alarm_event SET message='涂布机 01 涂布面密度连续 5 点偏离中心线，疑似浆料粘度变化', alarm_type='PROCESS_DEVIATION'
 WHERE alarm_code='ALM-DEMO-0004';
UPDATE dash_alarm_event SET message='辊压机 01 辊缝压力波动 8%，超出 ±5% 控制要求，建议检查液压系统', alarm_type='PRESSURE_FLUCTUATION'
 WHERE alarm_code='ALM-DEMO-0005';
UPDATE dash_alarm_event SET message='分切机 01 极片毛刺高度 0.028mm，超出上限 0.020mm，存在内短路风险', alarm_type='BURR_EXCEED'
 WHERE alarm_code='ALM-DEMO-0006';
UPDATE dash_alarm_event SET message='激光焊接机 01 焊接功率衰减至 1720W，低于 1800W 下限', alarm_type='WELD_POWER_LOW'
 WHERE alarm_code='ALM-DEMO-0007';
UPDATE dash_alarm_event SET message='注液机 01 单只注液节拍 38s，超出标准 30s 约 27%', alarm_type='CYCLE_TIME_EXCEED'
 WHERE alarm_code='ALM-DEMO-0008';

UPDATE dash_alarm_event SET remarks='更换浆料并重新校准涂布模头间隙，面密度恢复至 20.1mg/cm²' WHERE alarm_code='ALM-DEMO-0004';
UPDATE dash_alarm_event SET remarks='更换液压油并校准辊缝传感器，压力波动回到 ±2%'           WHERE alarm_code='ALM-DEMO-0005';
UPDATE dash_alarm_event SET remarks='更换分切刀片并降低张力，毛刺回落至 0.012mm'             WHERE alarm_code='ALM-DEMO-0006';
UPDATE dash_alarm_event SET remarks='更换焊头并重新标定功率曲线，恢复 2200W'                  WHERE alarm_code='ALM-DEMO-0007';
UPDATE dash_alarm_event SET remarks='清洗注液阀并排气，节拍恢复 31s'                          WHERE alarm_code='ALM-DEMO-0008';

-- 设备表残留的旧名称兜底（V18 里出现过 DEV-B001 立式加工中心）
UPDATE dash_alarm_event SET device_name='立式加工中心 01' WHERE device_code='DEV-B001';

-- =====================================================
-- 12. 结果核对
-- =====================================================
SELECT '物料数' AS item, COUNT(*) AS cnt FROM material WHERE deleted = 0
UNION ALL SELECT 'BOM 数',     COUNT(*) FROM bom WHERE deleted = 0
UNION ALL SELECT '工单数',     COUNT(*) FROM wo_work_order WHERE deleted = 0
UNION ALL SELECT '设备数',     COUNT(*) FROM dash_device_status WHERE deleted = 0
UNION ALL SELECT '追溯节点数', COUNT(*) FROM qms_traceability WHERE deleted = 0
UNION ALL SELECT '质检记录数', COUNT(*) FROM qms_quality_record WHERE deleted = 0
UNION ALL SELECT '告警数',     COUNT(*) FROM dash_alarm_event WHERE deleted = 0;

-- 工单 → BOM 匹配自检：电池场景下 matched_bom_id 应全部非空
SELECT o.id, o.product_name, o.product_model,
       (SELECT b.id FROM bom b LEFT JOIN material m ON m.id = b.product_id AND m.deleted = 0
         WHERE b.deleted = 0 AND (b.status IS NULL OR b.status <> 'DRAFT')
           AND ((m.material_name = o.product_name AND (m.spec = o.product_model OR m.spec IS NULL OR m.spec = ''))
                OR b.bom_name = o.product_name
                OR b.bom_name = CONCAT(o.product_name, ' ', o.product_model))
         ORDER BY b.id DESC LIMIT 1) AS matched_bom_id
  FROM wo_work_order o WHERE o.deleted = 0 ORDER BY o.id;
