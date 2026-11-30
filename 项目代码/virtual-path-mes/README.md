# Virtual Path MES

**面向锂电池制造的开源 MES（制造执行系统）** — 网关前置的多模块服务化架构 · 3D 数字孪生 · AI 生产助理 · MQTT + Kafka 设备接入

[![Java](https://img.shields.io/badge/Java-17-orange?style=flat-square)](https://www.oracle.com/java/)
[![Spring Boot](https://img.shields.io/badge/Spring%20Boot-3.2-brightgreen?style=flat-square)](https://spring.io/projects/spring-boot)
[![Vue](https://img.shields.io/badge/Vue-3-42b883?style=flat-square)](https://vuejs.org/)
[![Python](https://img.shields.io/badge/Python-3.12-3776ab?style=flat-square)](https://www.python.org/)
[![.NET](https://img.shields.io/badge/.NET-8-512bd4?style=flat-square)](https://dotnet.microsoft.com/)
[![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

## 项目简介

服务衢州鹏辉能源的铝壳电芯工厂：1 个厂房、5 条线，产品覆盖储能与动力。计划在用友 U9 下达电芯成品工单，物料和 BOM 从 PLM 同步过来；本系统按 BOM 拆成浆料、极片、电芯子工单，一天一批、结批后回传完工。产线分制片段（制胶、配料、涂布、辊压、分切）、装配段（卷绕到一次注液）、检测段（化成、分容、OCV、分档、装箱）。电芯之后的模组与 PACK 数据保留在同一套执行系统里。

**核心能力**

- **生产管理** — 工单全生命周期（创建 / 排产 / 报工 / 关闭）+ 生产调度看板 + APS 排产
- **工艺管理** — 工艺模板、工序步骤、参数配置与执行校验
- **质量管理** — 质检记录、质量追溯、SPC 统计过程控制与 Nelson 判异规则
- **设备监控** — MQTT 采集 → .NET 网关清洗 → Kafka 削峰 → InfluxDB/MySQL/Redis，Three.js 3D 数字孪生
- **AI 生产助理** — LangGraph 多 Agent 编排（Supervisor + 5 个领域专家），22 个 MES 工具，DeepSeek 驱动（可插拔）
- **AI 质量预测** — FastAPI + LightGBM/XGBoost，支持 ONNX 部署
- **视觉缺陷检测** — PatchCore / anomalib 工业异常检测服务

## 技术架构

| 层 | 技术 |
|---|---|
| 后端 | Java 17 · Spring Boot 3.2 · MyBatis-Plus · Spring Cloud Gateway |
| 前端 | Vue 3 · TypeScript · Element Plus · Three.js · ECharts · Pinia |
| AI | Python 3.12 · FastAPI · LangGraph · ONNX Runtime · Milvus |
| 设备接入 | .NET 8 · MQTT (EMQX) · Kafka |
| 数据 | MySQL 8 · Redis 7 · InfluxDB 2.7 · Milvus |
| 部署 | Docker Compose |

> **架构说明**：仅使用 Spring Cloud Gateway + LoadBalancer，**不使用** Nacos / OpenFeign / Sentinel / Seata，各服务共享单库。Docker 负责基础设施，Java 服务在宿主机直接运行便于调试。

## 模块

| 模块 | 说明 |
|---|---|
| `mes-gateway` | API 网关（JWT 鉴权 / 路由 / CORS） |
| `mes-auth` | 认证与 RBAC 权限 |
| `mes-workorder` | 工单与排产 |
| `mes-process` | 工艺管理 |
| `mes-quality` | 质量管理与 SPC |
| `mes-dashboard` | 设备监控 / BOM / 库存 / WebSocket |
| `mes-common` | 公共模块 |
| `mes-frontend` | Vue 3 前端 |
| `mes-ai-service` | AI 助理与预测服务 |
| `mes-vision-service` | 视觉缺陷检测 |
| `mes-device-gateway` | .NET 设备数据网关 |
| `mes-device-simulator-wpf` | WPF 设备模拟器 |

## 快速开始

**环境要求**：JDK 17 · Maven 3.9+ · Node.js 20+ · Docker Desktop；AI 服务需 Python 3.12+，设备网关需 .NET SDK 8.0+（二者可选）。

```bash
# ① 配置环境变量（JWT_SECRET 必填，≥32 字符，所有服务必须一致）
cp .env.example .env
# 编辑 .env：
#   JWT_SECRET=$(openssl rand -base64 48 | tr '+/' '-_' | tr -d '=')
#   DEEPSEEK_API_KEY=sk-...        # 可选，不填则 AI 对话降级
#   INFLUXDB_TOKEN=<随机值>         # 生产环境务必自定义

# ② 启动基础设施（MySQL / Redis / Kafka / EMQX / InfluxDB）
make docker

# ③ 编译并启动后端（6 个 Java 服务）
make backend

# ④ 启动前端
make frontend
```

AI 服务：`make ai`　　设备网关：`make dotnet-gateway`　　模拟器：`make simulator`

## 访问地址与默认账号

| 服务 | 地址 |
|---|---|
| 前端 | http://localhost:3000 |
| API 网关 | http://localhost:9090 |
| Knife4j 接口文档 | 各服务 `:808x/doc.html` |
| AI 服务 Swagger | http://localhost:8087/docs |
| 设备网关 | http://localhost:5000 |
| EMQX 控制台 | http://localhost:18083 |

| 系统 | 账号 | 密码 |
|---|---|---|
| 前端登录 | `admin` | `admin123` |
| EMQX | `admin` | `public` |

内置角色：`ADMIN`（超级管理员）· `MANAGER`（生产主管）· `USER`（生产员工）· `QC`（质检员）· `ENGINEER`（设备工程师），权限数据见 `sql/init.sql`。

```bash
# 登录获取 Token
curl -X POST http://localhost:9090/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "admin123"}'
```

## 安全说明

- 网关全局 JWT 鉴权 + CORS 白名单（`CORS_ALLOWED_ORIGINS` 可配），WebSocket 经 `/api/ws/**` 校验 token
- 写操作按权限码 / 角色控制；用户密码 BCrypt 加密
- **所有密钥必须通过环境变量注入**，`.env` 与 `mes-ai-service/.env.local` 已被 `.gitignore` 忽略
- `MYSQL_ROOT_PASSWORD=123455`、`EMQX public` 等为**本地开发默认值**，生产部署必须覆盖

## 文档

工程文档（部署指南、开发指南、数据库设计、系统操作手册等）不随仓库分发，详见维护者提供的文档包。

## 许可证

[MIT](LICENSE)
