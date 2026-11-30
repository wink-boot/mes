package com.mes.demo.module1_trace.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 批次信息实体（教程版）
 *
 * @author MES学习教程
 */
@Data
@TableName("batch_info")
public class BatchInfo {

    @TableId(type = IdType.AUTO)
    private Long id;

    /**
     * 批次号
     */
    private String batchNo;

    /**
     * 工序编号
     */
    private String operationNo;

    /**
     * 工序名称
     */
    private String operationName;

    /**
     * 物料编码
     */
    private String materialCode;

    /**
     * 物料名称
     */
    private String materialName;

    /**
     * 数量
     */
    private Integer qty;

    /**
     * 创建时间
     */
    private LocalDateTime createTime;
}
