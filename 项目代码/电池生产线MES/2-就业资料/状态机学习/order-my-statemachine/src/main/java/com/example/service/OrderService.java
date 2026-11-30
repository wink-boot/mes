package com.example.service;

import com.baomidou.mybatisplus.extension.service.IService;
import com.example.model.Order;

public interface OrderService extends IService<Order> {
    public Order create(Order order);

    public Order pay(Long id);

    public Order deliver(Long id);

    public Order receive(Long id);
}
