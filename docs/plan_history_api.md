# 历史对话 API 实现计划

> 日期：2026-06-30

## 任务分解

### T1 — 新增 Response Schema
**文件**: `app/api/schemas/history_schema.py`（新建）

定义 3 个 Pydantic 模型：
- `SessionListItem` — 侧边栏单条会话
- `SessionListResponse` — 分页会话列表响应
- `TaskDetailItem` — 会话中单轮对话
- `SessionDetailResponse` — 会话详情响应
- `DeleteTaskResponse` — 删除响应

### T2 — 新增 Repository 方法
**文件**: `app/repositories/mysql/chat_mysql_repository.py`（修改）

新增 3 个方法：
- `list_sessions(page, page_size)` → `(list[dict], int)`
- `get_tasks_by_session(session_id)` → `list[dict]`
- `delete_by_task_id(task_id)` → `(int, bool)`

SQL 要点：
- `list_sessions`: LEFT JOIN chat_message 统计 message_count，GROUP BY + ORDER BY create_time DESC + LIMIT/OFFSET
- `get_tasks_by_session`: 按 session_id + role=user 查询，ORDER BY create_time ASC
- `delete_by_task_id`: DELETE chat_message WHERE task_id，然后检查该 session 剩余消息数

### T3 — 创建 History Router
**文件**: `app/api/routers/history_router.py`（新建）

3 个端点：
- `GET /api/history/sessions` — 分页会话列表
- `GET /api/history/sessions/{session_id}` — 会话详情
- `DELETE /api/history/tasks/{task_id}` — 删除单轮对话

### T4 — 注册路由
**文件**: `main.py`（修改）

新增 1 行 import + 1 行 include_router。

---

## 验证步骤

- [ ] `app/api/schemas/history_schema.py` 无语法错误
- [ ] `app/repositories/mysql/chat_mysql_repository.py` 新增方法逻辑正确
- [ ] `app/api/routers/history_router.py` 端点行为符合设计
- [ ] `main.py` 路由注册正确
- [ ] 全文件审查一致性
