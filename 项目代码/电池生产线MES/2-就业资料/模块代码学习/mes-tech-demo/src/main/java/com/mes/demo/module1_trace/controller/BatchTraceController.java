package com.mes.demo.module1_trace.controller;

import com.mes.demo.common.Result;
import com.mes.demo.module1_trace.service.BatchTraceService;
import com.mes.demo.module1_trace.service.TraceGraph;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.bind.annotation.*;

import java.util.HashMap;
import java.util.Map;

/**
 * 批次追溯教程接口
 * 提供正反向追溯、内存统计等功能
 *
 * @author MES学习教程
 */
@Slf4j
@RestController
@RequestMapping("/api/tutorial/batch-trace")
@Tag(name = "【教程】批次追溯图算法", description = "批次追溯教程接口")
public class BatchTraceController {

    @Autowired
    private BatchTraceService batchTraceService;

    @Autowired
    private TraceGraph traceGraph;

    /**
     * 正向追溯：从原料查产品
     * 例如：A001能生产出哪些产品？
     */
    @GetMapping("/forward/{batchNo}")
    @Operation(summary = "正向追溯（原料→产品）")
    public Result<BatchTraceService.TraceResult> traceForward(
            @Parameter(description = "批次号", example = "A001")
            @PathVariable String batchNo) {

        try {
            BatchTraceService.TraceResult result = batchTraceService.traceForward(batchNo);

            if (result.getTotalCount() == 0) {
                return Result.failed("未找到批次: " + batchNo);
            }

            return Result.success(result);

        } catch (Exception e) {
            log.error("正向追溯失败: {}", batchNo, e);
            return Result.failed("追溯失败: " + e.getMessage());
        }
    }

    /**
     * 反向追溯：从产品查原料
     * 例如：K001是用哪些原料生产的？
     */
    @GetMapping("/backward/{batchNo}")
    @Operation(summary = "反向追溯（产品→原料）")
    public Result<BatchTraceService.TraceResult> traceBackward(
            @Parameter(description = "批次号", example = "K001")
            @PathVariable String batchNo) {

        try {
            BatchTraceService.TraceResult result = batchTraceService.traceBackward(batchNo);

            if (result.getTotalCount() == 0) {
                return Result.failed("未找到批次: " + batchNo);
            }

            return Result.success(result);

        } catch (Exception e) {
            log.error("反向追溯失败: {}", batchNo, e);
            return Result.failed("追溯失败: " + e.getMessage());
        }
    }

    /**
     * 获取批次详细信息
     */
    @GetMapping("/detail/{batchNo}")
    @Operation(summary = "获取批次详情")
    public Result<Map<String, Object>> getBatchDetail(
            @Parameter(description = "批次号", example = "B001")
            @PathVariable String batchNo) {

        Map<String, Object> detail = batchTraceService.getBatchDetail(batchNo);

        if (detail == null) {
            return Result.failed("批次不存在: " + batchNo);
        }

        return Result.success(detail);
    }

    /**
     * 获取内存图统计信息
     */
    @GetMapping("/stats")
    @Operation(summary = "获取内存统计")
    public Result<Map<String, Object>> getMemoryStats() {
        Map<String, Object> stats = new HashMap<>();

        // 节点数
        int nodeCount = traceGraph.getNodeCount();
        stats.put("nodeCount", nodeCount);

        // 关系数
        int edgeCount = traceGraph.getEdgeCount();
        stats.put("edgeCount", edgeCount);

        // 内存占用
        long memoryBytes = traceGraph.estimateMemorySize();
        double memoryKB = memoryBytes / 1024.0;
        double memoryMB = memoryKB / 1024.0;

        stats.put("memoryBytes", memoryBytes);
        stats.put("memoryKB", String.format("%.2f", memoryKB));
        stats.put("memoryMB", String.format("%.2f", memoryMB));

        // 平均每个节点的子节点数
        double avgChildren = nodeCount > 0 ? (double) edgeCount / nodeCount : 0;
        stats.put("avgChildrenPerNode", String.format("%.2f", avgChildren));

        log.info("内存统计: 节点={}, 关系={}, 内存={}KB", nodeCount, edgeCount, String.format("%.2f", memoryKB));

        return Result.success(stats);
    }

    /**
     * 重新加载内存图
     */
    @PostMapping("/reload")
    @Operation(summary = "重新加载内存图")
    public Result<String> reloadGraph() {
        try {
            batchTraceService.reloadGraph();
            return Result.success("内存图重新加载成功");
        } catch (Exception e) {
            log.error("重新加载失败", e);
            return Result.failed("重新加载失败: " + e.getMessage());
        }
    }

    /**
     * 健康检查
     */
    @GetMapping("/health")
    @Operation(summary = "健康检查")
    public Result<Map<String, Object>> healthCheck() {
        Map<String, Object> health = new HashMap<>();
        health.put("status", "UP");
        health.put("nodeCount", traceGraph.getNodeCount());
        health.put("edgeCount", traceGraph.getEdgeCount());
        health.put("timestamp", System.currentTimeMillis());

        return Result.success(health);
    }
}
