package com.mes.demo.module2_device.service;

import com.mes.demo.module2_device.entity.DeviceTestRecord;
import com.mes.demo.module2_device.mapper.DeviceTestRecordMapper;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;

/**
 * PACK测试业务服务（与技术文档完全一致）
 *
 * @author MES开发团队
 */
@Slf4j
@Service
public class DeviceTestService {
    
    @Autowired
    private SerialCommService commService;
    
    @Autowired
    private DeviceTestRecordMapper testRecordMapper;
    
    /**
     * 执行测试（与技术文档完全一致）
     */
    public DeviceTestRecord executeTest(String serialNo, String deviceNo) {
        log.info("开始测试电芯: {}", serialNo);
        
        long startTime = System.currentTimeMillis();
        int retryTimes = 0;
        
        try {
            // 1. 初始化设备配置
            commService.init(deviceNo);
            
            // 2. 下发测试指令
            String command = String.format("$TEST,%s#", serialNo);
            commService.sendCommand(command);
            
            // 3. 读取测试结果（带重试）
            String data = commService.readDataWithRetry();
            
            if (data == null) {
                log.error("测试失败，读取数据超时: {}", serialNo);
                return saveFailRecord(serialNo, deviceNo, startTime, 
                    commService.getConfig().getMaxRetryTimes(), "数据读取超时");
            }
            
            // 4. 解析数据
            TestResult result = commService.parseData(data);
            
            // 5. 判定合格/不良
            String grade = judgeGrade(result);
            
            // 6. 保存测试记录
            long costTime = System.currentTimeMillis() - startTime;
            DeviceTestRecord record = saveSuccessRecord(
                serialNo, deviceNo, result, grade, retryTimes, costTime
            );
            
            log.info("测试完成: {} -> {}, 耗时: {}ms", serialNo, grade, costTime);
            
            return record;
            
        } catch (Exception e) {
            log.error("测试异常: " + serialNo, e);
            long costTime = System.currentTimeMillis() - startTime;
            return saveFailRecord(serialNo, deviceNo, costTime, retryTimes, e.getMessage());
        }
    }
    
    /**
     * 判定档位
     */
    private String judgeGrade(TestResult result) {
        if (result.getVoltage() >= 3.6 && result.getVoltage() <= 3.7
            && result.getResistance() <= 50) {
            return "A品";
        } else if (result.getVoltage() >= 3.5 && result.getResistance() <= 80) {
            return "B品";
        } else {
            return "不良";
        }
    }
    
    /**
     * 保存成功记录
     */
    private DeviceTestRecord saveSuccessRecord(String serialNo, String deviceNo,
                                               TestResult result, String grade,
                                               int retryTimes, long costTime) {
        DeviceTestRecord record = new DeviceTestRecord();
        record.setSerialNo(serialNo);
        record.setDeviceNo(deviceNo);
        record.setVoltage(BigDecimal.valueOf(result.getVoltage()));
        record.setResistance(BigDecimal.valueOf(result.getResistance()));
        record.setCapacity(BigDecimal.valueOf(result.getCapacity()));
        record.setGrade(grade);
        record.setRetryTimes(retryTimes);
        record.setTestDuration((int) costTime);
        record.setStatus("SUCCESS");
        
        testRecordMapper.insert(record);
        
        return record;
    }
    
    /**
     * 保存失败记录
     */
    private DeviceTestRecord saveFailRecord(String serialNo, String deviceNo,
                                           long costTime, int retryTimes, String remark) {
        DeviceTestRecord record = new DeviceTestRecord();
        record.setSerialNo(serialNo);
        record.setDeviceNo(deviceNo);
        record.setGrade("不良");
        record.setRetryTimes(retryTimes);
        record.setTestDuration((int) costTime);
        record.setStatus("FAIL");
        record.setRemark(remark);
        
        testRecordMapper.insert(record);
        
        return record;
    }
}
