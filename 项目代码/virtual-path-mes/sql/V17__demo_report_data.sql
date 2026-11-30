-- ============================================
-- V17: 生产报表演示数据（报工 + 生产统计 + OEE）
-- 日期相对 CURDATE() 生成最近 7 天，可反复执行（先删后插）
-- 依赖: wo_work_order(1,3,4,6,7) / dash_device_status(设备1-4 对应工位1-4)
-- 口径与 ProductionStatsAggregationServiceImpl 保持一致：
--   每 10 分钟一个报工桶，run_time = 桶数 * 600s，理想节拍 30s/件
-- ============================================
SET NAMES utf8mb4;

-- ---------- 清理旧演示数据（保证可重复执行） ----------
-- init.sql 里 2026-03/04 的静态种子统计没有 work_order_id，
-- 会让「按工单」维度多出一行「工单-0」，一并清掉
DELETE FROM dash_production_stats
 WHERE work_order_id IS NULL
   AND stat_date < DATE_FORMAT(CURDATE() - INTERVAL 30 DAY, '%Y-%m-%d');
DELETE FROM wo_work_report WHERE remark = 'DEMO-REPORT';
DELETE FROM dash_production_stats
 WHERE work_order_id IN (1, 3, 4, 6, 7)
   AND stat_date >= DATE_FORMAT(CURDATE() - INTERVAL 6 DAY, '%Y-%m-%d');
DELETE FROM dash_oee_data
 WHERE device_id IN (1, 2, 3, 4)
   AND date_hour >= CONCAT(DATE_FORMAT(CURDATE() - INTERVAL 6 DAY, '%Y-%m-%d'), '-');

-- ---------- 时间槽：近 7 天 x 08~16 时 x 每 10 分钟 ----------
DROP TEMPORARY TABLE IF EXISTS tmp_demo_slots;
CREATE TEMPORARY TABLE tmp_demo_slots (d INT, h INT, b INT);

INSERT INTO tmp_demo_slots (d, h, b)
WITH RECURSIVE days AS (
    SELECT 0 AS n UNION ALL SELECT n + 1 FROM days WHERE n < 6
), hours AS (
    SELECT 8 AS n UNION ALL SELECT n + 1 FROM hours WHERE n < 16
), buckets AS (
    SELECT 0 AS n UNION ALL SELECT n + 1 FROM buckets WHERE n < 5
)
SELECT days.n, hours.n, buckets.n FROM days, hours, buckets;

-- ---------- 1. 报工记录 ----------
-- 每工单每天 8~16 点、每个 10 分钟桶一条；跳过约 9% 的桶模拟停机/换线
INSERT INTO wo_work_report
    (work_order_id, device_id, report_quantity, qualified_quantity, defective_quantity, report_time, remark, deleted, version)
SELECT t.order_id,
       t.ws_id,
       t.qty,
       t.qty - t.defect,
       t.defect,
       TIMESTAMP(DATE(CURDATE() - INTERVAL t.d DAY), MAKETIME(t.h, t.b * 10, 0)),
       'DEMO-REPORT',
       0,
       0
FROM (
    SELECT o.id                              AS order_id,
           o.workstation_id                  AS ws_id,
           s.d, s.h, s.b,
           18 + MOD(o.id + s.b + s.h, 4)     AS qty,
           IF(MOD(s.d + s.h + s.b + o.id, 23) = 0, 1, 0) AS defect
    FROM tmp_demo_slots s
    JOIN wo_work_order o ON o.id IN (1, 3, 4, 6, 7) AND o.deleted = 0
    WHERE MOD(s.d * 31 + s.h * 7 + s.b + o.id, 11) <> 0
      AND NOT (s.d = 0 AND s.h > HOUR(NOW()))
) t;

-- ---------- 2. OEE 明细（设备 + 小时） ----------
INSERT INTO dash_oee_data
    (device_id, date_hour, available_time, run_time, downtime,
     total_products, good_products, defective_products, ideal_cycle_time,
     oee, availability, performance, quality, deleted, version)
SELECT x.device_id,
       x.date_hour,
       3600000,
       x.run_time,
       3600000 - x.run_time,
       x.total,
       x.good,
       x.total - x.good,
       30000,
       ROUND(LEAST(1, x.run_time / 3600000) * LEAST(1, 30000 * x.total / x.run_time)
             * LEAST(1, x.good / x.total), 4),
       ROUND(LEAST(1, x.run_time / 3600000), 4),
       ROUND(LEAST(1, 30000 * x.total / x.run_time), 4),
       ROUND(LEAST(1, x.good / x.total), 4),
       0,
       0
FROM (
    SELECT r.device_id,
           DATE_FORMAT(r.report_time, '%Y-%m-%d-%H')                AS date_hour,
           COUNT(DISTINCT FLOOR(MINUTE(r.report_time) / 10)) * 600000 AS run_time,
           SUM(r.report_quantity)                                   AS total,
           SUM(r.qualified_quantity)                                AS good
    FROM wo_work_report r
    WHERE r.remark = 'DEMO-REPORT'
    GROUP BY r.device_id, DATE_FORMAT(r.report_time, '%Y-%m-%d-%H')
) x;

-- ---------- 3. 生产统计（日期 + 工位 + 工单） ----------
INSERT INTO dash_production_stats
    (stat_date, workstation_id, work_order_id, plan_quantity,
     completed_quantity, qualified_quantity, defective_quantity,
     oee_rate, availability_rate, performance_rate, quality_rate, deleted, version)
SELECT p.stat_date,
       o.workstation_id,
       p.work_order_id,
       o.plan_quantity,
       p.completed,
       p.qualified,
       p.defective,
       ROUND(LEAST(1, a.run_ms / a.av_ms) * LEAST(1, 30000 * a.tot / a.run_ms)
             * LEAST(1, a.good / a.tot), 4),
       ROUND(LEAST(1, a.run_ms / a.av_ms), 4),
       ROUND(LEAST(1, 30000 * a.tot / a.run_ms), 4),
       ROUND(LEAST(1, a.good / a.tot), 4),
       0,
       0
FROM (
    SELECT r.work_order_id,
           DATE_FORMAT(r.report_time, '%Y-%m-%d') AS stat_date,
           SUM(r.report_quantity)                 AS completed,
           SUM(r.qualified_quantity)              AS qualified,
           SUM(r.defective_quantity)              AS defective
    FROM wo_work_report r
    WHERE r.remark = 'DEMO-REPORT'
    GROUP BY r.work_order_id, DATE_FORMAT(r.report_time, '%Y-%m-%d')
) p
JOIN wo_work_order o ON o.id = p.work_order_id
JOIN (
    SELECT dd.order_id, dd.stat_date,
           SUM(d.available_time) AS av_ms,
           SUM(d.run_time)       AS run_ms,
           SUM(d.total_products) AS tot,
           SUM(d.good_products)  AS good
    FROM (
        SELECT DISTINCT r2.work_order_id AS order_id,
                        DATE_FORMAT(r2.report_time, '%Y-%m-%d') AS stat_date,
                        r2.device_id
        FROM wo_work_report r2
        WHERE r2.remark = 'DEMO-REPORT'
    ) dd
    JOIN dash_oee_data d
      ON d.device_id = dd.device_id
     AND d.date_hour LIKE CONCAT(dd.stat_date, '-%')
    GROUP BY dd.order_id, dd.stat_date
) a ON a.order_id = p.work_order_id AND a.stat_date = p.stat_date;

DROP TEMPORARY TABLE IF EXISTS tmp_demo_slots;
