"""多 Agent 协同编排包

对外只暴露 `MultiAgentOrchestrator`（编排门面）。子模块职责：

- config          : 配置读取（config.yaml:agent + AGENT_* 环境变量）
- events          : contextvar 事件发射器（SSE 与编排解耦）
- state           : 父图 / 子图状态定义与 reducer
- registry        : 5 个子智能体的工具绑定、标签、兜底路由
- tool_runtime    : 工具执行器（去重 / 知识库兜底 / 事件）
- specialist_*    : 五个业务子图，各有一条定制执行流程
- supervisor_graph: 父图（路由 → 扇出 → 合并 → 汇总）
- checkpoint_mysql: MySQL 持久化检查点（含内存降级）
- memory          : 会话语义摘要记忆
- orchestrator    : 超时分级、报告组装、记忆回写
"""

from src.services.agents.config import AgentSettings, get_settings
from src.services.agents.orchestrator import MultiAgentOrchestrator

__all__ = ["AgentSettings", "get_settings", "MultiAgentOrchestrator"]
