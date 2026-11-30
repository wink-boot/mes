package com.mes.demo.module4_fifo.controller;

import com.mes.demo.common.Result;
import com.mes.demo.module4_fifo.entity.CoilInventory;
import com.mes.demo.module4_fifo.service.CoilFifoService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.Data;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.bind.annotation.*;

import java.util.List;

/**
 * 卷料FIFO API（与技术文档完全一致）
 *
 * @author MES开发团队
 */
@Tag(name = "模块4：卷料先進先出加权算法", description = "卷料FIFO API")
@Slf4j
@RestController
@RequestMapping("/api/fifo")
public class CoilFifoController {
    
    @Autowired
    private CoilFifoService fifoService;
    
    /**
     * 智能推荐卷料
     * GET /api/fifo/recommend?type=正极片&length=1000&machine=A-1
     */
    @GetMapping("/recommend")
    @Operation(summary = "智能推荐卷料（加权FIFO算法）")
    public Result<RecommendResponse> recommend(
            @Parameter(description = "物料型号") @RequestParam String type,
            @Parameter(description = "需求长度") @RequestParam double length,
            @Parameter(description = "機台位置") @RequestParam(defaultValue = "A-1") String machine) {
        
        log.info("收到推荐请求: type={}, length={}米, machine={}", type, length, machine);
        
        List recommendations = fifoService.recommendCoils(type, length, machine);
        
        RecommendResponse response = new RecommendResponse();
        response.setMaterialType(type);
        response.setRequiredLength(length);
        response.setMachineLocation(machine);
        response.setRecommendCount(recommendations.size());
        response.setRecommendations(recommendations);
        
        return Result.success("推荐成功", response);
    }
    
    /**
     * 冻结卷料
     * POST /api/fifo/freeze?coilNo=C001&reason=质检
     */
    @PostMapping("/freeze")
    @Operation(summary = "冻结卷料")
    public Result freezeCoil(
            @Parameter(description = "卷料编号") @RequestParam String coilNo,
            @Parameter(description = "冻结原因") @RequestParam String reason) {
        
        fifoService.freezeCoil(coilNo, reason);
        return Result.success("卷料已冻结");
    }
    
    /**
     * 解冻卷料
     * POST /api/fifo/unfreeze?coilNo=C001
     */
    @PostMapping("/unfreeze")
    @Operation(summary = "解冻卷料")
    public Result unfreezeCoil(
            @Parameter(description = "卷料编号") @RequestParam String coilNo) {
        
        fifoService.unfreezeCoil(coilNo);
        return Result.success("卷料已解冻");
    }
}

@Data
class RecommendResponse {
    private String materialType;
    private Double requiredLength;
    private String machineLocation;
    private Integer recommendCount;
    private List recommendations;
}
