# NL2SQL 两级缓存（L1 + L2）实现文档

> **状态：已实现（含程序化 L2 向量匹配器）**
> L2 采用双重路径：程序化 BAAI 向量 cosine 匹配（主路径） + LLM 自主扫描（辅助路径）。
> 记忆文件按天分片（`AGENTS-YYYY-MM-DD.md`），通过 `_get_memory_sources()` 动态发现加载。

---

## 一、设计目标

两级缓存承担不同职责：

| 层级 | 类型 | 匹配方式 | 命中后行为 | 核心价值 |
|------|------|----------|------------|----------|
| **L1** | SQL Cache（精确缓存） | 用户问题文本完全匹配 | 直接执行历史 SQL，完全跳过 Agent | 零延迟，即时响应重复查询 |
| **L2** | SQL Reference Cache（参考缓存） | 程序化向量 cosine ≥ 0.75 + LLM 自主扫描双重路径 | 在生成 Prompt 中注入历史 SQL 作为 Few-shot 参考 | 快速生成高质量 SQL（基于历史模板微调，减少 LLM 自行推理） |

**核心原则**：L1 返回结果、L2 返回参考——两者都不代替 LLM 的最终 SQL 生成权（L1 直接执行但仅限完全匹配；L2 最终 SQL 仍由 LLM 重新生成）。

---

## 二、整体流程

```
                           用户问题
                               │
                    ┌──────────┴──────────┐
                    ▼                      ▼
          L1：chat_message 精确匹配    预生成 session_id
          (query_text == query_text)    并入库（防竞态）
                    │
              命中？──── 是 ────→ EXPLAIN 校验
                    │                    │
                    │              ┌─────┴─────┐
                    │           通过          失败
                    │              │            │
                    │              ▼            ▼
                    │     执行历史 SQL      回退到 Agent
                    │     (LIMIT 20         流程完全重新
                    │      + COUNT(*))      生成（走步骤
                    │              │         1-5 全部流程）
                    │              ▼
                    │     返回 SSE result
                    │     保存对话到 chat_message
                    │     （跳过 MinIO 写入，见 §3.5）
                    │
                   否
                    │
                    ▼
          进入 Agent 流程
          (Deep Agent + 3 Sub-Agents)
                    │
                    ▼
          deepagents MemoryMiddleware
          加载所有 /memories/AGENTS-*.md
          注入到 <agent_memory>
                    │
                    ▼
    步骤 1-3：正常执行
    1. extract_keywords → 提取业务关键词
    2. 并行召回 → column-recaller + metric-recaller + search_values
    3. get_table_schema → 获取表结构
                    │
                    ▼
    步骤 4：生成 SQL
    ├── 路径 A（主）：SqlGeneratorLimitMiddleware 自动执行
    │       └── L2Matcher 向量匹配 (cosine ≥ 0.75)
    │              │
    │         命中 → 通过 task_id 查 chat_message 获取完整 SQL
    │              → 【历史参考】注入 sql-generator task 描述
    │              │
    │         未命中 ─┐
    │                 │
    ├── 路径 B（辅）：主 Agent 自主扫描 <agent_memory>
    │       └── 存在相似历史查询？
    │              │
    │         是——┴——否
    │          │        │
    │          ▼        ▼
    │   通过 task_id    正常调用
    │   查 chat_message  sql-generator
    │   获取完整 SQL
    │          │        │
    │          └──┬─────┘
    │             ▼
    │   sql-generator（Flash 模型）
    │   - 有参考：基于历史 SQL 作为示例辅助生成
    │   - 无参考：首次生成 + 最多 1 次优化
    │   - SqlGeneratorLimitMiddleware: 硬限制最多 2 次调用
    │                    │
    │                    ▼
    步骤 5：execute_sql_tool
    (EXPLAIN 校验 → 人在回路审批 → 执行)
                    │
                    ▼
    保存对话到 chat_message
    - 条件追加长期记忆到 MinIO
      · L1 命中 / L2 历史参考命中 → 跳过
      · 未命中 → 写入今日文件 /memories/AGENTS-YYYY-MM-DD.md
```

---

## 三、L1 缓存：完全匹配

### 3.1 存储位置

MySQL `chat_message` 表（`meta` 库），字段 `query_text` + `sql_text`。

### 3.2 匹配逻辑

```python
# app/repositories/mysql/chat_mysql_repository.py → get_cached_sql()
async def get_cached_sql(self, query_text: str) -> str | None:
    """精确匹配：query_text 与历史记录完全相同的成功 SQL"""
    result = await self.session.execute(
        select(ChatMessageModel.sql_text).where(
            ChatMessageModel.query_text == query_text,          # 完全匹配
            ChatMessageModel.role == "assistant",
            ChatMessageModel.sql_text.isnot(None),
            ChatMessageModel.sql_text != "",
            (ChatMessageModel.error.is_(None)) | (ChatMessageModel.error == ""),
        ).order_by(ChatMessageModel.create_time.desc()).limit(1)  # 取最近一条
    )
    return result.scalars().first()
```

**特点**：
- 纯字符串比较（无 Hash、无向量），速度快
- 只匹配**成功执行过的** SQL（error 为空）
- 同一问题有多条记录时取最近一条

### 3.3 调用入口

`app/api/routers/query_router.py` 第 110-153 行，在进入 Agent 流程之前执行：

```
POST /api/talk/query
  │
  ├── 1. 预生成 session_id → 入库（防竞态）
  ├── 2. 对话数量上限检查（≤10 组/20 条）
  ├── 3. L1 缓存查询
  │      ├── 命中 → EXPLAIN 校验
  │      │      ├── 通过 → 执行 SQL（LIMIT 20 + COUNT(*)）
  │      │      │         → 推送 SSE result → 保存对话（跳过 MinIO 写入，见 §3.5）
  │      │      └── 失败 → 回退到 Agent 流程完全重新生成
  │      └── 未命中
  └── 4. L1 未命中 → 走 Agent 流程 → 保存对话 → 追加长期记忆
```

命中后的 SSE 消息：
```json
{"stage": "命中缓存，直接执行 ✓，返回 156 行"}
// ... 然后是正常 result
```

### 3.4 容错

对缓存的 SQL **先 EXPLAIN 校验**，通过才执行。校验失败（如表结构变更导致历史 SQL 不兼容）→ 不执行 → **回退到 Agent 流程完全重新生成**（走完整 5 步：关键词提取 → 并行召回 → 表结构 → LLM 生成 SQL → 执行）。执行成功时跳过 MinIO 写入（见 §3.5），执行失败回退时正常走 Agent 流程（包括条件写入长期记忆）。

### 3.5 长期记忆写入

L1 缓存命中后执行的是历史 SQL（EXPLAIN 校验通过），与已存储的长期记忆完全相同，**不重复写入 MinIO**——跳过 `append_memory_entry()`。

---

## 四、L2 缓存：历史查询参考（长期记忆）

### 4.1 存储架构

| 组件 | 存储 | 内容 |
|------|------|------|
| **MinIO** | 对象存储（bucket: `data-agent`） | `/memories/AGENTS-YYYY-MM-DD.md` — 按天分文件，每次成功查询追加一行 |
| **deepagents MemoryMiddleware** | 框架内置 | 从 MinIO 加载所有 `AGENTS-*.md` → 注入到 `<agent_memory>` |
| **chat_message 表** | MySQL `meta` 库 | 完整对话记录（含 sql_text，供 L1 匹配 + L2 获取完整 SQL + 分页翻页） |

**AGENTS.md 格式**（MinIO 中的 Markdown 表格，精简为仅 `问题 | task_id` 两列，完整 SQL 通过 task_id 在 chat_message 表查询，**按天分文件**（`AGENTS-YYYY-MM-DD.md`），每天一个独立文件，所有文件自动合并加载）：

```markdown
# NL2SQL 查询记忆

> 此文件自动记录每次 NL2SQL 查询的问题摘要和 task_id，供后续查询参考。完整 SQL 可通过 task_id 在 chat_message 表中查询。

| 问题 | task_id |
|------|---------|
| 华东地区2025年每月销售额 | task_abc123 |
| 湖北省每月销量 | task_def456 |
<!-- MEMORY_APPEND_POINT -->
```

- 精简格式：仅 `问题 | task_id` 两列，大幅减少记忆文件体积
- `<!-- MEMORY_APPEND_POINT -->` 是插入锚点，新记录通过 `edit_file(old_string=..., new_string=...)` 追加
- LLM 扫描问题文本判断相似性，命中后通过 task_id 从 chat_message 表获取完整 SQL

### 4.2 MinIO Backend 实现

```python
# app/deep_agent/backends/minio_backend.py → MinIOBackend
# 实现 deepagents BackendProtocol，对接 MinIO 对象存储
# 每个文件对应一个 MinIO 对象，key = 去掉 / 前缀的路径
# 元数据（create_time / modified_at）存于对象自定义 headers
# 核心方法：ls_info / read / write / edit / grep_raw / glob_info

# app/deep_agent/agent.py → _create_minio_memory_backend()
# 使用 CompositeBackend 做路由：
#   /memories/ → MinIOBackend（持久化，按天分文件：AGENTS-YYYY-MM-DD.md）
#   其他路径   → StateBackend（会话级临时存储）

# app/deep_agent/agent.py → _ensure_memory_file(backend)
# 首次写入时自动创建今日文件，含模板头部和 <!-- MEMORY_APPEND_POINT --> 锚点

# app/deep_agent/agent.py → _get_memory_sources()
# 动态列出 MinIO /memories/ 下所有 AGENTS-*.md 文件
# 作为 memory_sources 传递给 MemoryMiddleware，自动发现无需手动配置
```

### 4.3 记忆写入

**两处写入 + 一个中间件覆盖，程序级控制为最终权威：**

1. **Agent 内 LLM 自主写入**（System Prompt 中的强制规则）：
   - 列入 "LLM 自主写入规则"
   - `execute_sql` 返回后 → `edit_file` 追加到 `/memories/AGENTS-YYYY-MM-DD.md`（仅写入 `问题 | task_id`，不含 SQL）
   - 这是辅助路径，最终由 query_router 代码级条件决定是否实际写入

2. **Nl2sqlMemoryOverrideMiddleware**（`app/deep_agent/agent.py`）：
   - 覆盖 deepagents MemoryMiddleware 默认的 "one-time task 不保存" 规则
   - 确保 NL2SQL 查询（被视为 one-time task）也触发记忆保存
   - 不修改实际写入逻辑——仅改变"是否应该保存"的判定

3. **query_router 程序级条件写入**（代码级权威控制）：
   ```python
   # app/deep_agent/agent.py → append_memory_entry()
   # query_router 在 SSE 流 + 保存对话后调用
   # 按天分文件：写入今日文件 /memories/AGENTS-YYYY-MM-DD.md
   # 首次写入时自动创建文件（_ensure_memory_file）
   # 命中历史参考（L2）→ 跳过写入（已有相似记录，避免冗余）
   # 未命中 → 追加写入（仅 user_query + task_id，不含 SQL）
   if task_id and not used_l2_reference:
       append_memory_entry(
           user_query=body.query,
           task_id=task_id,
       )
   ```
   > **注意**：命中 L1 缓存时同样跳过 MinIO 写入（见 §3.5）。

### 4.4 记忆加载（启动时）

```python
# app/deep_agent/config.py
enable_memory: bool = True
memory_store_type: str = "minio"
memory_load_enabled: bool = True          # True = 完整记忆

# agent.py → create_nl2sql_agent()
# _create_minio_memory_backend() → 创建 MinIO 连接 + 确保今日文件存在
# _get_memory_sources() → 动态列出 MinIO /memories/ 下所有 AGENTS-*.md
# memory = _get_memory_sources() → 传递给 MemoryMiddleware
# 首次运行：创建今日 AGENTS-YYYY-MM-DD.md → before_agent 加载有空文件 → 注入保存指南
# 后续运行：MinIO 已有多个日期文件 → before_agent 加载全量 → 上下文继承
```

### 4.5 程序化 L2 向量匹配器（主路径）

`SqlGeneratorLimitMiddleware`（`app/deep_agent/agent.py`）在首次 `sql-generator` Sub-Agent 调用前，自动通过 `L2Matcher` 执行程序化向量匹配。这是 L2 的**主路径**——不依赖 LLM 判断，结果确定、速度快。

**流程**：

```
用户查询 → set_l2_user_query(query) → 模块变量暂存
    │
    ▼
Agent 开始执行 → SqlGeneratorLimitMiddleware.awrap_tool_call() 钩子
    │
    ▼
首次 task("sql-generator") 调用？
  → 是 → _do_l2_match()：
     1. 防重复（_l2_done 标志）
     2. 从模块变量获取查询文本
     3. 委托给 L2Matcher.match(query)
     4. 如果返回 SQL → 将 【历史参考】 注入到 task args["description"]
     5. 注入成功 → query_service 追踪 used_l2_reference = True
```

**L2Matcher 四步流程**（`app/utils/l2_matcher.py`）：

```python
class L2Matcher:
    threshold: float = 0.75  # cosine 阈值

    async def match(self, query: str) -> str | None:
        """
        Step 1: 从 MinIO 加载所有 /memories/AGENTS-*.md 文件
        Step 2: 正则解析 | 查询文本 | task_id | 条目
        Step 3: BAAI/bge-large-zh-v1.5 批量向量化 → cosine 排序
        Step 4: 取最高分 → 阈值过滤 → 通过 task_id 从 MySQL 获取完整 SQL
        """
```

**关键设计**：
- **批量向量化**：当前查询 + 全部历史查询一次性向量化，单次网络调用
- **cosine 阈值 0.75**：经实测从 0.85 下调，匹配率更合理
- **静默降级**：任何步骤异常 → 返回 None，不影响正常 Agent 流程
- **仅取最高分**：非 Top-K，只返回最相似的一条历史 SQL
- **中间件注入**：直接修改 task args，对 sql-generator 透明

### 4.6 LLM 自主参考机制（辅助路径）

**作为程序化向量匹配的补充。** 主 Agent（DeepSeek-V4-Pro）在生成 SQL 前会自主扫描 `<agent_memory>`，当程序化匹配未命中时（或作为额外参考），LLM 可以自行判断历史查询的语义相似性。

**流程**：
1. **扫描记忆**：主 Agent 读取 `<agent_memory>` 中的 `AGENTS.md`（仅有 `问题 | task_id` 两列）
2. **判断相似性**：LLM 自主比较当前查询与历史问题文本(只查询最近的)，找出 语义最接近 / 业务语义基本一致 的一条，
3. **获取完整 SQL**：通过 task_id 查询 MySQL `chat_message` 表，获取历史完整 SQL
4. **作为参考注入**：将（历史问题 + 历史 SQL）作为**参考上下文**附加到 sql-generator 的 task 描述中
5. **LLM 自主决策**：sql-generator 将历史 SQL 作为辅助参考，结合当前查询的实际召回结果自主生成 SQL

```markdown
# 摘自 app/deep_agent/prompts.py → NL2SQL_SYSTEM_PROMPT

## 历史查询参考
生成 SQL 前，先查看 `<agent_memory>` 中是否有与当前查询语义相似的历史问题。
如有相似问题，通过 task_id 获取其完整 SQL，作为**参考示例**提供给 sql-generator。
注意：历史 SQL 仅作为参考，sql-generator 仍需结合本次召回的表结构、字段信息自主生成最终 SQL。
如果task_id获取不到对应sql，或者对应数据不存在了，删除该条记忆，并无参考正常执行
```

**与旧版的关键差异**：

| 维度 | 旧版（强制复用） | 新版（参考生成） |
|------|-----------------|-----------------|
| **提示词策略** | 🔴 最高优先级规则，**必须**复用，禁止视而不见 | 温和提示，提供历史 SQL 作为**参考示例** |
| **LLM 自由度** | 低，被迫使用历史模板 | 高，自主决定是否参考、参考多少 |
| **task 描述** | `[复用历史模板：直接替换WHERE值]` 强标记 | 作为参考上下文自然注入 |
| **记忆写入** | 复用标记存在时跳过 MinIO 写入 | 未命中时追加写入，命中 L2 参考时跳过 |
| **命中后行为** | sql-generator 被迫基于模板改少量内容 | sql-generator 参考历史 + 自主生成 |

**典型参考场景示例**：

| 历史查询 | 当前查询 | 参考价值 | 说明 |
|---------|---------|---------|------|
| "湖北省的每月的销售总额" | "湖北省的每月的总销量" | 高 | 表/JOIN/GROUP BY 完全相同，仅指标不同——可参考整体结构 |
| "华中地区各省份的每月的销售总额" | "湖北省的每月的销售总额" | 高 | WHERE 缩小范围，其余结构可参考 |
| "2025年湖北省销售总额" | "2026年湖北省销售总额" | 高 | 仅时间值不同，表结构完全可参考 |
| "华东区上月GMV" | "本月新增客户数" | 低 | 不同业务场景，参考价值有限 |



### 4.7 L2 参考注入格式

找到相似历史查询后，主 Agent 不修改 System Prompt，而是在 sql-generator 的 task 描述中自然注入参考上下文：

```
【历史参考】
以下是一条与当前查询相似的历史查询及其 SQL，供参考：

历史问题：湖北省的每月的销售总额
历史 SQL：
SELECT dim_date.year_month, SUM(fact_order.order_amount) AS 销售总额
FROM fact_order
JOIN dim_date ON fact_order.date_key = dim_date.date_key
JOIN dim_region ON fact_order.region_id = dim_region.region_id
WHERE dim_region.province = '湖北省'
GROUP BY dim_date.year_month
ORDER BY dim_date.year_month

---
当前查询：湖北省的每月的总销量

请参考以上历史 SQL 的结构（表关联、分组维度），结合本次召回的表结构和字段信息，
自主生成针对当前查询的完整 SQL。
```

**设计原则**：
- 不强制复用：历史 SQL 作为示例上下文传入，sql-generator 自主决策
- 自然注入：不添加特殊标记前缀，以自然语言描述参考关系
- LLM 判断：如果历史查询与当前查询差异过大，sql-generator 可忽略参考独立生成

### 4.8 SSE 前端展示

`query_service.py` 检测 L2 参考标记 → 推送友好提示：

```python
# app/services/query_service.py
# 当 sql-generator 的 task 描述包含历史参考上下文时
# （程序化 L2Matcher 或 LLM 自主注入均通过同一检测逻辑）
if "【历史参考】" in task_desc or "【历史参考 -" in task_desc:
    logger.info("匹配到历史查询参考示例")
    display_name = "基于历史案例辅助生成 SQL"
    # SSE: {"stage": "基于历史案例辅助生成 SQL"}
```
> 当前主要通过程序化 `L2Matcher` 命中触发（主路径），LLM 自主参考作为辅助路径也走同样的 SSE 展示。

### 4.9 sql-generator Sub-Agent 调用限制

`SqlGeneratorLimitMiddleware`（`app/deep_agent/agent.py`）承担双重职责：

```python
# SqlGeneratorLimitMiddleware: L2 向量匹配 + 调用次数硬限制
# 职责 1：首次 sql-generator 调用前自动执行 L2 向量匹配（见 §4.5）
# 职责 2：硬拦截第 3 次调用，防止无限重试
# 第 1 次 → 正常执行（含 L2 参考注入）
# 第 2 次 → 优化重试（SSE: "正在优化 SQL 查询语句..."）
# 第 3 次 → 被拦截，强制返回 ToolMessage 要求直接执行 SQL
```

---

## 五、数据存储总结

| 数据 | 存储位置 | 表/对象 | 关键字段 |
|------|----------|---------|----------|
| 对话消息 | MySQL `meta` 库 | `chat_message` | id, session_id, task_id, role, query_text, sql_text, sql_hash, error, row_count |
| 会话标题 | MySQL `meta` 库 | `chat_session` | id, session_id (UNIQUE), title, create_time |
| 长期记忆 | MinIO | `memories/AGENTS-YYYY-MM-DD.md` | Markdown 表格: 问题 \| task_id（不含 SQL），按天分文件，动态发现加载 |
| L1 缓存查询 | MySQL `meta` 库 | `chat_message` | `query_text == query_text` 完全匹配 |
| L2 记忆加载 | deepagents | 自动从 MinIO 读取 | MemoryMiddleware 注入 `<agent_memory>` |
| 分页 SQL | MySQL `meta` 库 | `chat_message` | task_id → sql_text → 重新 COUNT(*) + LIMIT/OFFSET |

---

## 六、更新策略

### 6.1 L1 缓存

- **不主动清理。** 每次查询保存到 `chat_message` 时自动成为 L1 候选
- 取最近的一条成功记录（`ORDER BY create_time DESC LIMIT 1`）
- 历史失败记录（error 非空）不会被 L1 匹配

### 6.2 L2 长期记忆

- 按天分文件，每天一个记忆文件
- **条件追加**：命中历史参考时跳过（已有相似记录），未命中时追加。新记录插入到 `<!-- MEMORY_APPEND_POINT -->` 之前
- 同一天内多轮不同查询自动累积，LLM 扫描时自然选取最匹配的一条
- 无需维护独立的 `nl2sql_history` 表或 sql_id 映射
- 记忆文件的增长极限由 LLM 上下文窗口约束（当前主 Agent 上下文上限 16000 tokens），超过则清理历史最早的

---

## 七、配置一览

```yaml
# conf/app_config.yaml → app/deep_agent/config.py

# LLM
main_model_name: "deepseek-v4-pro"     # 主 Agent 决策（扫描记忆 + 判断参考 + sql生成）
fast_model_name: "deepseek-v4-flash"   # Sub-Agent 轻量任务

# MinIO
minio:
  endpoint: "192.168.10.110:9000"
  access_key: ${MINIO_ACCESS_KEY}
  secret_key: ${MINIO_SECRET_KEY}
  bucket_name: "data-agent"

# 长期记忆
enable_memory: true                    # 开启
memory_store_type: "minio"             # MinIO 持久化
memory_load_enabled: true              # 加载历史记忆（memory_sources 由 _get_memory_sources() 动态生成）

# Agent 限制
recursion_limit: 150                   # LangGraph 步数上限
context_max_tokens: 16000              # 主 Agent 上下文上限
```

---

## 八、注意事项

1. **L2 是程序化 + LLM 双重路径。** 主路径为程序化 `L2Matcher`（BAAI 向量 cosine 匹配，阈值 0.75），辅助路径为 LLM 自主扫描 `<agent_memory>`。程序化路径结果确定、速度快；LLM 路径可发现程序化路径可能遗漏的语义相似性。
2. **AGENTS-*.md 体积可控。** 仅存储 `问题 | task_id` 两列，不含 SQL 文本，每条记录约 50-100 字节。按天分文件，每天一个独立文件，旧文件自然归档。所有文件由 `_get_memory_sources()` 动态加载。无需频繁裁剪。
3. **chat_message 存储完整 SQL 和 sql_hash。** sql_hash 用于分页翻页时的防篡改校验（GET /api/query/page）。
4. **L1 缓存执行失败时自动回退。** 不会因为历史 SQL 失效而返回错误给用户。
5. **AGENTS-*.md 写入策略。** query_router 在 SSE 流结束后条件调用 `append_memory_entry()`——命中 L2 向量匹配或 L1 精确缓存的查询不再写入 MinIO（避免冗余）。`Nl2sqlMemoryOverrideMiddleware` 确保 NL2SQL 查询（one-time task）也能触发保存流程。这是程序级兜底控制，不依赖 LLM 的 `edit_file` 行为。
6. **SqlGeneratorLimitMiddleware 双重职责。** 首次 sql-generator 调用前自动执行 L2 向量匹配，同时硬限制 sql-generator 最多 2 次调用（防止无限重试）。
