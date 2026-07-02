# SQL 生成方案对比：DeepAgents LLM 直生成 vs Plan+Build 计划拼装

> 代码位置：
> - 当前方案（生产）：`app/deep_agent/` — DeepAgents 多 Agent 架构，LLM 直接生成完整 SQL
> - 备用方案（实验）：`test/plan/` — 两阶段架构，LLM 只生成 JSON 计划，Python 代码拼装 SQL

---

## 零、关键架构关系：Plan+Build 不是独立管线，而是 SQL 生成节点的替代实现

**两种方案共享完全相同的上游阶段**（关键词提取 → 向量/ES 召回 → 表/字段/指标过滤），区别仅在于「过滤后的元数据 → 可执行 SQL」这一步的实现方式。

```
                    ┌─────────── 共享阶段（两方案相同）───────────┐
                    │                                              │
  用户问题 → 关键词提取 → 向量+ES召回 → 表/字段过滤 → 指标过滤    │
                    │                              │              │
                    └──────────────────────────────┼──────────────┘
                                                   │
                          filtered table_infos + metric_infos
                                                   │
                    ┌──────────────┼──────────────┐
                    │              │              │
                    ▼                             ▼
          ┌─── Plan+Build ───┐          ┌── DeepAgents ──┐
          │ plan_sql (LLM→JSON)│         │ sql-generator    │
          │ build_sql (code→SQL)│         │ (LLM→SQL 直接)  │
          └────────┬──────────┘          └────────┬────────┘
                   │                              │
                   └──────────┬───────────────────┘
                              ▼
                    execute_sql_tool（共享）
                      ├─ EXPLAIN 校验
                      ├─ 失败 → LLM 修复 → 再校验
                      ├─ COUNT(*)
                      └─ LIMIT 20 → 返回结果
```

- **Plan+Build** 的 `plan_sql.py` 读取 `state["table_infos"]` 和 `state["metric_infos"]` — 这就是过滤阶段的输出
- **DeepAgents** 的 `sql-generator` Sub-Agent 接收的也是 `column-recaller` + `metric-recaller` 过滤后的结果
- 两者是**同一位置的两种实现**，不是两条独立管线

---

## 一、Plan+Build 方案概述

### 核心思想

**把 SQL 生成分成两步：LLM 负责逻辑规划，代码负责语法拼装。**

LLM 不再需要写 SQL 语句，只输出一个结构化 JSON 对象，描述「查哪些表、怎么 JOIN、按什么维度分组、用什么聚合、有什么过滤条件、是否需要窗口函数」。然后 Python 代码根据这个 JSON 确定性地拼装出 SQL 字符串。

### 两阶段流程

```
用户问题 + 表/指标/时间信息
        │
        ▼
  ┌─────────────────┐
  │  plan_sql 节点   │  ← LLM 调用（唯一一次）
  │  输出 JSON 计划  │
  └────────┬────────┘
           │
           ▼
  ┌─────────────────┐
  │  build_sql 节点  │  ← 纯 Python 代码，零 LLM
  │  拼装 SQL 字符串 │
  └────────┬────────┘
           │
           ▼
       execute_sql
```

### plan_sql 节点（`test/plan/plan_sql.py`）

调用 `llm_client.chat_json()`，让 LLM 输出如下 JSON 结构：

```json
{
  "tables": {"f": "fact_order", "r": "dim_region"},
  "joins": [{"left": "f.region_id", "right": "r.region_id"}],
  "dimensions": ["r.region_name AS 地区"],
  "measures": [{"expr": "SUM(f.order_amount)", "alias": "销售总额"}],
  "filters": ["r.region_name = '华北'"],
  "window": {
    "fn": "ROW_NUMBER",
    "partition": ["r.region_name"],
    "order": [{"expr": "SUM(f.order_quantity)", "dir": "DESC"}],
    "alias": "rn"
  }
}
```

Prompt 仅 55 行，核心规则 4 条：
1. 列名只能从给定表信息中选，禁止编造
2. dimensions 放展示列，_id 列只出现在 joins/filters
3. filters 用户明确说了才填，禁止自己编阈值
4. window.partition 用展示列，不用 _id 列

### build_sql 节点（`test/plan/build_sql.py`）

127 行 Python 代码，纯字符串拼装：

1. **自动修正**：`_fix_dimension()` 把 `_id` 列自动替换为 `_name` 列（如 `product_id` → `product_name`）
2. **SELECT 拼装**：dimensions + measures 的 `expr AS alias`
3. **FROM/JOIN 拼装**：`_build_from()` 按 tables 字典和 joins 列表生成
4. **WHERE 拼装**：filters 列表用 `AND` 连接
5. **GROUP BY 拼装**：从 dimensions 提取列引用
6. **窗口函数支持**：如果有 `window` 字段，生成 CTE + `ROW_NUMBER() OVER (...)` + 外层 `WHERE rn <= 3`

---

## 二、当前 DeepAgents 方案概述

### 架构

基于 `deepagents` 框架，主 Agent (DeepSeek-Pro) + 3 个 Sub-Agent (DeepSeek-Flash) + 5 个 Tool：

```
用户问题
  → extract_keywords (LLM #1, Pro)
  → 并行: column-recaller (LLM #2, Flash) + metric-recaller (LLM #3, Flash) + search_values (ES)
  → get_table_schema (代码, 无 LLM)
  → sql-generator Sub-Agent (LLM #4, Flash) ← 直接输出完整 SQL 语句
  → execute_sql_tool（EXPLAIN 校验, 失败则 LLM #5 修复）← 两方案共享
```

### SQL 生成 Prompt

`SQL_GENERATOR_PROMPT` 约 390 行，包含：
- 基本规则（SELECT only、JOIN 写法、GROUP BY）
- 维度粒度约束（region_name vs province 不可混用）
- 时间/日期处理规则（date_id 整数算术 vs JOIN dim_date 决策树）
- 分组 Top N 窗口函数模式（逐时段 vs 全时段两种模式）
- ONLY_FULL_GROUP_BY 合规规则
- 生成前自检清单（9 项）

---

## 三、核心对比

| 维度 | DeepAgents LLM 直生成 | Plan+Build 计划拼装 |
|------|----------------------|-------------------|
| **LLM 调用次数** | 4-5 次（关键词+2召回+生成+可能修复） | 1 次（仅 plan_sql） |
| **SQL 生成者** | LLM 直接写完整 SQL 文本 | LLM 写 JSON → Python 代码拼 SQL |
| **Prompt 复杂度** | ~390 行，含窗口函数/GROUP BY/日期处理等大量规则 | ~55 行，只描述 JSON 字段含义和 4 条死线 |
| **SQL 语法错误** | 可能发生（LLM 可能写错语法），触发 execute_sql_tool 内 EXPLAIN 校验 + LLM 修复 | 几乎不可能（代码拼装保证语法正确），但仍经过 EXPLAIN 校验（极少触发修复） |
| **列名幻觉风险** | 较高 — LLM 可能编造不存在的列名 | 较低 — LLM 从给定列中选，代码原样使用 |
| **灵活性** | 任意 SQL 模式：CTE 链、子查询、UNION、CASE WHEN、多级窗口等 | 限定模式：SELECT + JOIN + GROUP BY + WHERE + 简单窗口函数 TopN |
| **EXPLAIN 校验** | ✅ execute_sql_tool 内建（共享） | ✅ 同一个 execute_sql_tool（共享） |
| **查询模式覆盖** | 理论上无限 | tables/joins/dimensions/measures/filters/window 六种构件的组合 |
| **可维护性** | 改 Prompt 文字（容易引入回归） | 改 Python 代码（可测试、可 debug） |
| **响应速度** | 慢（多轮 LLM 往返，~10-30 秒） | 快（1 次 LLM + 毫秒级代码拼装，~3-8 秒） |
| **成本** | 高（Pro 模型多轮 + Flash 多轮） | 低（1 次 LLM 调用） |
| **可调试性** | 黑盒（LLM 输出难以断点调试） | 白盒（JSON 计划可审查，SQL 拼装可断点） |
| **新查询模式扩展** | 无需改代码（LLM 自适应） | 需改 build_sql.py 增加拼装逻辑 |

---

## 四、Plan+Build 的局限性

build_sql.py 当前只支持两种 SQL 结构：

### 结构 A：普通聚合查询
```sql
SELECT dimensions, measures
FROM ... JOIN ...
WHERE filters
GROUP BY dimensions
```

### 结构 B：窗口函数 Top N
```sql
WITH ranked AS (
    SELECT dimensions, measures,
           ROW_NUMBER() OVER (PARTITION BY ... ORDER BY ...) AS rn
    FROM ... JOIN ...
    WHERE filters
    GROUP BY ...
)
SELECT ... FROM ranked WHERE rn <= 3
```

### 无法处理的场景

| 场景 | 原因 |
|------|------|
| 多级 CTE 链（WITH a AS ..., b AS ...） | build_sql 只支持单层 CTE |
| 子查询（WHERE col IN (SELECT ...)） | JSON 计划没有子查询字段 |
| CASE WHEN 条件表达式 | measures.expr 只支持简单聚合表达式 |
| UNION / UNION ALL | JSON 结构无法表达 |
| HAVING 子句 | 计划中没有 having 字段 |
| 多窗口函数共存 | window 字段只支持单个窗口 |
| 自连接（同表两次别名） | tables 字典的 key 是唯一别名，但代码未阻止 |
| 复杂日期处理（FLOOR(date_id/100) 等） | dimensions/measures 需要写原始表达式，LLM 可能不会用整数算术 |

---

## 五、适用场景建议

### Plan+Build 适合

- **查询模式固定**的业务系统（如 BI 看板，查询类型可枚举）
- **对响应速度敏感**的场景（减少 LLM 调用 = 减少延迟）
- **对 SQL 正确性要求高**的场景（代码拼装消除语法错误）
- **Schema 稳定且查询模式有限**的数据仓库

### DeepAgents LLM 直生成适合

- **查询模式不可预测**的开放场景（用户可能问任意复杂问题）
- **需要生成复杂 SQL**（多级子查询、CTE 链、UNION 等）
- **Schema 经常变化**（LLM 自适应，不需要改拼装代码）
- **对灵活性要求 > 对速度要求**

### 混合策略（推荐）

两种方案可以共存，按查询复杂度路由：

```
用户问题
  → 简单查询（单表/简单聚合/TopN）→ Plan+Build（快速路径）
  → 复杂查询（多级 CTE/子查询/UNION）→ DeepAgents（灵活路径）
```

可以通过一个轻量级分类器（甚至 LLM 一次快速判断）来决定走哪条路径。

---

## 六、总结

Plan+Build 方案的本质是**用确定性代码替代 LLM 的语法生成能力**，把 LLM 的职责从「写 SQL」降级为「做查询规划」。这是一个经典的**约束换取可靠性**的工程权衡：

- **赢在**：速度、成本、正确性、可调试性
- **输在**：灵活性、扩展性

对于 data_agent 项目当前的 4 张表 + 2 个指标的规模，查询模式相对固定，Plan+Build 方案能覆盖大部分日常查询，且速度优势显著。但随着业务扩展（更多表、更复杂指标、更灵活的查询需求），DeepAgents 方案的灵活性优势会越来越明显。
