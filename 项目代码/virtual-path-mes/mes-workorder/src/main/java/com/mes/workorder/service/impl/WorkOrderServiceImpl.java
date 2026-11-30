package com.mes.workorder.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import com.mes.common.exception.BizException;
import com.mes.common.exception.ErrorCode;
import com.mes.common.result.PageResult;
import com.mes.common.result.Result;
import com.mes.workorder.client.StockCheckClient;
import com.mes.workorder.dto.CreateWorkOrderDTO;
import com.mes.workorder.dto.SubmitReportDTO;
import com.mes.workorder.dto.UpdateWorkOrderDTO;
import com.mes.workorder.entity.WorkOrder;
import com.mes.workorder.entity.WorkReport;
import com.mes.workorder.enums.WorkOrderStatusEnum;
import com.mes.workorder.mapper.TraceabilityWriterMapper;
import com.mes.workorder.mapper.WorkReportMapper;
import com.mes.workorder.service.WorkOrderService;
import com.mes.workorder.support.SnRangeResolver;
import cn.hutool.core.util.IdUtil;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import com.mes.workorder.mapper.WorkOrderMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

@Slf4j
@Service
@RequiredArgsConstructor
public class WorkOrderServiceImpl extends ServiceImpl<WorkOrderMapper, WorkOrder> implements WorkOrderService {

    private final WorkReportMapper workReportMapper;
    private final WorkOrderMapper workOrderMapper;
    private final TraceabilityWriterMapper traceabilityWriterMapper;
    private final org.springframework.data.redis.core.StringRedisTemplate stringRedisTemplate;
    private final com.mes.workorder.client.StockCheckClient stockCheckClient;

    /** 是否启用齐套校验（off 时整体跳过） */
    @org.springframework.beans.factory.annotation.Value("${mes.stock-check.mode:block}")
    private String stockCheckMode;

    /** 缺料是否阻断下发（warn 模式为 false） */
    private boolean stockCheckEnabled = true;
    private boolean stockCheckBlocking = true;

    @jakarta.annotation.PostConstruct
    void initStockCheckMode() {
        String mode = stockCheckMode == null ? "block" : stockCheckMode.trim().toLowerCase();
        switch (mode) {
            case "off", "false", "disabled" -> {
                stockCheckEnabled = false;
                stockCheckBlocking = false;
            }
            case "warn", "warning" -> {
                stockCheckEnabled = true;
                stockCheckBlocking = false;
            }
            default -> {
                stockCheckEnabled = true;
                stockCheckBlocking = true;
            }
        }
        log.info("物料齐套校验模式: {}", mode);
    }

    private static final String ORDER_SEQ_KEY = "wo:seq";
    private static final java.time.format.DateTimeFormatter SEQ_FORMAT =
            java.time.format.DateTimeFormatter.ofPattern("yyyyMMddHHmmss");

    @Override
    @Transactional(rollbackFor = Exception.class)
    public WorkOrder create(CreateWorkOrderDTO dto) {
        WorkOrder workOrder = new WorkOrder();
        workOrder.setDeleted(0);
        workOrder.setOrderNo(generateOrderNo());
        workOrder.setProductName(dto.getProductName());
        workOrder.setProductModel(dto.getProductModel());
        workOrder.setPlanQuantity(dto.getPlanQuantity());
        workOrder.setCompletedQuantity(0);
        workOrder.setStatus(WorkOrderStatusEnum.CREATED.getCode());
        workOrder.setWorkstationId(dto.getWorkstationId());
        workOrder.setProcessTemplateId(dto.getProcessTemplateId());
        workOrder.setPriority(dto.getPriority() != null ? dto.getPriority() : "MEDIUM");
        workOrder.setPlannedStartTime(dto.getPlannedStartTime());
        workOrder.setPlannedEndTime(dto.getPlannedEndTime());
        workOrder.setRemark(dto.getRemark());
        workOrder.setCreateBy(getCurrentUserId());
        this.save(workOrder);
        return workOrder;
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void issue(Long id) {
        WorkOrder wo = getByIdOrThrow(id);
        checkMaterialReadiness(wo);
        transitionStatus(wo, WorkOrderStatusEnum.ISSUED);
        wo.setIssueBy(getCurrentUserId());

        var updateWrapper = new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<WorkOrder>()
                .set("status", wo.getStatus())
                .set("issue_by", wo.getIssueBy())
                .set("update_time", LocalDateTime.now())
                .eq("id", id);
        workOrderMapper.update(null, updateWrapper);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void startProduction(Long id) {
        WorkOrder wo = getByIdOrThrow(id);
        transitionStatus(wo, WorkOrderStatusEnum.IN_PRODUCTION);
        
        var updateWrapper = new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<WorkOrder>()
                .set("status", wo.getStatus())
                .set("actual_start_time", LocalDateTime.now())
                .set("update_time", LocalDateTime.now())
                .eq("id", id);
        workOrderMapper.update(null, updateWrapper);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void complete(Long id) {
        WorkOrder wo = getByIdOrThrow(id);
        if (!WorkOrderStatusEnum.IN_PRODUCTION.getCode().equals(wo.getStatus()) 
            && !WorkOrderStatusEnum.PENDING_QC.getCode().equals(wo.getStatus())) {
            throw new BizException(ErrorCode.WORKORDER_STATUS_ERROR.getCode(), "只有生产中或待质检状态的工单可以完成");
        }
        transitionStatus(wo, WorkOrderStatusEnum.COMPLETED);
        wo.setActualEndTime(LocalDateTime.now());
        updateById(wo);
        log.info("工单完成: id={}, orderNo={}", id, wo.getOrderNo());
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void close(Long id) {
        WorkOrder wo = getByIdOrThrow(id);
        transitionStatus(wo, WorkOrderStatusEnum.CLOSED);
        updateById(wo);
        log.info("工单关闭: id={}, orderNo={}", id, wo.getOrderNo());
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void updateStatus(Long id, UpdateWorkOrderDTO dto) {
        WorkOrder wo = getByIdOrThrow(id);
        boolean editing = dto.getProductName() != null || dto.getProductModel() != null
                || dto.getPlanQuantity() != null || dto.getWorkstationId() != null
                || dto.getProcessTemplateId() != null || dto.getPlannedStartTime() != null
                || dto.getPlannedEndTime() != null;
        if (editing && !WorkOrderStatusEnum.CREATED.getCode().equals(wo.getStatus())) {
            throw new BizException(ErrorCode.WORKORDER_STATUS_ERROR.getCode(), "仅已创建的工单可以编辑业务信息");
        }
        if (dto.getStatus() != null) {
            WorkOrderStatusEnum target = WorkOrderStatusEnum.valueOf(dto.getStatus());
            transitionStatus(wo, target);
        }
        if (dto.getPriority() != null) {
            wo.setPriority(dto.getPriority());
        }
        if (dto.getRemark() != null) {
            wo.setRemark(dto.getRemark());
        }
        if (dto.getProductName() != null) {
            wo.setProductName(dto.getProductName());
        }
        if (dto.getProductModel() != null) {
            wo.setProductModel(dto.getProductModel());
        }
        if (dto.getPlanQuantity() != null) {
            wo.setPlanQuantity(dto.getPlanQuantity());
        }
        if (dto.getWorkstationId() != null) {
            wo.setWorkstationId(dto.getWorkstationId());
        }
        if (dto.getProcessTemplateId() != null) {
            wo.setProcessTemplateId(dto.getProcessTemplateId());
        }
        if (dto.getPlannedStartTime() != null) {
            wo.setPlannedStartTime(dto.getPlannedStartTime());
        }
        if (dto.getPlannedEndTime() != null) {
            wo.setPlannedEndTime(dto.getPlannedEndTime());
        }
        updateById(wo);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public WorkReport submitReport(SubmitReportDTO dto) {
        WorkOrder wo = getByIdOrThrow(dto.getWorkOrderId());
        if (!WorkOrderStatusEnum.IN_PRODUCTION.getCode().equals(wo.getStatus())) {
            throw new BizException(ErrorCode.WORKORDER_STATUS_ERROR.getCode(), "当前工单不在生产中，无法报工");
        }
        WorkReport report = new WorkReport();
        report.setWorkOrderId(dto.getWorkOrderId());
        report.setDeviceId(dto.getDeviceId());
        report.setOperatorId(getCurrentUserId());
        report.setReportQuantity(dto.getReportQuantity());
        report.setQualifiedQuantity(dto.getQualifiedQuantity() != null ? dto.getQualifiedQuantity() : dto.getReportQuantity());
        report.setDefectiveQuantity(dto.getDefectiveQuantity() != null ? dto.getDefectiveQuantity() : 0);
        report.setReportTime(LocalDateTime.now());
        report.setSnStart(dto.getSnStart());
        report.setSnEnd(dto.getSnEnd());
        report.setRemark(dto.getRemark());
        workReportMapper.insert(report);

        // 写追溯链路：报工是 SN 唯一的真实产生点，带 SN 区间时批量落 qms_traceability
        writeTraceability(wo, dto, report);

        // 原子更新已完成数量，避免并发报工时的读改写竞态（{0} 占位符参数化，杜绝拼接注入）
        var incrementWrapper = new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<WorkOrder>()
                .setSql("completed_quantity = completed_quantity + {0}", dto.getReportQuantity())
                .eq("id", dto.getWorkOrderId())
                .eq("deleted", 0);
        workOrderMapper.update(null, incrementWrapper);

        // 重新读取最新进度，判断是否达到计划量
        wo = getByIdOrThrow(dto.getWorkOrderId());
        if (wo.getCompletedQuantity() >= wo.getPlanQuantity()) {
            transitionStatus(wo, WorkOrderStatusEnum.PENDING_QC);
            updateById(wo);
        }
        return report;
    }

    /**
     * 下发前校验物料齐套。
     *
     * <p>模式由 {@code mes.stock-check.mode} 控制：</p>
     * <ul>
     *   <li>{@code block}（默认）：缺料则阻断下发并返回缺料明细；</li>
     *   <li>{@code warn}：缺料只记日志，不阻断（演示/试运行推荐）；</li>
     *   <li>{@code off}：完全不校验。</li>
     * </ul>
     * 库存服务不可达时按"无法判断"放行，只告警，避免库存故障导致生产停摆。
     */
    private void checkMaterialReadiness(WorkOrder wo) {
        if (!stockCheckEnabled) {
            return;
        }
        if (wo.getPlanQuantity() == null || wo.getPlanQuantity() <= 0) {
            return;
        }
        StockCheckClient.CheckResult result = stockCheckClient.check(
                null, wo.getProductName(), wo.getProductModel(),
                java.math.BigDecimal.valueOf(wo.getPlanQuantity()));

        if (!result.available()) {
            log.warn("工单下发：库存服务不可用，跳过齐套校验。orderNo={}", wo.getOrderNo());
            return;
        }
        if (result.matchedBomId() == null) {
            log.info("工单下发：产品未维护 BOM，跳过齐套校验。orderNo={}, product={}",
                    wo.getOrderNo(), wo.getProductName());
            return;
        }
        if (result.shortages().isEmpty()) {
            return;
        }

        String detail = result.shortages().stream()
                .map(s -> String.format("%s(%s) 需 %s / 可用 %s / 缺 %s",
                        s.materialName() == null ? "-" : s.materialName(),
                        s.materialCode() == null ? "-" : s.materialCode(),
                        s.required().stripTrailingZeros().toPlainString(),
                        s.available().stripTrailingZeros().toPlainString(),
                        s.shortage().stripTrailingZeros().toPlainString()))
                .collect(java.util.stream.Collectors.joining("；"));

        if (stockCheckBlocking) {
            throw new BizException(ErrorCode.WORKORDER_STATUS_ERROR.getCode(),
                    "物料不齐套，无法下发：" + detail);
        }
        log.warn("工单下发：物料不齐套（warn 模式放行）。orderNo={}, 缺料={}", wo.getOrderNo(), detail);
    }

    /**
     * 报工时按 SN 区间写入追溯节点。
     *
     * <p>节点粒度取工艺模板的工序列表：每个 SN 在每个工序上各写一行，
     * 参数快照记录报工上下文（设备、工位、数量、报工时间），
     * 使正向追溯能还原完整生产链路。无 SN 或无工序时静默跳过。</p>
     */
    private void writeTraceability(WorkOrder wo, SubmitReportDTO dto, WorkReport report) {
        if (dto.getSnStart() == null || dto.getSnStart().isBlank()) {
            return;
        }
        List<String> sns = SnRangeResolver.expand(dto.getSnStart(), dto.getSnEnd(), dto.getReportQuantity());
        if (sns.isEmpty()) {
            return;
        }

        List<Map<String, Object>> steps = wo.getProcessTemplateId() == null
                ? List.of()
                : traceabilityWriterMapper.selectProcessSteps(wo.getProcessTemplateId());
        // 无工艺模板时仍写一条「报工」节点，保证 SN 链路非空
        List<String> stepNames = steps.isEmpty()
                ? List.of("报工")
                : steps.stream()
                    .map(s -> s.get("stepName") == null ? null : s.get("stepName").toString())
                    .filter(Objects::nonNull)
                    .toList();

        int qualified = report.getQualifiedQuantity() == null ? 0 : report.getQualifiedQuantity();
        int defective = report.getDefectiveQuantity() == null ? 0 : report.getDefectiveQuantity();
        String result = defective > 0 ? "FAILED" : "PASSED";
        String snapshot = String.format(
                "{\"reportId\":%s,\"reportQuantity\":%s,\"qualifiedQuantity\":%s,\"defectiveQuantity\":%s,"
                        + "\"workstationId\":%s,\"reportTime\":\"%s\"}",
                report.getId(), report.getReportQuantity(), qualified, defective,
                wo.getWorkstationId() == null ? "null" : wo.getWorkstationId(), report.getReportTime());

        // 断点续跑：批量查出已写过链路的 SN，避免逐条 COUNT 的 N+1 查询
        java.util.Set<String> existing = new java.util.HashSet<>();
        int queryBatch = 1000;
        for (int i = 0; i < sns.size(); i += queryBatch) {
            existing.addAll(traceabilityWriterMapper.selectExistingSns(
                    wo.getId(), sns.subList(i, Math.min(i + queryBatch, sns.size()))));
        }

        List<Map<String, Object>> rows = new ArrayList<>();
        for (String sn : sns) {
            if (existing.contains(sn)) {
                continue;
            }
            for (String stepName : stepNames) {
                Map<String, Object> row = new HashMap<>();
                row.put("sn", sn);
                row.put("workOrderId", wo.getId());
                row.put("processStep", stepName);
                row.put("materialBatchNo", null);
                row.put("equipmentId", report.getDeviceId());
                row.put("operatorId", report.getOperatorId());
                row.put("paramSnapshot", snapshot);
                row.put("qualityResult", result);
                rows.add(row);
            }
        }
        if (rows.isEmpty()) {
            return;
        }
        // 分批插入，避免单条 SQL 过大
        int batchSize = 500;
        for (int i = 0; i < rows.size(); i += batchSize) {
            traceabilityWriterMapper.batchInsert(rows.subList(i, Math.min(i + batchSize, rows.size())));
        }
        log.info("追溯链路写入: workOrderId={}, sn={}~{}, steps={}, rows={}",
                wo.getId(), sns.get(0), sns.get(sns.size() - 1), stepNames.size(), rows.size());
    }

    @Override
    public PageResult<WorkOrder> queryPage(int current, int size, String status, String keyword) {
        LambdaQueryWrapper<WorkOrder> wrapper = new LambdaQueryWrapper<>();
        wrapper.eq(WorkOrder::getDeleted, 0);
        if (status != null && !status.isEmpty()) {
            wrapper.eq(WorkOrder::getStatus, status);
        }
        if (keyword != null && !keyword.isEmpty()) {
            wrapper.and(w -> w.like(WorkOrder::getOrderNo, keyword)
                    .or().like(WorkOrder::getProductName, keyword));
        }
        wrapper.orderByDesc(WorkOrder::getCreateTime);
        Page<WorkOrder> page = this.page(Page.of(current, size), wrapper);
        return PageResult.of(page.getTotal(), page.getRecords(), current, size);
    }

    private WorkOrder getByIdOrThrow(Long id) {
        WorkOrder wo = this.getById(id);
        if (wo == null) {
            throw new BizException(ErrorCode.WORKORDER_NOT_FOUND);
        }
        return wo;
    }

    private void transitionStatus(WorkOrder wo, WorkOrderStatusEnum target) {
        WorkOrderStatusEnum current = WorkOrderStatusEnum.valueOf(wo.getStatus());
        if (!current.canTransitionTo(target)) {
            throw new BizException(ErrorCode.WORKORDER_STATUS_ERROR.getCode(),
                    "不允许从" + current.getDesc() + "转换到" + target.getDesc());
        }
        wo.setStatus(target.getCode());
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public Result<Void> delete(Long id) {
        log.info("删除工单, id={}", id);
        WorkOrder order = getById(id);
        if (order == null) {
            log.warn("工单不存在, id={}", id);
            return Result.error("工单不存在");
        }

        String status = order.getStatus();
        log.info("工单状态: {}, orderNo: {}", status, order.getOrderNo());
        if (!WorkOrderStatusEnum.CREATED.getCode().equals(status) 
            && !WorkOrderStatusEnum.CLOSED.getCode().equals(status)) {
            log.warn("状态不正确无法删除, status={}", status);
            return Result.error("只有草稿或已关闭的工单可删除");
        }

        baseMapper.deleteById(id);
        log.info("删除成功, id={}", id);

        return Result.ok();
    }


    private String generateOrderNo() {
        // 优先使用Redis自增序列保证并发唯一（带日期前缀，可读性好）
        try {
            Long seq = stringRedisTemplate.opsForValue().increment(ORDER_SEQ_KEY);
            if (seq != null) {
                return "WO" + LocalDateTime.now().format(SEQ_FORMAT) + String.format("%04d", seq % 10000);
            }
        } catch (Exception e) {
            log.warn("Redis生成工单号失败，降级为时间戳: {}", e.getMessage());
        }
        return "WO" + System.currentTimeMillis();
    }

    private Long getCurrentUserId() {
        Long userId = com.mes.common.security.UserContext.getUserId();
        return userId != null ? userId : 1L;
    }
}
