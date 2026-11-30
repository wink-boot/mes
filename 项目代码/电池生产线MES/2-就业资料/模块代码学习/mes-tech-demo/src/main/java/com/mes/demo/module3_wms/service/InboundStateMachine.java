package com.mes.demo.module3_wms.service;

import com.alibaba.fastjson2.JSONObject;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.mes.demo.module3_wms.entity.InboundState;
import com.mes.demo.module3_wms.entity.WmsInboundState;
import com.mes.demo.module3_wms.mapper.WmsInboundStateMapper;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.*;

/**
 * 立库入库状态机（与技术文档完全一致）
 *
 * @author MES开发团队
 */
@Slf4j
@Service
public class InboundStateMachine {
    
    @Autowired
    private WmsInboundStateMapper stateMapper;
    
    // 状态转换规则
    private static final Map<InboundState, List<InboundState>> ALLOWED_TRANSITIONS = 
        new HashMap<InboundState, List<InboundState>>() {{
            put(InboundState.WAIT_SCAN, Arrays.asList(InboundState.VALIDATING));
            put(InboundState.VALIDATING, Arrays.asList(InboundState.SAVING_PALLET, InboundState.VALIDATE_FAILED));
            put(InboundState.SAVING_PALLET, Arrays.asList(InboundState.WAIT_IQC));
            put(InboundState.WAIT_IQC, Arrays.asList(InboundState.QUERY_LOCATION, InboundState.IQC_FAILED));
            put(InboundState.QUERY_LOCATION, Arrays.asList(InboundState.INBOUNDING, InboundState.LOCATION_FULL));
            put(InboundState.INBOUNDING, Arrays.asList(InboundState.PUTAWAY));
            put(InboundState.PUTAWAY, Arrays.asList(InboundState.COMPLETED, InboundState.DEVICE_ERROR));
        }};
    
    /**
     * 初始化状态
     */
    public String initState(String palletNo) {
        WmsInboundState record = new WmsInboundState();
        record.setPalletNo(palletNo);
        record.setCurrentState(InboundState.WAIT_SCAN.name());
        
        stateMapper.insert(record);
        
        log.info("初始化入库状态: {}", palletNo);
        return record.getId().toString();
    }
    
    /**
     * 状态转换（与技术文档完全一致）
     */
    @Transactional
    public void transition(String palletNo, InboundState toState, String remark) {
        // 1. 查询当前状态
        WmsInboundState record = stateMapper.selectOne(
            new LambdaQueryWrapper<WmsInboundState>().eq(WmsInboundState::getPalletNo, palletNo)
        );
        
        if (record == null) {
            throw new RuntimeException("入库记录不存在: " + palletNo);
        }
        
        InboundState fromState = InboundState.valueOf(record.getCurrentState());
        
        // 2. 检查转换是否合法
        if (!canTransition(fromState, toState)) {
            throw new RuntimeException(String.format(
                "非法状态转换: %s -> %s", fromState, toState
            ));
        }
        
        // 3. 更新状态
        record.setPreviousState(fromState.name());
        record.setCurrentState(toState.name());
        record.setRemark(remark);
        
        stateMapper.updateById(record);
        
        log.info("状态转换: {} {} -> {}", palletNo, fromState, toState);
        
        // 4. 触发下一步动作
        triggerNextAction(palletNo, toState);
    }
    
    /**
     * 检查状态转换是否合法
     */
    private boolean canTransition(InboundState from, InboundState to) {
        List<InboundState> allowed = ALLOWED_TRANSITIONS.get(from);
        return allowed != null && allowed.contains(to);
    }
    
    /**
     * 触发下一步动作（与技术文档完全一致）
     */
    private void triggerNextAction(String palletNo, InboundState state) {
        switch (state) {
            case VALIDATING:
                // 调用MES接口校验
                validatePallet(palletNo);
                break;
                
            case SAVING_PALLET:
                // 保存托盘信息
                savePallet(palletNo);
                break;
                
            case QUERY_LOCATION:
                // 查询库位
                queryLocation(palletNo);
                break;
                
            case INBOUNDING:
                // 保存入库记录
                saveInbound(palletNo);
                break;
                
            case PUTAWAY:
                // 通知堆垛机上架
                notifyPutaway(palletNo);
                break;
                
            default:
                break;
        }
    }
    
    /**
     * 校验托盘
     */
    private void validatePallet(String palletNo) {
        try {
            // 模拟调用MES接口
            log.info("调用MES接口校验托盘: {}", palletNo);
            
            // 模拟校验成功
            boolean success = true;
            
            if (success) {
                transition(palletNo, InboundState.SAVING_PALLET, "校验成功");
            } else {
                transition(palletNo, InboundState.VALIDATE_FAILED, "校验失败");
            }
            
        } catch (Exception e) {
            log.error("校验托盘异常: " + palletNo, e);
            transition(palletNo, InboundState.VALIDATE_FAILED, e.getMessage());
        }
    }
    
    /**
     * 保存托盘
     */
    private void savePallet(String palletNo) {
        try {
            log.info("保存托盘信息: {}", palletNo);
            
            // 保存成功，等待IQC
            transition(palletNo, InboundState.WAIT_IQC, "等待质检");
            
        } catch (Exception e) {
            log.error("保存托盘异常: " + palletNo, e);
        }
    }
    
    /**
     * 查询库位
     */
    private void queryLocation(String palletNo) {
        try {
            log.info("查询库位: {}", palletNo);
            
            // 模拟查询库位
            String location = "W-A-1-" + new Random().nextInt(10);
            
            WmsInboundState record = stateMapper.selectOne(
                new LambdaQueryWrapper<WmsInboundState>().eq(WmsInboundState::getPalletNo, palletNo)
            );
            record.setLocation(location);
            stateMapper.updateById(record);
            
            transition(palletNo, InboundState.INBOUNDING, "库位: " + location);
            
        } catch (Exception e) {
            log.error("查询库位异常: " + palletNo, e);
        }
    }
    
    /**
     * 保存入库记录
     */
    private void saveInbound(String palletNo) {
        try {
            log.info("保存入库记录: {}", palletNo);
            
            transition(palletNo, InboundState.PUTAWAY, "准备上架");
            
        } catch (Exception e) {
            log.error("保存入库记录异常: " + palletNo, e);
        }
    }
    
    /**
     * 通知堆垛机上架
     */
    private void notifyPutaway(String palletNo) {
        log.info("通知堆垛机上架: {}", palletNo);
        
        // 模拟异步上架，3秒后完成
        new Thread(() -> {
            try {
                Thread.sleep(3000);
                transition(palletNo, InboundState.COMPLETED, "入库完成");
            } catch (InterruptedException e) {
                e.printStackTrace();
            }
        }).start();
    }
    
    /**
     * IQC质检完成回调（与技术文档完全一致）
     */
    public void onIQCCompleted(String palletNo, boolean pass) {
        WmsInboundState record = stateMapper.selectOne(
            new LambdaQueryWrapper<WmsInboundState>().eq(WmsInboundState::getPalletNo, palletNo)
        );
        
        if (!InboundState.WAIT_IQC.name().equals(record.getCurrentState())) {
            log.warn("状态不匹配，忽略IQC回调: {} {}", palletNo, record.getCurrentState());
            return;
        }
        
        if (pass) {
            // IQC合格，查询库位
            transition(palletNo, InboundState.QUERY_LOCATION, "IQC合格");
        } else {
            // IQC不合格
            transition(palletNo, InboundState.IQC_FAILED, "IQC不合格");
        }
    }
    
    /**
     * 查询状态
     */
    public WmsInboundState getState(String palletNo) {
        return stateMapper.selectOne(
            new LambdaQueryWrapper<WmsInboundState>().eq(WmsInboundState::getPalletNo, palletNo)
        );
    }
}
