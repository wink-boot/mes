package com.example.config;

import com.example.core.AbstractStateMachine;
import com.example.core.StatusDefine;
import com.example.enums.OrderStatus;
import com.example.model.dto.OrderSnapshotDTO;
import com.example.service.BizSnapshotService;
import com.example.service.StateMachinePersister;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.stereotype.Component;

/**
 * 不同业务需要状态管理都要重新继承AbstractStateMachine
 *
 * @author robin
 */
@Component("orderStateMachine")
public class OrderStateMachine extends AbstractStateMachine<OrderSnapshotDTO> {
    /**
     * 构建订单状态机对象
     *
     * @param stateMachinePersister 状态机持久化service
     * @param bizSnapshotService    订单快照service
     * @param redisTemplate
     */
    public OrderStateMachine(StateMachinePersister stateMachinePersister, BizSnapshotService bizSnapshotService, RedisTemplate redisTemplate) {
        super(stateMachinePersister, bizSnapshotService, redisTemplate);
    }

    @Override
    protected String getName() {
        return "order";
    }

    @Override
    protected void postProcessor(OrderSnapshotDTO bizSnapshot) {

    }

    @Override
    protected StatusDefine getInitState() {
        return OrderStatus.WAIT_PAYMENT;
    }
}
