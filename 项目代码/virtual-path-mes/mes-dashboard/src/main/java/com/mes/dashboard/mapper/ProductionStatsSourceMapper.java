package com.mes.dashboard.mapper;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * 生产统计数据源查询（跨模块表只读）。
 *
 * <p>看板服务与工单/质量服务共库（mes_db），此处仅做只读聚合查询，
 * 不承担写入职责，避免 workorder → dashboard 的反向依赖。</p>
 *
 * @author MES
 */
@Mapper
public interface ProductionStatsSourceMapper {

    /**
     * 按 工单 + 日期 聚合报工数据。
     *
     * @param start 起始时间（含）
     * @param end   结束时间（不含）
     * @return key: workOrderId / statDate / reportQuantity / qualifiedQuantity / defectiveQuantity
     */
    @Select("""
            SELECT r.work_order_id                         AS workOrderId,
                   DATE_FORMAT(r.report_time, '%Y-%m-%d')  AS statDate,
                   SUM(r.report_quantity)                  AS reportQuantity,
                   SUM(IFNULL(r.qualified_quantity, r.report_quantity)) AS qualifiedQuantity,
                   SUM(IFNULL(r.defective_quantity, 0))    AS defectiveQuantity
            FROM wo_work_report r
            WHERE r.deleted = 0
              AND r.report_time >= #{start}
              AND r.report_time < #{end}
            GROUP BY r.work_order_id, DATE_FORMAT(r.report_time, '%Y-%m-%d')
            """)
    List<Map<String, Object>> sumReportsByWorkOrderAndDay(@Param("start") LocalDateTime start,
                                                          @Param("end") LocalDateTime end);

    /**
     * 按 设备 + 小时 聚合报工数据。
     *
     * @param start 起始时间（含）
     * @param end   结束时间（不含）
     * @return key: deviceId / dateHour / totalProducts / goodProducts / defectiveProducts / activeBuckets
     *         （activeBuckets 为该小时内出现报工的 10 分钟桶数量，用于估算运行时长）
     */
    @Select("""
            SELECT r.device_id                                        AS deviceId,
                   DATE_FORMAT(r.report_time, '%Y-%m-%d-%H')          AS dateHour,
                   SUM(r.report_quantity)                             AS totalProducts,
                   SUM(IFNULL(r.qualified_quantity, r.report_quantity)) AS goodProducts,
                   SUM(IFNULL(r.defective_quantity, 0))               AS defectiveProducts,
                   COUNT(DISTINCT FLOOR(MINUTE(r.report_time) / 10))  AS activeBuckets
            FROM wo_work_report r
            WHERE r.deleted = 0
              AND r.device_id IS NOT NULL
              AND r.report_time >= #{start}
              AND r.report_time < #{end}
            GROUP BY r.device_id, DATE_FORMAT(r.report_time, '%Y-%m-%d-%H')
            """)
    List<Map<String, Object>> sumReportsByDeviceAndHour(@Param("start") LocalDateTime start,
                                                        @Param("end") LocalDateTime end);

    /**
     * 查询报工涉及工单的计划量 / 工位 / 工单号（仅已存在工单）。
     *
     * @param ids 工单ID集合
     * @return key: id / orderNo / planQuantity / workstationId
     */
    @Select("""
            <script>
            SELECT id AS id, order_no AS orderNo, plan_quantity AS planQuantity, workstation_id AS workstationId
            FROM wo_work_order
            WHERE deleted = 0 AND id IN
            <foreach collection="ids" item="id" open="(" separator="," close=")">#{id}</foreach>
            </script>
            """)
    List<Map<String, Object>> selectWorkOrders(@Param("ids") List<Long> ids);

    /**
     * 查询某日期内 工单 实际使用过的设备集合（用于把设备 OEE 汇总到工单统计）。
     *
     * @param start 起始时间（含）
     * @param end   结束时间（不含）
     * @return key: workOrderId / deviceId
     */
    @Select("""
            SELECT DISTINCT r.work_order_id AS workOrderId, r.device_id AS deviceId
            FROM wo_work_report r
            WHERE r.deleted = 0
              AND r.device_id IS NOT NULL
              AND r.report_time >= #{start}
              AND r.report_time < #{end}
            """)
    List<Map<String, Object>> selectReportDevices(@Param("start") LocalDateTime start,
                                                  @Param("end") LocalDateTime end);

    /**
     * 查询设备 → 工位映射（用于把设备 OEE 汇总到工位）。
     *
     * @return key: deviceCode / workstationId
     */
    @Select("""
            SELECT device_code AS deviceCode, workstation_id AS workstationId
            FROM dash_device_status
            WHERE deleted = 0 AND workstation_id IS NOT NULL
            """)
    List<Map<String, Object>> selectDeviceWorkstationMapping();
}
