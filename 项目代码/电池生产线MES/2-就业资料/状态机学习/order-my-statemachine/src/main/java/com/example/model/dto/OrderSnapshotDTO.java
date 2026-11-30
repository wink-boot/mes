package com.example.model.dto;/**
 * @author robin
 * @description
 * @version 1.0
 */

import com.example.core.StateMachineSnapshot;
import com.example.enums.OrderStatus;
import lombok.*;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * @author robin
 */
@EqualsAndHashCode(callSuper = true)
@Data
@Builder
@AllArgsConstructor
@NoArgsConstructor
public class OrderSnapshotDTO extends StateMachineSnapshot {

    private Long id;
    /**
     * 订单编号
     */
    private String orderCode;

    /**
     * 订单状态: 1-待支付, 2-待发货, 3-待收货, 4-已完成
     */
    private OrderStatus status;

    /**
     * 商品名称
     */
    private String name;

    /**
     * 商品价格
     */
    private BigDecimal price;

    /**
     * 删除标识: true-已删除, false-未删除
     */
    private Boolean deleteFlag;

    /**
     * 创建时间
     */
    private LocalDateTime createTime;

    /**
     * 更新时间
     */
    private LocalDateTime updateTime;

    /**
     * 备注信息
     */
    private String remark;

    @Override
    public String getSnapshotId() {
        return String.valueOf(id);
    }

    @Override
    public Integer getSnapshotStatus() {
        return status.getStatus();
    }

    @Override
    public void setSnapshotId(String snapshotId) {
        if (snapshotId != null) {
            this.id = Long.parseLong(snapshotId);
        }
    }

    @Override
    public void setSnapshotStatus(Integer snapshotStatus) {
        if (snapshotStatus != null) {
            this.status = OrderStatus.getByStatus(snapshotStatus);
        }
    }
}
