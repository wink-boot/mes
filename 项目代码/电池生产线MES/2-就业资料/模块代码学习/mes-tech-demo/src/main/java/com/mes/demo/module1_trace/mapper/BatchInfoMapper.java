package com.mes.demo.module1_trace.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.mes.demo.module1_trace.entity.BatchInfo;
import org.apache.ibatis.annotations.Mapper;

/**
 * 批次信息Mapper
 *
 * @author MES学习教程
 */
@Mapper
public interface BatchInfoMapper extends BaseMapper<BatchInfo> {
}
