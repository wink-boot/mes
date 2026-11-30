package com.mes.demo.module1_trace.entity;

import lombok.Data;

import java.io.Serializable;
import java.util.ArrayList;
import java.util.List;

/**
 * 追溯图节点
 * 相当于"家族成员"，记录自己的父母和子女
 *
 * @author MES学习教程
 */
@Data
public class TraceNode implements Serializable {

    private static final long serialVersionUID = 1L;

    /**
     * 批次号（身份证）
     */
    private String batchNo;

    /**
     * 工序编号
     */
    private String operationNo;

    /**
     * 物料名称
     */
    private String materialName;

    /**
     * 数量
     */
    private Integer qty;

    /**
     * 父节点列表（上游原料）
     * 例如：B001的父节点是[A001]
     */
    private List<TraceNode> parents = new ArrayList<>();

    /**
     * 子节点列表（下游产品）
     * 例如：B001的子节点是[C001, C002]
     */
    private List<TraceNode> children = new ArrayList<>();

    /**
     * 构造函数
     */
    public TraceNode(String batchNo) {
        this.batchNo = batchNo;
    }

    /**
     * 添加父节点
     */
    public void addParent(TraceNode parent) {
        if (!parents.contains(parent)) {
            parents.add(parent);
        }
    }

    /**
     * 添加子节点
     */
    public void addChild(TraceNode child) {
        if (!children.contains(child)) {
            children.add(child);
        }
    }

    /**
     * 获取父节点批次号列表
     */
    public List<String> getParentBatchNos() {
        List<String> result = new ArrayList<>();
        for (TraceNode parent : parents) {
            result.add(parent.getBatchNo());
        }
        return result;
    }

    /**
     * 获取子节点批次号列表
     */
    public List<String> getChildBatchNos() {
        List<String> result = new ArrayList<>();
        for (TraceNode child : children) {
            result.add(child.getBatchNo());
        }
        return result;
    }
}
