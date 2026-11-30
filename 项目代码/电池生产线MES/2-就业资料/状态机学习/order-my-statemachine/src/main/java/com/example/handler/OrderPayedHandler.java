package com.example.handler;/**
 * @author robin
 * @description
 * @version 1.0
 */

import com.example.core.StatusChangeEvent;
import com.example.core.StatusChangeHandler;
import com.example.model.dto.OrderSnapshotDTO;
import com.example.service.OrderService;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;


/**
 * @author robin
 * @date 25.7.11 22:56
 */
@Slf4j
@Component("order_payed")
@RequiredArgsConstructor
public class OrderPayedHandler implements StatusChangeHandler<OrderSnapshotDTO> {
    private final OrderService orderService;

    @Override
    public void handler(String bizId, StatusChangeEvent statusChangeEventEnum, OrderSnapshotDTO orderSnapshotDTO) {
        log.info("OrderPayedHandler开始处理，statusChangeEventEnum===>{},orderSnapshotDTO===》{}", statusChangeEventEnum, orderSnapshotDTO);
    }
}
