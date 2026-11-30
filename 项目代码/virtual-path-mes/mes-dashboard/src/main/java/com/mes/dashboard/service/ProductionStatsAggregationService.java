package com.mes.dashboard.service;

import java.time.LocalDate;

/**
 * 生产统计 / OEE 数据聚合服务。
 *
 * <p>把报工（wo_work_report）与质检（qms_quality_record）的真实数据，
 * 聚合写入 {@code dash_production_stats} 与 {@code dash_oee_data}，
 * 让报表页与 OEE 展示不再依赖 init.sql 种子数据。</p>
 *
 * @author MES
 */
public interface ProductionStatsAggregationService {

    /**
     * 重算指定日期区间的生产统计与 OEE 明细（幂等 upsert）。
     *
     * @param startDate 起始日期（含）
     * @param endDate   结束日期（含）
     * @return 本次写入的统计行数 / OEE 行数
     */
    AggregationResult rebuild(LocalDate startDate, LocalDate endDate);

    /**
     * 聚合结果。
     *
     * @param statsRows 生产统计 upsert 行数
     * @param oeeRows   OEE 明细 upsert 行数
     */
    record AggregationResult(int statsRows, int oeeRows) {
    }
}
