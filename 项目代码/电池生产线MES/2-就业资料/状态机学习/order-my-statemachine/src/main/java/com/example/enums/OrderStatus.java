package com.example.enums;

import com.baomidou.mybatisplus.annotation.EnumValue;
import com.example.core.StatusDefine;
import com.fasterxml.jackson.annotation.JsonValue;
import lombok.AllArgsConstructor;

/**
 * @author robin
 */
@AllArgsConstructor
public enum OrderStatus implements StatusDefine {
    // 待支付，待发货，待收货，已完成
    WAIT_PAYMENT(1, "待支付", "NO_PAY"), WAIT_DELIVER(2, "待发货", "WAIT_DELIVER"), WAIT_RECEIVE(3, "待收货", "WAIT_RECEIVE"), FINISH(4, "已完成", "FINISH");
    // 状态编号
    @EnumValue
    @JsonValue
    private final Integer status;
    private final String desc;
    private final String code;


    public static OrderStatus getByStatus(Integer status) {
        for (OrderStatus os : values()) {
            if (os.getStatus().equals(status)) {
                return os;
            }
        }
        throw new RuntimeException("enum not exists.");
    }

    @Override
    public Integer getStatus() {
        return this.status;
    }

    @Override
    public String getDesc() {
        return this.desc;
    }

    @Override
    public String getCode() {
        return this.code;
    }
}
