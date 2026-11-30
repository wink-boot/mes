package com.mes.demo.module4_fifo.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.mes.demo.module4_fifo.entity.CoilInventory;
import org.apache.ibatis.annotations.Mapper;

/**
 * 卷料库存Mapper
 *
 * @author MES开发团队
 */
@Mapper
public interface CoilInventoryMapper extends BaseMapper<CoilInventory> {
}
