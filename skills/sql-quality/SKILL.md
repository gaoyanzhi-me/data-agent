# SQL 质量保障技能

当 SQL 执行出错时，指导 Agent 进行诊断、修复和用户沟通。`execute_sql` 工具内部会先执行 EXPLAIN 校验，此技能在 `execute_sql` 返回错误时被激活，驱动修复循环。

---

## 1. 校验失败诊断流程

### 1.1 完整诊断三步法

```
execute_sql(sql) 内部 EXPLAIN 校验
    │
    ├── 通过 → 执行 SQL 并返回结果
    │
    └── 失败 → 步骤 1: 错误分类
                │
                ▼
              步骤 2: 根因定位 + 修复
                │
                ▼
              步骤 3: 重新执行（最多 3 次）
                │
                ├── 通过 → 返回结果
                └── 3 次均失败 → §3 人工介入
```

### 1.2 错误分类速查表

| 错误类型 | MySQL 典型错误消息关键词 | 优先级 | 修复方向 |
|----------|--------------------------|:------:|----------|
| **语法错误** | `You have an error in your SQL syntax` | 🔴 | 检查关键字拼写、括号配对、逗号位置、引号配对 |
| **表不存在** | `Table '...' doesn't exist` | 🔴 | 用 `get_table_schema` 确认正确表名 |
| **字段不存在** | `Unknown column '...' in '...'` | 🔴 | 用 `get_table_schema` 确认字段名，检查别名 |
| **字段歧义** | `Column '...' in field list is ambiguous` | 🟡 | 添加表前缀（如 `f.order_date`），检查所有 ON/USING 子句 |
| **不可见字符** | 非打印字符导致的奇怪错误 | 🔴 | 严格禁止零宽字符：零宽空格(U+200B)、零宽连接符(U+200C)、零宽非连接符(U+200D)、BOM(U+FEFF) |
| **类型不匹配** | `Truncated incorrect DOUBLE value` | 🟡 | 检查 JOIN 条件两侧字段类型是否一致，必要时 CAST/CONVERT |
| **字符集冲突** | `Illegal mix of collations` | 🟡 | 检查表字符集一致性，用 `CONVERT(expr USING utf8mb4)` 统一 |
| **除零错误** | `Division by 0` | 🟡 | 添加 NULLIF 保护：`SUM(amount)/NULLIF(COUNT(*), 0)` |
| **子查询多行** | `Subquery returns more than 1 row` | 🟡 | 子查询加 LIMIT 1 或改用 IN/EXISTS/JOIN |
| **权限不足** | `Access denied` / `command denied` | 🔴 | 向用户报告权限受限的表/操作 |

---

## 2. SQL 错误模式库（真实错误 → 修复映射）

以下为常见真实场景及修复对照，Agent 遇到相似错误时直接参考。

### 模式 1：字段名是 MySQL 保留字

```
❌ 错误 SQL：
SELECT order, status FROM fact_order

❌ MySQL 错误：
ERROR 1064 (42000): You have an error in your SQL syntax near 'order, status'

✅ 修复：
SELECT `order`, `status` FROM fact_order
```

### 模式 2：多表 JOIN 时字段歧义

```
❌ 错误 SQL：
SELECT id, name, amount FROM fact_order f JOIN dim_region d ON region_id = d.id

❌ MySQL 错误：
ERROR 1052 (23000): Column 'id' in field list is ambiguous

✅ 修复：
SELECT f.id, d.name, f.amount FROM fact_order f JOIN dim_region d ON f.region_id = d.id
```

### 模式 3：零宽字符导致的语法错误

```
❌ 错误 SQL：
SELECT * FROM fact_order WHERE region_id = 1[零宽空格]

❌ MySQL 错误：
ERROR 1064 (42000): 末尾有不可见字符，报错位置不准确

✅ 修复：
SELECT * FROM fact_order WHERE region_id = 1
（用 sql_rules.sanitize_sql() 自动移除）
```

### 模式 4：隐式逗号连接

```
❌ 错误 SQL：
SELECT d.name, SUM(f.amount) FROM fact_order f, dim_region d WHERE f.region_id = d.id

❌ 问题：
不是语法错误，但可读性差、容易漏 JOIN 条件、MySQL 8.0+ 某些场景下优化器行为不同

✅ 修复：
SELECT d.name, SUM(f.amount)
FROM fact_order f
INNER JOIN dim_region d ON f.region_id = d.id
```

### 模式 5：LEFT JOIN 后用 WHERE 过滤右表 → 变成 INNER JOIN

```
❌ 错误 SQL：
SELECT d.name, COUNT(f.id)
FROM dim_region d
LEFT JOIN fact_order f ON d.id = f.region_id
WHERE f.order_date >= '2026-01-01'

❌ 问题：
WHERE 对右表的过滤会让 LEFT JOIN 退化为 INNER JOIN（NULL 行被过滤掉）

✅ 修复：
SELECT d.name, COUNT(f.id)
FROM dim_region d
LEFT JOIN fact_order f ON d.id = f.region_id AND f.order_date >= '2026-01-01'
（将右表过滤条件移到 ON 子句中）
```

### 模式 6：GROUP BY 与 SELECT 列不一致

```
❌ 错误 SQL：
SELECT region_id, product_id, SUM(amount)
FROM fact_order
GROUP BY region_id

❌ MySQL 错误：
ERROR 1055 (42000): Expression #2 of SELECT list is not in GROUP BY clause

✅ 修复：
SELECT region_id, product_id, SUM(amount)
FROM fact_order
GROUP BY region_id, product_id
```

---

## 3. 重试策略与人机协作

### 3.1 三级重试协议

| 重试次数 | 策略 | 行为 |
|:------:|------|------|
| **第 1 次** | 直接修正 | 根据错误分类表中的修复方向直接修正 SQL，不改动查询逻辑。不需要重新调用 get_table_schema |
| **第 2 次** | 完全重写 | 基于已有的表结构信息完全重写 SQL（不重新获取 schema） |
| **第 3 次** | 降级兜底 | 用最简单的 SQL 形式重写（去掉子查询、窗口函数），确保语法正确 |

### 3.2 重试失败后的人机协作

如果 3 次重试后 `execute_sql` 仍失败（含内部 EXPLAIN 校验失败）：

```
Agent 必须执行以下动作：
1. 停止重试循环
2. 向用户输出结构化诊断报告：
   - 原始自然语言问题
   - 当前 SQL（完整文本）
   - 最后一条 MySQL 错误信息
   - 已知尝试的修复方向和结果
   - 请求用户提供更明确的数据意图或字段名
3. 等待用户响应后再继续
```

### 3.3 无 EXPLAIN 权限的兜底策略

某些 MySQL 环境下 `EXPLAIN` 可能被禁用或无权限：

```
检测到 EXPLAIN 失败：
├── 如果错误是 "Access denied" → 跳过 EXPLAIN 校验
│   直接进入安全检查 → execute_sql
│   向用户说明："此环境不支持 EXPLAIN 校验，SQL 将直接执行"
│
└── 如果错误是其他原因 → 按标准重试策略处理
```

---

## 4. SQL 安全检查清单

在调用 `execute_sql` 前，Agent 必须逐项确认以下清单：

### 4.1 结构安全

- [ ] 语句以 `SELECT` / `WITH` / `EXPLAIN` / `SHOW` / `DESCRIBE` 开头
- [ ] 不包含 `INSERT`、`UPDATE`、`DELETE`、`ALTER`、`DROP`、`TRUNCATE`、`CREATE`
- [ ] 未使用 `INTO OUTFILE` / `INTO DUMPFILE` 文件写入语法
- [ ] 未使用 `LOAD_FILE()` / `LOAD DATA` 文件读取函数

### 4.2 注入防护

- [ ] 不包含多语句（分号后无有效 SQL 内容）
- [ ] 注释中不包含危险 DDL/DML 关键字
- [ ] 字符串内部分号不计入多语句检测

### 4.3 执行安全

- [ ] 已通过 `execute_sql` 内部 EXPLAIN 校验（或确认无 EXPLAIN 权限）
- [ ] LIMIT 值合理（无 `LIMIT 999999999` 式的大量提取）
- [ ] 不包含 `BENCHMARK()` / `SLEEP()` 等执行时间控制函数

### 4.4 程序化校验

安全检查的后端实现在 `skills/nl2sql/scripts/sql_rules.py` 中。Agent 的 `execute_sql` 工具会在执行前内部调用 `validate_sql_rules()` 做前置检测。

---

## 5. 常见陷阱速查

### 5.1 不可见字符（🔴 零容忍）

| 字符 | Unicode | 中文名 | 来源 |
|------|---------|--------|------|
| `​` | U+200B | 零宽空格 | 富文本编辑器复制 |
| `‌` | U+200C | 零宽非连接符 | Word/网页复制 |
| `‍` | U+200D | 零宽连接符 | Emoji 序列 |
| `﻿` | U+FEFF | BOM | UTF-8 文件头 |
| ` ` | U+00A0 | 不换行空格 | HTML `&nbsp;` |

**解决方案**：Agent 生成 SQL 时禁止使用上述字符，`execute_sql` 工具内部会自动调用 `sanitize_sql()` 清理。

### 5.2 关键字冲突

需要反引号包裹的常见字段名：`order`、`group`、`key`、`status`、`rank`、`index`、`desc`、`range`、`level`、`type`、`name`、`value`。

### 5.3 日期格式

- 日期字面量：`'2026-06-29'`
- 时间戳字面量：`'2026-06-29 08:30:00'`
- 日期函数：`CURDATE()`、`NOW()`、`DATE_SUB(NOW(), INTERVAL 1 MONTH)`

### 5.4 NULL 处理

- 聚合函数自动跳过 NULL：`SUM`/`COUNT`/`AVG` 安全
- 比较运算 NULL 短路：`column = NULL` 永远为假，应用 `IS NULL` / `IS NOT NULL`
- COALESCE 提供默认值：`COALESCE(amount, 0)`
- 除法保护：`SUM(amount) / NULLIF(COUNT(*), 0)`
