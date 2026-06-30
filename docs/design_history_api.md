# 历史对话 API 设计文档

> 创建日期：2026-06-30
> 状态：设计中

## 需求

1. **侧边栏会话历史列表（分页）** — 前端侧边栏展示所有会话，支持分页
2. **会话详情** — 点击会话展开历史对话列表，按时间升序，不暴露 sql/sql_hash
3. **单轮对话删除** — 删除同一个 task_id 下的 user + assistant 两条消息

3 个接口统一放在独立的 `history_router` 中。

---

## API 设计

### 端点摘要

| 方法 | 路径 | 用途 |
|------|------|------|
| GET | `/api/history/sessions` | 侧边栏会话列表（分页） |
| GET | `/api/history/sessions/{session_id}` | 会话详情（task 列表，无 sql/sql_hash） |
| DELETE | `/api/history/tasks/{task_id}` | 删除单轮对话 |

---

### 1. GET `/api/history/sessions`

**查询参数**：

| 参数 | 类型 | 默认 | 说明 |
|------|------|------|------|
| page | int | 1 | 页码，>=1 |
| page_size | int | 20 | 每页数量，1-100 |

**响应格式**：

```json
{
  "sessions": [
    {
      "session_id": "sess_a1b2c3",
      "title": "上月华东区 GMV 是多少",
      "create_time": 1751270400,
      "message_count": 6
    }
  ],
  "page": 1,
  "page_size": 20,
  "total": 15
}
```

**排序**：按 `create_time` 降序（最新会话在最上面）。

**`message_count`**：该会话中 user 消息的数量（即对话轮数）。

---

### 2. GET `/api/history/sessions/{session_id}`

**路径参数**：`session_id`（chat_session.session_id，前端管理的标识符）

**响应格式**：

```json
{
  "session_id": "sess_a1b2c3",
  "title": "上月华东区 GMV 是多少",
  "create_time": 1751270400,
  "tasks": [
    {
      "task_id": "task_d4e5f6",
      "query_text": "上月华东区 GMV 是多少",
      "create_time": 1751270400,
      "error": null,
      "row_count": 42
    },
    {
      "task_id": "task_g7h8i9",
      "query_text": "那华南区呢",
      "create_time": 1751270500,
      "error": null,
      "row_count": 35
    }
  ]
}
```

**排序**：task 按 `create_time` 升序（最早的在最上面）。

**注意**：返回结果中 **不包含** `sql` 和 `sql_hash` 字段。

**task 字段来源**：
- `task_id` — 来自 chat_message.task_id
- `query_text` — 来自 role=user 的消息
- `create_time` — 来自 role=user 的消息（同一轮对话的 user/assistant 时间相同）
- `error` — 来自 role=assistant 的消息（成功时为 null）
- `row_count` — 来自 role=assistant 的消息

**边界情况**：
- `session_id` 不存在 → 404
- 会话存在但无消息 → tasks 返回空数组 `[]`

---

### 3. DELETE `/api/history/tasks/{task_id}`

**路径参数**：`task_id`

**行为**：
- 删除 `chat_message` 表中所有 `task_id` 匹配的记录（user + assistant 各一条）
- 如果删除后该 session 不再有任何消息，则同时删除 `chat_session` 记录（清理空会话）

**响应**：

```json
{
  "status": "deleted",
  "deleted_count": 2,
  "session_cleaned": false
}
```

- `deleted_count`：删除的 chat_message 行数（通常为 2）
- `session_cleaned`：是否同时清理了 session（该会话已无消息时为 true）

**幂等性**：task_id 不存在时返回 `deleted_count: 0`，不抛 404。

---

## 实现细节

### 文件清单

| 文件 | 类型 | 说明 |
|------|------|------|
| `app/api/schemas/history_schema.py` | 新增 | Pydantic 响应模型 |
| `app/api/routers/history_router.py` | 新增 | API 路由 |
| `app/repositories/mysql/chat_mysql_repository.py` | 修改 | 新增 3 个方法 |
| `main.py` | 修改 | 注册 history_router |

### Repository 新增方法

```python
class ChatMysqlRepository:
    # 新增方法：

    async def list_sessions(self, page: int, page_size: int) -> tuple[list[dict], int]:
        """分页列出会话，按 create_time DESC 排序。
        返回 (session_list, total)。
        每个 session 附带 message_count。
        """

    async def get_tasks_by_session(self, session_id: str) -> list[dict]:
        """按 session_id 获取所有 task 列表。
        按任务组的 create_time ASC 排序。
        返回不含 sql/sql_hash 的 task 信息。
        """

    async def delete_by_task_id(self, task_id: str) -> tuple[int, bool]:
        """删除 task_id 下的所有消息。
        返回 (deleted_count, session_cleaned)。
        如果 session 无剩余消息则同时清理 session。
        """
```

### 路由集成方式

沿用现有模式，在 `main.py` 中注册：

```python
from app.api.routers.history_router import history_router
app.include_router(history_router)
```

### 数据库操作

- 所有操作使用 `mysql_client_manager_meta`（meta 库）
- 读操作用 `async with meta_session`（自动管理生命周期）
- 写操作额外包裹 `async with meta_session.begin()` 事务

### 安全考量

- 所有端点无用户认证（当前项目阶段无 auth），后续可添加
- DELETE 操作无软删除（直接物理删除），符合当前项目阶段
- GET 详情接口已排除 sql/sql_hash，不会泄露 SQL 数据
