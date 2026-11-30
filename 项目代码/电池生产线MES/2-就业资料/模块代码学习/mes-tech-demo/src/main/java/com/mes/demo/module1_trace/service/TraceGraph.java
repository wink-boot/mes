package com.mes.demo.module1_trace.service;

import com.mes.demo.module1_trace.entity.TraceNode;
import lombok.AllArgsConstructor;
import lombok.Data;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;

import java.util.*;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 批次追溯图（核心）
 * 相当于"家族族谱"，记录所有人的关系
 *
 * @author MES学习教程
 */
@Slf4j
@Component
public class TraceGraph {

    /**
     * 核心数据结构：批次号 -> 节点
     * 相当于"通讯录"，根据姓名快速找到人
     * <p>
     * 为什么用ConcurrentHashMap？
     * - 线程安全：多个请求同时查询不会出问题
     * - 高性能：O(1)查找速度
     */
    private final Map<String, TraceNode> nodes = new ConcurrentHashMap<>();

    /**
     * 添加批次关系
     *
     * @param parentBatch 父批次号
     * @param childBatch  子批次号
     * @param operationNo 工序号
     */
    public synchronized void addRelation(String parentBatch, String childBatch, String operationNo) {
        // 1. 获取或创建父节点
        TraceNode parentNode = getOrCreateNode(parentBatch);

        // 2. 获取或创建子节点
        TraceNode childNode = getOrCreateNode(childBatch);
        childNode.setOperationNo(operationNo);

        // 3. 建立双向关联（像记录亲子关系）
        parentNode.addChild(childNode);
        childNode.addParent(parentNode);

        log.debug("添加关系: {} -> {} (工序: {})", parentBatch, childBatch, operationNo);
    }

    /**
     * 批量添加关系（提升性能）
     */
    public synchronized void addRelations(List<RelationData> relations) {
        for (RelationData relation : relations) {
            addRelation(relation.getParentBatch(), relation.getChildBatch(), relation.getOperationNo());
        }
        log.info("批量添加关系: {} 条", relations.size());
    }

    /**
     * 获取或创建节点
     */
    private TraceNode getOrCreateNode(String batchNo) {
        return nodes.computeIfAbsent(batchNo, TraceNode::new);
    }

    /**
     * 正向追溯：从原料找成品
     * 例如：A001 能生产出哪些产品？
     *
     * @param startBatch 起始批次号
     * @return 所有下游批次号列表
     */
    public List<String> traceForward(String startBatch) {
        Set<String> visited = new HashSet<>();
        List<String> result = new ArrayList<>();

        long startTime = System.currentTimeMillis();
        dfsForward(startBatch, visited, result, 0);
        long endTime = System.currentTimeMillis();

        log.info("✅ 正向追溯: {} -> 找到{}个相关批次，耗时{}ms", startBatch, result.size(), (endTime - startTime));
        return result;
    }

    /**
     * 深度优先搜索（正向）
     *
     * @param batch   当前批次
     * @param visited 已访问集合（防止死循环）
     * @param result  结果集合
     * @param depth   当前深度（防止无限递归）
     */
    private void dfsForward(String batch, Set<String> visited, List<String> result, int depth) {
        // 边界条件1：已经访问过，防止死循环
        if (visited.contains(batch)) {
            return;
        }

        // 边界条件2：深度超过20层，防止栈溢出
        if (depth > 20) {
            log.warn("⚠️ 递归深度超过20层，停止搜索: {}", batch);
            return;
        }

        // 标记为已访问
        visited.add(batch);
        result.add(batch);

        // 递归查找所有子节点
        TraceNode node = nodes.get(batch);
        if (node != null && node.getChildren() != null) {
            for (TraceNode child : node.getChildren()) {
                dfsForward(child.getBatchNo(), visited, result, depth + 1);
            }
        }
    }

    /**
     * 反向追溯：从成品找原料
     * 例如：K001 是用哪些原料生产的？
     *
     * @param endBatch 结束批次号
     * @return 所有上游批次号列表
     */
    public List<String> traceBackward(String endBatch) {
        Set<String> visited = new HashSet<>();
        List<String> result = new ArrayList<>();

        long startTime = System.currentTimeMillis();
        dfsBackward(endBatch, visited, result, 0);
        long endTime = System.currentTimeMillis();

        log.info("✅ 反向追溯: {} -> 找到{}个相关批次，耗时{}ms", endBatch, result.size(), (endTime - startTime));
        return result;
    }

    /**
     * 深度优先搜索（反向）
     */
    private void dfsBackward(String batch, Set<String> visited, List<String> result, int depth) {
        if (visited.contains(batch) || depth > 20) {
            return;
        }

        visited.add(batch);
        result.add(batch);

        // 递归查找所有父节点
        TraceNode node = nodes.get(batch);
        if (node != null && node.getParents() != null) {
            for (TraceNode parent : node.getParents()) {
                dfsBackward(parent.getBatchNo(), visited, result, depth + 1);
            }
        }
    }

    /**
     * 获取节点详细信息
     */
    public TraceNode getNode(String batchNo) {
        return nodes.get(batchNo);
    }

    /**
     * 获取所有节点
     */
    public Collection<TraceNode> getAllNodes() {
        return nodes.values();
    }

    /**
     * 获取节点总数
     */
    public int getNodeCount() {
        return nodes.size();
    }

    /**
     * 获取边总数（关系数）
     */
    public int getEdgeCount() {
        int count = 0;
        for (TraceNode node : nodes.values()) {
            count += node.getChildren().size();
        }
        return count;
    }

    /**
     * 清空图（用于重新加载）
     */
    public void clear() {
        nodes.clear();
        log.info("🔄 内存图已清空");
    }

    /**
     * 计算内存占用（估算）
     *
     * @return 内存占用（字节）
     */
    public long estimateMemorySize() {
        // 粗略估算：每个节点约1KB
        return (long) nodes.size() * 1024;
    }

    /**
     * 打印内存统计信息
     */
    public void printMemoryStats() {
        long memoryBytes = estimateMemorySize();
        double memoryMB = memoryBytes / (1024.0 * 1024.0);

        log.info("=====================================");
        log.info("📊 内存图统计信息");
        log.info("=====================================");
        log.info("节点总数: {}", getNodeCount());
        log.info("关系总数: {}", getEdgeCount());
        log.info("预估内存占用: {} KB ({} MB)", memoryBytes / 1024, String.format("%.2f", memoryMB));
        log.info("=====================================");
    }

    /**
     * 关系数据传输对象
     */
    @Data
    @AllArgsConstructor
    public static class RelationData {
        private String parentBatch;
        private String childBatch;
        private String operationNo;
    }
}
