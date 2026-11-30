package com.mes.dashboard.dto;

import lombok.AllArgsConstructor;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;

/**
 * 缺料明细行。
 *
 * @author MES
 */
@Data
@NoArgsConstructor
@AllArgsConstructor
public class StockShortageVO {

    /** 物料ID */
    private Long materialId;

    /** 物料编码 */
    private String materialCode;

    /** 物料名称 */
    private String materialName;

    /** 单位 */
    private String unit;

    /** 按工单计划量折算的需求量 */
    private BigDecimal requiredQuantity;

    /** 当前可用库存（available_quantity 汇总） */
    private BigDecimal availableQuantity;

    /** 缺口 = required - available（>0 表示不足） */
    private BigDecimal shortageQuantity;
}
