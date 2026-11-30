package com.mes.demo.module4_fifo.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.LocalDateTime;

/**
 * 卷料库存实体
 *
 * @author MES开发团队
 */
@Data
@TableName("coil_inventory")
public class CoilInventory {
    
    @TableId(type = IdType.AUTO)
    private Long id;
    
    /**
     * 卷料编号
     */
    private String coilNo;
    
    /**
     * 物料型号
     */
    private String materialType;
    
    /**
     * 物料名称
     */
    private String materialName;
    
    /**
     * 长度(米)
     */
    private BigDecimal length;
    
    /**
     * 入库日期
     */
    private LocalDate inboundDate;
    
    /**
     * 状态：正常/冻结/解冻/MK
     */
    private String status;
    
    /**
     * 库位
     */
    private String location;
    
    /**
     * 冻结原因
     */
    private String freezeReason;
    
    /**
     * 创建时间
     */
    private LocalDateTime createTime;
    
    /**
     * 更新时间
     */
    private LocalDateTime updateTime;
}
