package com.mes.demo.module4_fifo.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.mes.demo.module4_fifo.entity.CoilInventory;
import com.mes.demo.module4_fifo.mapper.CoilInventoryMapper;
import lombok.Data;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.time.LocalDate;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.util.stream.Collectors;

/**
 * 卷料先进先出加权算法服务（与技术文档完全一致）
 *
 * @author MES开发团队
 */
@Slf4j
@Service
public class CoilFifoService {
    
    // 权重配置（与技术文档一致）
    @Value("${mes.fifo.weight-time:0.40}")
    private double WEIGHT_TIME;      // 时间因子权重
    
    @Value("${mes.fifo.weight-length:0.30}")
    private double WEIGHT_LENGTH;    // 长度因子权重
    
    @Value("${mes.fifo.weight-status:0.20}")
    private double WEIGHT_STATUS;    // 状态因子权重
    
    @Value("${mes.fifo.weight-location:0.10}")
    private double WEIGHT_LOCATION;  // 位置因子权重
    
    @Autowired
    private CoilInventoryMapper coilMapper;
    
    /**
     * 推荐卷料（加权FIFO，与技术文档完全一致）
     * @param materialType 物料型号
     * @param requiredLength 需求长度
     * @param machineLocation 机台位置
     * @return 推荐的卷料清单（Top 3）
     */
    public List<CoilRecommendation> recommendCoils(
            String materialType, 
            double requiredLength, 
            String machineLocation) {
        
        log.info("开始推荐卷料: 型号={}, 需求长度={}米", materialType, requiredLength);
        
        // 1. 查询可用卷料
        List<CoilInventory> availableCoils = coilMapper.selectList(
            new LambdaQueryWrapper<CoilInventory>()
                .eq(CoilInventory::getMaterialType, materialType)
                .in(CoilInventory::getStatus, Arrays.asList("正常", "解冻", "新入库"))
        );
        
        if (availableCoils.isEmpty()) {
            log.warn("无可用卷料: {}", materialType);
            return Collections.emptyList();
        }
        
        // 2. 计算每个卷料的评分
        List<CoilRecommendation> recommendations = new ArrayList<>();
        
        for (CoilInventory coil : availableCoils) {
            // 跳过冻结、MK状态
            if ("冻结".equals(coil.getStatus()) || "MK".equals(coil.getStatus())) {
                continue;
            }
            
            // 计算四个因子分数（与技术文档完全一致）
            double timeScore = calculateTimeScore(coil);
            double lengthScore = calculateLengthScore(coil, requiredLength);
            double statusScore = calculateStatusScore(coil);
            double locationScore = calculateLocationScore(coil, machineLocation);
            
            // 加权总分
            double totalScore = 
                timeScore * WEIGHT_TIME +
                lengthScore * WEIGHT_LENGTH +
                statusScore * WEIGHT_STATUS +
                locationScore * WEIGHT_LOCATION;
            
            // 记录推荐结果
            CoilRecommendation rec = new CoilRecommendation();
            rec.setCoil(coil);
            rec.setTotalScore(totalScore);
            rec.setTimeScore(timeScore);
            rec.setLengthScore(lengthScore);
            rec.setStatusScore(statusScore);
            rec.setLocationScore(locationScore);
            
            recommendations.add(rec);
            
            log.debug("卷料评分: {} 总分={} (时间={}, 长度={}, 状态={}, 位置={})",
                coil.getCoilNo(), totalScore, timeScore, lengthScore, 
                statusScore, locationScore);
        }
        
        // 3. 按总分降序排序
        recommendations.sort((a, b) -> 
            Double.compare(b.getTotalScore(), a.getTotalScore())
        );
        
        // 4. 返回Top 3
        List<CoilRecommendation> top3 = recommendations.stream()
            .limit(3)
            .collect(Collectors.toList());
        
        log.info("推荐完成，Top3: {}", 
            top3.stream().map(r -> r.getCoil().getCoilNo()).collect(Collectors.toList()));
        
        return top3;
    }
    
    /**
     * 计算时间因子分数（与技术文档完全一致）
     */
    private double calculateTimeScore(CoilInventory coil) {
        LocalDate inboundDate = coil.getInboundDate();
        LocalDate today = LocalDate.now();
        
        long days = ChronoUnit.DAYS.between(inboundDate, today);
        
        if (days <= 3) {
            return 60.0;  // 还很新，不急
        } else if (days <= 7) {
            return 80.0;  // 正常范围
        } else if (days <= 10) {
            return 90.0;  // 快到期
        } else {
            return 100.0;  // 超期，立即用
        }
    }
    
    /**
     * 计算长度因子分数（与技术文档完全一致）
     */
    private double calculateLengthScore(CoilInventory coil, double requiredLength) {
        double coilLength = coil.getLength().doubleValue();
        
        if (coilLength >= requiredLength) {
            // 够用的情况
            double diff = coilLength - requiredLength;
            
            if (diff <= 200) {
                return 100.0;  // 刚刚好
            } else if (diff <= 500) {
                return 90.0;   // 稍多
            } else if (diff <= 1000) {
                return 80.0;   // 多较多
            } else {
                return 70.0;   // 太多
            }
            
        } else {
            // 不够的情况，降分
            return (coilLength / requiredLength) * 60.0;
        }
    }
    
    /**
     * 计算状态因子分数（与技术文档完全一致）
     */
    private double calculateStatusScore(CoilInventory coil) {
        String status = coil.getStatus();
        
        switch (status) {
            case "正常":
                return 100.0;
            case "解冻":
                return 90.0;  // 刚解冻，优先用
            case "新入库":
                return 80.0;  // 还不急
            case "冻结":
            case "MK":
                return 0.0;   // 不可用
            default:
                return 70.0;
        }
    }
    
    /**
     * 计算位置因子分数（与技术文档完全一致）
     */
    private double calculateLocationScore(CoilInventory coil, String machineLocation) {
        String coilLocation = coil.getLocation();
        
        if (coilLocation == null || machineLocation == null) {
            return 80.0;  // 默认分数
        }
        
        // 解析库位编码：A-1-1-01
        String[] coilParts = coilLocation.split("-");
        String[] machineParts = machineLocation.split("-");
        
        if (coilParts.length < 2 || machineParts.length < 2) {
            return 80.0;
        }
        
        String coilZone = coilParts[0];    // A区
        String coilRow = coilParts[1];     // 第1排
        
        String machineZone = machineParts[0];
        String machineRow = machineParts[1];
        
        if (coilZone.equals(machineZone)) {
            if (coilRow.equals(machineRow)) {
                return 100.0;  // 同区同排
            } else {
                return 90.0;   // 同区不同排
            }
        } else {
            return 80.0;  // 不同区
        }
    }
    
    /**
     * 冻结卷料
     */
    public void freezeCoil(String coilNo, String reason) {
        CoilInventory coil = coilMapper.selectOne(
            new LambdaQueryWrapper<CoilInventory>().eq(CoilInventory::getCoilNo, coilNo)
        );
        
        if (coil != null) {
            coil.setStatus("冻结");
            coil.setFreezeReason(reason);
            coilMapper.updateById(coil);
            log.info("卷料已冻结: {}, 原因: {}", coilNo, reason);
        }
    }
    
    /**
     * 解冻卷料
     */
    public void unfreezeCoil(String coilNo) {
        CoilInventory coil = coilMapper.selectOne(
            new LambdaQueryWrapper<CoilInventory>().eq(CoilInventory::getCoilNo, coilNo)
        );
        
        if (coil != null) {
            coil.setStatus("解冻");
            coil.setFreezeReason(null);
            coilMapper.updateById(coil);
            log.info("卷料已解冻: {}", coilNo);
        }
    }
}

/**
 * 推荐结果（与技术文档完全一致）
 */
@Data
class CoilRecommendation {
    private CoilInventory coil;      // 卷料信息
    private double totalScore;       // 总分
    private double timeScore;        // 时间因子分数
    private double lengthScore;      // 长度因子分数
    private double statusScore;      // 状态因子分数
    private double locationScore;    // 位置因子分数
    
    /**
     * 推荐理由
     */
    public String getReason() {
        StringBuilder sb = new StringBuilder();
        
        if (timeScore >= 90) {
            sb.append("库存时间较长，建议优先使用；");
        }
        if (lengthScore >= 90) {
            sb.append("长度匹配度高；");
        }
        if (statusScore == 90) {
            sb.append("刚解冻，需尽快消化；");
        }
        if (locationScore == 100) {
            sb.append("库位距离近，搬运方便；");
        }
        
        return sb.length() > 0 ? sb.toString() : "综合评分最优";
    }
}
