# AGENTS.md — data_agent 长期记忆框架

> 创建日期：2026-06-29  
> 状态：**框架预留，暂不启用**（设计文档 §6 长期记忆策略）  
> 启用条件：多轮追问 / Schema 缓存 / 用户画像需求出现时

---

## 当前行为

每次 `create_nl2sql_agent()` 创建的 Agent 实例中 `memory=None`，
每个 `agent.invoke()` 创建全新上下文。查询 A 和查询 B 之间零状态共享。

```python
# app/deep_agent/agent.py
agent = create_deep_agent(
    ...
    memory=None,  # 长期记忆：暂不启用
)
```

## 为什么不启用

NL2SQL 的每个查询是独立的。"上月 GMV" 的历史推理上下文对"本周订单量"
毫无帮助，反而是噪声。

| 场景 | 问题 |
|------|------|
| 查询 A: "上月华东区 GMV" | Agent 推理了 `上月=2026-05`、`GMV=fact_order.order_amount` |
| 查询 B: "本周新增客户数" | 残留上下文 `GMV=fact_order` 会错误引导到订单表而非客户表 |

## 未来启用方式

取消 `agent.py` 中 `memory=None` 的配置，添加 store 后端即可：

```python
# 方式 1：内存存储（开发/测试）
from langgraph.store.memory import InMemoryStore
memory = InMemoryStore()

# 方式 2：SQLite 持久化（生产）
from deepagents.middleware import MemoryMiddleware
agent = create_deep_agent(
    ...
    memory=MemoryMiddleware(store=SqliteStore("data/memory.db")),
)
```

## 启用时机

| 触发条件 | 记忆内容 |
|---------|---------|
| 多轮追问（同一 session） | 上轮查询的 SQL 和结果摘要 |
| Schema 变化频率低 | 启动时缓存表结构到 memory |
| 用户画像分析需求 | 记录用户的常用查询维度和偏好 |
| Agent 监控/调试 | 记录每次查询的工具调用轨迹 |

## 预留数据结构

```python
# 未来启用时的 Schema 设计
NL2QLMemory = {
    "session_id": "uuid",
    "query": "用户问题",
    "sql": "生成的 SQL",
    "tables_used": ["dim_region", "fact_order"],
    "metrics_used": ["GMV", "AOV"],
    "result_summary": "查询返回 5 行...",
    "timestamp": "2026-06-29T08:00:00Z",
}
```

---

## 长期记忆 vs 短期记忆 vs 文件系统

| 层级 | 生命周期 | 存储内容 | 实现 |
|------|---------|---------|------|
| **长期记忆（此文件）** | 跨 Session | Schema 缓存、用户画像 | `memory` 参数（暂不启用） |
| **对话历史** | 单次 query | 工具调用轨迹、LLM 推理 | Agent 内置 messages 列表 |
| **虚拟文件系统** | 单次 query | 检索中间结果 | `/workspace/*.md` 文件 |
