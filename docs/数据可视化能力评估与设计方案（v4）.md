# 数据可视化能力评估与设计方案（v4）

> 日期：2026-06-30 | 版本：v4 | 阶段：Brainstorming

---

## 一、需求理解

| # | 需求 | 本质 |
|---|------|------|
| 1 | 查询结果以 JSON 格式输出，前端自行渲染表格 | 解耦：后端只提供结构化数据，不格式化 |
| 2 | 增加结果分析接口，判断能否做柱形图/折线图/饼图 | 智能推荐：自动识别数据可视化潜力 |
| 3 | 根据可图表类型返回对应结构的 JSON 数据 | 数据转换：查询结果 → 前端图表库格式 |

核心用户故事：
> 自然语言查询 → SQL + JSON 结果 → 前端渲染表格 → 分析可图表化 → 返回 ECharts 格式数据 → 前端渲染图表

---

## 二、核心架构决策：数据通道与推理通道分离

### 2.1 当前问题

```
当前链路：
  DwMySQLRepository.execute_sql() → List[dict]（原始JSON数据）
    → 格式化 Markdown 表格（列名转中文、截断、转义）
    → 返回 str → 进入 LLM conversation history
    → LLM 再花 token 生成自然语言摘要
    → SSE {"result": "摘要+Markdown表格"}
```

**问题**：
1. 原始 JSON 数据被 Markdown 格式化"吃掉"了，前端拿不到结构化数据
2. LLM 看到完整数据表 → 浪费 token（它不需要数据，只需要知道"成功/失败"）
3. LLM 再生成自然语言摘要 → 用户要的是 JSON 表格，不是摘要

### 2.2 修正后的架构

**核心原则**：LLM 只管"该不该继续"，不碰数据本身。

```
修正后链路：

  ┌─ 推理通道（给 LLM）─────────────────────────────┐
  │  execute_sql_tool → "✅ 成功，5行" 或 "❌ 失败：..." │
  │  LLM 收到状态 → 成功则终止，失败则重试              │
  └───────────────────────────────────────────────────┘

  ┌─ 数据通道（给前端）─────────────────────────────┐
  │  DwMySQLRepository.execute_sql() → List[dict]     │
  │  → 存入进程级缓存（request_id 为 key）            │
  │  → QueryService 从缓存读取 → SSE result_json      │
  └───────────────────────────────────────────────────┘
```

**为什么 LLM 不需要看到数据**：

| execute_sql_tool 内部步骤 | 是否需要 LLM | 说明 |
|--------------------------|-------------|------|
| 安全校验（sql_rules.py） | ❌ | 规则引擎 |
| EXPLAIN 校验 | ❌ | MySQL 返回 |
| EXPLAIN 失败 → _fix_sql_with_llm() | ✅ | **唯一需要 LLM 的点**，但这是工具内部自主修复 |
| 执行 SQL | ❌ | 数据库操作 |
| 返回结果给 Agent | ❌ | 只需"成功/失败"状态 |

**LLM 在 execute 阶段的唯一介入点**是步骤 3 的 `_fix_sql_with_llm()`——这是工具内部行为，对外不可见。工具执行完毕后，只有两种状态：

- **✅ 成功**：Agent 任务完成，直接终止。LLM 不需要看数据。
- **❌ 失败**：Agent 需要错误信息决定是否重试。LLM 不需要看数据，只需要错误描述。

---

## 三、各需求详细设计

### 3.1 需求 1：JSON 格式查询结果 ✅

**改动**：

`execute_sql_tool`：
```python
@tool
def execute_sql_tool(sql: str) -> str:
    # 安全校验 + EXPLAIN + 内部修复（不变）
    raw_data = dw_repo.execute_sql(sql)  # List[dict]
    
    # 存入进程级缓存，给前端用
    result_cache[get_request_id()] = raw_data
    
    if raw_data is not None:
        return f"✅ 查询成功，返回 {len(raw_data)} 行"
    else:
        return f"❌ 查询失败：{error_detail}"
```

`QueryService._map_event`：
```python
# execute_sql_tool 的 on_tool_end 事件中：
if tool_name == "execute_sql":
    raw_data = result_cache.get(request_id)
    events = [
        {"stage": f"查询执行 ✓，返回 {len(raw_data)} 行"},
        {"result_json": raw_data},  # 新增：前端直接消费
    ]
    result_cache.pop(request_id, None)  # 用完即删
```

**进程级缓存设计**：
- 类型：`dict[str, list[dict]]`，定义在 `query_service.py` 模块级
- Key：`request_id`（已有的 ContextVar）
- 生命周期：请求结束即清除（`pop`）
- 不依赖 LangGraph 长期记忆，不需要 ContextVar 传递，不需要 Redis

**SSE 输出示例**：
```
data: {"stage": "提取业务关键词"}
data: {"stage": "提取业务关键词 ✓，耗时 1.3s"}
data: {"stage": "查询执行 ✓，返回 3 行"}
data: {"result_json": [{"地区":"华东","产品":"产品A","GMV":123456},
                        {"地区":"华东","产品":"产品B","GMV":98765},
                        {"地区":"华东","产品":"产品C","GMV":54321}]}
```

**删除的东西**：
- `execute_sql_tool` 中的 Markdown 格式化逻辑（`format_as_markdown_table` 等）
- 中文列名转换（`get_column_cn_name_map`）——JSON 保留原始列名，前端自行映射
- 50 行截断——JSON 全量输出，多数 BI 查询 10-100 行
- SSE 中的 `{"result": "Markdown文本..."}` 事件——不再需要

**变更量**：修改 `execute_sql.py`（删 Markdown 格式化 ~80 行，加缓存 ~5 行）+ `query_service.py`（改事件映射 ~15 行）

### 3.2 分页设计

前端展示空间有限，必须支持分页。分两层策略：

#### 基础层：客户端分页（当前实施）

- SSE 返回全量 JSON 数据 + 分页元信息
- 前端拿到全量数据后，根据版面自行分页展示

```json
{
  "result_json": [
    {"地区":"华东","产品":"产品A","GMV":123456},
    ...
  ],
  "page_info": {
    "total": 156,
    "page_size": 50
  }
}
```

- `page_info.total` 让前端知道总行数，提前构建分页器
- `page_size` 建议前端每页展示行数（前端可自行调整）
- 前端一次性拿到所有数据，翻页时不需要再请求后端

#### 优化层：服务端分页（后续优化，当前仅设计记录）

> ⚠️ 以下为优化方向的设计记录，当前版本不做代码改动。

**设计概述**：查询结果较大时（>500 行），改为服务端分页——首次只返回第一页，后续翻页由后端执行。

```
流程：
1. Agent 生成 SQL → 安全校验 + EXPLAIN + 执行 → 成功
2. 将正确的 SQL 存入持久化存储：key=task_id, value=SQL
3. 首次响应：返回分页元信息 + 第一页数据（LIMIT page_size OFFSET 0）
4. 前端根据 total/page_size 构建分页器
5. 用户点击第 N 页 → 前端调用分页接口：task_id + page + page_size
6. 分页接口从存储中取出 SQL → 加 LIMIT/OFFSET → 执行 → 返回第 N 页数据
```

**接口设计**：
```
GET /api/query/page?task_id=xxx&page=2&page_size=50
Response: {
  "data": [...],
  "page": 2,
  "page_size": 50,
  "total": 156
}
```

**持久化存储选择**：

| 方案 | 优点 | 缺点 |
|------|------|------|
| **MongoDB**（用户提议） | 文档型存储灵活，TTL 索引自动过期 | 引入新基础设施，增加运维复杂度 |
| **MySQL meta 库**（推荐） | 已有基础设施，无需新增依赖 | 需建新表，但 meta 库本就是元数据用途 |

**推荐用 MySQL meta 库而非 MongoDB**——项目已有 meta MySQL 客户端和配置，新增两张表即可，不引入新基础设施依赖。

> ⚠️ 注意：下方 `task_sql_cache` 表已被 3.3 的 `chat_message` 表替代。
> 分页接口通过 `chat_message` 的 `task_id + sql + sql_hash` 字段获取 SQL，
> 不需要单独的缓存表。以下仅为原始设计参考。

```sql
-- 已废弃，被 chat_message 表替代
CREATE TABLE task_sql_cache (
  task_id VARCHAR(64) PRIMARY KEY,
  sql_text TEXT NOT NULL,
  sql_hash VARCHAR(64) NOT NULL,
  total_rows INT,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  expires_at DATETIME
);
```

**安全措施**：
- 每次分页请求取出 SQL 后，校验 `sql_hash`（SHA256）确保未被篡改
- 分页接口重新执行 `check_non_select_statement()` + `EXPLAIN` 安全校验
- LIMIT/OFFSET 通过参数化拼接，不直接拼接字符串

**数据一致性 caveat**：
- LIMIT/OFFSET 分页在两次请求间，底层数据可能变化 → 行偏移/重复
- BI 分析查询通常基于历史数据，影响极小
- 若需严格一致性，可改用 keyset 分页（WHERE id > last_id），但实现更复杂

**何时从客户端分页切换到服务端分页**：

```
结果行数 ≤ 500 → 客户端分页（全量返回）
结果行数 > 500 → 服务端分页（首次只返回第一页 + total）
```

### 3.3 对话历史存储设计 ✅

使用 MySQL meta 库新建两张表，类似长期记忆的存储方式，当前不启用跨 session 记忆。

#### 表结构

**会话表 `chat_session`**：

```sql
CREATE TABLE chat_session (
  id         VARCHAR(36) PRIMARY KEY,    -- UUID
  session_id VARCHAR(64) NOT NULL UNIQUE, -- 自行生成的会话ID
  title      VARCHAR(500) NOT NULL,       -- 第一次用户的问题（UI侧边栏标题）
  create_time BIGINT NOT NULL             -- 时间戳（秒）
);
```

**对话表 `chat_message`**：

```sql
CREATE TABLE chat_message (
  id          VARCHAR(36) PRIMARY KEY,    -- UUID
  session_id  VARCHAR(64) NOT NULL,       -- 属于哪个会话
  task_id     VARCHAR(64) NOT NULL,       -- 当前任务ID（关联分页接口）
  role        VARCHAR(16) NOT NULL,       -- 'user' 或 'assistant'
  query_text  TEXT,                       -- 用户的自然语言问题（role=user 时）
  sql         TEXT,                       -- 生成的SQL（role=assistant 时）
  sql_hash    VARCHAR(64),                -- SQL的SHA256（防篡改，分页复用时校验）
  error       TEXT,                       -- SQL生成失败的错误信息（role=assistant 时）
  row_count   INT,                        -- 结果行数（role=assistant 时，分页接口用）
  create_time BIGINT NOT NULL,            -- 时间戳（user: 接口调用时间，assistant: 结果保存时间）
  INDEX idx_session (session_id),
  INDEX idx_task (task_id)
);
```

#### 业务规则

1. **一次对话产生 user + assistant 两条记录**，统一在结果产生返回前保存（单事务 INSERT）
2. **一条对话 = 一个用户问题 + 一个助手回答**，保证数据一致性（不会出现只有问题没有回答的孤儿记录）
3. **每个 session 最多 10 条对话 = 20 条 message**，超出时拒绝新对话或自动清理最旧的
4. **当前不启用长期记忆**——每次对话独立，Agent 的 `memory=None` 保持不变

#### 与分页设计的融合

对话表 `chat_message` 的 `sql` + `task_id` 字段**直接替代**了原来设计的 `task_sql_cache` 表。

```
原来：分页接口 → task_sql_cache 表 → 取出 SQL → 执行
现在：分页接口 → chat_message 表 → WHERE task_id=? AND role='assistant' → 取出 sql → 校验 sql_hash → 执行
```

**不需要 `task_sql_cache` 表了**——一张 `chat_message` 表同时服务于对话历史和分页 SQL 缓存。

#### 保存时机（事务流程）

```python
# 在 QueryService 中，SSE 流结束后、返回前端前执行
async def save_conversation(session_id, task_id, user_query, sql, error, row_count):
    async with meta_session.begin():  # 单事务
        # 1. 检查 session 是否存在，不存在则创建
        if not session_exists(session_id):
            insert_chat_session(id=uuid, session_id=session_id, title=user_query, create_time=now)
        
        # 2. 检查对话数量限制
        count = count_messages(session_id)
        if count >= 20:
            # 拒绝或清理最旧的对话
        
        # 3. 同时插入 user + assistant 两条记录
        insert_chat_message(id=uuid1, session_id=session_id, task_id=task_id,
                           role='user', query_text=user_query, create_time=user_time)
        insert_chat_message(id=uuid2, session_id=session_id, task_id=task_id,
                           role='assistant', sql=sql, sql_hash=sha256(sql),
                           error=error, row_count=row_count, create_time=now)
```

#### API 变更

`QuerySchema` 增加 `session_id` 字段：

```python
class QuerySchema(BaseModel):
    query: str
    session_id: Optional[str] = None  # 首次查询可不传，后端自动生成
```

SSE 响应增加 `session_id`：

```json
data: {"session_id": "sess_abc123", "task_id": "task_xyz456"}
```

前端拿到后保存，后续同一会话的查询带上 `session_id`。

#### 评估小结

| 方面 | 评价 |
|------|------|
| 表结构 | ✅ 清晰，session/message 分层合理 |
| 与分页融合 | ✅ `chat_message.sql + task_id` 替代 `task_sql_cache`，少一张表 |
| 数据一致性 | ✅ 单事务保存 user+assistant，无孤儿记录 |
| 10对话限制 | ✅ 防止滥用，实现简单（COUNT 检查） |
| session_id 生成 | ⚠️ 前端传或后端生成均可；推荐前端管理，首次不传则后端自动生成 |
| 时间戳 vs DATETIME | ⚠️ 时间戳(BIGINT)可行，调试时不如 DATETIME 直观，但影响不大 |
| 不存 result_json | ✅ 正确——大数据量不适合持久化，分页接口按需重查即可 |

### 3.4 需求 2+3：图表分析 + 数据转换 ✅

合并为一个接口，两个步骤：

**接口设计**：
```
POST /api/query/analyze
Request:  {"data": [{"地区":"华东","GMV":123456}, {"地区":"华北","GMV":98765}]}
Response: {
  "analyzable": true,
  "charts": {
    "柱形图": {
      "x_field": "地区",
      "y_fields": ["GMV"],
      "data": {
        "xAxis": {"type": "category", "data": ["华东", "华北"]},
        "yAxis": {"type": "value"},
        "series": [{"name": "GMV", "type": "bar", "data": [123456, 98765]}]
      }
    },
    "饼图": {
      "category_field": "地区",
      "value_field": "GMV",
      "data": [
        {"name": "华东", "value": 123456},
        {"name": "华北", "value": 98765}
      ]
    }
  }
}
```

**图表判定规则引擎**（纯规则，不需要 LLM）：

| 图表类型 | 判定条件 | 数据结构要求 |
|---------|---------|-------------|
| 柱形图 | 有 ≥1 个类别列 + ≥1 个数值列 | 2-50 行，类别数 2-20 |
| 折线图 | 有时间/有序列 + 数值列 | ≥3 行，X 轴有序 |
| 饼图 | 有 1 个类别列 + 1 个数值列 | 类别数 2-10 |
| 不推荐 | 单值聚合、纯文本列、行数过多 | — |

**列类型推断**：
- 数值列：值全是 int/float → y_field 候选
- 时间列：列名含 `date/time/月/年/周` 或值匹配日期格式 → x_field 候选（折线图）
- 类别列：非数值、非时间、唯一值数 2-50 → x_field 候选（柱形图/饼图）

**ECharts 格式输出**（标准，前端零转换）。

**变更量**：新增 `app/services/chart_service.py`（~200 行）+ `app/api/routers/chart_router.py`（~50 行）+ `app/api/schemas/chart_schema.py`（~30 行）

---

## 四、实施计划

| 步骤 | 内容 | 文件 | 代码量 |
|------|------|------|--------|
| 1 | `execute_sql_tool`：删 Markdown 格式化，加缓存存储 | 改 `execute_sql.py` | -80 行，+5 行 |
| 2 | `QueryService`：改事件映射，从缓存读取 emit `result_json` | 改 `query_service.py` | ~15 行 |
| 3 | 对话历史：建表 + ORM + repository + 保存逻辑 | 新 `chat_session.py` + `chat_message.py` + repo + service 改动 | ~120 行 |
| 4 | 图表分析服务（规则引擎 + 数据转换） | 新 `chart_service.py` | ~200 行 |
| 5 | 图表分析路由 + Schema | 新 `chart_router.py` + `chart_schema.py` | ~80 行 |
| 6 | 测试 | 新 `test/test_chart/` + 对话历史测试 | ~150 行 |

**总估算：净增 ~290 行，5 个新文件，3 个修改文件。**

---

## 五、风险与边界

| 风险 | 缓解措施 |
|------|---------|
| Agent 成功后仍继续推理（不终止） | 在 System Prompt 中明确："execute_sql 成功后直接结束，不要再生成摘要" |
| 缓存未及时清除 | QueryService 在 SSE 流结束时 `pop(request_id)`，lifespan shutdown 时清空整个 dict |
| 图表误判 | 规则引擎严格检测列类型，不做模糊推断 |
| 对话历史表膨胀 | 每个 session 限制 10 对话 = 20 条 message；定期清理超期 session |

**边界外（不做）**：
- 不生成图表图片/HTML（纯数据接口）
- 不做前端渲染（前端团队负责）
- 不用 LLM 做图表判定（纯规则引擎足够）
- 不启用跨 session 长期记忆（每次对话独立）

---

## 六、修订记录

### v1 → v2

| 变更 | v1 | v2 | 原因 |
|------|----|----|------|
| LLM 是否看数据 | 返回 Markdown 给 LLM | 只返回"成功/失败"状态 | LLM 不需要数据，只需知道是否继续 |
| 数据传递方式 | ContextVar | 进程级 dict 缓存 | ContextVar 在 async 环境不稳定；缓存更简单可靠 |
| 结果格式 | 双通道（Markdown + JSON） | 纯 JSON | Markdown 格式化代码全部删除，前端只用 JSON |
| 分页 | 截断 500 行 + 分页参数 | 不分页，全量输出 | 多数结果 ≤100 行；超 1000 行说明 SQL 有问题 |
| 图表判定 | 规则 + LLM 兜底 | 纯规则引擎 | BI 数据结构规律性强，规则足够覆盖 |

### v2 → v3

| 变更 | v2 | v3 | 原因 |
|------|----|----|------|
| 分页策略 | 不分页，全量输出 | 客户端分页（基础层）+ 服务端分页（优化层） | 前端展示空间有限，必须支持分页 |
| SQL 持久化 | 无 | MySQL meta 库 task_sql_cache 表 | 服务端分页需要复用 SQL；推荐用已有 MySQL 而非新引入 MongoDB |
| 大结果集 | 不处理 | ≤500 行客户端分页，>500 行服务端分页 | 按数据量自动切换策略 |

### v3 → v4

| 变更 | v3 | v4 | 原因 |
|------|----|----|------|
| 对话历史存储 | 无 | chat_session + chat_message 两张表 | 类似长期记忆的存储方式，服务分页 SQL 缓存 + 对话历史 |
| task_sql_cache 表 | 独立缓存表 | **废弃，被 chat_message 替代** | chat_message 的 sql + task_id + sql_hash 已覆盖缓存功能，少一张表 |
| API 请求 | 只有 query 字段 | 增加 session_id（可选） | 前端管理会话，首次不传后端自动生成 |
| SSE 响应 | 只有 result_json | 增加 session_id + task_id | 前端保存后用于分页和后续对话 |
| 对话限制 | 无 | 每个 session 最多 10 对话 = 20 条 | 防止滥用 |
