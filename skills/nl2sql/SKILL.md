# NL2SQL 检索与生成技能

当用户提出数据查询问题时，此技能指导 Agent 完成从意图理解、检索策略选择、字段/指标过滤到 SQL 生成的全流程。Agent 应在每次接收用户请求后按顺序参考以下章节。

---

## 1. 检索引擎选择 —— Qdrant vs Elasticsearch 决策树

Agent 在发起检索前 MUST 根据用户问题的内容特征选择正确的检索引擎：

```
用户问题分析
    │
    ├── 问题包含具体实体名称？
    │   ├── 地名（华东/北京/浦东）→ search_values(ES) 全文匹配
    │   ├── 产品名/品牌名          → search_values(ES) 全文匹配
    │   ├── 客户名/公司名          → search_values(ES) 全文匹配
    │   └── 状态/类型枚举值        → search_values(ES) 全文匹配
    │
    ├── 问题包含业务指标概念？
    │   ├── GMV/订单量/转化率       → search_metrics(Qdrant) 语义检索
    │   ├── 客单价/复购率/留存率    → search_metrics(Qdrant) 语义检索
    │   └── 自定义度量（"效果"、"增长"）→ search_metrics(Qdrant) 语义检索
    │
    └── 问题描述模糊/泛化？
        ├── "哪些数据跟销售有关"     → search_columns(Qdrant) 语义检索
        ├── "订单相关的所有信息"      → search_columns(Qdrant) 语义检索
        └── 不确定 → 先 search_columns，再按需补充 search_values

⚠️ 规则：ES 用于精确文本匹配，Qdrant 用于语义相似度匹配。
```

### 1.1 检索优先级矩阵

| 问题特征 | 首选引擎 | 次选引擎 | 触发条件 |
|----------|----------|----------|----------|
| "华东地区" + "GMV" | ES → 取值 | Qdrant → 指标 | 实体 + 指标都出现 |
| "订单量最高的产品" | Qdrant → 字段 | Qdrant → 指标 | 无具体实体名 |
| "上月转化率多少" | Qdrant → 指标 | Qdrant → 字段 | 指标为主 |
| "北京客户的订单" | ES → 取值 | Qdrant → 字段 | 实体名为主 |
| "帮我看看数据" | Qdrant → 字段 | Qdrant → 指标 | 完全模糊 |

### 1.2 检索轮数控制

> ⚠️ **与 System Prompt 冲突项已作废。** 以下规则仅供参考，实际执行以 System Prompt 的「1 次上限」规则为准：Agent 对每个工具/Sub-Agent 仅调用 1 次，不支持多轮检索。

<details>
<summary>原始规则（已作废）</summary>

| 问题复杂度 | 字段检索轮数 | 指标检索轮数 | 取值检索轮数 |
|------------|:----------:|:----------:|:----------:|
| 简单（单实体/单指标） | 1-2 | 1-2 | 1 |
| 中等（多实体/多指标） | 2-3 | 2-3 | 2-3 |
| 复杂（多表JOIN/时间段） | 3-4 | 3-4 | 3-4 |

</details>

---

## 2. 字段过滤原则

检索完成后，Agent MUST 执行字段过滤以裁剪出最小可用字段集。

### 2.1 过滤决策流程

```
全部召回字段
    │
    ├── 步骤 1：去重
    │   同一字段名多次出现 → 保留最高分的记录
    │
    ├── 步骤 2：按表分组
    │   将字段按所属表归类，标记每个表的角色（事实表/维度表）
    │
    ├── 步骤 3：表级裁剪
    │   对每个表问："回答用户问题需要这个表吗？"
    │   ├── 不需要 → 丢弃该表所有字段
    │   └── 需要 → 进入步骤 4
    │
    ├── 步骤 4：字段级裁剪
    │   对保留表中的每个字段问：
    │   ├── SELECT 子句需要它吗？（聚合/展示）
    │   ├── WHERE 子句需要它吗？（过滤）
    │   ├── GROUP BY 需要它吗？（分组）
    │   ├── JOIN 条件需要它吗？（关联）
    │   └── 都不需要 → 丢弃
    │
    └── 步骤 5：输出最小字段集
       仅保留必需字段，最多 12 个
```

### 2.2 表裁剪判定标准

| 表类型 | 保留条件 | 丢弃条件 |
|--------|----------|----------|
| 事实表 | 查询涉及任何度量值 | 纯维度查询（"有哪些地区？"） |
| 维度表（地区） | WHERE/GROUP BY 中包含地区 | 查询只关心时间维度 |
| 维度表（产品） | 查询涉及产品分类/排名 | 查询不区分产品维度 |
| 维度表（客户） | 查询涉及客户属性 | 查询不区分客户维度 |
| 维度表（日期） | 查询涉及时间过滤 | 查询不限定时间范围 |

### 2.3 当前表关系（硬编码，Agent 必须知晓）

事实表 `fact_order` 通过外键关联以下维度表：

| 外键（fact_order） | 目标表 | 目标主键 |
|---------------------|--------|----------|
| `region_id` | `dim_region` | `id` |
| `customer_id` | `dim_customer` | `id` |
| `product_id` | `dim_product` | `id` |
| `date_id` | `dim_date` | `id` |

---

## 3. 指标选择规则

### 3.1 指标匹配优先级

当用户问题中提到度量概念时，Agent 按以下优先级匹配指标：

| 优先级 | 匹配方式 | 示例 |
|:------:|----------|------|
| 1 | **精确匹配**：用户用了指标的标准名称 | "GMV" → `GMV` 指标 |
| 2 | **别名匹配**：用户用了指标的别名 | "成交总额" → `GMV` 指标 |
| 3 | **语义匹配**：用户用了近义描述 | "销售额" → `GMV` 指标 |
| 4 | **计算推导**：用户问了需要组合指标的概念 | "客单价" → `GMV/订单量` → 两个指标 |

### 3.2 当前已知指标（从 meta_config.yaml 提取）

| 指标名 | 别名 | 关联字段 | 计算方式 |
|--------|------|----------|----------|
| GMV | 成交总额、总销售额、GMV | fact_order.order_amount | SUM(order_amount) |
| AOV | 客单价、平均订单金额 | fact_order.order_amount, fact_order.order_quantity | SUM(order_amount)/COUNT(DISTINCT order_id) |

### 3.3 指标冲突处理

当两个指标可能冲突时（用户问题模糊），Agent 应：
1. 选择更具体的指标（而非更泛化的）
2. 如果无法确定 → 在 SQL 生成后向用户说明假设的指标，请求确认

---

## 4. SQL 生成规范

### 4.1 关键字与字符安全

- MySQL 保留字作为字段名 → 反引号包裹（`order`、`group`、`key`、`status`、`rank`）
- **零宽字符绝对禁止**：零宽空格（U+200B）、零宽连接符（U+200C）、零宽非连接符（U+200D）等不可见 Unicode 字符不得出现在 SQL 中
- 字符串值使用单引号 `'`，不使用双引号 `"`
- 所有 SQL 关键字使用大写（SELECT、FROM、WHERE、JOIN、GROUP BY、ORDER BY、LIMIT）

### 4.2 JOIN 风格

- ✅ 始终使用显式 `INNER JOIN ... ON ...` 语法
- ❌ 禁止隐式逗号连接：`FROM a, b WHERE a.id = b.id`
- ❌ 禁止 NATURAL JOIN 和 USING 语法

### 4.3 聚合与排序

- 聚合函数：`SUM`、`COUNT`、`AVG`、`MAX`、`MIN`
- 去重计数：`COUNT(DISTINCT column)`
- 排序：`ORDER BY column [ASC|DESC]`
- 限制行数：`LIMIT n`

### 4.4 时间过滤

`fact_order.date_id` 是 `yyyyMMdd` 格式的整数（如 `20250101`），同时是关联 `dim_date` 的外键。

**核心原则：能用 `date_id` 直查就不 JOIN `dim_date`，减少不必要的 JOIN 开销。**

```sql
-- ✅ 日期范围过滤：直接用 date_id（无需 JOIN dim_date）
WHERE fo.date_id BETWEEN 20250101 AND 20250331        -- 1月到3月
WHERE fo.date_id BETWEEN 20250101 AND 20250131        -- 仅1月
WHERE fo.date_id BETWEEN 20250101 AND 20251231        -- 全年
WHERE fo.date_id >= 20250601                          -- 6月1日起

-- ✅ 年月维度展示/分组：用整数算术提取（无需 JOIN dim_date）
FLOOR(fo.date_id / 10000)        AS 年份     -- → 2025
FLOOR(fo.date_id / 100) % 100    AS 月份     -- → 1 ~ 12
FLOOR(fo.date_id / 100)          AS 年月     -- → 202501

-- ⚠️ 只在需要季度/星期等衍生维度时，才 JOIN dim_date
JOIN dim_date dd ON fo.date_id = dd.date_id   -- 获取 dd.quarter（"Q1"/"Q2"/"Q3"/"Q4"）、dd.day_of_week 等

-- 特别说明：quarter 是字符串类型，无法用整数算术从 date_id 提取，必须 JOIN dim_date
```

**禁止写法**（浪费 JOIN）：
```sql
-- ❌ 仅为日期过滤就 JOIN dim_date
JOIN dim_date dd ON fo.date_id = dd.date_id
WHERE dd.year = 2025 AND dd.month BETWEEN 1 AND 3
```

### 4.5 别名规范

- 聚合字段：`AS '中文别名'`（如 `SUM(amount) AS '总GMV'`）
- 表名：简短别名（`fact_order AS f`、`dim_region AS r`）
- 字段别名不可与表名冲突

### 4.6 窗口函数

#### 基础语法

```sql
-- 排名
RANK() OVER (ORDER BY SUM(amount) DESC) AS ranking
ROW_NUMBER() OVER (PARTITION BY region_id ORDER BY amount DESC)

-- 趋势
LAG(amount, 1) OVER (ORDER BY order_date) AS prev_amount
```

#### 分组 Top N 查询 —— 粒度决策树

当用户要求"各 X 的 Top N"且同时要求展示时间维度时，**PARTITION BY 的粒度决定了结果的语义**：

```
「各地区销量前三的商品，要地区、时间、商品名、销量和总金额」
                                    │
                    ┌───────────────┴───────────────┐
                    │                               │
         "各"修饰的是"地区"                 时间是展示字段，不是分组条件
                    │                               │
        PARTITION BY 只应包含地区          禁止把时间加入 PARTITION BY
                    │                               │
                    └───────────────┬───────────────┘
                                    │
                    正确：先按地区聚合全时段排名 → JOIN 时间明细
                    错误：PARTITION BY (地区, 时间) → 每月独立排名
```

**两条核心规则**：

| 规则 | 说明 |
|------|------|
| **"各"修饰谁，就只按谁分区** | "各地区"→ PARTITION BY region；"各地区各月"→ PARTITION BY (region, month) |
| **时间仅作展示时不入分区** | 用户要"时间"字段但没说"每月前N"，时间就只放在 SELECT/GROUP BY，不进 PARTITION BY |

**模式 A：逐时段分组（PARTITION BY 含时间）**

```sql
-- "各地区每月的销量前 3" → PARTITION BY (地区, 月份)
ROW_NUMBER() OVER (
    PARTITION BY dr.region_name, dd.month
    ORDER BY SUM(fo.order_quantity) DESC
) AS rn
```

**模式 B：全时段分组 + 时间下钻（PARTITION BY 不含时间）**

```sql
-- "各地区销量前三，含月度明细" → 两步走
-- 步骤 1：CTE 按地区聚合全时段排名
WITH top_n AS (
    SELECT dr.region_name, dp.product_name,
           SUM(fo.order_quantity) AS total_qty,
           ROW_NUMBER() OVER (
               PARTITION BY dr.region_name
               ORDER BY SUM(fo.order_quantity) DESC
           ) AS rn
    FROM fact_order fo
    JOIN dim_region dr ON fo.region_id = dr.region_id
    JOIN dim_product dp ON fo.product_id = dp.product_id
    JOIN dim_date dd ON fo.date_id = dd.date_id
    WHERE dd.year = 2025 AND dd.month BETWEEN 1 AND 3
    GROUP BY dr.region_name, dp.product_name
)
-- 步骤 2：JOIN 回月度明细
SELECT dr.region_name, dd.month, dp.product_name,
       SUM(fo.order_quantity) AS 销量,
       SUM(fo.order_amount) AS 总金额
FROM fact_order fo
JOIN dim_region dr ON fo.region_id = dr.region_id
JOIN dim_product dp ON fo.product_id = dp.product_id
JOIN dim_date dd ON fo.date_id = dd.date_id
JOIN top_n tn ON dr.region_name = tn.region_name AND dp.product_name = tn.product_name
WHERE dd.year = 2025 AND dd.month BETWEEN 1 AND 3 AND tn.rn <= 3
GROUP BY dr.region_name, dd.month, dp.product_name, tn.rn
ORDER BY dr.region_name, dd.month, tn.rn
```

### 4.7 附属脚本规则

SQL 生成的硬性程序化规则定义在 `scripts/sql_rules.py` 中，可作为生成 SQL 时的自检参考。`execute_sql` 执行前会在内部做 EXPLAIN 校验。

### 4.8 查询维度回显

**核心原则："统计什么就输出什么。"** 用户用 WHERE 限定的每个查询维度（地区、时间、产品分类、客户分类等），必须在 SELECT 中作为输出列出现，让用户能从结果中直接确认数据的归属。

| 用户限定了... | SELECT 必须包含... | GROUP BY 必须包含... |
|---------------|-------------------|---------------------|
| 地区/区域/大区 | `dr.region_name AS 地区` | `dr.region_name` |
| 省份 | `dr.province AS 省份` | `dr.province` |
| 时间范围 | 对应的时间维度列（从数据提取，格式化为可读字符串） | 相同的时间表达式 |
| 产品/商品分类 | `dp.product_name AS 商品` | 相同字段 |
| 客户分类 | `dc.customer_name AS 客户` | 相同字段 |

示例：
```
用户："统计华北地区的2025年1月销售的商品，销量，和销售金额"

✅ 正确：地区 | 月份 | 商品 | 销量 | 销售金额
❌ 错误：商品 | 销量 | 销售金额  （缺少地区和时间维度）
```

例外：全局汇总查询（无维度过滤时）无需回显维度，只需输出聚合值。

---

## 5. 检索结果存储约定

> ⚠️ **文件写入为可选行为，非强制。** sql-generator 通过主 Agent 的 task 描述直接接收完整上下文，不依赖文件系统读取。

<details>
<summary>原始约定（已作废）</summary>

| 文件路径 | 内容 | 写入者 | 格式 |
|----------|------|--------|------|
| `/retrieved_columns.md` | 字段召回精炼摘要 | column-recaller Sub-Agent | Markdown 表格 |
| `/retrieved_metrics.md` | 指标召回精炼摘要 | metric-recaller Sub-Agent | Markdown 表格 |
| `/retrieved_values.md` | 取值召回精炼摘要 | 主 Agent（search_values 工具） | Markdown 表格 |
| `/retrieved_info.md` | 三路合并 + 过滤结果 | 主 Agent | Markdown 文档 |
| `/generated_sql.sql` | 最终生成的 SQL | 主 Agent | 纯 SQL 文本 |

</details>

---

## 6. 完整工作流检查清单

Agent 在响应每次查询时，内部应确保以下步骤完成：

- [ ] 用户意图分析：提取实体、度量、维度、时间范围
- [ ] 关键词提取：调用 `extract_keywords`（Tool）
- [ ] 三路并行检索：调用 `column-recaller` + `metric-recaller` (Sub-Agent，各 1 次) + `search_values`（主 Agent 直接工具，1 次）
- [ ] 字段过滤：裁剪最小表集和最小字段集
- [ ] 指标确认：匹配或推导业务指标
- [ ] 表结构获取：调用 `get_table_schema` 一次，并把结果传给 `sql-generator`
- [ ] 环境信息获取：调用 `get_db_context`（注入日期等）
- [ ] SQL 生成：调用 `sql-generator` Sub-Agent（直接生成 SQL，不调用任何工具）
- [ ] SQL 执行：调用 `execute_sql`（内部先做 EXPLAIN 校验，再执行，需用户审批）
- [ ] 结果呈现：格式化返回给用户
