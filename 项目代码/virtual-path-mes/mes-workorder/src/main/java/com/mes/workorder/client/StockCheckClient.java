package com.mes.workorder.client;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.client.RestTemplateBuilder;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import java.math.BigDecimal;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;

/**
 * 物料齐套校验客户端（调用看板服务 /dashboard/inventory/check）。
 *
 * <p>工单与库存分属两个服务，通过 HTTP 调用保持模块边界；
 * 转发当前请求的 Authorization，避免额外维护服务间凭证。</p>
 *
 * <p>降级策略：看板服务不可达时返回 {@link CheckResult#unavailable()}，
 * 由调用方按 {@code mes.stock-check.mode} 决定阻断或放行，
 * 绝不让库存服务故障拖垮工单下发。</p>
 *
 * @author MES
 */
@Slf4j
@Component
public class StockCheckClient {

    private final RestTemplate restTemplate;
    private final ObjectMapper objectMapper;
    private final String baseUrl;

    public StockCheckClient(@Value("${mes.dashboard.base-url:http://localhost:8085}") String baseUrl,
                            RestTemplateBuilder builder) {
        // 超时收紧到 3s：库存服务抖动时不许拖慢工单下发
        this.restTemplate = builder
                .setConnectTimeout(Duration.ofSeconds(2))
                .setReadTimeout(Duration.ofSeconds(3))
                .build();
        this.objectMapper = new ObjectMapper();
        this.baseUrl = baseUrl.endsWith("/") ? baseUrl.substring(0, baseUrl.length() - 1) : baseUrl;
    }

    /**
     * 缺料明细行。
     */
    public record Shortage(String materialCode, String materialName, BigDecimal required,
                           BigDecimal available, BigDecimal shortage) {
    }

    /**
     * 校验结果。
     *
     * @param available 服务是否可用（false 表示无法判断）
     * @param matchedBomId 匹配到的 BOM ID（null 表示产品未维护 BOM）
     * @param shortages 缺料列表（空表示齐套）
     */
    public record CheckResult(boolean available, Long matchedBomId, List<Shortage> shortages) {

        static CheckResult unavailable() {
            return new CheckResult(false, null, List.of());
        }

        /** 未找到 BOM 时视为无需校验（不是缺料） */
        public boolean isShortage() {
            return available && matchedBomId != null && !shortages.isEmpty();
        }
    }

    /**
     * 按 BOM 校验计划量的齐套情况。
     *
     * @param bomId        BOM ID（为空时由服务端按产品匹配）
     * @param productName  产品名称
     * @param productModel 产品型号
     * @param planQuantity 计划数量
     * @return 校验结果；服务不可用时 {@code available=false}
     */
    public CheckResult check(Long bomId, String productName, String productModel, BigDecimal planQuantity) {
        if (bomId == null && (productName == null || productName.isBlank())) {
            return new CheckResult(true, null, List.of());
        }
        try {
            StringBuilder url = new StringBuilder(baseUrl).append("/dashboard/inventory/check?");
            if (bomId != null) {
                url.append("bomId=").append(bomId).append('&');
            } else {
                url.append("productName=").append(encode(productName)).append('&');
                if (productModel != null && !productModel.isBlank()) {
                    url.append("productModel=").append(encode(productModel)).append('&');
                }
            }
            url.append("planQuantity=").append(planQuantity.toPlainString());

            HttpHeaders headers = new HttpHeaders();
            String token = currentAuthorizationHeader();
            if (token != null) {
                headers.set(HttpHeaders.AUTHORIZATION, token);
            }
            ResponseEntity<String> resp = restTemplate.exchange(
                    url.toString(), HttpMethod.GET, new HttpEntity<>(headers), String.class);

            JsonNode root = objectMapper.readTree(resp.getBody());
            if (root.path("code").asInt(-1) != 200) {
                log.warn("齐套校验返回业务错误: productName={}, message={}",
                        productName, root.path("message").asText());
                return CheckResult.unavailable();
            }
            JsonNode data = root.path("data");
            JsonNode bomNode = data.path("matchedBomId");
            Long matchedBomId = bomNode.isNumber() || bomNode.isTextual() ? bomNode.asLong() : null;

            List<Shortage> shortages = new ArrayList<>();
            for (JsonNode n : data.path("shortages")) {
                shortages.add(new Shortage(
                        n.path("materialCode").asText(null),
                        n.path("materialName").asText(null),
                        decimal(n.path("requiredQuantity")),
                        decimal(n.path("availableQuantity")),
                        decimal(n.path("shortageQuantity"))));
            }
            return new CheckResult(true, matchedBomId, shortages);
        } catch (Exception e) {
            log.warn("齐套校验调用失败（降级处理）: productName={}, err={}", productName, e.getMessage());
            return CheckResult.unavailable();
        }
    }

    private static BigDecimal decimal(JsonNode node) {
        return node.isNumber() || node.isTextual() ? node.decimalValue() : BigDecimal.ZERO;
    }

    private static String encode(String value) {
        return java.net.URLEncoder.encode(value, java.nio.charset.StandardCharsets.UTF_8);
    }

    /** 转发当前请求的 Authorization 头（服务间调用复用登录态） */
    private static String currentAuthorizationHeader() {
        var attrs = RequestContextHolder.getRequestAttributes();
        if (attrs instanceof ServletRequestAttributes sra) {
            return sra.getRequest().getHeader(HttpHeaders.AUTHORIZATION);
        }
        return null;
    }
}
