package com.mes.demo.module2_device.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 设备配置实体
 *
 * @author MES开发团队
 */
@Data
@TableName("device_config")
public class DeviceConfig {
    
    @TableId(type = IdType.AUTO)
    private Long id;
    
    /**
     * 设备编号
     */
    private String deviceNo;
    
    /**
     * 串口号
     */
    private String portName;
    
    /**
     * 波特率
     */
    private Integer baudrate;
    
    /**
     * 最大重试次数
     */
    private Integer maxRetryTimes;
    
    /**
     * 初始延时(秒)
     */
    private BigDecimal readDelayTime;
    
    /**
     * 重试递增(秒)
     */
    private BigDecimal retryIncrement;
    
    /**
     * 是否启用CRC校验
     */
    private Boolean enableCrc;
    
    /**
     * 创建时间
     */
    private LocalDateTime createTime;
    
    /**
     * 更新时间
     */
    private LocalDateTime updateTime;
}
