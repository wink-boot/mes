package com.example.enums;

import com.example.core.StatusChangeEvent;
import lombok.AllArgsConstructor;
import lombok.Getter;

/**
 * @author robin
 * 订单事件枚举
 * 支付，发货，确认收货
 */
@Getter
@AllArgsConstructor
public enum OrderEvent implements StatusChangeEvent {
    // 支付，发货，确认收货
    PAYED(OrderStatus.WAIT_PAYMENT, OrderStatus.WAIT_DELIVER, "支付事件完成", "payed"),
    DELIVERY(OrderStatus.WAIT_DELIVER, OrderStatus.WAIT_RECEIVE, "发货事件完成", "delivered"),
    RECEIVED(OrderStatus.WAIT_RECEIVE, OrderStatus.FINISH, "收货事件完成", "received");

    private final OrderStatus sourceStatus;
    private final OrderStatus targetStatus;
    private final String desc;
    private final String code;
}
