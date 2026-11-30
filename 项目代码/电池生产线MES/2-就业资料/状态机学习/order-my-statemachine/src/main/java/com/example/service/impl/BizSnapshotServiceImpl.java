package com.example.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.IdWorker;
import com.baomidou.mybatisplus.core.toolkit.ObjectUtils;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.example.core.StatusDefine;
import com.example.model.BizSnapshot;
import com.example.mapper.BizSnapshotMapper;
import com.example.service.BizSnapshotService;
import org.springframework.stereotype.Component;

/**
 * 业务数据服务层
 *
 * @author itcast
 * @create 2023/8/18 20:33
 **/
@Component
public class BizSnapshotServiceImpl implements BizSnapshotService {
    /**
     * 业务快照数据层处理程序
     */
    private final BizSnapshotMapper bizSnapshotMapper;

    /**
     * 默认分库键值，不进行分库时使用
     */
    private static final Long DEFAULT_DB_SHARD_ID = 1L;

    /**
     * 构造器
     *
     * @param bizSnapshotMapper 业务快照数据层处理程序
     */
    public BizSnapshotServiceImpl(BizSnapshotMapper bizSnapshotMapper) {
        this.bizSnapshotMapper = bizSnapshotMapper;
    }

    /**
     * 新增业务快照
     *
     * @param dbShardId        分库键
     * @param stateMachineName 状态机名称
     * @param bizId            业务id
     * @param statusDefine     状态
     * @param bizSnapshot      业务快照
     */
    @Override
    public void save(Long dbShardId, String stateMachineName, String bizId, StatusDefine statusDefine, String bizSnapshot) {
        BizSnapshot model = BizSnapshot.builder()
                                       .id(IdWorker.getId())
                                       .stateMachineName(stateMachineName)
                                       .bizId(bizId)
                                       .dbShardId(dbShardId)
                                       .state(statusDefine.getCode())
                                       .bizData(bizSnapshot).build();

        //如果分库键为空，即数据库不进行分库，使其默认值为1
        if (null == dbShardId) {
            model.setDbShardId(DEFAULT_DB_SHARD_ID);
        }
        bizSnapshotMapper.insert(model);
    }

    /**
     * 根据业务id和状态查询最新业务快照
     *
     * @param stateMachineName 状态机名称
     * @param bizId            业务id
     * @param state            状态代码
     * @return 业务快照
     */
    @Override
    public String findLastSnapshotByBizIdAndState(String stateMachineName, String bizId, String state) {
        LambdaQueryWrapper<BizSnapshot> queryWrapper = Wrappers.<BizSnapshot>lambdaQuery()
                                                               .eq(ObjectUtils.isNotEmpty(stateMachineName), BizSnapshot::getStateMachineName, stateMachineName)
                                                               .eq(ObjectUtils.isNotEmpty(bizId), BizSnapshot::getBizId, bizId)
                                                               .eq(ObjectUtils.isNotEmpty(state), BizSnapshot::getState, state)
                                                               .gt(BizSnapshot::getDbShardId, 0)
                                                               .orderByDesc(BizSnapshot::getCreateTime)
                                                               .last("limit 1");
        BizSnapshot bizSnapshot = bizSnapshotMapper.selectOne(queryWrapper);
        return ObjectUtils.isNotNull(bizSnapshot) ? bizSnapshot.getBizData() : null;
    }
}
