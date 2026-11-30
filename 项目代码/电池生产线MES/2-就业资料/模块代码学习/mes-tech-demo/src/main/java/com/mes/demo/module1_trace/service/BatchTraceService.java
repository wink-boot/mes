package com.mes.demo.module1_trace.service;

import com.mes.demo.module1_trace.entity.BatchInfo;
import com.mes.demo.module1_trace.entity.BatchTraceRelation;
import com.mes.demo.module1_trace.entity.TraceNode;
import com.mes.demo.module1_trace.mapper.BatchInfoMapper;
import com.mes.demo.module1_trace.mapper.BatchTraceRelationMapper;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 批次追溯业务服务
 * 核心功能：
 * 1. 启动时从MySQL加载数据到内存图
 * 2. 提供正反向追溯接口
 * 3. 集成Redis缓存（可选）
 *
 * @author MES学习教程
 */
@Slf4j
@Service
public class BatchTraceService implements CommandLineRunner {

    @Autowired
    private TraceGraph traceGraph;

    @Autowired
    private BatchInfoMapper batchInfoMapper;

    @Autowired
    private BatchTraceRelationMapper batchTraceRelationMapper;

    @Autowired(required = false)
    private RedisTraceCache redisTraceCache;

    /**
     * 应用启动时自动加载数据到内存图
     */
    @Override
    public void run(String... args) throws Exception {
        log.info("=====================================");
        log.info("🚀 开始加载批次追溯图...");
        log.info("=====================================");

        long startTime = System.currentTimeMillis();

        try {
            // 1. 加载批次信息：存在问题
            loadBatchInfo();

            // 2. 加载批次关系
            loadBatchRelations();

            // 3. 打印统计信息
            traceGraph.printMemoryStats();

            long endTime = System.currentTimeMillis();
            log.info("✅ 批次追溯图加载完成！耗时: {} ms", (endTime - startTime));
            log.info("=====================================");

        } catch (Exception e) {
            log.error("❌ 加载批次追溯图失败！", e);
            throw e;
        }
    }

    /**
     * 加载批次信息
     */
    private void loadBatchInfo() {
        List<BatchInfo> batchList = batchInfoMapper.selectList(null);
        log.info("📊 从数据库加载批次信息: {} 条", batchList.size());

        // 填充节点属性
        for (BatchInfo batch : batchList) {
            TraceNode node = traceGraph.getNode(batch.getBatchNo());
            if (node != null) {
                node.setOperationNo(batch.getOperationNo());
                node.setMaterialName(batch.getMaterialName());
                node.setQty(batch.getQty());
            }
        }
    }

    /**
     * 加载批次关系
     */
    private void loadBatchRelations() {
        List<BatchTraceRelation> relationList = batchTraceRelationMapper.selectList(null);
        log.info("📊 从数据库加载批次关系: {} 条", relationList.size());

        // 转换为TraceGraph.RelationData
        List<TraceGraph.RelationData> relations = new ArrayList<>();
        for (BatchTraceRelation relation : relationList) {
            relations.add(new TraceGraph.RelationData(
                    relation.getParentBatch(),
                    relation.getChildBatch(),
                    relation.getOperationNo()));
        }

        // 批量添加到内存图
        traceGraph.addRelations(relations);
    }

    /**
     * 正向追溯：从原料查产品
     *
     * @param batchNo 起始批次号
     * @return 追溯结果
     */
    public TraceResult traceForward(String batchNo) {
        log.info("🔍 开始正向追溯: {}", batchNo);

        // 1. 尝试从Redis缓存获取
        if (redisTraceCache != null) {
            List<String> cached = redisTraceCache.getForwardCache(batchNo);
            if (cached != null) {
                return buildTraceResult(batchNo, cached, "正向", true);
            }
        }

        // 2. 从内存图查询
        List<String> result = traceGraph.traceForward(batchNo);

        // 3. 缓存到Redis
        if (redisTraceCache != null && !result.isEmpty()) {
            redisTraceCache.cacheForwardResult(batchNo, result);
        }

        return buildTraceResult(batchNo, result, "正向", false);
    }

    /**
     * 反向追溯：从产品查原料
     *
     * @param batchNo 起始批次号
     * @return 追溯结果
     */
    public TraceResult traceBackward(String batchNo) {
        log.info("🔍 开始反向追溯: {}", batchNo);

        // 1. 尝试从Redis缓存获取
        if (redisTraceCache != null) {
            List<String> cached = redisTraceCache.getBackwardCache(batchNo);
            if (cached != null) {
                return buildTraceResult(batchNo, cached, "反向", true);
            }
        }

        // 2. 从内存图查询
        List<String> result = traceGraph.traceBackward(batchNo);

        // 3. 缓存到Redis
        if (redisTraceCache != null && !result.isEmpty()) {
            redisTraceCache.cacheBackwardResult(batchNo, result);
        }

        return buildTraceResult(batchNo, result, "反向", false);
    }

    /**
     * 获取批次详细信息
     *
     * @param batchNo 批次号
     * @return 节点详情
     */
    public Map<String, Object> getBatchDetail(String batchNo) {
        TraceNode node = traceGraph.getNode(batchNo);

        if (node == null) {
            return null;
        }

        Map<String, Object> detail = new HashMap<>();
        detail.put("batchNo", node.getBatchNo());
        detail.put("operationNo", node.getOperationNo());
        detail.put("materialName", node.getMaterialName());
        detail.put("qty", node.getQty());
        detail.put("parentBatchNos", node.getParentBatchNos());
        detail.put("childBatchNos", node.getChildBatchNos());

        return detail;
    }

    /**
     * 重新加载内存图
     * 用于数据更新后的刷新
     */
    public void reloadGraph() {
        log.info("🔄 开始重新加载内存图...");

        // 清空现有数据
        traceGraph.clear();

        // 清空Redis缓存
        if (redisTraceCache != null) {
            redisTraceCache.evictAllCache();
        }

        // 重新加载
        loadBatchInfo();
        loadBatchRelations();

        traceGraph.printMemoryStats();
        log.info("✅ 内存图重新加载完成");
    }

    /**
     * 构建追溯结果
     */
    private TraceResult buildTraceResult(String startBatch, List<String> batchList,
                                         String direction, boolean fromCache) {
        TraceResult result = new TraceResult();
        result.setStartBatch(startBatch);
        result.setDirection(direction);
        result.setTotalCount(batchList.size());
        result.setFromCache(fromCache);

        // 填充详细信息
        List<Map<String, Object>> details = new ArrayList<>();
        for (String batchNo : batchList) {
            Map<String, Object> detail = getBatchDetail(batchNo);
            if (detail != null) {
                details.add(detail);
            }
        }
        result.setDetails(details);

        return result;
    }

    /**
     * 追溯结果封装类
     */
    public static class TraceResult {
        private String startBatch; // 起始批次
        private String direction; // 追溯方向（正向/反向）
        private Integer totalCount; // 总数量
        private Boolean fromCache; // 是否来自缓存
        private List<Map<String, Object>> details; // 详细信息

        // Getters and Setters
        public String getStartBatch() {
            return startBatch;
        }

        public void setStartBatch(String startBatch) {
            this.startBatch = startBatch;
        }

        public String getDirection() {
            return direction;
        }

        public void setDirection(String direction) {
            this.direction = direction;
        }

        public Integer getTotalCount() {
            return totalCount;
        }

        public void setTotalCount(Integer totalCount) {
            this.totalCount = totalCount;
        }

        public Boolean getFromCache() {
            return fromCache;
        }

        public void setFromCache(Boolean fromCache) {
            this.fromCache = fromCache;
        }

        public List<Map<String, Object>> getDetails() {
            return details;
        }

        public void setDetails(List<Map<String, Object>> details) {
            this.details = details;
        }
    }
}
