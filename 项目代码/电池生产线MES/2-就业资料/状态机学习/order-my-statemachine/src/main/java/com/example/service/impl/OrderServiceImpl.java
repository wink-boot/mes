package com.example.service.impl;

import cn.hutool.core.bean.BeanUtil;
import com.baomidou.mybatisplus.core.toolkit.Assert;
import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import com.example.config.OrderStateMachine;
import com.example.enums.OrderEvent;
import com.example.enums.OrderStatus;
import com.example.mapper.OrderMapper;
import com.example.model.Order;
import com.example.model.dto.OrderSnapshotDTO;
import com.example.service.OrderService;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;

/**
 * @author robin
 */
@Slf4j
@Service("orderService")
@RequiredArgsConstructor
public class OrderServiceImpl extends ServiceImpl<OrderMapper, Order> implements OrderService {
    private final OrderStateMachine orderStateMachine;

    /**
     * 创建订单
     *
     * @param order
     * @return
     */
    @Override
    public Order create(Order order) {
        order.setStatus(OrderStatus.WAIT_PAYMENT);
        save(order);
        orderStateMachine.start(String.valueOf(order.getId()), BeanUtil.toBean(order, OrderSnapshotDTO.class));
        log.info("创建订单，状态机初始化======>");
        return order;
    }

    /**
     * 对订单进行支付
     *
     * @param id
     * @return
     */
    @Override
    public Order pay(Long id) {
        Order order = getById(id);
        Assert.notNull(order, "订单不存在");
        // TODO 如果是待支付状态，才能更改订单状态为待发货
        orderStateMachine.changeStatus(String.valueOf(order.getId()), OrderEvent.PAYED, BeanUtil.toBean(order, OrderSnapshotDTO.class));
        return order;
    }

    /**
     * 对订单进行发货
     *
     * @param id
     * @return
     */
    @Override
    public Order deliver(Long id) {
        Order order = getById(id);
        Assert.notNull(order, "订单不存在");
        // TODO 如果是待发货状态，才能更改订单状态为待收货
        orderStateMachine.changeStatus(String.valueOf(order.getId()), OrderEvent.DELIVERY, BeanUtil.toBean(order, OrderSnapshotDTO.class));
        return order;
    }

    /**
     * 对订单进行确认收货
     *
     * @param id
     * @return
     */
    @Override
    public Order receive(Long id) {
        Order order = getById(id);
        Assert.notNull(order, "订单不存在");
        // TODO 如果是待收货状态，才能更改订单状态为已完成
        orderStateMachine.changeStatus(String.valueOf(order.getId()), OrderEvent.RECEIVED, BeanUtil.toBean(order, OrderSnapshotDTO.class));
        return order;
    }
}

