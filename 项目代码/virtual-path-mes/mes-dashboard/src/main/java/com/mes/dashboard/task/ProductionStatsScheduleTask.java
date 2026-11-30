package com.mes.dashboard.task;

import com.mes.dashboard.service.ProductionStatsAggregationService;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDate;

/**
 * 生产统计定时聚合任务。
 *
 * <p>数据源为报工真实数据，聚合结果写入 {@code dash_production_stats}
 * 与 {@code dash_oee_data}。今日数据每 10 分钟重算一次（幂等 upsert），
 * 一并补算昨日，保证跨天边界完整。</p>
 *
 * <p>开关：{@code mes.stats.aggregation.enabled}（默认 true）。</p>
 *
 * @author MES
 */
@Slf4j
@Component
public class ProductionStatsScheduleTask {

    private final ProductionStatsAggregationService aggregationService;
    private final boolean enabled;

    public ProductionStatsScheduleTask(ProductionStatsAggregationService aggregationService,
                                       @Value("${mes.stats.aggregation.enabled:true}") boolean enabled) {
        this.aggregationService = aggregationService;
        this.enabled = enabled;
    }

    /**
     * 每 10 分钟重算今日 + 昨日数据。
     */
    @Scheduled(cron = "${mes.stats.aggregation.cron:0 */10 * * * ?}")
    public void aggregateRecent() {
        if (!enabled) {
            return;
        }
        try {
            LocalDate today = LocalDate.now();
            aggregationService.rebuild(today.minusDays(1), today);
        } catch (Exception e) {
            log.error("定时聚合生产统计失败: {}", e.getMessage(), e);
        }
    }
}
