package com.mes.demo.module1_trace.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.mes.demo.module1_trace.entity.TraceNode;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.stereotype.Service;

import java.util.List;
import java.util.concurrent.TimeUnit;

/**
 * Redis追溯缓存服务
 * 作用：在分布式环境下，共享追溯结果，加速查询
 *
 * @author MES学习教程
 */
@Slf4j
@Service
@ConditionalOnProperty(name = "mes.module.redis-enabled", havingValue = "true")
public class RedisTraceCache {

    @Autowired(required = false)
    private RedisTemplate<String, Object> redisTemplate;

    private final ObjectMapper objectMapper = new ObjectMapper();

    /**
     * Redis Key前缀
     */
    private static final String CACHE_PREFIX_FORWARD = "trace:forward:";
    private static final String CACHE_PREFIX_BACKWARD = "trace:backward:";
    private static final String CACHE_PREFIX_NODE = "trace:node:";

    /**
     * 缓存过期时间（1小时）
     */
    private static final long CACHE_TTL = 3600;

    /**
     * 缓存正向追溯结果
     *
     * @param batchNo 批次号
     * @param result  追溯结果
     */
    public void cacheForwardResult(String batchNo, List<String> result) {
        if (redisTemplate == null) {
            return;
        }

        try {
            String key = CACHE_PREFIX_FORWARD + batchNo;
            redisTemplate.opsForValue().set(key, result, CACHE_TTL, TimeUnit.SECONDS);
            log.debug("✅ 缓存正向追溯结果: {} -> {} 个批次", batchNo, result.size());
        } catch (Exception e) {
            log.error("❌ 缓存正向追溯结果失败: {}", batchNo, e);
        }
    }

    /**
     * 获取正向追溯缓存
     *
     * @param batchNo 批次号
     * @return 追溯结果，未找到返回null
     */
    @SuppressWarnings("unchecked")
    public List<String> getForwardCache(String batchNo) {
        if (redisTemplate == null) {
            return null;
        }

        try {
            String key = CACHE_PREFIX_FORWARD + batchNo;
            Object cached = redisTemplate.opsForValue().get(key);

            if (cached != null) {
                log.debug("✅ 命中正向追溯缓存: {}", batchNo);
                return (List<String>) cached;
            }
        } catch (Exception e) {
            log.error("❌ 获取正向追溯缓存失败: {}", batchNo, e);
        }

        return null;
    }

    /**
     * 缓存反向追溯结果
     *
     * @param batchNo 批次号
     * @param result  追溯结果
     */
    public void cacheBackwardResult(String batchNo, List<String> result) {
        if (redisTemplate == null) {
            return;
        }

        try {
            String key = CACHE_PREFIX_BACKWARD + batchNo;
            redisTemplate.opsForValue().set(key, result, CACHE_TTL, TimeUnit.SECONDS);
            log.debug("✅ 缓存反向追溯结果: {} -> {} 个批次", batchNo, result.size());
        } catch (Exception e) {
            log.error("❌ 缓存反向追溯结果失败: {}", batchNo, e);
        }
    }

    /**
     * 获取反向追溯缓存
     *
     * @param batchNo 批次号
     * @return 追溯结果，未找到返回null
     */
    @SuppressWarnings("unchecked")
    public List<String> getBackwardCache(String batchNo) {
        if (redisTemplate == null) {
            return null;
        }

        try {
            String key = CACHE_PREFIX_BACKWARD + batchNo;
            Object cached = redisTemplate.opsForValue().get(key);

            if (cached != null) {
                log.debug("✅ 命中反向追溯缓存: {}", batchNo);
                return (List<String>) cached;
            }
        } catch (Exception e) {
            log.error("❌ 获取反向追溯缓存失败: {}", batchNo, e);
        }

        return null;
    }

    /**
     * 缓存节点信息
     *
     * @param batchNo 批次号
     * @param node    节点信息
     */
    public void cacheNode(String batchNo, TraceNode node) {
        if (redisTemplate == null) {
            return;
        }

        try {
            String key = CACHE_PREFIX_NODE + batchNo;
            redisTemplate.opsForValue().set(key, node, CACHE_TTL, TimeUnit.SECONDS);
            log.debug("✅ 缓存节点信息: {}", batchNo);
        } catch (Exception e) {
            log.error("❌ 缓存节点信息失败: {}", batchNo, e);
        }
    }

    /**
     * 获取节点缓存
     *
     * @param batchNo 批次号
     * @return 节点信息，未找到返回null
     */
    public TraceNode getNodeCache(String batchNo) {
        if (redisTemplate == null) {
            return null;
        }

        try {
            String key = CACHE_PREFIX_NODE + batchNo;
            Object cached = redisTemplate.opsForValue().get(key);

            if (cached != null) {
                log.debug("✅ 命中节点缓存: {}", batchNo);
                return (TraceNode) cached;
            }
        } catch (Exception e) {
            log.error("❌ 获取节点缓存失败: {}", batchNo, e);
        }

        return null;
    }

    /**
     * 清除指定批次的所有缓存
     *
     * @param batchNo 批次号
     */
    public void evictCache(String batchNo) {
        if (redisTemplate == null) {
            return;
        }

        try {
            redisTemplate.delete(CACHE_PREFIX_FORWARD + batchNo);
            redisTemplate.delete(CACHE_PREFIX_BACKWARD + batchNo);
            redisTemplate.delete(CACHE_PREFIX_NODE + batchNo);
            log.info("🔄 清除批次缓存: {}", batchNo);
        } catch (Exception e) {
            log.error("❌ 清除缓存失败: {}", batchNo, e);
        }
    }

    /**
     * 清除所有追溯缓存
     */
    public void evictAllCache() {
        if (redisTemplate == null) {
            return;
        }

        try {
            redisTemplate.delete(redisTemplate.keys(CACHE_PREFIX_FORWARD + "*"));
            redisTemplate.delete(redisTemplate.keys(CACHE_PREFIX_BACKWARD + "*"));
            redisTemplate.delete(redisTemplate.keys(CACHE_PREFIX_NODE + "*"));
            log.info("🔄 清除所有追溯缓存");
        } catch (Exception e) {
            log.error("❌ 清除所有缓存失败", e);
        }
    }
}
