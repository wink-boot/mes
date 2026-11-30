package com.mes.demo.module1_trace.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 批次追溯关系实体（教程版）
 *
 * @author MES学习教程
 */
@Data
@TableName("batch_trace_relation")
public class BatchTraceRelation {

    @TableId(type = IdType.AUTO)
    private Long id;

    /**
     * 父批次(原料)
     */
    private String parentBatch;

    /**
     * 子批次(产出)
     */
    private String childBatch;

    /**
     * 工序编号
     */
    private String operationNo;

    /**
     * 使用数量
     */
    private BigDecimal qty;

    /**
     * 创建时间
     */
    private LocalDateTime createTime;
}
