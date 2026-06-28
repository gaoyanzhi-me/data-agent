# data_agent → Deep Agents 设计讲解

> 生成日期：2026-06-28  
> 基于前期多轮讨论沉淀的最终设计决策  
> 配套技术分析见 `deepagents_transformation.md`

---

## 目录

1. [设计哲学](#1-设计哲学)
2. [核心架构](#2-核心架构)
3. [Tool 与 Sub-Agent 的划分法则](#3-tool-与-sub-agent-的划分法则)
4. [完整执行流程](#4-完整执行流程)
5. [并行度与噪声控制](#5-并行度与噪声控制)
6. [长期记忆策略](#6-长期记忆策略)
7. [关键设计决策汇总](#7-关键设计决策汇总)

---

## 1. 设计哲学

### 1.1 从"流程设计"到"工具设计 + 提示词工程"

当前 data_agent 的思维模式是"我知道数据查询应该走哪几步"——于是预先编译一个 11 节点的 DAG，每个节点职责明确。这种模式对标准查询很高效，但一旦遇到需要动态探索的场景（"帮我看看哪个区域的数据有异常"），固定的流程就力不从心。

Deep Agents 的思维模式是"我给 AI 一套工具，让它自己决定怎么用"。你不需要预判 LLM 会走哪条路——你只需要把路修好。

```
当前：                       目标：
 固定流程                    动态 Agent 循环
 ┌─────┐                    ┌─────────────────┐
 │ A→B→C │                    │ 观察 → 思考      │
 │  ↓   │                    │   ↓       ↓     │
 │ D→E→F │                    │ 行动 → 观察     │
 │  ↓   │                    │   ↓       ↓     │
 │ G→H→I │                    │ 思考 → 行动     │
 └─────┘                    └─────────────────┘
 所有查询走同样的路            每轮 LLM 自主决定下一步
```

### 1.2 三项核心原则

| 原则 | 含义 | 落地方式 |
|------|------|---------|
| **噪声隔离** | 不同领域的推理互不干扰 | 字段/指标/取值三路提取各自只看原始 query |
| **并行优先** | 独立操作全并行，不串行等待 | 四路 LLM 调用同时发出 |
| **上下文节俭** | 大结果不下沉到主上下文 | 召回结果用 Sub-Agent 隔离，主 Agent 只收摘要 |

---

## 2. 核心架构

### 2.1 高层视图

```
                        ┌──────────────────────┐
                        │   FastAPI / SSE 入口  │
                        └──────────┬───────────┘
                                   │
                        ┌──────────▼───────────┐
                        │   Deep Agent Harness  │
                        │                       │
                        │  ┌─ System Prompt ──┐ │
                        │  │ NL2SQL 身份定义   │ │
                        │  │ 工具使用指南      │ │
                        │  │ SQL 生成规则      │ │
                        │  └──────────────────┘ │
                        │                       │
                        │  Tool               Sub-Agent           │
                        │  ├─ extract_keywords   ├─ column-recaller  │
                        │  ├─ search_columns     ├─ metric-recaller  │
                        │  ├─ search_metrics     └─ value-recaller  │
                        │  ├─ search_values                        │
                        │  ├─ get_table_schema                     │
                        │  ├─ validate_sql                         │
                        │  ├─ execute_sql                          │
                        │  └─ write_file / read_file               │
                        │                       │
                        │  Skill                                  │
                        │  ├─ nl2sql-recall (检索策略)            │
                        │  └─ sql-quality (校验+纠错策略)         │
                        │                       │
                        │  Config                                 │
                        │  ├─ interrupt_on: execute_sql           │
                        │  └─ memory: 保留但暂不启用               │
                        └───────────────────────┘
                                   │
                    ┌──────────────┼──────────────┐
                    ▼              ▼              ▼
               Qdrant         MySQL(meta)    Elasticsearch
               MySQL(dw)       Embedding      文件系统
```

### 2.2 当前组件 → 目标组件映射

| 当前（LangGraph 节点） | 目标（Deep Agent 组件） | 类型 | 原因 |
|------------------------|------------------------|------|------|
| `extract_keywords` | `extract_keywords` | **Tool** | 单步 LLM 调用，输出 <200 token |
| `recall_column` | `column-recaller` | **Sub-Agent** | LLM推理 + 多轮Qdrant搜索，大批量结果 |
| `recall_metric` | `metric-recaller` | **Sub-Agent** | 同上 |
| `recall_value` | `value-recaller` | **Sub-Agent** | LLM推理 + ES全文检索，大批量结果 |
| `merge_retrieved_info` | 虚拟文件系统 + 主Agent | 内置能力 | 三路结果合并后写入文件 |
| `filter_table` | `nl2sql-recall` Skill | **Skill** | 可复用的检索策略 |
| `filter_metric` | `nl2sql-recall` Skill | **Skill** | 同上 |
| `generate_sql` | 主Agent LLM 自主生成 | 内置能力 | System Prompt 规范 + 工具辅助 |
| `validate_sql` | `validate_sql` | **Tool** | 确定性操作（EXPLAIN） |
| `correct_sql` | `sql-quality` Skill | **Skill** | 失败时的修复策略 |
| `execute_sql` | `execute_sql` + interrupt_on | **Tool** | 需人工审批 |
| `add_extra_context` | `get_db_context` | **Tool** | 注入日期/版本信息 |

---

## 3. Tool 与 Sub-Agent 的划分法则

这是本次设计中最核心的决策。当前项目有 4 个访问 LLM 的操作——但它们在 deepagents 中的归宿完全不同。

### 3.1 黄金法则

```
Tool（函数）                     Sub-Agent（子智能体）
─────────────────────────       ─────────────────────────
单次操作                        多步推理 + 行动
无中间状态                      独立上下文需求
输出 < 500 token                输出可能 > 2000 token
在主循环中即时执行               可与其他 Sub-Agent 并行
不产生自己的对话历史             有独立的 conversation 循环
```

### 3.2 四个操作的逐一判决

| 操作 | 步骤数 | 是否多轮LLM | 输出大小 | 判归 | 理由 |
|------|:--:|:--:|:--:|:--:|------|
| `extract_keywords` | 1 | 否 | ~200 token | **Tool** | 就是单次 LLM 调用返回 3-15 个词，Tool 就够 |
| `recall_column` | 2+ | 是 | 可达 2000+ token | **Sub-Agent** | LLM 推断裂字段 → Qdrant 多轮搜索 → 结构化结果，隔离上下文才干净 |
| `recall_metric` | 2+ | 是 | 可达 2000+ token | **Sub-Agent** | 同理 |
| `recall_value` | 2+ | 是 | 可达 2000+ token | **Sub-Agent** | LLM 推断取值关键词 → ES 检索 → 结果列表，隔离上下文才干净 |

### 3.3 反例说明——为什么 extract_keywords 不能做 Sub-Agent

如果把它做成 Sub-Agent：

```
浪费的操作:
  Sub-Agent 创建 system prompt:  ~300 token
  Sub-Agent 内部对话:           ~100 token
  实际提取关键词:               ~200 token
  合计框架开销:                  ~400 token（有效输出的 2 倍！）

而它的"工作"就是返回 3-15 个字符串，总共不到 200 token。
做 Sub-Agent 的框架开销比它的产出还大——典型的设计过度。
```

### 3.4 为什么三路召回必须做 Sub-Agent

三个召回各自返回的结果可能是 **5-20 条结构化记录**（字段名/类型/表名/描述/分数）。如果全塞到主 Agent 上下文：

```
Column 召回:   15 条 × ~80 token ≈ 1200 token
Metric 召回:    8 条 × ~80 token ≈  640 token
Value 召回:    10 条 × ~80 token ≈  800 token
───────────────────────────────────────────
合计:                              2640 token

这些在后续的 filter→generate_sql 阶段都是噪声。
Sub-Agent 内部做精炼，只把去重摘要返回给主 Agent → 节省 60%+ 上下文。
```

---

## 4. 完整执行流程

### 4.1 单次查询的生命周期

```
用户输入: "上月华东区 GMV 最高的 3 个产品是什么？"
          │
          ▼
┌─────────────────────────────────────────────────────────┐
│  Phase 0: API 入口                                       │
│  FastAPI → POST /api/query 接收请求                      │
│  → 创建 agent.invoke({"messages": [user_message]})       │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│  Phase 1: 四路并行初始化（1 个 Tool + 3 个 Sub-Agent）    │
│                                                          │
│  ┌───────────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
│  │ extract_keywords  │  │ column-      │  │ metric-      │  │ value-       │
│  │ (Tool, 主上下文)  │  │ recaller     │  │ recaller     │  │ recaller     │
│  │                   │  │ (Sub-Agent)  │  │ (Sub-Agent)  │  │ (Sub-Agent)  │
│  │ 输入: query       │  │ 输入: query  │  │ 输入: query  │  │ 输入: query  │
│  │ 输出: keywords[]  │  │ 输出: 字段集 │  │ 输出: 指标集 │  │ 输出: 取值集 │
│  └─────────┬─────────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘
│            │                   │                 │                 │
│            │    ═══ 全部并行，零互相依赖 ═══        │                 │
│            │                   │                 │                 │
└────────────┼───────────────────┼─────────────────┼─────────────────┘
             │                   │                 │
             ▼                   ▼                 ▼
┌─────────────────────────────────────────────────────────┐
│  Phase 2: 结果汇集与过滤                                  │
│                                                          │
│  keywords[] + columns[] + metrics[] + values[]           │
│       │                                                  │
│       ▼                                                  │
│  合并三路召回结果，按表分组                                │
│       │                                                  │
│       ├──→ 调用 filter_table: LLM 裁剪最小表字段集       │
│       ├──→ 调用 filter_metric: LLM 裁剪最小指标集        │
│       │                                                  │
│       ▼                                                  │
│  filtered_info = {tables, columns, metrics}              │
│  写入虚拟文件系统 → /workspace/retrieved_info.md         │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│  Phase 3: SQL 生成                                       │
│                                                          │
│  主 Agent 读取 /workspace/retrieved_info.md              │
│  + keywords[]（业务语义参考）                             │
│  + get_db_context()（日期、数据库版本）                   │
│                                                          │
│  → LLM 生成 SQL（遵循 System Prompt 中的生成规则）       │
│  → 输出包含完整 SQL 语句                                  │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│  Phase 4: 校验与纠错                                      │
│                                                          │
│  validate_sql(sql)                                       │
│       │                                                  │
│       ├── error=False ──→ 继续                            │
│       │                                                  │
│       └── error=True ──→ 触发 sql-quality Skill          │
│            │                                              │
│            ├── 分析 EXPLAIN 错误信息                      │
│            ├── LLM 生成修正 SQL                           │
│            └── 再次 validate_sql(sql_fixed)              │
│                │                                          │
│                ├── error=False ──→ 继续                   │
│                └── error=True ──→ 重试（最多 3 次）      │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│  Phase 5: 执行                                            │
│                                                          │
│  interrupt_on 触发 → SSE 推送审批请求给用户               │
│       │                                                  │
│       ├── 用户拒绝 → 返回 "执行已取消"                    │
│       │                                                  │
│       └── 用户批准 → execute_sql(sql)                     │
│            │                                              │
│            ▼                                              │
│           结果格式化 → SSE 流式返回给用户                  │
└─────────────────────────────────────────────────────────┘
```

### 4.2 Sub-Agent 内部流程（以 column-recaller 为例）

```
Main Agent 委派:
  "找出与'华东区 GMV 产品排名'相关的数据库字段"

        ▼

Column-Recaller Sub-Agent（独立上下文窗口）:

  Step 1: LLM 推理
  "用户想查华东区的 GMV 和产品排名。
   可能需要：
   - 地理字段（地区/省份）
   - 金额字段（GMV/销售额）
   - 产品字段（产品名/产品ID）
   - 排名相关字段"

  Step 2: Qdrant 搜索（多轮）
  用这些语义描述分别命中 Qdrant 向量索引
  每轮返回 top-K 相似字段

  Step 3: 去重 + 精炼
  合并多轮结果，按表分组，去掉冗余

  Step 4: 返回摘要
  → "找到 8 个相关字段:
     dim_region.province / dim_region.region_code
     dim_product.product_name / dim_product.product_category
     fact_order.order_amount / fact_order.order_quantity
     ..."

（Sub-Agent 的完整对话历史对 Main Agent 不可见）
```

### 4.3 Skill 的调用方式

Skill 不是独立的进程/Agent，而是**注入到 Main Agent System Prompt 中的行为指令**。它告诉 LLM "当遇到某类情况时，你应该按这个步骤做"。

```markdown
# Skill: nl2sql-recall

当需要搜索数据库字段和取值时，遵循以下策略：

1. **理解用户意图**：提取问题中的实体、维度、度量
2. **多角度搜索**：
   - 用中文描述搜索字段（面向业务用户）
   - 用英文/缩写搜索字段（面向数据库实际命名）
   - 用同义词/近义词扩展搜索
3. **结果筛选**：
   - 优先选择与已知表结构关联的字段
   - 去重：相同字段名只保留最高分
   - 最多保留 5 个字段
4. **写入文件**：将筛选后的结果写入 /workspace/retrieved_info.md
```

---

## 5. 并行度与噪声控制

### 5.1 解耦前的问题

```
extract_keywords(query)
    │
    ├── keywords ──→ recall_column(query + keywords)   ← 噪声！
    ├── keywords ──→ recall_metric(query + keywords)   ← 噪声！
    └── keywords ──→ recall_value(query + keywords)    ← 噪声！

问题：
- 串行依赖：必须先等 extract_keywords 完成，三路召回才能开始
- 语义污染：通用的"上月"、"GMV"等词混入字段提取 prompt
  例：LLM 被要求"从 keywords 中挖字段"，但它拿到的 keywords 包含
      明显不是字段名的词（"上月"、"最高的"），反而干扰推理
```

### 5.2 解耦后：零噪声全并行

```
query ──┬──→ extract_keywords(query only)     ← Tool，单步  ~200 token
        ├──→ column-recaller(query only)       ← Sub-Agent ~2000 token
        ├──→ metric-recaller(query only)       ← Sub-Agent ~2000 token
        └──→ value-recaller(query only)        ← Sub-Agent ~2000 token

═══ 四个操作完全并行，零互相等待 ═══
```

| 指标 | 解耦前 | 解耦后 |
|------|--------|--------|
| 串行链长度 | extract → 三路（2 步） | 全并行（1 步） |
| 字段提取准确率 | 受通用关键词干扰 | 只看原始 query，语义纯粹 |
| 指标提取准确率 | 同上 | 同上 |
| 取值提取准确率 | 同上 | 同上 |
| keywords 的消费者 | 三路召回（删除） | filter_table / filter_metric / generate_sql / correct_sql（保留） |

### 5.3 keywords 仍然存在且有价值

解耦不意味着删除 `extract_keywords`。它产出的 `keywords[]` 在后续步骤中有重要用途：

```
keywords[] 的消费者：
├── filter_table   → LLM 裁剪表时，keywords 提供业务语义上下文
├── filter_metric  → LLM 裁剪指标时，keywords 提供业务语义上下文
├── generate_sql   → SQL 生成时作为额外语义参考
└── correct_sql    → SQL 纠错时作为语义锚点

为什么这些场景需要 keywords？
- filter 阶段：LLM 需要理解"问题到底在问什么"才能正确裁剪
  keywords["上月","华东","GMV","产品","排名"] 帮 LLM 理解意图全貌
- generate/纠错：额外的语义锚点帮助 LLM 避免"只见字段不见问题"的偏航
```

---

## 6. 长期记忆策略

### 6.1 核心决策：保留但不启用

```
当前行为:
  每次 agent.invoke() 创建全新上下文
  查询 A("上月GMV") 和查询 B("本周订单量") 之间零状态共享

保留:
  - AGENTS.md 文件框架（未来用于缓存数据库 schema）
  - deepagents 内置的 store 和 memory 机制不变
  - 代码层面保留记忆接口，配置开关控制

为什么：
  NL2SQL 的每个查询是独立的。
  "上月 GMV" 的历史推理上下文对"本周订单量"毫无帮助，反而是噪声。
  这是 NL2SQL 场景的结构性特征，不是短期限制。
```

### 6.2 噪声污染的实例

```
Session 1: 用户问 "上月华东区 GMV"
  → Agent 推理了"上月 = 2026-05"、"GMV = fact_order.order_amount"
  → 如果记忆保留这些推理，下次查询时它们会出现在上下文中

Session 2: 用户问 "本周新增客户数"
  → 上下文中残留 "GMV = fact_order.order_amount"、"华东区 = dim_region"
  → LLM 看到这些残留信息，可能：
    ❌ 错误地找 fact_order 表而不是 dim_customer
    ❌ 加上不必要的 region 过滤条件
    ❌ Token 被无效信息占用，挤占真正的推理空间
```

### 6.3 未来启用条件

| 条件 | 触发场景 | 示例 |
|------|----------|------|
| 多轮追问 | 用户在同一轮对话中追问细节 | "上月 GMV 多少？" → "其中华东占多少？" |
| Schema 缓存 | 元数据 schema 极少变化，可缓存加速 | 启动时加载表结构到 memory，避免重复查 MySQL |
| 用户画像 | 需要记住用户的常用查询模式 | "王经理每次查的都是华东区数据" |

启用方式：取消 `create_deep_agent()` 中记忆配置的注释，添加 store 后端即可。

---

## 7. 关键设计决策汇总

| # | 决策 | 理由 | 位置 |
|---|------|------|------|
| 1 | `extract_keywords` 是 Tool | 单步 LLM 调用，输出小 | Phase 1 |
| 2 | 三路召回是 Sub-Agent | 多步推理 + 大输出需要上下文隔离 | Phase 1 |
| 3 | 四路操作全并行 | 解耦后零依赖，消除串行等待 | Phase 1 |
| 4 | 召回只看原始 query | 消除 keywords 跨领域的噪声污染 | Phase 1 |
| 5 | keywords 仍保留 | filter/generate 阶段需要业务语义上下文 | Phase 2-3 |
| 6 | 长期记忆不启用 | NL2SQL 查询独立，跨查询记忆 = 噪声 | Phase 4 |
| 7 | 记忆框架保留 | 架构完整性，未来一个开关启用 | Phase 4 |
| 8 | SQL 执行需审批 | 防止误操作，降低安全风险 | Phase 3 |
| 9 | 渐进式迁移 | Strangler Fig，旧图和新 Agent 并存 | 全程 |

---

## 附录：代码中的关键配置

```python
# app/deep_agent/agent.py

from deepagents import create_deep_agent
from app.deep_agent.tools import (
    extract_keywords,
    search_columns, search_metrics, search_values,
    get_table_schema, get_db_context,
    validate_sql, execute_sql,
)
from app.deep_agent.sub_agents import create_recall_sub_agent
from app.deep_agent.prompts import NL2SQL_SYSTEM_PROMPT

async def create_nl2sql_agent():
    """工厂函数：创建 NL2SQL Deep Agent"""

    model = ChatOpenAI(
        base_url="https://api.siliconflow.cn/v1",
        model="deepseek-ai/DeepSeek-V4-Pro",
    )

    agent = create_deep_agent(
        model=model,
        tools=[
            # Phase 1: 四路并行操作
            extract_keywords,      # Tool: 提取业务关键词
            search_columns,        # Tool: Qdrant 字段检索（Sub-Agent 备用）
            search_metrics,        # Tool: Qdrant 指标检索（Sub-Agent 备用）
            search_values,         # Tool: ES 取值检索（Sub-Agent 备用）

            # Phase 2-3: 表结构 & SQL 生成辅助
            get_table_schema,      # Tool: 获取表字段定义
            get_db_context,        # Tool: 获取日期/数据库信息

            # Phase 4-5: SQL 校验与执行
            validate_sql,          # Tool: EXPLAIN 校验
            execute_sql,           # Tool: 执行 SQL
        ],
        sub_agents=[
            # Phase 1: 三路召回并行子智能体
            create_recall_sub_agent("column-recaller",
                prompt="你负责从原始查询中推理需要的数据库字段..."),
            create_recall_sub_agent("metric-recaller",
                prompt="你负责从原始查询中推理需要的业务指标..."),
            create_recall_sub_agent("value-recaller",
                prompt="你负责从原始查询中推断具体的字段取值..."),
        ],
        system_prompt=NL2SQL_SYSTEM_PROMPT,
        # Skills（渐进式加载的行为策略）
        skills=["skills/nl2sql", "skills/sql-quality"],
        # 安全控制：SQL 执行前需要用户审批
        interrupt_on={"execute_sql": True},
        # 长期记忆：暂不启用。每次 invoke() 全新上下文
        # 未来启用：取消注释并配置 store 后端
        # store=InMemoryStore(),
    )
    return agent
```
