package com.mes.dashboard.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.mes.dashboard.entity.OeeData;
import com.mes.dashboard.entity.ProductionStats;
import com.mes.dashboard.mapper.OeeDataMapper;
import com.mes.dashboard.mapper.ProductionStatsMapper;
import com.mes.dashboard.mapper.ProductionStatsSourceMapper;
import com.mes.dashboard.service.ProductionStatsAggregationService;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 生产统计 / OEE 聚合实现。
 *
 * <p>口径说明：</p>
 * <ul>
 *   <li>生产统计按 {@code 日期 + 工位 + 工单} 粒度，数据源为 {@code wo_work_report}；</li>
 *   <li>OEE 明细按 {@code 设备 + 小时} 粒度，运行时长以 10 分钟报工桶估算（每桶 600s），
 *       停机时长 = 小时总时长 - 运行时长；理想节拍取 {@code mes.stats.ideal-cycle-seconds}；</li>
 *   <li>全部 upsert 幂等，重复执行不会产生重复行。</li>
 * </ul>
 *
 * @author MES
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class ProductionStatsAggregationServiceImpl implements ProductionStatsAggregationService {

    /** 一天按小时分段写入 OEE，单小时可用时长（毫秒） */
    private static final long HOUR_MS = 3_600_000L;

    /** 报工统计桶宽度（分钟），与 SQL 中 FLOOR(MINUTE / 10) 保持一致 */
    private static final int REPORT_BUCKET_MINUTES = 10;

    private static final DateTimeFormatter DATE_FMT = DateTimeFormatter.ISO_LOCAL_DATE;

    private final ProductionStatsMapper productionStatsMapper;
    private final OeeDataMapper oeeDataMapper;
    private final ProductionStatsSourceMapper sourceMapper;

    /** 理想节拍（秒/件），缺省 30s；用于反推性能率 */
    @Value("${mes.stats.ideal-cycle-seconds:30}")
    private double idealCycleSeconds;

    @Override
    @Transactional(rollbackFor = Exception.class)
    public AggregationResult rebuild(LocalDate startDate, LocalDate endDate) {
        if (startDate == null || endDate == null) {
            throw new IllegalArgumentException("startDate / endDate 不能为空");
        }
        if (endDate.isBefore(startDate)) {
            LocalDate tmp = startDate;
            startDate = endDate;
            endDate = tmp;
        }
        // 防止一次聚合过大区间拖垮数据库
        if (startDate.plusDays(93).isBefore(endDate)) {
            startDate = endDate.minusDays(93);
        }

        LocalDateTime windowStart = startDate.atStartOfDay();
        LocalDateTime windowEnd = endDate.plusDays(1).atStartOfDay();

        int oeeRows = rebuildOee(windowStart, windowEnd);
        int statsRows = rebuildProductionStats(windowStart, windowEnd);

        log.info("生产统计聚合完成: {} ~ {}, stats={} rows, oee={} rows",
                startDate, endDate, statsRows, oeeRows);
        return new AggregationResult(statsRows, oeeRows);
    }

    // ==================== OEE ====================

    private int rebuildOee(LocalDateTime windowStart, LocalDateTime windowEnd) {
        List<Map<String, Object>> hourly = sourceMapper.sumReportsByDeviceAndHour(windowStart, windowEnd);
        int written = 0;
        for (Map<String, Object> row : hourly) {
            Long deviceId = toLong(row.get("deviceId"));
            String dateHour = toStringValue(row.get("dateHour"));
            if (deviceId == null || dateHour == null) {
                continue;
            }
            int total = toInt(row.get("totalProducts"));
            int good = toInt(row.get("goodProducts"));
            int defective = toInt(row.get("defectiveProducts"));
            int buckets = Math.max(1, toInt(row.get("activeBuckets")));

            long runTime = Math.min(HOUR_MS, buckets * REPORT_BUCKET_MINUTES * 60_000L);
            long downtime = Math.max(0L, HOUR_MS - runTime);

            double availability = (double) runTime / HOUR_MS;
            double idealCycleMs = idealCycleSeconds * 1000.0;
            double performance = runTime > 0 ? (idealCycleMs * total) / runTime : 0.0;
            double quality = total > 0 ? (double) good / total : 0.0;

            performance = clamp01(performance);
            quality = clamp01(quality);
            availability = clamp01(availability);

            OeeData data = findByDeviceAndHour(deviceId, dateHour);
            boolean insert = data == null;
            if (insert) {
                data = new OeeData();
                data.setDeviceId(deviceId);
                data.setDateHour(dateHour);
                data.setDeleted(0);
            }
            data.setAvailableTime(HOUR_MS);
            data.setRunTime(runTime);
            data.setDowntime(downtime);
            data.setTotalProducts(total);
            data.setGoodProducts(good);
            data.setDefectiveProducts(defective);
            data.setIdealCycleTime(idealCycleMs);
            data.setAvailability(round4(availability));
            data.setPerformance(round4(performance));
            data.setQuality(round4(quality));
            data.setOee(round4(availability * performance * quality));

            if (insert) {
                oeeDataMapper.insert(data);
            } else {
                oeeDataMapper.updateById(data);
            }
            written++;
        }
        return written;
    }

    private OeeData findByDeviceAndHour(Long deviceId, String dateHour) {
        return oeeDataMapper.selectOne(new LambdaQueryWrapper<OeeData>()
                .eq(OeeData::getDeviceId, deviceId)
                .eq(OeeData::getDateHour, dateHour)
                .last("LIMIT 1"));
    }

    // ==================== Production Stats ====================

    private int rebuildProductionStats(LocalDateTime windowStart, LocalDateTime windowEnd) {
        List<Map<String, Object>> reports = sourceMapper.sumReportsByWorkOrderAndDay(windowStart, windowEnd);
        if (reports.isEmpty()) {
            return 0;
        }

        // 工单基础信息（计划量 / 工位）
        Set<Long> workOrderIds = new HashSet<>();
        for (Map<String, Object> row : reports) {
            Long id = toLong(row.get("workOrderId"));
            if (id != null) {
                workOrderIds.add(id);
            }
        }
        Map<Long, Map<String, Object>> workOrders = new HashMap<>();
        if (!workOrderIds.isEmpty()) {
            for (Map<String, Object> wo : sourceMapper.selectWorkOrders(new ArrayList<>(workOrderIds))) {
                workOrders.put(toLong(wo.get("id")), wo);
            }
        }

        // 工单 → 当日使用设备，用于把设备小时 OEE 汇总到工单
        Map<Long, Set<Long>> orderDevices = new HashMap<>();
        for (Map<String, Object> row : sourceMapper.selectReportDevices(windowStart, windowEnd)) {
            Long orderId = toLong(row.get("workOrderId"));
            Long deviceId = toLong(row.get("deviceId"));
            if (orderId == null || deviceId == null) {
                continue;
            }
            orderDevices.computeIfAbsent(orderId, k -> new HashSet<>()).add(deviceId);
        }

        int written = 0;
        for (Map<String, Object> row : reports) {
            Long workOrderId = toLong(row.get("workOrderId"));
            String statDate = toStringValue(row.get("statDate"));
            if (statDate == null) {
                continue;
            }
            int completed = toInt(row.get("reportQuantity"));
            int qualified = toInt(row.get("qualifiedQuantity"));
            int defective = toInt(row.get("defectiveQuantity"));

            Map<String, Object> wo = workOrders.get(workOrderId);
            Long workstationId = wo == null ? null : toLong(wo.get("workstationId"));
            Integer planQuantity = wo == null ? null : toIntOrNull(wo.get("planQuantity"));

            Rates rates = aggregateRates(workOrderId, statDate, completed, qualified, orderDevices);

            ProductionStats stats = findStats(statDate, workstationId, workOrderId);
            boolean insert = stats == null;
            if (insert) {
                stats = new ProductionStats();
                stats.setStatDate(statDate);
                stats.setWorkstationId(workstationId);
                stats.setWorkOrderId(workOrderId);
                stats.setDeleted(0);
            }
            stats.setPlanQuantity(planQuantity != null ? planQuantity : 0);
            stats.setCompletedQuantity(completed);
            stats.setQualifiedQuantity(qualified);
            stats.setDefectiveQuantity(defective);
            stats.setAvailabilityRate(rates.availability);
            stats.setPerformanceRate(rates.performance);
            stats.setQualityRate(rates.quality);
            stats.setOeeRate(rates.oee);

            if (insert) {
                productionStatsMapper.insert(stats);
            } else {
                productionStatsMapper.updateById(stats);
            }
            written++;
        }
        return written;
    }

    /**
     * 汇总某工单当日的 OEE 三率：优先用设备小时 OEE 聚合，无设备数据时按报工良品率兜底。
     */
    private Rates aggregateRates(Long workOrderId, String statDate, int completed, int qualified,
                                 Map<Long, Set<Long>> orderDevices) {
        Set<Long> deviceIds = workOrderId == null ? null : orderDevices.get(workOrderId);
        if (deviceIds != null && !deviceIds.isEmpty()) {
            String hourPrefix = statDate + "-";
            List<OeeData> rows = oeeDataMapper.selectList(new LambdaQueryWrapper<OeeData>()
                    .in(OeeData::getDeviceId, deviceIds)
                    .likeRight(OeeData::getDateHour, hourPrefix));
            if (!rows.isEmpty()) {
                long run = 0, available = 0, total = 0, good = 0;
                for (OeeData o : rows) {
                    available += o.getAvailableTime() == null ? 0 : o.getAvailableTime();
                    run += o.getRunTime() == null ? 0 : o.getRunTime();
                    total += o.getTotalProducts() == null ? 0 : o.getTotalProducts();
                    good += o.getGoodProducts() == null ? 0 : o.getGoodProducts();
                }
                double availability = available > 0 ? (double) run / available : 0.0;
                double performance = run > 0 ? (idealCycleSeconds * 1000.0 * total) / run : 0.0;
                double quality = total > 0 ? (double) good / total : 0.0;
                availability = clamp01(availability);
                performance = clamp01(performance);
                quality = clamp01(quality);
                return new Rates(round4(availability), round4(performance), round4(quality),
                        round4(availability * performance * quality));
            }
        }
        // 无设备维度数据：质量率按报工良品率，可用率/性能率留空（前端显示 '-'）
        double quality = completed > 0 ? (double) qualified / completed : 0.0;
        quality = clamp01(quality);
        return new Rates(null, null, round4(quality), null);
    }

    private ProductionStats findStats(String statDate, Long workstationId, Long workOrderId) {
        LambdaQueryWrapper<ProductionStats> query = new LambdaQueryWrapper<ProductionStats>()
                .eq(ProductionStats::getStatDate, statDate)
                .eq(ProductionStats::getWorkOrderId, workOrderId);
        if (workstationId == null) {
            query.isNull(ProductionStats::getWorkstationId);
        } else {
            query.eq(ProductionStats::getWorkstationId, workstationId);
        }
        query.last("LIMIT 1");
        return productionStatsMapper.selectOne(query);
    }

    // ==================== helpers ====================

    private record Rates(Double availability, Double performance, Double quality, Double oee) {
    }

    private static double clamp01(double v) {
        if (Double.isNaN(v) || v < 0) return 0.0;
        return Math.min(v, 1.0);
    }

    private static Double round4(double v) {
        return BigDecimal.valueOf(v).setScale(4, RoundingMode.HALF_UP).doubleValue();
    }

    private static Long toLong(Object value) {
        if (value instanceof Number n) return n.longValue();
        if (value == null) return null;
        try {
            return Long.parseLong(value.toString().trim());
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private static int toInt(Object value) {
        if (value instanceof Number n) return n.intValue();
        if (value == null) return 0;
        try {
            return (int) Double.parseDouble(value.toString().trim());
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    private static Integer toIntOrNull(Object value) {
        if (value instanceof Number n) return n.intValue();
        if (value == null) return null;
        try {
            return (int) Double.parseDouble(value.toString().trim());
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private static String toStringValue(Object value) {
        return value == null ? null : value.toString();
    }
}
