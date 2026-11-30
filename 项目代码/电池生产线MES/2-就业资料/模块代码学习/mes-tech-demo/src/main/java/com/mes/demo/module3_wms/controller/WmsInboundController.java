package com.mes.demo.module3_wms.controller;

import com.mes.demo.common.Result;
import com.mes.demo.module3_wms.entity.InboundState;
import com.mes.demo.module3_wms.entity.WmsInboundState;
import com.mes.demo.module3_wms.service.InboundStateMachine;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.bind.annotation.*;

/**
 * 立库入库API（与技术文档完全一致）
 *
 * @author MES开发团队
 */
@Tag(name = "模块3：立库WMS状态机对接", description = "立库入库API")
@Slf4j
@RestController
@RequestMapping("/api/wms")
public class WmsInboundController {
    
    @Autowired
    private InboundStateMachine stateMachine;
    
    /**
     * 入库流程
     * POST /api/wms/inbound?palletNo=P001
     */
    @PostMapping("/inbound")
    @Operation(summary = "启动入库流程（状态机自动流转）")
    public Result<String> startInbound(
            @Parameter(description = "托盘号") @RequestParam String palletNo) {
        
        log.info("启动入库流程: {}", palletNo);
        
        try {
            // 1. 初始化状态
            stateMachine.initState(palletNo);
            
            // 2. 开始校验（触发状态流转）
            stateMachine.transition(palletNo, InboundState.VALIDATING, "开始校验");
            
            return Result.success("入库流程已启动，状态机自动流转中", palletNo);
            
        } catch (Exception e) {
            log.error("入库流程启动失败", e);
            return Result.error("入库流程启动失败: " + e.getMessage());
        }
    }
    
    /**
     * 查询状态
     * GET /api/wms/state?palletNo=P001
     */
    @GetMapping("/state")
    @Operation(summary = "查询入库状态")
    public Result<WmsInboundState> getState(
            @Parameter(description = "托盘号") @RequestParam String palletNo) {
        
        WmsInboundState state = stateMachine.getState(palletNo);
        
        if (state == null) {
            return Result.error("托盘不存在: " + palletNo);
        }
        
        return Result.success(state);
    }
    
    /**
     * IQC质检回调
     * POST /api/wms/iqc-callback?palletNo=P001&pass=true
     */
    @PostMapping("/iqc-callback")
    @Operation(summary = "IQC质检完成回调")
    public Result iqcCallback(
            @Parameter(description = "托盘号") @RequestParam String palletNo,
            @Parameter(description = "是否合格") @RequestParam boolean pass) {
        
        log.info("IQC质检回调: {}, pass={}", palletNo, pass);
        
        try {
            stateMachine.onIQCCompleted(palletNo, pass);
            return Result.success("IQC回调处理成功");
        } catch (Exception e) {
            log.error("IQC回调处理失败", e);
            return Result.error("IQC回调处理失败: " + e.getMessage());
        }
    }
}
