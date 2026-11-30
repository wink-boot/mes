package com.mes.demo.module2_device.controller;

import com.mes.demo.common.Result;
import com.mes.demo.module2_device.entity.DeviceTestRecord;
import com.mes.demo.module2_device.service.DeviceTestService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.bind.annotation.*;

/**
 * 设备测试API（与技术文档完全一致）
 *
 * @author MES开发团队
 */
@Tag(name = "模块2：设备数据采集容错机制", description = "设备测试API")
@Slf4j
@RestController
@RequestMapping("/api/device")
public class DeviceTestController {
    
    @Autowired
    private DeviceTestService testService;
    
    /**
     * 执行测试
     * POST /api/device/test?serialNo=TEST001&deviceNo=PACK-TEST-01
     */
    @PostMapping("/test")
    @Operation(summary = "执行PACK测试（带动态重试）")
    public Result<DeviceTestRecord> executeTest(
            @Parameter(description = "产品序列号") @RequestParam String serialNo,
            @Parameter(description = "设备编号") @RequestParam(defaultValue = "PACK-TEST-03") String deviceNo) {
        
        log.info("收到测试请求: serialNo={}, deviceNo={}", serialNo, deviceNo);
        
        DeviceTestRecord record = testService.executeTest(serialNo, deviceNo);
        
        if ("SUCCESS".equals(record.getStatus())) {
            return Result.success("测试成功", record);
        } else {
            return Result.error(500, "测试失败: " + record.getRemark());
        }
    }
    
    /**
     * 查询测试记录
     */
    @GetMapping("/record/{serialNo}")
    @Operation(summary = "查询测试记录")
    public Result<DeviceTestRecord> getRecord(
            @Parameter(description = "产品序列号") @PathVariable String serialNo) {
        
        // 这里简化实现，实际应该从数据库查询
        return Result.success();
    }
}
