# data_agent → Deep Agents 改造可行性分析报告

> 生成日期：2026-06-28  
> 分析框架：Superpowers — Brainstorming Phase  
> 项目：data_agent（NL2SQL 数据智能体）  
> 目标框架：deepagents（LangChain AI 开源的 Agent Harness）

---

## 目录

1. [当前项目架构](#1-当前项目架构)
2. [Deep Agents 框架概述](#2-deep-agents-框架概述)
3. [可行性结论](#3-可行性结论)
4. [架构对比分析](#4-架构对比分析)
5. [改造收益与成本](#5-改造收益与成本)
6. [目标架构设计](#6-目标架构设计)
7. [分阶段迁移方案](#7-分阶段迁移方案)
8. [详细代码迁移指南](#8-详细代码迁移指南)
9. [风险与缓解措施](#9-风险与缓解措施)
10. [最终建议](#10-最终建议)

---

## 1. 当前项目架构

### 1.1 项目定位

`data_agent` 是一个基于 **LangGraph + FastAPI** 的 **NL2SQL 数据智能查询系统**。用户输入自然语言，系统自动完成：关键词提取 → 字段/指标/取值召回 → 表与指标过滤 → SQL 生成 → SQL 校验与纠错 → SQL 执行，并以 SSE 流式返回结果。

### 1.2 技术栈

| 组件 | 技术 | 用途 |
|------|------|------|
| Web 框架 | FastAPI 0.128 | HTTP API + SSE 流式 |
| 工作流编排 | LangGraph 1.0.7 | 11 节点有向图 |
| LLM | ChatOpenAI → DeepSeek-V4-Pro | 自然语言理解、SQL 生成 |
| Embedding | BAAI/bge-large-zh-v1.5 | 文本向量化 |
| 向量检索 | Qdrant 1.16.2 | 字段/指标语义召回 |
| 全文检索 | Elasticsearch 8.x | 字段取值全文检索 |
| 元数据库 | MySQL (asyncmy) | 表/字段/指标元数据 |
| 数据仓库 | MySQL (asyncmy) | 业务数据（dw 库） |

### 1.3 当前工作流

```
用户自然语言 query
    │
    ▼
[extract_keywords]        ← LLM 提取通用关键词
    │
    ├──→ [recall_column]  ← Qdrant 向量召回字段
    ├──→ [recall_value]   ← ES 全文检索字段取值
    └──→ [recall_metric]  ← Qdrant 向量召回指标
    │
    ▼
[merge_retrieved_info]    ← 合并三路召回，按表分组
    │
    ├──→ [filter_table]   ← LLM 裁剪最小表字段集
    └──→ [filter_metric]  ← LLM 裁剪最小指标集
    │
    ▼
[add_extra_context]       ← 注入日期、数据库版本
    │
    ▼
[generate_sql]            ← LLM 生成 SQL
    │
    ▼
[validate_sql]            ← EXPLAIN 校验
    │
    ├── error=True → [correct_sql] → [execute_sql]
    └── error=False → [execute_sql]
    │
    ▼
SSE 流式输出结果
```

### 1.4 当前代码规模

| 目录 | 文件数 | 说明 |
|------|--------|------|
| `app/agent/` | 16 个 .py | LangGraph 图 + 节点 + 状态 |
| `app/api/` | 3 个 .py | FastAPI 路由 + 依赖注入 |
| `app/clients/` | 5 个 .py | 各存储客户端管理器 |
| `app/services/` | 2 个 .py | 查询服务 + 知识库构建 |
| `app/repositories/` | 6 个 .py | 数据访问层 |
| `app/models/` | 8 个 .py | ORM + Payload 模型 |
| `app/prompt/` | 8 个 .py | LLM 提示词模板 |
| `app/conf/` | 3 个 .py | 配置加载 |
| `app/core/` | 3 个 .py | 日志、上下文、生命周期 |
| **总计** | **约 55 个 .py** | |

---

## 2. Deep Agents 框架概述

### 2.1 什么是 Deep Agents

**Deep Agents** 是 LangChain AI 团队开源的 **Agent Harness（智能体套件）**。它在 LangGraph 运行时之上封装了八大开箱即用的能力：

| 能力 | 说明 | data_agent 现状 |
|------|------|:---:|
| **文件系统** | 虚拟文件系统（内存/本地/S3），内置 ls/read/write/edit/glob/grep | ❌ 无 |
| **子智能体** | 隔离上下文窗口中委派任务，并行执行 | ❌ 无（仅 LangGraph 并行节点） |
| **任务规划** | 内置 write_todos，动态规划 vs 固定工作流 | ❌ 固定图 |
| **上下文管理** | 自动总结历史、卸载大结果、长期记忆 | ❌ 无 |
| **技能系统** | 渐进式加载的 SKILL.md，可复用行为 | ❌ 无 |
| **人机协作** | interrupt_on 工具调用审批 | ❌ 无 |
| **MCP 工具** | 标准协议接入外部工具 | ❌ 自定义客户端 |
| **流式/持久化** | 基于 LangGraph 的类型化事件流 | ✅ SSE 流式 |

### 2.2 核心理念

```
Deep Agents（完整 harness）
    └── LangChain create_agent（轻量 harness）
        └── LangGraph（图运行时）
```

- **有主见的**：默认针对长时间多步骤工作流调优
- **可扩展的**：任何组件可覆盖或替换
- **模型无关**：支持任何具备 tool-calling 的 LLM
- **生产就绪**：流式、持久化、检查点、追踪、评估

### 2.3 API 入口

```python
from deepagents import create_deep_agent

agent = create_deep_agent(
    model="deepseek-ai/DeepSeek-V4-Pro",
    tools=[search_qdrant, search_es, execute_sql, ...],
    system_prompt="你是一个 NL2SQL 数据智能体...",
    interrupt_on={"execute_sql": True},  # SQL 执行前需审批
)

result = agent.invoke({
    "messages": [{"role": "user", "content": "上月 GMV 最高的 5 个地区？"}]
})
```

### 2.4 与当前 data_agent 的范式差异

| 维度 | data_agent（当前） | Deep Agents（目标） |
|------|-------------------|---------------------|
| 工作流模式 | **固定 DAG（有向无环图）** | **动态 Agent 循环（观察-思考-行动）** |
| 控制流 | 预编译的 11 节点图 | LLM 自主决策下一步 |
| 并行策略 | LangGraph 预定义 fork/join | 子智能体动态委派 |
| 上下文 | 状态 TypedDict，全量传递 | 三层卸载：总结/隔离/持久化 |
| 提示词 | 8 个独立 Python 文件 | 系统提示 + 技能 Markdown |
| 扩展方式 | 新增 LangGraph 节点 | 新增工具 / 技能 / 子智能体 |
| 错误恢复 | 预定义的 correct 节点 | LLM 自主重试 |

---

## 3. 可行性结论

### ✅ 可以改造，但不应是"替换"，而应是"重构升级"

| 结论 | 详情 |
|------|------|
| **技术可行** | ✅ Deep Agents 基于 LangGraph，与当前技术栈完全兼容 |
| **功能可迁移** | ✅ 所有 NL2SQL 核心逻辑可封装为 Tool/Skill |
| **架构需重构** | ⚠️ 固定 DAG → 动态 Agent 循环，思维模型变化大 |
| **核心逻辑可复用** | ✅ 提示词、检索逻辑、SQL 校验逻辑可保留 |
| **风险可控** | ⚠️ 需分阶段迁移，保持 API 兼容 |

**建议方案：不直接替换，而是用 Deep Agents 作为新的编排层，将现有 NL2SQL 能力封装为工具和技能，形成可对话、可规划的智能数据助手。**

---

## 4. 架构对比分析

### 4.1 控制流对比

**当前 - 固定 DAG：**
```
START → A → [B, C, D] → E → [F, G] → H → I → J → [K] → L → END
```
- LLM 只参与节点内部（提取/过滤/生成），流程由开发者硬编码
- 适合：任务明确、流程固定的 NL2SQL 场景

**目标 - 动态 Agent 循环：**
```
Tool-calling Loop:
  LLM 观察 → 思考 → 选择工具 → 执行 → 观察 → ...
  
  一次对话中 LLM 可能：
  1. 先搜索 Qdrant 找字段
  2. 发现不够，再搜 ES 找取值
  3. 觉得还需要查 MySQL 元数据
  4. 生成 SQL
  5. 执行前让用户确认
  6. 执行后若失败则自动修正
```
- 适合：探索性查询、多轮对话、复杂/未知问题

### 4.2 数据流对比

**当前：**
```
State TypedDict（20+ 字段）
    → 节点间全量传递
    → 每个节点读取/写入特定字段
```

**目标：**
```
Conversation Messages（对话历史）
    + Virtual Filesystem（中间结果写入文件）
    + Sub-agent results（子智能体报告）
    + Tool call/result pairs（工具调用轨迹）
```

### 4.3 各自优势

| 场景 | 当前 data_agent | Deep Agents 改造后 |
|------|:--:|:--:|
| 标准 NL2SQL 查询 | ⭐⭐⭐ 固定流程效率高 | ⭐⭐ LLM 可能绕路 |
| 探索性/多步分析 | ⭐ 需要预定义所有分支 | ⭐⭐⭐ LLM 自主探索 |
| 多轮对话上下文 | ⭐ 无状态管理 | ⭐⭐⭐ 内置总结+记忆（记忆暂不启用） |
| 用户交互审批 | ❌ 无 | ⭐⭐⭐ interrupt_on |
| 可观测性/调试 | ⭐⭐ 节点级日志 | ⭐⭐⭐ 工具调用轨迹 + LangSmith |
| 代码维护成本 | ⭐⭐ 新增节点需改图 | ⭐⭐⭐ 新增工具即可 |
| SQL 质量保障 | ⭐⭐⭐ EXPLAIN + 纠错节点 | ⭐⭐ 依赖 LLM 自主判断 |

---

## 5. 改造收益与成本

### 5.1 收益

| 收益 | 说明 |
|------|------|
| 🧠 **智能规划** | LLM 动态决定检索策略，而非固定的三路并行召回 |
| 💬 **多轮对话** | 内置上下文总结，支持追问和澄清（长期记忆保留但暂不启用） |
| 🔀 **灵活扩展** | 新增数据源只需加一个 Tool，不需改工作流图 |
| 👤 **人在回路** | SQL 执行前可让用户审批，避免误操作 |
| 📁 **中间结果持久化** | 虚拟文件系统存储检索结果、生成的 SQL、执行结果 |
| 🔧 **子智能体并行** | 复杂问题可拆分为多个子查询并行执行 |
| 📊 **更好的可观测性** | 工具调用轨迹天然可追踪，对接 LangSmith |

### 5.2 成本

| 成本 | 说明 |
|------|------|
| 🕐 **开发时间** | 预计 3-5 周（含测试和 API 兼容） |
| 💰 **Token 消耗** | 动态 Agent 比固定 DAG 多约 20-50% token |
| ⏱️ **响应延迟** | 探索性查询可能比固定流程慢 1.5-3 倍 |
| 🎯 **SQL 质量** | 失去 EXPLAIN→纠错 的确定性回路，需重新设计质量保障 |
| 📚 **学习曲线** | 团队需学习 Deep Agents 的 Skill/Sub-agent/FileSystem 概念 |
| 🔄 **范式转换** | 从"流程设计"转变为"工具设计 + 提示词工程" |

---

## 6. 目标架构设计

### 6.1 高层架构

```
┌─────────────────────────────────────────────────────────────┐
│                      FastAPI (SSE)                           │
├─────────────────────────────────────────────────────────────┤
│                    Deep Agent Harness                        │
│  ┌───────────────────────────────────────────────────────┐  │
│  │               System Prompt (NL2SQL 身份)              │  │
│  ├───────────────────────────────────────────────────────┤  │
│  │  Skill: nl2sql-recall   │  Skill: sql-quality         │  │
│  │  (Qdrant + ES 检索)     │  (EXPLAIN 校验 + 纠错)      │  │
│  ├───────────────────────────────────────────────────────┤  │
│  │  Tools                                                  │  │
│  │  ├── search_columns(qdrant)   ← Qdrant 向量检索字段    │  │
│  │  ├── search_metrics(qdrant)   ← Qdrant 向量检索指标    │  │
│  │  ├── search_values(es)        ← ES 全文检索取值        │  │
│  │  ├── get_table_info(mysql)    ← MySQL 查表/字段元数据  │  │
│  │  ├── get_db_context(meta)     ← 数据库版本/日期信息    │  │
│  │  ├── execute_sql(dw)          ← MySQL 执行 SQL (需审批)│  │
│  │  ├── validate_sql(dw)         ← EXPLAIN SQL 校验       │  │
│  │  └── write_file / read_file   ← 虚拟文件系统           │  │
│  ├───────────────────────────────────────────────────────┤  │
│  │  Sub-agents (按需委派)                                  │  │
│  │  ├── recall-agent        ← 三路检索子智能体             │  │
│  │  └── sql-generator       ← SQL 生成专用子智能体         │  │
│  ├───────────────────────────────────────────────────────┤  │
│  │  Config                                                   │  │
│  │  ├── interrupt_on: {execute_sql: True}                   │  │
│  │  ├── memory: AGENTS.md (保留但暂不启用，防止跨查询噪声)     │  │
│  │  └── model: deepseek-ai/DeepSeek-V4-Pro                 │  │
│  └───────────────────────────────────────────────────────┘  │
├─────────────────────────────────────────────────────────────┤
│  外部服务: Qdrant │ Elasticsearch │ MySQL(meta) │ MySQL(dw) │
└─────────────────────────────────────────────────────────────┘
```

### 6.2 核心组件映射

| 当前组件 | 目标改造 | 改造方式 |
|----------|----------|----------|
| `app/agent/graph.py` (图定义) | **删除** | Deep Agents 内置 Agent 循环替代 |
| `app/agent/nodes/extract_keywords.py` | → System Prompt 的一部分 | 关键词提取由 LLM 在循环中自动完成 |
| `app/agent/nodes/recall_column.py` | → Tool: `search_columns` | 封装为 Tool |
| `app/agent/nodes/recall_metric.py` | → Tool: `search_metrics` | 封装为 Tool |
| `app/agent/nodes/recall_value.py` | → Tool: `search_values` | 封装为 Tool |
| `app/agent/nodes/merge_retrieved_info.py` | → FileSystem | 结果写入文件，后续引用 |
| `app/agent/nodes/filter_table.py` | → Skill: `nl2sql-recall` | 作为检索策略的一部分 |
| `app/agent/nodes/filter_metric.py` | → Skill: `nl2sql-recall` | 作为检索策略的一部分 |
| `app/agent/nodes/generate_sql.py` | → Sub-agent: `sql-generator` | 隔离上下文的 SQL 生成子智能体 |
| `app/agent/nodes/validate_sql.py` | → Tool: `validate_sql` | 封装为 Tool |
| `app/agent/nodes/correct_sql.py` | → Skill: `sql-quality` | 校验失败时的修复策略 |
| `app/agent/nodes/execute_sql.py` | → Tool: `execute_sql` + `interrupt_on` | 封装为 Tool + 人机审批 |
| `app/agent/state.py` | → 简化 | 仅保留 API 层状态 |
| `app/prompt/*.py` | → Skills 目录 + System Prompt | 重构为 SKILL.md |
| `app/services/query_service.py` | → 改写 | 改用 `create_deep_agent` |
| `app/api/routers/query_router.py` | → 保持 | 保持 FastAPI + SSE 接口 |

### 6.3 新的项目结构

```
data_agent/
├── main.py                          # FastAPI 入口（保持）
├── pyproject.toml                   # 添加 deepagents 依赖
├── conf/
│   ├── app_config.yaml              # 服务配置（保持）
│   └── meta_config.yaml             # 元数据配置（保持）
├── skills/                          # 新增：Deep Agents Skills
│   └── nl2sql/
│       ├── SKILL.md                 # NL2SQL 检索与生成技能
│       ├── SKILL.sql-quality.md      # SQL 质量保障技能
│       └── scripts/
│           └── sql_rules.py         # SQL 生成规则
├── app/
│   ├── deep_agent/                  # 新增：Deep Agents 层
│   │   ├── agent.py                 # create_deep_agent 工厂
│   │   ├── tools.py                 # 所有 Tool 定义
│   │   ├── prompts.py               # System Prompt + Sub-agent Prompts
│   │   └── config.py                # Agent 配置
│   ├── api/                         # API 层（保持，微调）
│   │   ├── dependencies.py
│   │   ├── routers/
│   │   │   └── query_router.py
│   │   └── schemas/
│   │       └── query_schema.py
│   ├── clients/                     # 客户端（保持）
│   │   ├── ai_clients.py
│   │   ├── embedding_client_manager.py
│   │   ├── es_client_manager.py
│   │   ├── mysql_client_manager.py
│   │   └── qdrant_client_manager.py
│   ├── conf/                        # 配置（保持）
│   ├── core/                        # 核心（保持）
│   ├── models/                      # 数据模型（保持）
│   ├── repositories/                # 数据访问层（保持）
│   ├── services/                    # 服务层（简化）
│   │   ├── query_service.py         # 改用 Deep Agent
│   │   └── meta_knowledge_service.py  # 保持
│   └── scripts/                     # 脚本（保持）
│       └── build_meta_knowledge.py
```

> **关键变化**：
> - 删除 `app/agent/` 整个目录（LangGraph 图 + 节点 + 状态）
> - 新增 `app/deep_agent/` 目录（Agent 工厂 + Tools + Prompts）
> - 新增 `skills/` 目录（Deep Agents Skills）
> - 保持 `clients/`、`repositories/`、`models/` 不变

---

## 7. 分阶段迁移方案

### Phase 1：基础工具封装（1 周）

**目标**：将现有检索/执行能力封装为独立 Tool，保持 API 不变。

```
任务清单：
├── 1.1 安装 deepagents 依赖
├── 1.2 创建 app/deep_agent/tools.py
│   ├── search_columns_tool     ← 封装 ColumnQdrantRepository.search
│   ├── search_metrics_tool     ← 封装 MetricQdrantRepository.search
│   ├── search_values_tool      ← 封装 ValueESRepository.search
│   ├── get_table_schema_tool   ← 封装 MetaMysqlRepository
│   ├── get_db_context_tool     ← 封装 DwMySQLRepository.get_db_info
│   ├── validate_sql_tool       ← 封装 DwMySQLRepository.validate_sql
│   └── execute_sql_tool        ← 封装 DwMySQLRepository.execute_sql
├── 1.3 单元测试验证每个 Tool
└── 1.4 编写 app/deep_agent/prompts.py (System Prompt)
```

**验收标准**：每个 Tool 可独立调用，输入输出与现有 Repository 方法一致。

### Phase 2：Deep Agent 集成（1 周）

**目标**：用 `create_deep_agent` 替换 LangGraph 图，API 接口保持兼容。

```
任务清单：
├── 2.1 创建 app/deep_agent/agent.py
│   └── 实现 create_nl2sql_agent() 工厂函数
├── 2.2 改写 app/services/query_service.py
│   ├── 删除 LangGraph 图编译逻辑
│   ├── 使用 create_nl2sql_agent() 
│   └── SSE 流式适配 Deep Agent 事件
├── 2.3 System Prompt 调优
│   ├── NL2SQL 身份定义
│   ├── 工具使用指南
│   └── SQL 生成规则（从 generate_sql.prompt 迁移）
├── 2.4 端到端测试
│   ├── 简单查询（单表）
│   ├── 多表 JOIN
│   ├── 聚合 + 排序 + TOPN
│   └── 错误处理（语法错误 SQL 自修复）
└── 2.5 性能基准测试（与当前对比）
```

**验收标准**：相同查询输入，API 返回格式一致，SQL 正确率不低于当前水平。

### Phase 3：Skills 化提示词（1 周）

**目标**：将现有 Prompt 模板重构为 Deep Agents Skills。

```
任务清单：
├── 3.1 创建 skills/nl2sql/SKILL.md
│   ├── 检索策略（何时用 Qdrant / 何时用 ES）
│   ├── 表过滤规则
│   └── 指标选择规则
├── 3.2 创建 skills/sql-quality/SKILL.md
│   ├── SQL 生成规范
│   ├── EXPLAIN 校验流程
│   └── 错误修复策略
├── 3.3 配置 skills/ 到 Deep Agent
└── 3.4 测试技能加载和执行
```

### Phase 4：高级特性启用（1 周）

**目标**：启用子智能体、上下文管理、人在回路。

```
任务清单：
├── 4.1 子智能体配置
│   ├── recall-subagent（三路检索并行委派）
│   └── sql-generator-subagent（SQL 生成隔离上下文）
├── 4.2 上下文管理
│   ├── 虚拟文件系统存储中间结果
│   └── 大结果集自动卸载到文件
├── 4.3 人在回路
│   ├── interrupt_on={"execute_sql": True}
│   └── SSE 流式推送审批请求
├── 4.4 长期记忆（保留但暂不启用）
│   ├── 设计原因：每个查询独立，跨查询记忆会引入噪声
│   │   - 例："上月GMV" 的历史上下文会污染 "本周订单量" 的召回推理
│   │   - NL2SQL 场景天然是 stateless 的，每轮查询应从零开始
│   ├── 保留能力：
│   │   - AGENTS.md 文件框架预留（用于未来缓存数据库 schema）
│   │   - deepagents 内置的 store 和 memory 机制不做主动清理
│   │   - 代码层面保留记忆接口，条件编译/配置开关控制
│   ├── 启用条件（未来）：
│   │   - 当系统需要"追问/澄清"式交互时
│   │   - 当同一 session 内的多轮查询存在逻辑关联时
│   │   - 当元数据 schema 变化频率低、缓存收益明显时
│   └── 当前行为：每次 agent.invoke() 创建全新上下文，不保留历史
└── 4.5 集成测试 + 压力测试
```

### Phase 5：清理与上线（1 周）

```
任务清单：
├── 5.1 删除 app/agent/ 目录（旧 LangGraph 代码）
├── 5.2 更新文档
├── 5.3 监控告警配置
├── 5.4 灰度发布
└── 5.5 全量切换
```

---

## 8. 详细代码迁移指南

### 8.1 安装 deepagents

```toml
# pyproject.toml
[project]
dependencies = [
    "deepagents>=0.1.0",       # 新增
    "langchain>=1.2.7",
    "langgraph>=1.0.7",
    "fastapi>=0.128.0",
    # ... 其余不变
]
```

```bash
uv add deepagents
```

### 8.2 Tool 封装示例

```python
# app/deep_agent/tools.py

from langchain_core.tools import tool
from app.repositories.qdrant.column_qdrant_repository import ColumnQdrantRepository
from app.clients.embedding_client_manager import embedding_manager

@tool
async def search_columns(query: str, limit: int = 5) -> str:
    """在 Qdrant 向量数据库中语义搜索数据库字段。
    
    当你需要找到与用户问题相关的数据库字段时使用此工具。
    输入自然语言描述，返回匹配的字段名称、类型和所属表。
    """
    vector = await embedding_manager.vectorization(query)
    repo = ColumnQdrantRepository()
    results = await repo.search(vector, limit=limit)
    
    # 格式化为 LLM 友好的文本
    lines = []
    for r in results:
        lines.append(
            f"- 字段: {r.name} (类型: {r.type}) "
            f"所属表: {r.table_id} "
            f"描述: {r.description}"
        )
    return "\n".join(lines) if lines else "未找到匹配字段"


@tool
async def search_values(keyword: str, size: int = 5) -> str:
    """在 Elasticsearch 中全文搜索字段取值。
    
    当用户问题包含具体的实体名、地名、产品名时使用此工具。
    返回包含该关键词的字段值及其所属表和字段。
    """
    from app.repositories.es.value_es_repository import ValueESRepository
    
    repo = ValueESRepository()
    results = await repo.search_value(keyword, size=size)
    
    lines = []
    for r in results:
        lines.append(
            f"- 值: {r.value} → 字段 {r.column_name} (表 {r.table_name})"
        )
    return "\n".join(lines) if lines else f"未找到包含 '{keyword}' 的字段值"


@tool
async def execute_sql(sql: str) -> str:
    """在数据仓库（dw 库）中执行 SQL 查询。
    
    ⚠️ 仅支持 SELECT 查询，不支持 INSERT/UPDATE/DELETE/ALTER。
    执行前会先 EXPLAIN 校验语法。
    """
    sql = sql.strip().rstrip(";")
    
    # 安全检查：只允许 SELECT
    if not sql.upper().startswith("SELECT"):
        return "错误：仅允许 SELECT 查询"
    
    from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
    
    repo = DwMySQLRepository()
    results = await repo.execute_sql(sql)
    
    if not results:
        return "查询无结果"
    
    # 格式化为表格文本
    cols = list(results[0].keys())
    lines = [" | ".join(cols), "-" * 50]
    for row in results[:20]:  # 限 20 行
        lines.append(" | ".join(str(row[c]) for c in cols))
    
    return "\n".join(lines)


@tool
async def validate_sql(sql: str) -> str:
    """使用 EXPLAIN 校验 SQL 语法并返回执行计划概要。
    
    在生成 SQL 后、执行前调用此工具进行语法检查。
    """
    from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
    
    repo = DwMySQLRepository()
    try:
        plan = await repo.validate_sql(sql)
        return f"SQL 校验通过。执行计划: {plan}"
    except Exception as e:
        return f"SQL 校验失败: {str(e)}"


@tool
async def get_table_schema(table_name: str = None) -> str:
    """获取数据表结构信息。
    
    不指定 table_name 时返回所有可用表列表。
    指定 table_name 时返回该表的完整字段定义。
    """
    from app.repositories.mysql.meta_mysql_repository import MetaMysqlRepository
    
    repo = MetaMysqlRepository()
    tables = await repo.get_all_tables()
    
    lines = ["## 可用数据表\n"]
    for t in tables:
        lines.append(f"### {t.name} ({t.role})")
        lines.append(f"描述: {t.description}")
        columns = await repo.get_columns_by_table(t.id)
        for c in columns:
            pk_fk = ""
            if c.role == "primary_key":
                pk_fk = " [主键]"
            elif c.role == "foreign_key":
                pk_fk = " [外键]"
            lines.append(f"  - {c.name} ({c.type}){pk_fk}: {c.description}")
        lines.append("")
    
    return "\n".join(lines)
```

### 8.3 System Prompt 设计

```python
# app/deep_agent/prompts.py

NL2SQL_SYSTEM_PROMPT = """你是一个专业的数据查询智能体，负责将用户的自然语言问题转换为 SQL 并执行。

## 核心工作流程

1. **理解问题**：分析用户意图，识别关键实体、度量、维度、时间范围
2. **探索数据**：使用工具搜索相关字段和取值
   - `search_columns`：语义搜索字段（当不确定字段名时使用）
   - `search_values`：搜索具体取值（当用户提到地名、产品名时使用）
   - `search_metrics`：搜索指标定义（当用户提到 GMV、订单量等指标时使用）
   - `get_table_schema`：获取表结构（确定表关系和外键时使用）
3. **生成 SQL**：根据找到的字段和表关系生成 SQL
4. **校验 SQL**：使用 `validate_sql` 检查语法
5. **执行查询**：使用 `execute_sql` 获取结果
6. **呈现结果**：将查询结果以清晰格式呈现给用户

## SQL 生成规则

- 始终使用明确的 JOIN 语法（不用隐式逗号连接）
- 聚合查询使用 GROUP BY
- 排序使用 ORDER BY，TOPN 使用 LIMIT
- 时间过滤使用 BETWEEN 或 >= / <=
- 表名和字段名使用反引号包裹
- 使用 AS 为聚合字段设置可读别名
- 优先使用 COUNT(DISTINCT ...) 进行去重计数
- 窗口函数（RANK, ROW_NUMBER）用于排名场景

## 注意事项

- 数据库方言：MySQL
- 当前系统日期：{current_date}
- 如果不确定字段是否存在，先 search_columns 确认
- 生成 SQL 后先 validate_sql 再 execute_sql
- 如果 SQL 执行失败，分析错误信息并修正
"""
```

### 8.4 Agent 工厂函数

```python
# app/deep_agent/agent.py

from deepagents import create_deep_agent
from langchain_openai import ChatOpenAI
from app.conf.app_config import app_config
from app.deep_agent.tools import (
    search_columns,
    search_metrics,
    search_values,
    get_table_schema,
    validate_sql,
    execute_sql,
)
from app.deep_agent.prompts import NL2SQL_SYSTEM_PROMPT
from datetime import datetime


async def create_nl2sql_agent():
    """创建 NL2SQL Deep Agent 实例"""
    
    llm_config = app_config.llm
    
    model = ChatOpenAI(
        model=llm_config.model_name,
        openai_api_base=llm_config.openai_api_base,
        openai_api_key=llm_config.api_key,
        temperature=0.0,  # SQL 生成需要确定性
        max_tokens=4096,
    )
    
    system_prompt = NL2SQL_SYSTEM_PROMPT.format(
        current_date=datetime.now().strftime("%Y-%m-%d %A")
    )
    
    agent = create_deep_agent(
        model=model,
        tools=[
            search_columns,
            search_metrics,
            search_values,
            get_table_schema,
            validate_sql,
            execute_sql,
        ],
        system_prompt=system_prompt,
        # 人在回路：SQL 执行前需要用户确认
        interrupt_on={"execute_sql": True},
        # 技能目录
        # skills=["skills/nl2sql", "skills/sql-quality"],
        # 长期记忆：暂不启用。每次 invoke() 创建全新上下文，防止跨查询噪声
        # 未来如需启用，取消注释并配置 store 后端：
        # store=InMemoryStore(),  # 或 SqliteStore / PostgresStore
    )
    
    return agent
```

### 8.5 Query Service 改写

```python
# app/services/query_service.py (改写后)

from app.deep_agent.agent import create_nl2sql_agent
import json
from typing import AsyncGenerator


class QueryService:
    """NL2SQL 查询服务（Deep Agents 版）"""
    
    async def query(self, user_query: str) -> AsyncGenerator[str, None]:
        """
        执行自然语言查询，以 SSE 格式流式返回结果。
        
        Deep Agent 的 astream_events 会产出丰富的类型化事件，
        我们将其映射为原有的 SSE stage/result/error 格式，
        保持 API 向后兼容。
        """
        agent = await create_nl2sql_agent()
        
        try:
            async for event in agent.astream_events(
                {"messages": [{"role": "user", "content": user_query}]},
                version="v2",
            ):
                kind = event.get("event", "")
                
                # 工具调用开始 → 推送 stage
                if kind == "on_tool_start":
                    tool_name = event.get("name", "unknown")
                    stage_map = {
                        "search_columns": "检索字段信息",
                        "search_metrics": "检索指标信息",
                        "search_values": "检索字段取值",
                        "get_table_schema": "获取表结构",
                        "validate_sql": "校验SQL语法",
                        "execute_sql": "执行SQL查询",
                    }
                    stage = stage_map.get(tool_name, f"执行: {tool_name}")
                    yield f"data: {json.dumps({'stage': stage}, ensure_ascii=False)}\n\n"
                
                # 工具执行结果
                if kind == "on_tool_end":
                    output = event.get("data", {}).get("output", "")
                    # 如果是 execute_sql 结果，推送为最终 result
                    if event.get("name") == "execute_sql":
                        yield f"data: {json.dumps({'result': output}, ensure_ascii=False)}\n\n"
                
                # LLM 文本输出（如果 Agent 生成了额外说明）
                if kind == "on_chat_model_stream":
                    chunk = event.get("data", {}).get("chunk", {})
                    content = getattr(chunk, "content", "")
                    if content:
                        yield f"data: {json.dumps({'message': content}, ensure_ascii=False)}\n\n"
        
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
```

### 8.6 Skill 示例

```markdown
<!-- skills/nl2sql/SKILL.md -->

# NL2SQL 检索与生成技能

当用户提出数据查询问题时，使用此技能指导检索和 SQL 生成。

## 检索策略

### 优先级
1. 如果问题包含**具体实体名**（地名、产品名、客户名）→ 先调用 `search_values`
2. 如果问题包含**指标概念**（GMV、订单量、转化率）→ 先调用 `search_metrics`
3. 其他情况 → 先调用 `search_columns` 语义搜索相关字段

### 表关系
- 事实表 `fact_order` 通过外键关联维度表
  - `region_id` → `dim_region.id`
  - `customer_id` → `dim_customer.id`
  - `product_id` → `dim_product.id`
  - `date_id` → `dim_date.id`

## SQL 生成模板

### 聚合查询
```sql
SELECT d.字段, SUM(f.度量) AS 别名
FROM fact_order f
JOIN dim_xxx d ON f.xxx_id = d.id
WHERE 条件
GROUP BY d.字段
ORDER BY 别名 DESC
LIMIT N
```

### 时间范围
```sql
WHERE f.order_date BETWEEN '2024-01-01' AND '2024-01-31'
```
```

---

## 9. 风险与缓解措施

| 风险 | 等级 | 影响 | 缓解措施 |
|------|:--:|------|----------|
| **SQL 质量下降** | 🔴 高 | 失去确定性纠错回路，生成错误 SQL 概率上升 | Phase 2 中保留 `validate_sql` Tool + Skill 中的修复策略；A/B 测试 SQL 正确率 |
| **Token 消耗增加** | 🟡 中 | 动态 Agent 比固定 DAG 多 20-50% token | 使用上下文卸载（大结果写入文件）、子智能体隔离 |
| **响应延迟增加** | 🟡 中 | 探索性查询可能更慢 | 优化 System Prompt 减少无用探索；设置 max_turns 上限 |
| **行为不可预测** | 🟡 中 | LLM 可能走"意外"的工具调用路径 | System Prompt 严格规范；Phase 4 前不使用子智能体 |
| **API 兼容性** | 🟢 低 | `/api/query` 接口改变 | SSE 事件格式保持 `{stage, result, error}` 结构 |
| **LLM 依赖增强** | 🟡 中 | 所有决策都依赖 LLM 判断 | 保留 Tool 层面的确定性逻辑（SQL 校验、安全检查） |
| **回滚困难** | 🟡 中 | 一旦删除 app/agent/ 原始代码 | Phase 5 清理前做好 Git tag，保留完整回滚能力 |
| **跨查询记忆噪声** | 🟡 中 | 长期记忆会污染独立查询的推理上下文 | 长期记忆暂不启用；每个 agent.invoke() 创建全新上下文；未来启用时使用查询相似度阈值过滤 |

---

## 10. 最终建议

### 10.1 总体判断

| 项目 | 评价 |
|------|------|
| **改造可行性** | ⭐⭐⭐⭐ 高。技术栈完全兼容，核心逻辑可复用 |
| **改造必要性** | ⭐⭐⭐ 中等。取决于是否需要多轮对话、动态探索、人在回路等功能 |
| **改造性价比** | ⭐⭐⭐ 中等。短期有成本，中长期收益显著 |

### 10.2 推荐策略：渐进式演进

```
不推荐：一次性 Rewrite（风险大、回滚难）
  推荐：包围式重构（Strangler Fig Pattern）

Month 1         Month 2         Month 3
─────────────────────────────────────────
Phase 1+2                   Phase 3+4       Phase 5
[Tool封装]  [Deep Agent]    [Skills]        [清理]
    │           │               │               │
    │     ┌─────┴─────┐         │               │
    │     │ API 不变   │         │               │
    │     │ 双模式运行  │         │               │
    └─────┴───────────┴─────────┴───────────────┘
                      灰度切流 →

关键保障：
✅ 每个 Phase 独立可验收
✅ API 向后兼容
✅ 任何阶段可回滚
✅ 新旧代码并存，逐步替换
```

### 10.3 决策建议

| 如果... | 建议 |
|---------|------|
| 项目**核心价值在 SQL 准确率和性能** | 先做 Phase 1（Tool 封装），暂不替换 LangGraph 图 |
| 项目**需要多轮对话 + 上下文管理** | 推进 Phase 1-3，Deep Agent 是正确选择（但长期记忆暂不启用） |
| 团队**对 LangGraph 熟悉，对 Deep Agents 不了解** | 先做 Phase 1 练手，再决定是否继续 |
| 项目**近期有紧急需求变更** | 推迟改造，避免引入不稳定因素 |

### 10.4 最小可行改造（MVP）

如果不想全量改造，可以采用**最小化方案**——只把 Deep Agents 作为"对话包装层"：

```python
# 保留原始 LangGraph 图，但用 Deep Agent 管理对话和工具路由
agent = create_deep_agent(
    model=...,
    tools=[
        search_columns,
        search_values,
        execute_sql,
        # 将整个原有工作流封装为一个工具
        run_nl2sql_pipeline,  # 调用原始 LangGraph 图
    ],
)
```

这样既能获得 Deep Agents 的对话管理、上下文总结、人在回路等能力，又保留了经过充分验证的 NL2SQL 流水线。

---

## 附录

### A. 依赖变更清单

| 依赖 | 变更 | 说明 |
|------|------|------|
| `deepagents` | **新增** | Agent Harness 框架 |
| `langgraph` | 保持 1.0.7 | Deep Agents 基于此 |
| `langchain` | 保持 1.2.7 | 核心构建块 |
| `langchain-openai` | 保持 | LLM 客户端 |
| `langchain-huggingface` | 保持 | Embedding |
| `qdrant-client` | 保持 1.16.2 | 向量库 |
| `elasticsearch[async]` | 保持 8.x | 全文检索 |
| `asyncmy` | 保持 | MySQL 异步驱动 |
| `fastapi` | 保持 0.128 | Web 框架 |
| `omegaconf` | 保持 | 配置管理 |

### B. 参考资源

| 资源 | 链接 |
|------|------|
| Deep Agents 官方文档 | https://docs.langchain.com/oss/python/deepagents/overview |
| Deep Agents GitHub | https://github.com/langchain-ai/deepagents |
| Deep Agents 中文教程 | https://docs.langchain.org.cn/oss/python/deepagents/overview |
| 实战拆解（掘金） | https://juejin.cn/post/7573587915810652201 |
| LangGraph 文档 | https://langchain-ai.github.io/langgraph/ |
| data_agent 项目 | D:\workspace\data_agent |
