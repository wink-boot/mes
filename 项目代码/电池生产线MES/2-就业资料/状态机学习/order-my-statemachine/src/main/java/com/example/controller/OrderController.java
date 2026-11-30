package com.example.controller;

import com.example.model.Order;
import com.example.service.OrderService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;

/**
 * @author robin
 */
@RestController
@RequestMapping("/order")
@RequiredArgsConstructor
public class OrderController {
    private final OrderService orderService;

    /**
     * 根据id查询订单
     *
     * @return
     */
    @GetMapping("/getById")
    public Order getById(@RequestParam("id") Long id) {
        // 根据id查询订单
        return orderService.getById(id);
    }

    /**
     * 创建订单
     *
     * @return
     */
    @PostMapping("/create")
    public String create(@RequestBody Order order) {
        // 创建订单
        orderService.create(order);
        return "sucess";
    }

    /**
     * 对订单进行支付
     *
     * @param id
     * @return
     */
    @PostMapping("/pay")
    public String pay(@RequestParam("id") Long id) {
        // 对订单进行支付
        orderService.pay(id);
        return "success";
    }

    /**
     * 对订单进行发货
     *
     * @param id
     * @return
     */
    @PostMapping("/deliver")
    public String deliver(@RequestParam("id") Long id) {
        // 对订单进行确认收货
        orderService.deliver(id);
        return "success";
    }

    /**
     * 对订单进行确认收货
     *
     * @param id
     * @return
     */
    @PostMapping("/receive")
    public String receive(@RequestParam("id") Long id) {
        // 对订单进行确认收货
        orderService.receive(id);
        return "success";
    }
}
