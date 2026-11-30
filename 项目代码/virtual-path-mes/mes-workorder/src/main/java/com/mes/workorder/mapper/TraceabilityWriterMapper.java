package com.mes.workorder.mapper;

import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

import java.util.List;
import java.util.Map;

/**
 * 追溯链路写入 Mapper（跨模块表只读/只写）。
 *
 * <p>工单服务与质量服务共库（mes_db）。报工是 SN 链路唯一的真实产生点，
 * 因此由报工流程直接写出 {@code qms_traceability}，避免为一条链路引入
 * 服务间同步调用（质量服务不可用时报工会失败）。</p>
 *
 * @author MES
 */
@Mapper
public interface TraceabilityWriterMapper {

    /**
     * 查询工艺模板下的工序（用于追溯节点名称）。
     *
     * @param templateId 工艺模板ID
     * @return key: stepNo / stepName
     */
    @Select("""
            SELECT step_no AS stepNo, step_name AS stepName
            FROM proc_step
            WHERE template_id = #{templateId} AND deleted = 0
            ORDER BY sequence ASC, step_no ASC
            """)
    List<Map<String, Object>> selectProcessSteps(@Param("templateId") Long templateId);

    /**
     * 批量写入追溯节点。
     *
     * @param rows 节点行
     * @return 写入行数
     */
    @Insert("""
            <script>
            INSERT INTO qms_traceability
                (sn, work_order_id, process_step, material_batch_no, equipment_id,
                 operator_id, param_snapshot, quality_result, deleted)
            VALUES
            <foreach collection="rows" item="r" separator=",">
                (#{r.sn}, #{r.workOrderId}, #{r.processStep}, #{r.materialBatchNo}, #{r.equipmentId},
                 #{r.operatorId}, #{r.paramSnapshot}, #{r.qualityResult}, 0)
            </foreach>
            </script>
            """)
    int batchInsert(@Param("rows") List<Map<String, Object>> rows);

    /**
     * 批量查询某工单下已写入追溯的 SN（一次查询代替逐条 COUNT，避免 N+1）。
     *
     * @param workOrderId 工单ID
     * @param sns         SN 列表（调用方分批，单批不超过 1000）
     * @return 已存在的 SN 列表
     */
    @Select("""
            <script>
            SELECT DISTINCT sn FROM qms_traceability
            WHERE work_order_id = #{workOrderId} AND deleted = 0 AND sn IN
            <foreach collection="sns" item="sn" open="(" separator="," close=")">#{sn}</foreach>
            </script>
            """)
    List<String> selectExistingSns(@Param("workOrderId") Long workOrderId, @Param("sns") List<String> sns);
}
