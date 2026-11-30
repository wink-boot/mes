package com.example.handler;/**
 * @author robin
 * @description
 * @version 1.0
 */

import com.example.core.StatusChangeEvent;
import com.example.core.StatusChangeHandler;
import com.example.model.dto.OrderSnapshotDTO;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;

/**
 * @author robin
 * @date 25.7.12 8:48
 */
@Component("order_delivered")
@Slf4j
public class OrderDeliveredHandler implements StatusChangeHandler<OrderSnapshotDTO> {
    @Override
    public void handler(String bizId, StatusChangeEvent statusChangeEventEnum, OrderSnapshotDTO orderSnapshotDTO) {
        log.info("OrderDeliveredHandler开始处理，statusChangeEventEnum===>{},orderSnapshotDTO===》{}", statusChangeEventEnum, orderSnapshotDTO);
    }
}
