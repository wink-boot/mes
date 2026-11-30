# AGENTS.md

> 本文件供 Codex / 其他编码 agent 自动加载。范围与 `CLAUDE.md` 一致，补充了可直接执行的环境事实与踩坑点。
> 冲突时：**数字与架构口径以本文件「口径表」一节为准**，其上游是同源的口径表文档。

---

## 1. 仓库构成

| 目录 | 说明 |
|---|---|
| `mes-gateway` / `mes-auth` / `mes-workorder` / `mes-process` / `mes-quality` / `mes-dashboard` | Java 17 + Spring Boot 3.2.5 服务，端口 9090 / 8081–8085 |
| `mes-common` | 公共库（`Result` / `PageResult` / 安全注解 / 实体基类），**不是可部署服务** |
| `mes-ai-service` | Python 3.12 + FastAPI，端口 8087（Agent / 预测 / SPC / 能耗 / RAG 知识库） |
| `mes-vision-service` | Python + anomalib PatchCore 视觉质检，端口 8088，CPU 推理 |
| `mes-frontend` | Vue 3.5 + TS + Vite 6 + Element Plus，端口 3000 |
| `mes-device-gateway` | .NET 8 + MQTTnet + Kafka，容器内 5000 |
| `mes-device-simulator-wpf` | WPF 设备数据模拟器 |
| `sql/` | `init.sql` 全量安装 + `V2…V23` 增量迁移 |
| `docs/` | **只放工程文档**（见第 4 节） |

## 2. 常用命令

```bash
# 全栈起（基础设施 + 后端 + AI + 前端 + 模拟器）
make all

# 基础设施（MySQL/Redis/Kafka/EMQX/InfluxDB）
make docker

# Java 后端（逐个）
mvn spring-boot:run -pl mes-workorder
make backend           # 6 个服务一起起

# AI 服务（Windows venv 路径固定）
make ai                # = cd mes-ai-service && .venv/Scripts/python.exe -m src.main

# AI 服务测试
cd mes-ai-service && .venv/Scripts/python.exe -m pytest tests/ -q

# 前端
make frontend          # npm install && npm run dev

# Milvus 三件套（本机 Docker Desktop 需叠 local 覆盖层）
make milvus-up

# 端口占用清理 / 状态
make stop
make status
```

- Python 一律用 `mes-ai-service/.venv/Scripts/python.exe`（Windows），不要用系统 `python`——默认 `python` 没装 langgraph 等依赖。
- 依赖安装：`.venv/Scripts/pip.exe install -r requirements.txt`。
- **Windows 控制台是 GBK**：脚本里 `print` 中文易乱码，需要输出时写文件（`encoding="utf-8"`）再读。

## 3. 口径表（汇报/文档/注释都必须与此一致）

**架构说法**：「网关前置的多模块服务化架构」——7 个 Maven 模块，`mes-common` 是公共库，**6 个可部署服务**（auth/workorder/process/quality/dashboard/gateway，端口 8081–8085 + 9090）。**不是完整微服务**：没有 Nacos、没有 OpenFeign、没有 Sentinel；服务间只有 `StockCheckClient` 一处 RestTemplate 直连。被问起必须答"没用"。

**关键数字**

| 项 | 值 | 依据 |
|---|---|---|
| AI Agent 工具 | **22 个唯一工具 / 38 个绑定**，按 5 位子专家分区（生产 12 / 设备 11 / 质量 7 / 知识 4 / 图纸 4），允许跨子图复用 | `mes-ai-service/src/services/tools.py` 的 `TOOL_DEFINITIONS`；`src/services/agents/registry.py` 的 `SPECIALISTS` |
| Agent 编排 | **LangGraph 1.2.22 多 Agent**：Supervisor（单 `delegate_tasks` 工具）+ 5 张专家子图（`Send` 并行 / 串行队列）；旧单图 `agent ⇄ tools` 保留为降级路径 | `src/services/agents/supervisor_graph.py`；`agent_graph.py` |
| 模型 | DeepSeek `deepseek-chat`（OpenAI 兼容，可插拔）；密钥只从 `DEEPSEEK_API_KEY` 读 | `src/services/llm_service.py` |
| Agent 参数 | 单工具 HTTP 8s / 整体 100s（Supervisor 18s / 专家 30s / 汇总 20s）/ 专家子图 3–5 轮 / 最多派发 4 任务 / 语义记忆 900 字 / 会话焦点 Redis 1800s / 限流 60 次每分钟 / 结果缓存 1h | `src/services/agents/config.py`、`registry.py` |
| Agent 存储 | 检查点 `ai_agent_checkpoints` + `_writes`（7 天 / 每 thread 50 条，不可用降级内存）；语义记忆 `ai_agent_session_memory`（900 字 / TTL 7 天，Redis 镜像 1800s） | `checkpoint_mysql.py`、`memory.py` |
| 流式接口 | `POST /api/v1/agent/stream`，10 类事件 + 15s `: ping` 心跳；前端 `VITE_AGENT_STREAM=true` 开启 | `src/router/agent.py`、`src/api/agentStream.ts` |
| 意图 | **8 类**（健康总览/设备监控/告警诊断/工单/知识检索/分析/库存/闲聊） | `task_planner.py` |
| 知识库 | 内置 6 篇 + `knowledge/` 1 篇 = 实际 7 篇（3 个分类）；Milvus 向量 + TF-IDF，RRF 融合（k=60，权重 1.2/1.0） | `knowledge_base.py` |
| 数据库 | **36 张表**（`init.sql` 30 + V22 `ai_kb_documents` + V23 五张） | `sql/init.sql`、`V22`/`V23` |
| 前端菜单 | **4 组 19 项**（权威清单 `src/views/layout/MainLayout.vue` 侧边栏定义） | — |
| 前端页面 | 22 个 `.vue` 文件（19 路由页 + LoginView + MainLayout + 未进路由的 `UserView.vue`）。**「22」是文件数，不是菜单数** | — |

**产品**：衢州鹏辉能源的铝壳电芯 MES。范围是 1 个厂房、5 条线，储能 / 动力两个方向。计划在用友 U9（与广州鹏辉同一套）下达电芯成品工单，物料和 BOM 从 PLM 同步；MES 按 BOM 拆成浆料、极片（到分切）、电芯（从卷绕开始）子工单，一天一批，结批后回传完工。工序按制片段、装配段、检测段。电芯之后仍保留模组 / PACK / 电池簇数据。当前物料口径是**储能磷酸铁锂（LFP）**：方形铝壳 314/280/100Ah、1P52S 模组、液冷 PACK、1P416S 417kWh 电池簇。不是汽车启动电瓶，不是三元圆柱。背景以《衢州鹏辉-电池生产线MES系统标准实施方案 V2.0》为准，不要把就业讲义里的「4 个厂房」「追溯 2 小时改 5 秒」写进代码或注释。

**上下游**：上游 ERP（收工单/物料主数据，回传生产结果）；下游 PLC/SCADA、WMS；旁挂 QMS/OA/PLM。表述时要能说清每个系统**传什么数据**。

**真实项目参照**：衢州鹏辉 134 页实施方案 = 7 个模块、86 个流程编码、88 个章节。

## 4. 文档存放规矩（硬性）

仓库 `docs/` **只放工程文档**：

- `docs/01-入门与部署/` — 开发指南、环境搭建、部署指南、系统操作手册
- `docs/02-架构与数据/` — 数据库设计、技术架构加固清单、更新日志、实施方案
- `docs/screenshots/` — 手册配图

**业务分析、求职参赛、项目理解、会议纪要一律不放仓库**，写到本机：

```
C:\Users\AlanTuring\Desktop\工业项目\
├── 业务与分析\
├── 求职与参赛\
└── 项目理解\        # 内含 00-口径表.md（唯一数字来源）
```

不要往 `docs/README.md` 加分析类文档索引。分析文档引用仓库工程文档用绝对路径 `file:///E:/Code/项目实战/virtual-path-mes/...`。

## 5. 写作红线

这是**真实的面试项目**，文档与注释按真实项目正面表述。不要写「Demo」「demo」「演示」「未接」「没接」「展示型」，也不要写「不破第 N 行红线」这类自我标注。要写就写：已打通 / 已落地 / 配套设施 / 初始化数据 / 种子数据。

（文件名 `V21__battery_full_demo_data.sql` 是既有代码路径，引用时保持原样即可。）

## 6. 数据脚本约束

- 顺序：`init.sql`（全新）或 `V2 → … → V23`（既有库）。
- **V16/V17/V18/V19 内部写了 `USE mes_db;`**：想验证不要用 `-D 临时库`，会写进 `mes_db`。要隔离验证就把脚本里的库名 sed 掉再跑。
- V20/V21 是**幂等**的（储能锂电语义改造 + 30 天全链路数据）。V20 里 `UPDATE ... WHERE param_code='旧'` 这种写法重复执行会失配，条件要写成 `WHERE param_code IN ('旧','新')`。
- `bom_item` 无唯一键，必须按 `bom_id` 整段先删后插。
- `material.spec` 必须逐字等于 `wo_work_order.product_model`，否则齐套校验匹配不到 BOM。
- 报工 → 生产统计 → OEE 由 Java 侧 `ProductionStatsAggregationServiceImpl` 复算，脚本数值必须与之一致（`run_time = 10 分钟桶数 × 10min`、`performance = min(1, 30s × 产量 / run_time)`、`oee = A × P × Q`），复算后偏差必须为 0。

## 7. mes-ai-service 结构速查

```
src/
├── app.py                  create_app()：JWT 中间件、路由注册、init_db/init_kb_db
├── main.py                 入口（先加载根 .env）
├── security.py             HS256 JWT 校验 + contextvar 持有 token（供工具透传）
├── router/                 agent / llm / analysis / prediction / knowledge
└── services/
    ├── agent_service.py    门面：multi_agent 开 → 委托 MultiAgentOrchestrator
    ├── agent_graph.py      旧单 Agent 图（agent⇄tools），降级路径
    ├── agents/             多 Agent 协同
    │   ├── config.py          agent.* + AGENT_* 环境变量
    │   ├── events.py          contextvar 事件发射器
    │   ├── registry.py        专家定义 / 工具分区 / INTENT_TO_AGENTS 兜底
    │   ├── state.py           SupervisorState + merge_results + pending reducer
    │   ├── supervisor_graph.py 父图：路由 → Send 扇出 → merge → synthesize
    │   ├── specialist_*.py    5 张专家子图（生产/设备/质量/知识/图纸）
    │   ├── tool_runtime.py    工具执行器（事件/去重/kb 兜底/步骤缓冲）
    │   ├── checkpoint_mysql.py 自研 BaseCheckpointSaver（MySQL，降级内存）
    │   ├── memory.py          语义记忆（MySQL + Redis 镜像）
    │   └── orchestrator.py    分级超时 / 报告 / 记忆回写
    ├── task_planner.py     规则意图/实体/计划 + Redis 会话焦点（兼作路由兜底）
    ├── report_builder.py   LLM JSON 报告 + 规则兜底
    ├── tools.py            22 个 OpenAI function 工具 + TOOL_DISPATCH + execute_tool（地址走 env）
    ├── knowledge_base.py   Milvus + TF-IDF（RRF）
    ├── documents.py        上传解析/切块/入库（ai_kb_documents）
    ├── embeddings.py       本地特征哈希向量（512 维，无 torch）
    ├── vector_store.py     Milvus server → Milvus Lite → disabled
    ├── conversation_store.py  MySQL 会话/消息/分析历史
    ├── redis_store.py      Redis 封装，连不上静默降级
    └── llm_service.py      openai SDK 客户端 + langchain ChatOpenAI 双句柄
```

**已 know 的坑**：

1. `tools.py` 的 5 个后端地址已改为 `os.getenv`（`MES_BASE_URL` / `AUTH_BASE_URL` / `WORKORDER_BASE_URL` / `PROCESS_BASE_URL` / `QUALITY_BASE_URL`，超时 `TOOL_HTTP_TIMEOUT`），本地默认 `localhost:80xx`，容器内由 `docker-compose.prod.yml` 注入服务名。新增工具时沿用 env 变量，不要再硬编码。
2. `query_device_docs` 不在 `TOOL_DISPATCH` 里——由编排层直接调用 `KnowledgeBase.search()`，`execute_tool` 对它抛 `ValueError`。
3. 工具的 JWT 透传靠 `src/security.py` 的 contextvar，由 `app.py` 的 HTTP 中间件写入。**不要**改成 FastAPI `Depends`——依赖与端点之间 contextvar 不传播，会 401。
4. `httpx` 客户端一律 `trust_env=False`，否则被系统代理劫持（localhost 与 DeepSeek 都可能卡住）。
5. 持久化 checkpointer 与 `add_messages` 叠加会导致历史重复追加（系统提示词每轮多一份）。需要「每轮重建上下文」时用 `RemoveMessage(id=REMOVE_ALL_MESSAGES)` 重置。
6. 自定义 `BaseCheckpointSaver` 必须实现异步方法（`aget_tuple/aput/alist/aput_writes`），基类异步版直接 `raise NotImplementedError`，异步执行循环只调异步版。

## 8. 编码与测试约定

- Python：类型标注 + 中文 docstring；服务层方法不抛异常到编排层（返回 `{success, error}` 结构）。
- AI 服务测试不依赖真实 LLM/后端：用 `tests/test_agent_graph.py` 的 `ScriptedModel` 假模型 + `monkeypatch` 替换 `execute_tool`；知识库测试用 `FakeVectorStore` 与 `_get_conn` 抛错走 JSON 降级。
- Java：Controller 返回 `Result<T>`；权限用 `@RequirePermission("domain:action")`，由 `SecurityInterceptor` 校验。
- 前端：API 封装在 `src/api/*.ts`，axios 全局实例会把响应解包成 `{code,message,data}`——需要原始流（如 SSE）时用原生 `fetch`，不要用全局 axios 实例。
- 提交前至少跑：AI 服务 `pytest tests/ -q`；前端 `npm run build`（或 `vue-tsc --noEmit`）。

## 9. 多 Agent 协同（已落地）

规格与实现说明见
[`docs/02-架构与数据/多Agent改造实施方案.md`](./docs/02-架构与数据/多Agent改造实施方案.md)。

已实现：Supervisor + **5 个业务子智能体（生产 / 设备 / 质量 / 知识 / 图纸）**，各子图**流程各自定制**——设备是并行取数 + 因果关联，生产是 ReAct 查询 + 写操作二次确认，知识/图纸是固定检索链（不 bind_tools）。工具按业务绑定、**允许跨子图复用**，不从属于单一子图。另有：MySQL 持久化检查点（自研 `BaseCheckpointSaver`，降级内存）、会话语义记忆（`ai_agent_session_memory` + Redis 镜像，900 字注入预算）、`POST /api/v1/agent/stream` SSE 流式、contextvar 事件发射器。

改这块前注意：

1. **`Send` 扇出的分支合并顺序不保证** → `results` 用按 `index` 排序的 `merge_results` reducer，别改成 `operator.add`。
2. **并行分支会同时写 `pending`** → 用「后者覆盖」语义的 `merge_pending`；改成「非空者胜」会让某个分支的队列循环，触发 `GraphRecursionError`。
3. **`get_stream_writer()` 的事件传不出子图** → 一律走 `events.emit()`（contextvar）。
4. **直接回答的分支必须回 `finalize`**（不能回 `END`），否则 `final_content` 为空。
5. 关闭开关 `agent.multi_agent: false` / `AGENT_MULTI_AGENT=false` 时走旧单图，`/stream` 返回 501。
6. 桌面《AI模块讲解》里关于 CLIP / FAISS / Qwen2.5-VL 的描述**不是仓库现状**；图片能力实际是 `documents.extract_pdf_images` + `search_images`（关键词打分），不要照它写代码。
