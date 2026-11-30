package com.mes.demo.module3_wms.entity;

/**
 * 入库状态枚举（与技术文档完全一致）
 *
 * @author MES开发团队
 */
public enum InboundState {
    WAIT_SCAN("等待扫码"),
    VALIDATING("校验中"),
    SAVING_PALLET("保存托盘"),
    WAIT_IQC("等待IQC"),
    QUERY_LOCATION("查询库位"),
    INBOUNDING("入库中"),
    PUTAWAY("上架中"),
    COMPLETED("完成"),
    
    // 异常状态
    VALIDATE_FAILED("校验失败"),
    IQC_FAILED("IQC不合格"),
    LOCATION_FULL("库位满"),
    DEVICE_ERROR("设备故障"),
    TIMEOUT("超时");
    
    private String desc;
    
    InboundState(String desc) {
        this.desc = desc;
    }
    
    public String getDesc() {
        return desc;
    }
}
