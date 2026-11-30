package com.mes.demo.module3_wms.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 入库状态记录实体
 *
 * @author MES开发团队
 */
@Data
@TableName("wms_inbound_state")
public class WmsInboundState {
    
    @TableId(type = IdType.AUTO)
    private Long id;
    
    /**
     * 托盘号
     */
    private String palletNo;
    
    /**
     * 当前状态
     */
    private String currentState;
    
    /**
     * 前一状态
     */
    private String previousState;
    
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
    private BigDecimal qty;
    
    /**
     * 库位
     */
    private String location;
    
    /**
     * 备注
     */
    private String remark;
    
    /**
     * 创建时间
     */
    private LocalDateTime createTime;
    
    /**
     * 更新时间
     */
    private LocalDateTime updateTime;
}
