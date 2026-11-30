package com.mes.demo.module2_device.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 设备测试记录实体
 *
 * @author MES开发团队
 */
@Data
@TableName("device_test_record")
public class DeviceTestRecord {
    
    @TableId(type = IdType.AUTO)
    private Long id;
    
    /**
     * 产品序列号
     */
    private String serialNo;
    
    /**
     * 设备编号
     */
    private String deviceNo;
    
    /**
     * 电压(V)
     */
    private BigDecimal voltage;
    
    /**
     * 内阻(mΩ)
     */
    private BigDecimal resistance;
    
    /**
     * 容量(mAh)
     */
    private BigDecimal capacity;
    
    /**
     * 档位：A品/B品/不良
     */
    private String grade;
    
    /**
     * 重试次数
     */
    private Integer retryTimes;
    
    /**
     * 测试耗时(ms)
     */
    private Integer testDuration;
    
    /**
     * 状态：SUCCESS/FAIL
     */
    private String status;
    
    /**
     * 备注
     */
    private String remark;
    
    /**
     * 创建时间
     */
    private LocalDateTime createTime;
}
