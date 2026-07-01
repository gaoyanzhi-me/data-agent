# Harness Engineering 在项目中的体现

> data_agent — 自然语言转 SQL 的 AI 数据智能体系统  
> 基于 DeepAgents（LangChain 团队定义的 "Agent Harness" 框架）

---

## 什么是 Harness Engineering

**Harness Engineering（智能体马具/驾驭工程）** 是构建一个框架或"脚手架"来协调多个具有特定角色的 Agent，管理它们的生命周期、工具访问权限、通信模式和约束条件。它关注的是**如何驾驭 Agent**，而不仅仅是创建 Agent。

DeepAgents 本身就是 LangChain 团队对 Harness Engineering 思想的一个具体且高阶的实现。本项目基于 DeepAgents 构建，在以下 7 个维度上系统性地体现了这种理念。

---

## 1. 装配式工厂模式

`create_nl2sql_agent()` 函数是整个系统的"装配线"——它不执行业务逻辑，而是声明式地将所有组件组装成一个完整的 Agent 运行时。

```python
# app/deep_agent/agent.py — 12 行完成装配
agent = create_deep_agent(
    model=main_model,          # 主 LLM 注入
    tools=tools,               # 工具集注册
    system_prompt=system_prompt,  # 行为约束注入
    subagents=subagents,       # 3 个专用 Sub-Agent
    interrupt_on=interrupt_on, # 人在回路配置
    memory=None,               # 长期记忆策略
    skills=skills,             # 声明式行为策略
)
```

| 装配步骤 | 组件 | 来源 |
|---------|------|------|
| LLM 创建 × 2 | DeepSeek-V4-Pro + Flash | `AIClients` 线程安全单例工厂 |
| 工具组装 | 7 个 LangChain Tool | `app/deep_agent/tools/` |
| Sub-Agent 模型注入 | Pro 注入主 Agent，Flash 注入 Sub-Agent | `sub_agents/` 定义文件 |
| Prompt 加载 | 5 步工作流 + 禁止模式表 | `app/deep_agent/prompts.py` |
| Skill 路径注册 | nl2sql + sql-quality | `skills/` 目录 |

每个组件都在工厂中被**显式装配**，而非隐式发现或硬编码内嵌。

---

## 2. 工具到 Agent 的作用域隔离

工具不是全局池——每个工具被精确地分配给特定的执行上下文，框架严格控制"谁可以用什么"。

```
主 Agent (Pro):
  ├─ extract_keywords    → LLM 关键词提取
  ├─ search_values       → ES 全文检索（直接工具，绕过 Sub-Agent）
  ├─ get_table_schema    → MySQL 表结构查询
  ├─ get_db_context      → MySQL 数据上下文查询
  └─ execute_sql         → SQL 执行（含四层安全 + 人工审批）

column-recaller (Flash):
  └─ search_columns      → Qdrant 向量字段召回

metric-recaller (Flash):
  └─ search_metrics      → Qdrant 向量指标召回

sql-generator (Flash):
  └─ （无工具，纯推理）
```

### 关键设计决策：search_values 的归位

`search_values`（ES 全文检索）原本设计为一个独立的 `value-recaller` Sub-Agent，但被**重新设计为主 Agent 的直接工具**。原因是：

> 避免 Sub-Agent 内部 LLM 循环调用导致 ES 请求爆炸

工具归位的依据是**实际性能影响**而非概念一致性——这正是 Harness Engineering 的工程务实精神。

---

## 3. 严格约束的编排程序

System Prompt 不是"建议"，而是可执行的约束程序。通过"禁止模式表"精确控制 Agent 的状态转换：

### 5 步工作流

```
步骤 1: extract_keywords       ── 关键词提取（串行，1 次）
         │
步骤 2: ─ 三路并行 ─
         ├─ column-recaller    ── 字段召回
         ├─ metric-recaller    ── 指标召回
         └─ search_values      ── ES 全文检索
         │
步骤 3: get_table_schema       ── 获取表结构（串行，1 次）
         │
步骤 4: sql-generator          ── SQL 生成（串行，1 次）
         │
步骤 5: execute_sql            ── EXPLAIN 校验 + 人工审批 + 执行
         │
         结束（禁止任何后续输出）
```

### 禁止模式表

| 违规行为 | 说明 |
|---------|------|
| 重复调用 | 任何工具/Sub-Agent 只允许调用 1 次 |
| 反思/质疑 | 禁止"让我重新思考"等反思性文字 |
| 二次确认 | 禁止"是否可以执行？"——拿到 SQL 直接 execute |
| 最终总结 | execute_sql 返回后立即停止 |
| 跳过步骤 | 严格按 1→2→3→4→5 顺序执行 |
| 补调工具 | sql-generator 返回后立即 execute_sql |

### 强制终止机制

`QueryService` 中通过 `self._sql_executed = True` 标志实现硬切断——`execute_sql` 完成后，SSE 事件流立即终止：

```python
if self._sql_executed:
    break  # 100% 完成，不再输出任何文字
```

---

## 4. 四层纵深防御

`execute_sql_tool` 实现了多层独立的安全网，每层都是独立防线：

```
┌─────────────────────────────────────────────┐
│ 第 1 层: 程序化规则校验                       │
│  ├─ check_non_select_statement() — 拒绝非SELECT│
│  └─ validate_sql_rules() — 零宽字符/多语句/注释│
├─────────────────────────────────────────────┤
│ 第 2 层: EXPLAIN 校验                        │
│  ├─ MySQL EXPLAIN 语法校验                    │
│  └─ 失败 → LLM 自动修复（1 次）                │
├─────────────────────────────────────────────┤
│ 第 3 层: 人工审批                            │
│  └─ HumanInTheLoopMiddleware 中断             │
├─────────────────────────────────────────────┤
│ 第 4 层: 执行 & 缓存                          │
│  ├─ COUNT(*) 获取总行数                       │
│  ├─ LIMIT 20 获取首页数据                     │
│  └─ 写入进程级 _result_cache                  │
└─────────────────────────────────────────────┘
```

三层规则的 SQL 校验（`skills/nl2sql/scripts/sql_rules.py`）：

| 级别 | 示例规则 | 行为 |
|------|---------|------|
| FATAL | 零宽字符注入、非 SELECT 语句、多语句注入 | 立即拒绝 |
| WARN | 未包裹保留字、隐式逗号连接 | 警告但继续 |
| INFO | 大 LIMIT、全表扫描 | 仅记录 |

---

## 5. 声明式技能策略注入

Skills 系统将行为规范**外部化**为可插拔的文档 + 代码模块，而不是硬编码在 Agent 代码中。

```
skills/
├── nl2sql/
│   ├── SKILL.md          ← 6 章行为指导（检索引擎选择、字段过滤、指标匹配、SQL规范…）
│   └── scripts/
│       └── sql_rules.py  ← 可执行校验函数（FATAL/WARN/INFO 三级规则）
│
└── sql-quality/
    └── SKILL.md          ← 错误诊断流程、10类错误速查表、6个真实错误模式、重试策略
```

### nl2sql 技能：六级行为规范

| 章节 | 内容 |
|------|------|
| 检索引擎选择 | Qdrant vs Elasticsearch 决策树 |
| 字段过滤原则 | 5 步过滤：去重→按表分组→表级裁剪→字段级裁剪→输出最小字段集 |
| 指标选择规则 | 精准匹配→别名匹配→语义匹配→计算推导（四级优先级） |
| SQL 生成规范 | JOIN 风格、聚合排序、时间过滤、别名、窗口函数、分组 Top N |
| 存储约定 | 检索结果中间态格式约定（已废弃） |
| 工作流检查清单 | 10 步完整检查清单 |

### sql-quality 技能：质量保障体系

- **三步诊断法**：错误分类 → 根因定位+修复 → 重新执行
- **三级重试协议**：直接修正 → 完全重写 → 降级兜底

这种设计实现了 **行为规则与执行引擎的分离**——修改 SKILL.md 即可改变 Agent 行为，无需修改 Agent 代码。

---

## 6. 双模型计算资源分层

将推理任务按复杂度分配到不同成本层级的 LLM：

| 角色 | 模型 | 职责 | 特征 |
|------|------|------|------|
| 主 Agent | DeepSeek-V4-**Pro** | 关键推理、决策、编排、执行 | 高能力，高成本 |
| Sub-Agent | DeepSeek-V4-**Flash** | 字段召回、指标召回、SQL 生成 | 轻量，低成本 |
| 工具内部 | DeepSeek-V4-**Flash** | 关键词提取 | 简单 NLP 任务 |

这是一种**计算资源分层策略**：Pro 模型的推理能力被视为"稀缺资源"，只用于关键决策路径；Flash 处理边缘计算任务。模型的选择通过依赖注入在工厂中完成，Sub-Agent 定义文件不绑定具体模型：

```python
# 依赖注入 — 组装时决定模型
subagents = [
    {**column_recaller_def, "model": fast_model},
    {**metric_recaller_def, "model": fast_model},
    {**sql_generator_def, "model": fast_model},
]
```

---

## 7. 隐式中间件管道

DeepAgents 框架提供 8 个内建中间件，在 4 个生命周期钩子点透明地修改 Agent 的运行时行为：

```
请求进入
  │
  ├─ SkillsMiddleware         ← 技能文档注入上下文
  ├─ TodoListMiddleware       ← 任务清单管理
  ├─ SummarizationMiddleware  ← 上下文摘要压缩
  ├─ MemoryMiddleware         ← 长期记忆读写
  ├─ HumanInTheLoopMiddleware ← 人工审批中断
  ├─ SubAgentMiddleware       ← 子代理调度（task 工具封装）
  ├─ PatchToolCallsMiddleware ← 工具调用修补
  └─ FileSystemMiddleware     ← 虚拟文件系统
  │
  ▼
模型推理
```

这是一条**隐式且不可见的编排管道**——Agent 本身不知道中间件的存在，但中间件修改了 Agent 的运行时行为。`QueryService` 通过 `_INTERNAL_CHAIN_NAMES` 和 `_INTERNAL_TOOL_NAMES` 过滤这些内部事件，向用户隐藏框架细节。

---

## 总结

本项目不仅仅是"一个 Agent 调用几个工具"——它是一个**精心设计的 Agent 运行时框架**，具有：

| 维度 | 实现方式 |
|------|---------|
| **装配式构造** | 工厂函数显式组装 LLM、工具、Sub-Agent、技能、中间件 |
| **作用域隔离** | 每个工具精确分配到特定执行上下文，无全局工具池 |
| **角色专业化** | 每个 Sub-Agent 拥有独立 System Prompt 和专用工具集 |
| **严格约束** | System Prompt 作为可执行程序，禁止模式表控制状态转换 |
| **纵深防御** | execute_sql 四层安全检查，每层独立防线 |
| **声明式策略** | Skills 系统将行为规范外部化为可插拔模块 |
| **计算分层** | Pro/Flash 双模型按任务复杂度分配 |
| **中间件管道** | 8 个中间件在生命周期钩子点透明修改运行时行为 |

这些正是 **Harness Engineering** 的核心内涵——构建一个驾驭 Agent 的框架，而非仅仅创建 Agent。
