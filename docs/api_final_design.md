# data_agent 查询 / 分页 / 图表 API 最终设计方案

> 日期：2026-06-30 | 基于 chart_feasibility_design.md v4 整理，含 5 点确认修订
>
> **三条核心变更：**
> 1. 查询执行默认返回前 20 条 + 分页参数 + task_id + session_id
> 2. 图表分析接口传 task_id，后端自行查询分析
> 3. 分页接口传 task_id + page + page_size，后端返回对应页数据

---

## 一、整体数据流

```
用户自然语言 query
  ┌─ NL2SQL Agent ───────────────────────────────────────┐
  │  extract_keywords → search_columns/search_metrics    │
  │  → search_values → get_table_schema                  │
  │  → generate_sql → execute_sql_tool                   │
  └──────────────────────────────────────────────────────┘
                        │
                        ▼
  ┌─ execute_sql_tool ───────────────────────────────────┐
  │  1. 安全校验 + EXPLAIN + 内部 LLM 修复                │
  │  2. COUNT(*) 获取总行数                                │
  │  3. 执行 SQL + LIMIT 20  获取首页数据                  │
  │  4. 存入 chat_message 表（SQL + task_id + row_count）   │
  │  5. 返回 "✅ 成功，156 行" → Agent 内部 LLM 推理后终止  │
  └──────────────────────────────────────────────────────┘
                        │
                        ▼
  SSE 流输出（前端消费）—— 统一 result 格式
  ┌──────────────────────────────────────────────────────┐
  │  {"stage": "提取业务关键词"}                           │
  │  {"stage": "提取业务关键词 ✓，耗时 1.3s"}              │
  │  {"stage": "查询执行 ✓，返回 156 行"}                  │
  │  {"result": {                                         │
  │    "session_id": "sess_abc123",                       │
  │    "task_id":    "task_xyz456",                       │
  │    "result_json": [前20条数据],                        │
  │    "page_info": {"total":156,"page":1,"page_size":20} │
  │  }}                                                   │
  └──────────────────────────────────────────────────────┘
                        │
          ┌─────────────┼─────────────┐
          ▼             ▼             ▼
    前端渲染表格     点击翻页       点击图表分析
          │             │             │
          │             ▼             ▼
          │    GET /api/query/page   POST /api/query/analyze
          │    ?task_id=xxx         {"task_id":"xxx"}
          │    &page=2&page_size=20
          │             │             │
          │             ▼             ▼
          │    取 SQL → 校验 hash   取 SQL → 校验 hash
          │    → COUNT(*) 更新total  → 执行 SQL
          │    → LIMIT/OFFSET       → 规则引擎分析
          │    → 返回第2页数据       → 返回 ECharts 数据
```

---

## 二、execute_sql_tool 返回值与 LLM 调用分析

### 2.1 当前 Agent 循环机制

LangGraph Agent 的执行循环是：

```
LLM (推理) → Tool (执行) → LLM (推理工具结果) → Tool → ... → LLM (最终回复) → END
```

当 `execute_sql_tool` 返回 `"✅ 查询成功，返回 156 行"` 后，这个字符串会进入 Agent 的消息列表，触发**下一轮 LLM 推理**——Agent 需要判断"既然 SQL 执行成功了，我应该终止对话"。

### 2.2 是否多调用了一次 LLM？

**是的。** Agent 内部会多产生一次 LLM 调用，但前端不会感知到。

`QueryService` 现有的 `_sql_executed` 机制（`query_service.py` Line 167 / Line 280）：

```python
# _map_event 中：execute_sql 完成 → 标记
if tool_name == "execute_sql_tool":
    self._sql_executed = True

# produce_agent_events 中：下一轮迭代立即 break，丢弃后续事件
async for event in agent.astream_events(...):
    sse_line = self._map_event(event)
    if sse_line:
        await output.put(sse_line)
    if self._sql_executed:
        break  # ← 截断 LLM 后续输出
```

**效果**：LLM 多调用一次（~200-500ms，少量 token），但它的输出不被消费、不推给前端。

### 2.3 是否需要消除这次 LLM 调用？

| 方案 | 做法 | 代价 |
|------|------|------|
| **A：保持现状（推荐）** | 不改 Agent 图结构，依赖现有 `_sql_executed` 截断 | 多 1 次 LLM 调用（~200-500ms） |
| **B：图级路由** | 修改 compiled graph，tools 节点后加条件边 → END | 需深入 `create_deep_agent` 内部图结构，维护成本高 |

**结论：方案 A 即可。** 一次 LLM 调用的开销在整体查询链路中占比很小（关键词提取、向量召回、SQL 生成已经消耗了 5+ 次 LLM 调用），为了省这一次去改 Agent 图结构得不偿失。前端完全无感。

---

## 三、查询存储设计

### 3.1 数据库表结构（MySQL meta 库）

**会话表 `chat_session`**：

```sql
CREATE TABLE chat_session (
    id         VARCHAR(36) PRIMARY KEY,    -- UUID
    session_id VARCHAR(64) NOT NULL UNIQUE, -- 前端管理或后端生成的会话ID
    title      VARCHAR(500) NOT NULL,       -- 第一次用户问题（UI 侧边栏标题）
    create_time BIGINT NOT NULL             -- Unix 时间戳（秒）
);
```

**对话表 `chat_message`**：

```sql
CREATE TABLE chat_message (
    id          VARCHAR(36) PRIMARY KEY,    -- UUID
    session_id  VARCHAR(64) NOT NULL,       -- 属于哪个会话
    task_id     VARCHAR(64) NOT NULL,       -- 任务ID（分页/图表接口的查询键）
    role        VARCHAR(16) NOT NULL,       -- 'user' 或 'assistant'
    query_text  TEXT,                       -- 用户自然语言问题（role=user 时）
    sql         TEXT,                       -- 生成的 SQL（role=assistant 时）
    sql_hash    VARCHAR(64),                -- SQL 的 SHA256（防篡改校验）
    error       TEXT,                       -- 错误信息（role=assistant 失败时）
    row_count   INT,                        -- 结果总行数
    create_time BIGINT NOT NULL,            -- Unix 时间戳（秒）
    INDEX idx_session (session_id),
    INDEX idx_task (task_id)
);
```

> `chat_message` 一张表同时服务三个用途：
> - 对话历史查询（按 session_id）
> - 分页 SQL 缓存（按 task_id 取 sql）
> - 图表分析数据源（按 task_id 取 sql → 执行 → 分析）

### 3.2 对话数量限制 —— 在 API 入口处检查

**检查时机：接口调用时，执行 Agent 之前。**

```python
# app/api/routers/query_router.py

@router.post("/api/query")
async def query(body: QuerySchema):
    session_id = body.session_id or generate_session_id()

    # ✅ 入口处先检查消息数量限制
    if body.session_id:
        count = await chat_message_repo.count_by_session(body.session_id)
        if count >= 20:
            raise HTTPException(
                429,
                f"当前会话对话数量已达上限（10组对话），请新建会话继续"
            )

    # 限额通过，执行 NL2SQL Agent
    async for sse_line in query_service.query(body.query):
        yield sse_line

    # Agent 完成后保存对话（此时不再做限额检查，入口已保证）
    await save_conversation(session_id, task_id, body.query, sql, error, row_count)
```

**逻辑链条**：
1. 初次查询（`session_id=None`）→ 跳过检查，后端生成 session_id → Agent 执行 → 保存
2. 后续查询（带 `session_id`）→ 先 COUNT → 已达上限直接 429 → 不消耗 Agent 资源
3. 保存时无需再检查（入口已保证），简化为直接 INSERT

### 3.3 保存规则

```python
# 在 SSE 流结束后，单事务写入 meta 库
async def save_conversation(session_id, task_id, user_query, sql, error, row_count):
    async with meta_session.begin():
        # 1. 确保 session 存在（幂等）
        if not await session_exists(session_id):
            insert_chat_session(
                id=uuid4(), session_id=session_id,
                title=user_query[:500], create_time=int(time.time())
            )

        # 2. 单事务同时插入 user + assistant 两条
        insert_chat_message(id=uuid4(), session_id=session_id, task_id=task_id,
                           role='user', query_text=user_query, create_time=int(time.time()))
        insert_chat_message(id=uuid4(), session_id=session_id, task_id=task_id,
                           role='assistant', sql=sql, sql_hash=sha256(sql or ''),
                           error=error, row_count=row_count, create_time=int(time.time()))
```

> 注意：保存函数不检查对话数量限制，该检查已在 API 入口完成。

### 3.4 查询执行流程（execute_sql_tool 改造）

```python
@tool
def execute_sql_tool(sql: str) -> str:
    """
    安全校验 + EXPLAIN + 执行 + 缓存。
    只返回状态给 LLM；数据走独立通道给前端。
    """
    sql = _extract_sql(sql)
    check_non_select_statement(sql)

    dw_repo = DwMySQLRepository(session_factory)

    # 步骤1：EXPLAIN 校验（失败则 LLM 自动修复 1 次）
    try:
        dw_repo.explain(sql)
    except Exception as e:
        sql = _fix_sql_with_llm(sql, str(e))
        dw_repo.explain(sql)

    # 步骤2：获取总行数
    count_sql = f"SELECT COUNT(*) AS total FROM ({sql}) AS _cnt"
    total = dw_repo.execute_sql(count_sql)[0]["total"]

    # 步骤3：执行 SQL + LIMIT 20（首页）
    page_sql = f"SELECT * FROM ({sql}) AS _p LIMIT 20"
    first_page = dw_repo.execute_sql(page_sql)

    # 步骤4：存入进程级缓存（给 QueryService 读取，emit 到 SSE）
    _result_cache[get_request_id()] = {
        "data": first_page,
        "total": total,
        "sql": sql,          # 保存给 QueryService 写 chat_message 用
    }

    return f"✅ 查询成功，返回 {total} 行"
```

### 3.5 QueryService 事件映射改造

```python
# QueryService._map_event() 中 execute_sql_tool 的 on_tool_end：
if tool_name == "execute_sql_tool":
    self._sql_executed = True
    cached = _result_cache.pop(request_id, None)
    if cached:
        return _sse_data({"stage": f"查询执行 ✓，返回 {cached['total']} 行"}) \
             + _sse_data({"result": {
                 "session_id": session_id,
                 "task_id": task_id,
                 "result_json": cached["data"],
                 "page_info": {
                     "total": cached["total"],
                     "page": 1,
                     "page_size": 20,
                     "has_more": cached["total"] > 20,
                 },
             }})
```

**SSE 格式：`session_id` / `task_id` / `result_json` / `page_info` 统一包裹在一个 `result` 对象中。**

### 3.6 SSE 完整输出示例

```
data: {"stage": "提取业务关键词"}
data: {"stage": "提取业务关键词 ✓，耗时 1.3s"}
data: {"stage": "正在搜索匹配的字段..."}
data: {"stage": "正在生成 SQL..."}
data: {"stage": "查询执行 ✓，返回 156 行"}
data: {"result": {"session_id":"sess_a1b2c3","task_id":"task_d4e5f6","result_json":[前20条数据],"page_info":{"total":156,"page":1,"page_size":20,"has_more":true}}}
```

**前端行为**：
1. 收到 `result` → 解析 `session_id` + `task_id` 保存（用于翻页和图表分析）
2. 收到 `result.result_json` → 渲染首页表格（20 行）
3. 收到 `result.page_info` → 构建分页器（显示 "共 156 条，第 1/8 页"）

---

## 四、分页接口

### 4.1 接口契约

```
GET /api/query/page?task_id={task_id}&page={page}&page_size={page_size}
```

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| task_id | string | ✅ | 查询任务 ID |
| page | int | ✅ | 页码，从 1 开始 |
| page_size | int | 否 | 每页行数，默认 20，最大 100 |

**响应**：

```json
{
    "data": [
        {"地区": "华南", "产品": "产品D", "GMV": 23456},
        ...
    ],
    "page": 2,
    "page_size": 20,
    "total": 159
}
```

### 4.2 后端实现（含数据一致性更新）

```python
# app/api/routers/query_router.py

@router.get("/api/query/page")
async def get_page(
    task_id: str,
    page: int = 1,
    page_size: int = 20,
):
    # 1. 从 chat_message 取 SQL + row_count
    msg = await chat_message_repo.get_by_task_id(task_id)
    if not msg or not msg.sql:
        raise HTTPException(404, "task_id 不存在或 SQL 为空")

    # 2. 校验 sql_hash 防篡改
    if sha256(msg.sql) != msg.sql_hash:
        raise HTTPException(400, "SQL 校验失败，可能被篡改")

    # 3. 参数校验
    if page < 1 or page_size < 1 or page_size > 100:
        raise HTTPException(400, "分页参数不合法")

    # 4. 重新执行 COUNT(*) 获取最新 total（应对底层数据变更）
    count_sql = f"SELECT COUNT(*) AS total FROM ({msg.sql}) AS _cnt"
    fresh_total = await dw_repo.execute_sql(count_sql)[0]["total"]

    # 5. 如果 total 发生变化，更新 chat_message.row_count
    if fresh_total != msg.row_count:
        await chat_message_repo.update_row_count(task_id, fresh_total)
        logger.info("task_id={} row_count 更新: {} → {}", task_id, msg.row_count, fresh_total)

    if (page - 1) * page_size >= fresh_total:
        return {"data": [], "page": page, "page_size": page_size, "total": fresh_total}

    # 6. 构造分页 SQL
    offset = (page - 1) * page_size
    page_sql = f"SELECT * FROM ({msg.sql}) AS _p LIMIT {page_size} OFFSET {offset}"

    # 7. 安全校验 + 执行
    check_non_select_statement(page_sql)
    data = await dw_repo.execute_sql(page_sql)

    return {
        "data": data,
        "page": page,
        "page_size": page_size,
        "total": fresh_total,
    }
```

### 4.3 安全措施

| 措施 | 说明 |
|------|------|
| sql_hash 校验 | SHA256 比对，发现篡改立即拒绝 |
| 仅允许 SELECT | 分页接口也执行 `check_non_select_statement()` |
| LIMIT/OFFSET 参数化 | 整数类型，SQL 注入无效 |
| page_size 上限 | 最大 100，防止单次返回过多数据 |
| 过期清理 | `chat_message` 超过 24h 的 task_id 自动失效（定时清理） |

### 4.4 数据一致性处理

```
┌─ 时刻 T0：用户查询，COUNT(*)=156，row_count 写入 156
│
├─ 时刻 T5：底层新增 3 条数据（实际 count 变为 159）
│
├─ 时刻 T10：用户点击第 8 页
│   → 分页接口执行 COUNT(*) → 159 ✓
│   → 更新 chat_message.row_count = 159 ✓
│   → 前端分页器自动刷新为 "共 159 条" ✓
│
├─ 时刻 T12：用户点击第 2 页（OFFSET 20）
│   → 可能看到 T0 时的行 20-39，也可能因新增数据产生偏移
│   → LIMIT/OFFSET 分页的固有限制，BI 场景影响极小
│
└─ 备选方案：如需严格一致性，可改用 keyset 分页（WHERE id > last_id）
```

---

## 五、图表分析接口

### 5.1 接口契约

```
POST /api/query/analyze
Content-Type: application/json
```

**请求**：

```json
{
    "task_id": "task_d4e5f6"
}
```

**响应**：

```json
{
    "analyzable": true,
    "charts": {
        "bar": {
            "label": "柱形图",
            "x_field": "地区",
            "y_fields": ["GMV"],
            "data": {
                "xAxis": {"type": "category", "data": ["华东", "华北", "华南"]},
                "yAxis": {"type": "value"},
                "series": [{"name": "GMV", "type": "bar", "data": [123456, 98765, 54321]}]
            }
        },
        "pie": {
            "label": "饼图",
            "category_field": "地区",
            "value_field": "GMV",
            "data": [
                {"name": "华东", "value": 123456},
                {"name": "华北", "value": 98765},
                {"name": "华南", "value": 54321}
            ]
        }
    }
}
```

**不可图表化时**：

```json
{
    "analyzable": false,
    "reason": "查询结果为单值聚合（总GMV=5000000），无可比较维度，不推荐图表展示",
    "charts": {}
}
```

### 5.2 后端实现

```python
# app/services/chart_service.py

class ChartService:
    def __init__(self, dw_repo: DwMySQLRepository, chat_message_repo):
        self.dw_repo = dw_repo
        self.chat_message_repo = chat_message_repo

    async def analyze(self, task_id: str) -> dict:
        # 1. 从 chat_message 取 SQL
        msg = await self.chat_message_repo.get_by_task_id(task_id)
        if not msg or not msg.sql:
            raise ChartAnalysisError("task_id 不存在或 SQL 为空")

        # 2. 校验 sql_hash（与分页接口同款校验）
        if sha256(msg.sql) != msg.sql_hash:
            raise ChartAnalysisError("SQL 校验失败，可能被篡改")

        # 3. 安全校验
        check_non_select_statement(msg.sql)

        # 4. 执行 SQL 获取分析数据（不做 LIMIT，保留完整聚合结果）
        raw_data = await self.dw_repo.execute_sql(msg.sql)
        if not raw_data:
            return {"analyzable": False, "reason": "查询结果为空", "charts": {}}

        # 5. 规则引擎：推断列类型 → 判定可图表类型 → 生成 ECharts 数据
        analyzer = ChartAnalyzer(raw_data)
        return analyzer.analyze()
```

> **关键安全点**：图表分析接口与分页接口一样，必须经过 `sql_hash` 校验 + `check_non_select_statement()` 两道防线。

### 5.3 图表判定规则引擎

**列类型推断**（`infer_column_types`）：

```python
class ColumnType(Enum):
    NUMERIC = "numeric"    # 全是 int/float
    TIME = "time"          # 列名含 date/time/月/年/周，或值匹配日期格式
    CATEGORY = "category"  # 非数值、非时间、唯一值数 2-50
    TEXT = "text"          # 唯一值太多或纯文本（不适合做轴）
```

**图表判定规则**（`determine_charts`）：

| 图表类型 | 判定条件 | 数据要求 |
|---------|---------|---------|
| **柱形图 (bar)** | ≥1 个类别列 + ≥1 个数值列 | 行数 2-50，类别数 2-20 |
| **折线图 (line)** | 有时间列 + ≥1 个数值列 | 行数 ≥3，时间有序 |
| **饼图 (pie)** | 1 个类别列 + 1 个数值列 | 类别数 2-10 |
| **不推荐** | 单值聚合、纯文本列、行数 > 50 | — |

**ECharts 格式生成**（`generate_echarts_data`）：

每个匹配的图表类型生成标准 ECharts option 格式，前端零转换直接渲染。

### 5.4 为什么传 task_id 而非 raw_data

| 传 raw_data（v4 设计） | 传 task_id（最终设计） |
|----------------------|---------------------|
| 前端需要缓存完整数据 | 前端只需保存 task_id |
| 图表数据可能过期（前端缓存 vs 后端实时） | 后端重查保证数据一致 |
| 大数据量 JSON 序列化开销大 | 只传 task_id，payload 极小 |
| 前端需感知 SQL 逻辑 | 前端完全无感 |

### 5.5 前端调用时机

```
用户看到表格 → 点击 "图表分析" 按钮
  → 前端 POST /api/query/analyze  {"task_id": saved_task_id}
  → 后端返回 {analyzable: true, charts: {...}}
  → 前端根据 charts 中的键渲染：
      - charts.bar 存在 → 渲染柱形图 tab
      - charts.line 存在 → 渲染折线图 tab
      - charts.pie 存在 → 渲染饼图 tab
```

---

## 六、API 一览

| 方法 | 路径 | 用途 | 请求 | 响应 |
|------|------|------|------|------|
| POST | `/api/query` | 自然语言查询 | `{"query":"...","session_id":"?"}` | SSE 流：stage + `{"result":{session_id,task_id,result_json,page_info}}` |
| GET | `/api/query/page` | 分页翻页 | `?task_id=&page=&page_size=` | `{"data":[...],"page":2,"page_size":20,"total":159}` |
| POST | `/api/query/analyze` | 图表分析 | `{"task_id":"..."}` | `{"analyzable":true,"charts":{bar:{...},pie:{...}}}` |
| POST | `/api/query/stream` | 流式查询（备用） | `?query=...` | 同 POST `/api/query` |
| POST | `/api/query/approve` | 人在回路审批 | `{"approved":true}` | `{"status":"approved"}` |

---

## 七、QuerySchema 变更

```python
# app/api/schemas/query_schema.py

from pydantic import BaseModel, Field
from typing import Optional

class QuerySchema(BaseModel):
    query: str = Field(..., description="用户自然语言问题")
    session_id: Optional[str] = Field(
        default=None,
        description="会话ID。首次查询不传，后端自动生成并返回"
    )
```

**session_id 生命周期**：
- 首次查询不传 → 后端生成 `sess_xxx` → 包含在 SSE `result.session_id` 中返回
- 后续同一会话查询传 `session_id` → 对话归入同一 session
- 前端负责持久化（localStorage），刷新页面后新建 session

---

## 八、实施计划

> **阅读建议**：按 Phase 顺序执行；每个 Phase 完成后可独立测试，不影响其他模块运行。

---

### Phase 1 — 数据存储层（ORM + Repository）

> **目标**：建好底层存储，后续所有 Phase 依赖它。  
> **涉及文件**：新增 2 个 ORM 模型、1 个 Repository 文件；执行 DDL 建表。

**步骤**：

1. **建表（DDL）**  
   在 MySQL meta 库执行以下 DDL（可写 `scripts/migrate_chat.sql`）：
   ```sql
   CREATE TABLE chat_session (
       id          VARCHAR(36) PRIMARY KEY,
       session_id  VARCHAR(64) NOT NULL UNIQUE,
       title       VARCHAR(500) NOT NULL,
       create_time BIGINT NOT NULL
   );

   CREATE TABLE chat_message (
       id          VARCHAR(36) PRIMARY KEY,
       session_id  VARCHAR(64) NOT NULL,
       task_id     VARCHAR(64) NOT NULL,
       role        VARCHAR(16) NOT NULL,
       query_text  TEXT,
       sql         TEXT,
       sql_hash    VARCHAR(64),
       error       TEXT,
       row_count   INT,
       create_time BIGINT NOT NULL,
       INDEX idx_session (session_id),
       INDEX idx_task (task_id)
   );
   ```

2. **新增 ORM 模型** `app/models/mysql/chat_session_mysql.py`：
   ```python
   class ChatSessionModel(Base):
       __tablename__ = "chat_session"
       id, session_id, title, create_time
   ```

3. **新增 ORM 模型** `app/models/mysql/chat_message_mysql.py`：
   ```python
   class ChatMessageModel(Base):
       __tablename__ = "chat_message"
       id, session_id, task_id, role, query_text, sql, sql_hash, error, row_count, create_time
   ```

4. **新增 Repository** `app/repositories/mysql/chat_mysql_repository.py`：
   - `get_by_task_id(task_id)` → 返回 assistant 角色的 ChatMessageModel
   - `count_by_session(session_id)` → 返回 user 角色的消息数
   - `update_row_count(task_id, new_count)` → 更新 row_count
   - `save_conversation(session_id, task_id, user_query, sql, sql_hash, error, row_count)` → 单事务插入 user + assistant 两条
   - `ensure_session(session_id, title, create_time)` → 幂等创建 session

**验证**：
```python
# 直接运行 repository 的简单单测，确保 CRUD 正确
```

---

### Phase 2 — execute_sql_tool 改造

> **目标**：将 SQL 执行结果从 Markdown 字符串改为"总行数 + 首页 20 条 + SQL 进缓存"。  
> **涉及文件**：`app/agent/tools/execute_sql.py`（修改）

**步骤**：

1. **移除 Markdown 格式化**  
   删除原有的 `| col | ... |` 表格拼接逻辑。

2. **加入 COUNT(*) 查询**：
   ```python
   count_sql = f"SELECT COUNT(*) AS total FROM ({sql}) AS _cnt"
   total = dw_repo.execute_sql(count_sql)[0]["total"]
   ```

3. **加入 LIMIT 20 首页查询**：
   ```python
   page_sql = f"SELECT * FROM ({sql}) AS _p LIMIT 20"
   first_page = dw_repo.execute_sql(page_sql)
   ```

4. **写入进程级缓存**（给 QueryService 跨函数读取）：
   ```python
   _result_cache[get_request_id()] = {
       "data": first_page,
       "total": total,
       "sql": sql,
   }
   ```

5. **返回状态字符串给 LLM**：
   ```python
   return f"✅ 查询成功，返回 {total} 行"
   ```

**验证**：单测 `test/test_execute_sql_tool.py`，mock dw_repo，验证缓存写入正确。

---

### Phase 3 — QueryService SSE 事件改造

> **目标**：统一 SSE 输出格式，把 result 包裹成单一 JSON 对象。  
> **涉及文件**：`app/services/query_service.py`（修改）

**步骤**：

1. **修改 `_map_event`** 中 `execute_sql_tool` 的 `on_tool_end` 处理：
   - 从 `_result_cache` 取出数据（`pop`，用完即删）
   - 生成两个 SSE 事件：
     ```python
     _sse_data({"stage": f"查询执行 ✓，返回 {total} 行"})
     _sse_data({"result": {
         "session_id": session_id,
         "task_id": task_id,
         "result_json": data,
         "page_info": {"total": total, "page": 1, "page_size": 20, "has_more": total > 20}
     }})
     ```

2. **生成 task_id**：在 `QueryService.query()` 入口生成 `task_xyz...`，传入内部上下文（ContextVar 或实例变量）。

3. **确认 `_sql_executed` 截断逻辑不变**（Phase 1 步骤不需要改）。

**验证**：用 `test/test_query_service.py` mock Agent，捕获 SSE 流，断言 result 格式正确。

---

### Phase 4 — QuerySchema + API 入口 + 对话保存

> **目标**：API 入口加 `session_id` 支持、对话数量限制检查、SSE 结束后保存对话。  
> **涉及文件**：`app/api/schemas/query_schema.py`（修改）、`app/api/routers/query_router.py`（修改）、`app/services/query_service.py`（补充保存逻辑）

**步骤**：

1. **修改 `QuerySchema`**，加 `session_id: Optional[str] = None`。

2. **修改 `query_router.py` 入口**，在调用 Agent 之前：
   ```python
   if body.session_id:
       count = await chat_repo.count_by_session(body.session_id)
       if count >= 20:
           raise HTTPException(429, "会话对话已达上限（10组），请新建会话")
   ```

3. **SSE 流结束后保存对话**（在 `query_service.py` 或 router 的 finally 块）：
   ```python
   await chat_repo.save_conversation(
       session_id, task_id, user_query, sql, sql_hash, error, row_count
   )
   ```

4. **session_id 生成规则**：
   - 入参为空 → 生成 `sess_{uuid4().hex[:12]}`
   - 入参有值 → 直接用

**验证**：
- 无 session_id 首次查询 → 返回 `result.session_id`
- 达上限后第 11 次查询 → 返回 429

---

### Phase 5 — 分页接口

> **目标**：实现 `GET /api/query/page`，含 sql_hash 校验 + 动态 row_count 更新。  
> **涉及文件**：`app/api/routers/query_router.py`（补充）

**步骤**：

1. **新增路由** `GET /api/query/page`，参数：`task_id`, `page`, `page_size=20`。

2. **从 chat_message 取 SQL + row_count**：
   ```python
   msg = await chat_repo.get_by_task_id(task_id)
   if not msg or not msg.sql:
       raise HTTPException(404, "task_id 不存在")
   ```

3. **sql_hash 校验**：
   ```python
   if sha256(msg.sql) != msg.sql_hash:
       raise HTTPException(400, "SQL 校验失败")
   ```

4. **参数校验**：`page >= 1`，`1 <= page_size <= 100`。

5. **COUNT(*) 获取最新 total + 更新 row_count**：
   ```python
   fresh_total = await dw_repo.count(msg.sql)
   if fresh_total != msg.row_count:
       await chat_repo.update_row_count(task_id, fresh_total)
   ```

6. **构造分页 SQL + 执行**：
   ```python
   offset = (page - 1) * page_size
   page_sql = f"SELECT * FROM ({msg.sql}) AS _p LIMIT {page_size} OFFSET {offset}"
   check_non_select_statement(page_sql)
   data = await dw_repo.execute_sql(page_sql)
   ```

7. **返回**：`{"data": data, "page": page, "page_size": page_size, "total": fresh_total}`

**验证**：`test/test_pagination.py`，mock dw_repo 和 chat_repo，覆盖：首页、中间页、超出范围页、hash 篡改返回 400。

---

### Phase 6 — 图表分析服务 + 接口

> **目标**：实现 `POST /api/query/analyze`，含规则引擎 + ECharts 格式生成。  
> **涉及文件**：`app/services/chart_service.py`（新增）、`app/api/routers/chart_router.py`（新增）、`app/api/schemas/chart_schema.py`（新增）

**步骤**：

1. **新增 `chart_schema.py`**：
   ```python
   class ChartRequest(BaseModel):
       task_id: str

   class ChartResponse(BaseModel):
       analyzable: bool
       reason: Optional[str]
       charts: dict
   ```

2. **新增 `chart_service.py`** 核心逻辑（详见 §5.2 / §5.3）：
   - `get_msg` → 取 SQL
   - `verify_hash` → sql_hash 校验
   - `execute` → 执行 SQL（无 LIMIT）
   - `ChartAnalyzer.analyze()` → 列类型推断 → 图表判定 → ECharts 数据生成

3. **列类型推断规则**（`infer_column_types`，见 §5.3）：
   - NUMERIC / TIME / CATEGORY / TEXT 四类
   - TIME 判定：列名含 date/time/月/年/周，或值匹配 `YYYY-MM-DD` 格式

4. **图表判定规则**（`determine_charts`，见 §5.3）：
   - bar：≥1 CATEGORY + ≥1 NUMERIC，行数 2-50
   - line：有 TIME + ≥1 NUMERIC，行数 ≥3
   - pie：1 CATEGORY + 1 NUMERIC，类别数 2-10

5. **新增 `chart_router.py`**：
   ```python
   @router.post("/api/query/analyze", response_model=ChartResponse)
   async def analyze_chart(body: ChartRequest):
       return await chart_service.analyze(body.task_id)
   ```

6. **注册 router** 到 `main.py` / `app.py`。

**验证**：`test/test_chart/test_chart_service.py`，mock dw_repo，覆盖：
- 含 CATEGORY + NUMERIC → 返回 bar + pie
- 含 TIME + NUMERIC → 返回 line
- 单值聚合 → analyzable=false
- hash 篡改 → 400

---

### Phase 7 — task_id 过期清理（⚠️ 保留设计，暂不实施）

> **状态**：设计已完备，当前阶段暂不实施。待数据量增长到需要清理时再启用。  
> **涉及文件**：Repository 补充删除方法 + lifespan 注册定时任务

**设计方案（备用）**：

1. **Repository 补充删除方法**：
   ```python
   async def delete_expired(expire_seconds: int = 86400):
       threshold = int(time.time()) - expire_seconds
       DELETE FROM chat_message WHERE create_time < threshold
       DELETE FROM chat_session WHERE create_time < threshold
   ```

2. **两种触发方式（二选一）**：
   - **方式 A（简单）**：在 FastAPI `lifespan` 中启动 `asyncio.create_task` 定时循环（每小时执行一次）
   - **方式 B（生产）**：独立定时脚本 `scripts/cleanup_expired_tasks.py`，cron 每小时执行

3. **推荐方式 A**（开发阶段够用）：
   ```python
   async def cleanup_loop():
       while True:
           await asyncio.sleep(3600)
           await chat_repo.delete_expired()
   ```

**验证**（启用时）：单测 `delete_expired` 的 SQL 逻辑；集成测试验证 24h 后 task_id 访问返回 404。

---

### Phase 汇总

| Phase | 主要内容 | 新增/修改文件数 | 可独立测试 | 状态 |
|-------|---------|--------------|----------|------|
| **1** | ORM + Repository + DDL 建表 | 3 新增 | ✅ | 待实施 |
| **2** | execute_sql_tool 改造 | 1 修改 | ✅ | 待实施 |
| **3** | QueryService SSE 格式改造 | 1 修改 | ✅ | 待实施 |
| **4** | Schema + API 入口 + 对话保存 | 2 修改 | ✅ | 待实施 |
| **5** | 分页接口 | 1 修改 | ✅ | 待实施 |
| **6** | 图表分析服务 + 接口 | 3 新增 | ✅ | 待实施 |
| **7** | 过期清理 | 1 新增/修改 | ✅ | ⚠️ 保留设计，暂不实施 |

> **执行顺序**：Phase 1 → 2 → 3 → 4 → 5 → 6  
> Phase 1 是前置依赖，其余 Phase 可以在 Phase 1 完成后并行开发。  
> Phase 7 设计已完备，待数据量增长后再启用。

---

## 九、边界与约束

| 边界 | 说明 |
|------|------|
| 不生成图表图片/HTML | 纯 JSON 数据接口，前端自行渲染 |
| 不用 LLM 做图表判定 | 纯规则引擎，确定性行为 |
| 不启用跨 session 长期记忆 | Agent `memory=None`，每次对话独立 |
| 不缓存 result_json 到数据库 | 分页/图表接口按需重查 SQL |
| 24h 过期（预留） | `chat_message` 超过 24h 的 task_id 定时清理，设计已完备，暂不实施 |
| page_size 上限 100 | 防止单次分页请求过大 |
| session 上限 10 对话 | API 入口检查，超限返回 429 |
| LLM 多调用 1 次 | execute_sql 后 Agent 内部多 1 次 LLM 推理，前端无感 |

---

## 十、五个确认点的设计决策

| # | 确认点 | 决策 |
|---|--------|------|
| 1 | execute_sql 后的 LLM 调用 | **是，多调用了一次。** Agent 内部 LLM 推理工具返回值，但 QueryService 的 `_sql_executed` 标志截断了其输出。保持现状，不修改图结构 |
| 2 | SSE 格式统一 | `{"result": {"session_id":..., "task_id":..., "result_json":..., "page_info":...}}` 统一包裹 |
| 3 | 图表分析 hash 校验 | **必须。** 取 SQL → 校验 sql_hash → 安全校验 → 执行 → 分析 |
| 4 | 对话数量限制 | **API 入口处检查。** 执行 Agent 前先 COUNT → 超限 429 → 不消耗 Agent 资源 |
| 5 | 分页数据一致性 | **每次分页重新 COUNT(*)。** total 变化时更新 chat_message.row_count，分页器自动刷新 |

---

## 十一、与 v4 设计的关键差异

| 维度 | v4 设计 | 最终设计 | 原因 |
|------|---------|---------|------|
| 首次返回 | 全量数据 | 前 20 条 | 用户明确要求 |
| SSE 格式 | session_id/task_id/result_json/page_info 分开发 | 统一 `result` 包裹 | 前端解析更简洁 |
| 分页策略 | 客户端分页默认，>500 行才服务端 | 始终服务端分页 | 简化前端，统一行为 |
| 图表分析入参 | `{"data": [...]}` | `{"task_id": "..."}` | 前端无需缓存数据 |
| 对话限制位置 | 保存时检查 | **API 入口检查** | 超限立即拒绝，不浪费 Agent |
| 分页 row_count | 静态，不更新 | **每次 COUNT(*) 动态更新** | 应对底层数据变化 |
| 保存时限额检查 | 需要 | **不需要**（入口已保证） | 简化保存逻辑 |

---

## 十二、修订记录

| 版本 | 日期 | 变更 |
|------|------|------|
| vFinal | 2026-06-30 | 基于 v4 整理：默认返回 20 条 + 分页参数；图表分析改为 task_id 入参；分页接口 task_id + page + page_size |
| vFinal.1 | 2026-06-30 | 5 点确认修订：LLM 调用分析；SSE result 格式统一；图表 hash 校验；限额入口检查；分页 COUNT(*) 动态更新 |
| vFinal.2 | 2026-06-30 | 补充 Phase 1-7 分阶段执行步骤，含具体文件、伪代码和验证方法 |
| vFinal.3 | 2026-06-30 | Phase 7 过期清理改为"保留设计，暂不实施" |
