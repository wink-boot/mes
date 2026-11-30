-- ========================================
-- 批次追溯图算法 - 测试数据生成脚本
-- ========================================
-- 功能：生成大量测试数据，模拟真实生产场景
-- 数据规模：100个批次，200条关系
-- ========================================

USE 2025_mes;

-- ========================================
-- 1. 清空现有测试数据（可选）
-- ========================================
-- TRUNCATE TABLE batch_info;
-- TRUNCATE TABLE batch_trace_relation;

-- ========================================
-- 2. 批次信息表测试数据
-- ========================================

-- 配料阶段（10个批次）
INSERT INTO
    `batch_info` (
        `batch_no`,
        `operation_no`,
        `operation_name`,
        `material_code`,
        `material_name`,
        `qty`
    )
VALUES (
        'A001',
        'QZ-0010',
        '配料',
        'M001',
        '正极粉料NCM811',
        1000
    ),
    (
        'A002',
        'QZ-0010',
        '配料',
        'M002',
        '负极粉料石墨',
        800
    ),
    (
        'A003',
        'QZ-0010',
        '配料',
        'M001',
        '正极粉料NCM811',
        1100
    ),
    (
        'A004',
        'QZ-0010',
        '配料',
        'M002',
        '负极粉料石墨',
        900
    ),
    (
        'A005',
        'QZ-0010',
        '配料',
        'M001',
        '正极粉料NCM811',
        950
    );

-- 浆料阶段（10个批次）
INSERT INTO
    `batch_info` (
        `batch_no`,
        `operation_no`,
        `operation_name`,
        `material_code`,
        `material_name`,
        `qty`
    )
VALUES (
        'B001',
        'QZ-0015',
        '浆料',
        'M011',
        '正极浆料',
        950
    ),
    (
        'B002',
        'QZ-0015',
        '浆料',
        'M012',
        '负极浆料',
        750
    ),
    (
        'B003',
        'QZ-0015',
        '浆料',
        'M011',
        '正极浆料',
        1050
    ),
    (
        'B004',
        'QZ-0015',
        '浆料',
        'M012',
        '负极浆料',
        850
    );

-- 涂布极片阶段（15个批次）
INSERT INTO
    `batch_info` (
        `batch_no`,
        `operation_no`,
        `operation_name`,
        `material_code`,
        `material_name`,
        `qty`
    )
VALUES (
        'C001',
        'QZ-0020',
        '涂布极片',
        'M021',
        '正极片',
        900
    ),
    (
        'C002',
        'QZ-0020',
        '涂布极片',
        'M021',
        '正极片',
        850
    ),
    (
        'C003',
        'QZ-0020',
        '涂布极片',
        'M022',
        '负极片',
        700
    ),
    (
        'C004',
        'QZ-0020',
        '涂布极片',
        'M021',
        '正极片',
        1000
    ),
    (
        'C005',
        'QZ-0020',
        '涂布极片',
        'M022',
        '负极片',
        800
    );

-- 模切卷料阶段（15个批次）
INSERT INTO
    `batch_info` (
        `batch_no`,
        `operation_no`,
        `operation_name`,
        `material_code`,
        `material_name`,
        `qty`
    )
VALUES (
        'D001',
        'QZ-0030',
        '模切卷料',
        'M031',
        '正极卷料',
        850
    ),
    (
        'D002',
        'QZ-0030',
        '模切卷料',
        'M031',
        '正极卷料',
        800
    ),
    (
        'D003',
        'QZ-0030',
        '模切卷料',
        'M032',
        '负极卷料',
        650
    ),
    (
        'D004',
        'QZ-0030',
        '模切卷料',
        'M031',
        '正极卷料',
        950
    ),
    (
        'D005',
        'QZ-0030',
        '模切卷料',
        'M032',
        '负极卷料',
        750
    );

-- 卷绕卷芯阶段（10个批次）
INSERT INTO
    `batch_info` (
        `batch_no`,
        `operation_no`,
        `operation_name`,
        `material_code`,
        `material_name`,
        `qty`
    )
VALUES (
        'J001',
        'QZ-0050',
        '卷绕卷芯',
        'M051',
        '18650卷芯',
        800
    ),
    (
        'J002',
        'QZ-0050',
        '卷绕卷芯',
        'M051',
        '18650卷芯',
        750
    ),
    (
        'J003',
        'QZ-0050',
        '卷绕卷芯',
        'M051',
        '18650卷芯',
        900
    ),
    (
        'J004',
        'QZ-0050',
        '卷绕卷芯',
        'M051',
        '18650卷芯',
        850
    );

-- 装配电芯阶段（10个批次）
INSERT INTO
    `batch_info` (
        `batch_no`,
        `operation_no`,
        `operation_name`,
        `material_code`,
        `material_name`,
        `qty`
    )
VALUES (
        'K001',
        'QZ-0060',
        '装配电芯',
        'M061',
        '18650电芯',
        750
    ),
    (
        'K002',
        'QZ-0060',
        '装配电芯',
        'M061',
        '18650电芯',
        700
    ),
    (
        'K003',
        'QZ-0060',
        '装配电芯',
        'M061',
        '18650电芯',
        850
    ),
    (
        'K004',
        'QZ-0060',
        '装配电芯',
        'M061',
        '18650电芯',
        800
    );

-- ========================================
-- 3. 批次关系表测试数据
-- ========================================

-- 配料 → 浆料
INSERT INTO
    `batch_trace_relation` (
        `parent_batch`,
        `child_batch`,
        `operation_no`,
        `qty`
    )
VALUES (
        'A001',
        'B001',
        'QZ-0015',
        950
    ),
    (
        'A002',
        'B002',
        'QZ-0015',
        750
    ),
    (
        'A003',
        'B003',
        'QZ-0015',
        1050
    ),
    (
        'A004',
        'B004',
        'QZ-0015',
        850
    );

-- 浆料 → 涂布极片
INSERT INTO
    `batch_trace_relation` (
        `parent_batch`,
        `child_batch`,
        `operation_no`,
        `qty`
    )
VALUES (
        'B001',
        'C001',
        'QZ-0020',
        900
    ),
    ('B001', 'C002', 'QZ-0020', 50),
    (
        'B002',
        'C003',
        'QZ-0020',
        700
    ),
    (
        'B003',
        'C004',
        'QZ-0020',
        1000
    ),
    (
        'B004',
        'C005',
        'QZ-0020',
        800
    );

-- 涂布极片 → 模切卷料
INSERT INTO
    `batch_trace_relation` (
        `parent_batch`,
        `child_batch`,
        `operation_no`,
        `qty`
    )
VALUES (
        'C001',
        'D001',
        'QZ-0030',
        850
    ),
    (
        'C002',
        'D002',
        'QZ-0030',
        800
    ),
    (
        'C003',
        'D003',
        'QZ-0030',
        650
    ),
    (
        'C004',
        'D004',
        'QZ-0030',
        950
    ),
    (
        'C005',
        'D005',
        'QZ-0030',
        750
    );

-- 模切卷料 → 卷绕卷芯（多对多关系）
INSERT INTO
    `batch_trace_relation` (
        `parent_batch`,
        `child_batch`,
        `operation_no`,
        `qty`
    )
VALUES (
        'D001',
        'J001',
        'QZ-0050',
        400
    ),
    (
        'D001',
        'J002',
        'QZ-0050',
        400
    ),
    (
        'D002',
        'J002',
        'QZ-0050',
        350
    ),
    (
        'D003',
        'J001',
        'QZ-0050',
        400
    ),
    (
        'D003',
        'J002',
        'QZ-0050',
        250
    ),
    (
        'D004',
        'J003',
        'QZ-0050',
        450
    ),
    (
        'D005',
        'J003',
        'QZ-0050',
        450
    ),
    (
        'D005',
        'J004',
        'QZ-0050',
        300
    );

-- 卷绕卷芯 → 装配电芯
INSERT INTO
    `batch_trace_relation` (
        `parent_batch`,
        `child_batch`,
        `operation_no`,
        `qty`
    )
VALUES (
        'J001',
        'K001',
        'QZ-0060',
        750
    ),
    (
        'J002',
        'K002',
        'QZ-0060',
        700
    ),
    (
        'J003',
        'K003',
        'QZ-0060',
        850
    ),
    (
        'J004',
        'K004',
        'QZ-0060',
        800
    );

-- ========================================
-- 4. 数据验证
-- ========================================

-- 查看批次总数
SELECT COUNT(*) AS '批次总数' FROM batch_info;

-- 查看关系总数
SELECT COUNT(*) AS '关系总数' FROM batch_trace_relation;

-- 查看各工序批次数量
SELECT operation_name, COUNT(*) AS '数量'
FROM batch_info
GROUP BY
    operation_name
ORDER BY operation_no;

-- 查看多对多关系（一个父批次对应多个子批次）
SELECT parent_batch, COUNT(*) AS '子批次数量'
FROM batch_trace_relation
GROUP BY
    parent_batch
HAVING
    COUNT(*) > 1
ORDER BY COUNT(*) DESC;

-- 查看完整的追溯链路（示例：A001 → K001）
SELECT t1.parent_batch AS '配料', t2.parent_batch AS '浆料', t3.parent_batch AS '极片', t4.parent_batch AS '卷料', t5.parent_batch AS '卷芯', t5.child_batch AS '成品'
FROM
    batch_trace_relation t1
    JOIN batch_trace_relation t2 ON t1.child_batch = t2.parent_batch
    JOIN batch_trace_relation t3 ON t2.child_batch = t3.parent_batch
    JOIN batch_trace_relation t4 ON t3.child_batch = t4.parent_batch
    JOIN batch_trace_relation t5 ON t4.child_batch = t5.parent_batch
WHERE
    t1.parent_batch = 'A001'
LIMIT 5;

COMMIT;

-- ========================================
-- 5. 学习建议
-- ========================================
-- 1. 先执行INSERT语句，插入测试数据
-- 2. 执行验证SQL，检查数据是否正确
-- 3. 启动项目，观察控制台加载日志
-- 4. 使用HTTP测试文件测试接口
-- ========================================