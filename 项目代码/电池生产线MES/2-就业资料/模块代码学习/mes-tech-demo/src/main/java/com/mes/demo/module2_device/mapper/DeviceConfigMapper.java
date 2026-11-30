package com.mes.demo.module2_device.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.mes.demo.module2_device.entity.DeviceConfig;
import org.apache.ibatis.annotations.Mapper;

/**
 * 设备配置Mapper
 *
 * @author MES开发团队
 */
@Mapper
public interface DeviceConfigMapper extends BaseMapper<DeviceConfig> {
}
