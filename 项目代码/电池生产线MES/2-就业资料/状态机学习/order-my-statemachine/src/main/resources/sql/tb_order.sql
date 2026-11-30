CREATE TABLE `tb_order`
(
    `id`          bigint(20) unsigned NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    `order_code`  varchar(128) COLLATE utf8mb4_bin DEFAULT NULL COMMENT '订单编码',
    `status`      smallint(3)                      DEFAULT NULL COMMENT '订单状态',
    `name`        varchar(64) COLLATE utf8mb4_bin  DEFAULT NULL COMMENT '订单名称',
    `price`       decimal(12, 2)                   DEFAULT NULL COMMENT '价格',
    `delete_flag` tinyint(2)          NOT NULL     DEFAULT '0' COMMENT '删除标记，0未删除  1已删除',
    `create_time` timestamp                        DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` timestamp                        DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    `remark`      varchar(64) COLLATE utf8mb4_bin  DEFAULT NULL COMMENT '备注',
    PRIMARY KEY (`id`)
) ENGINE = InnoDB
  AUTO_INCREMENT = 6
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_bin COMMENT ='订单表';

/*Data for the table `tb_order` */

INSERT INTO tb_order (order_code, status, name, price, remark)
VALUES ('ORD-20250709-001', 1, 'iPhone 15 Pro', 899.99, '新客户首单');

-- 2. 待发货订单 (WAIT_DELIVER)
INSERT INTO tb_order (order_code, status, name, price, remark, create_time)
VALUES ('ORD-20250709-002', 2, 'MacBook Air M2', 1099.99, '企业采购', '2025-07-08 10:00:00');

-- 3. 待收货订单 (WAIT_RECEIVE)
INSERT INTO tb_order (order_code, status, name, price, remark, create_time, update_time)
VALUES ('ORD-20250709-003', 3, 'iPad Pro 12.9', 799.99, '生日礼物', '2025-07-07 14:30:00', '2025-07-08 09:15:00');

-- 4. 已完成订单 (FINISH)
INSERT INTO tb_order (order_code, status, name, price, delete_flag, create_time, update_time)
VALUES ('ORD-20250706-004', 4, 'AirPods Pro', 199.99, 0, '2025-07-05 16:45:00', '2025-07-07 11:20:00');

-- 5. 已关闭订单 (CLOSED)
INSERT INTO tb_order (order_code, status, name, price, remark, delete_flag, create_time, update_time)
VALUES ('ORD-20250705-005', 5, 'Apple Watch Series 9', 399.99, '客户取消订单', 1, '2025-07-05 09:30:00',
        '2025-07-05 10:45:00');
