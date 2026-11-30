package com.mes.dashboard.mqtt;

import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.extern.slf4j.Slf4j;
import org.eclipse.paho.client.mqttv3.MqttClient;
import org.eclipse.paho.client.mqttv3.MqttConnectOptions;
import org.eclipse.paho.client.mqttv3.MqttException;
import org.eclipse.paho.client.mqttv3.MqttMessage;
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;

/**
 * 设备下行指令发布器（MQTT）。
 *
 * <p>发布到 {@code mes/device/{deviceCode}/command}，与
 * {@code MesConstants.MqttTopic.DEVICE_CONTROL} 保持同一命名规范；
 * .NET 网关与 WPF 模拟器订阅该主题后执行启动/停止。</p>
 *
 * <p>设计原则：</p>
 * <ul>
 *   <li>懒连接 + 断线重连，Broker 不可达时只打日志，绝不阻断设备页面操作；</li>
 *   <li>连接参数取自 {@code MQTT_*} 环境变量，与应用其余中间件配置习惯一致。</li>
 * </ul>
 *
 * @author MES
 */
@Slf4j
@Component
public class DeviceCommandPublisher {

    /** 指令主题模板：mes/device/{deviceCode}/command */
    public static final String COMMAND_TOPIC_TEMPLATE = "mes/device/%s/command";

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Value("${mqtt.broker-url:tcp://${MQTT_HOST:localhost}:${MQTT_PORT:1883}}")
    private String brokerUrl;

    @Value("${mqtt.username:${MQTT_USERNAME:admin}}")
    private String username;

    @Value("${mqtt.password:${MQTT_PASSWORD:public}}")
    private String password;

    @Value("${mqtt.enabled:${MQTT_ENABLED:true}}")
    private boolean enabled;

    @Value("${mqtt.client-id-prefix:mes-dashboard}")
    private String clientIdPrefix;

    private MqttClient client;

    @PostConstruct
    void init() {
        if (!enabled) {
            log.info("MQTT 下行指令发布已禁用（mqtt.enabled=false）");
        }
    }

    /**
     * 发布设备控制指令。
     *
     * @param deviceCode 设备编码
     * @param action     START / STOP
     * @param source     指令来源（用户名或 SYSTEM）
     * @return 是否成功投递
     */
    public boolean publishCommand(String deviceCode, String action, String source) {
        if (!enabled) {
            return false;
        }
        if (deviceCode == null || deviceCode.isBlank()) {
            log.warn("设备编码为空，跳过 MQTT 指令下发");
            return false;
        }
        try {
            MqttClient c = ensureConnected();
            if (c == null) {
                return false;
            }
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("deviceCode", deviceCode);
            payload.put("command", action);
            payload.put("action", action);
            payload.put("source", source == null ? "SYSTEM" : source);
            payload.put("timestamp", Instant.now().toString());
            payload.put("requestId", UUID.randomUUID().toString());

            MqttMessage message = new MqttMessage(
                    objectMapper.writeValueAsBytes(payload));
            message.setQos(1);
            message.setRetained(false);

            c.publish(String.format(COMMAND_TOPIC_TEMPLATE, deviceCode), message);
            log.info("MQTT 指令已下发: device={}, action={}, source={}", deviceCode, action, source);
            return true;
        } catch (Exception e) {
            log.warn("MQTT 指令下发失败（不影响数据库状态更新）: device={}, action={}, err={}",
                    deviceCode, action, e.getMessage());
            closeQuietly();
            return false;
        }
    }

    /**
     * 查询当前连接状态（供健康检查/状态接口使用）。
     */
    public boolean isConnected() {
        return enabled && client != null && client.isConnected();
    }

    private MqttClient ensureConnected() {
        if (client != null && client.isConnected()) {
            return client;
        }
        synchronized (this) {
            if (client != null && client.isConnected()) {
                return client;
            }
            try {
                String clientId = clientIdPrefix + "-" + UUID.randomUUID().toString().substring(0, 8);
                client = new MqttClient(brokerUrl, clientId, new MemoryPersistence());

                MqttConnectOptions options = new MqttConnectOptions();
                options.setAutomaticReconnect(true);
                options.setCleanSession(true);
                options.setConnectionTimeout(5);
                options.setKeepAliveInterval(30);
                if (username != null && !username.isBlank()) {
                    options.setUserName(username);
                }
                if (password != null && !password.isBlank()) {
                    options.setPassword(password.toCharArray());
                }

                client.connect(options);
                log.info("MQTT 指令发布器已连接: {}", brokerUrl);
                return client;
            } catch (MqttException e) {
                log.warn("MQTT Broker 连接失败: {}（下行指令将不可用）", e.getMessage());
                closeQuietly();
                return null;
            }
        }
    }

    private void closeQuietly() {
        if (client == null) {
            return;
        }
        try {
            if (client.isConnected()) {
                client.disconnect();
            }
            client.close();
        } catch (Exception ignored) {
            // 关闭失败无需处理
        }
        client = null;
    }

    @PreDestroy
    void shutdown() {
        closeQuietly();
    }
}
