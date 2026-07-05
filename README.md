# Data Agent

基于 Deep Agents 的 NL2SQL 智能数据查询系统，将自然语言自动转换为 SQL 并执行，通过 SSE 流式返回结果。配套 Vue3 前端，支持对话查询、分页翻页、图表分析与历史会话管理。

![架构图](./docs/architecture.svg)

## 技术栈

| 组件 | 技术 | 用途 |
|------|------|------|
| Web 框架 | FastAPI 0.128 | HTTP API + SSE 流式响应 |
| AI 框架 | Deep Agents + LangGraph 1.0.7 | Sub-Agent 协作式查询编排 |
| LLM | DeepSeek-V4-Pro / V4-Flash | 主 Agent 推理 + Sub-Agent 工具调用 |
| 向量检索 | Qdrant 1.16 | 字段和指标的语义召回 |
| 全文检索 | Elasticsearch 8.x | 字段取值的 IK 分词搜索 |
| 元数据存储 | MySQL (asyncmy) | 表/字段/指标元数据 + 对话历史 |
| 数据仓库 | MySQL (asyncmy) | 业务数据存储与 SQL 执行 |
| Embedding | BAAI/bge-large-zh-v1.5 | 1024 维文本向量化 |
| 配置管理 | OmegaConf 2.3 | YAML 配置解析 |
| 日志 | Loguru 0.7 | 结构化请求级日志 |
| 前端 | Vue3 + Element Plus + ECharts | 对话界面 + 图表可视化 |

## 项目结构

```
data_agent/
├── main.py                          # FastAPI 应用入口
├── pyproject.toml                   # 依赖配置 (uv)
├── conf/
│   ├── app_config.yaml              # 服务配置（DB/Qdrant/ES/LLM/Embedding）
│   └── meta_config.yaml             # 表/字段/指标定义
├── app/
│   ├── api/                         # API 层
│   │   ├── routers/                 # query_router / chart_router / history_router
│   │   └── schemas/                 # Pydantic 请求/响应模型
│   ├── deep_agent/                  # Deep Agents 核心
│   │   ├── agent.py                 # Agent 工厂函数 + L2 中间件 + 记忆写入
│   │   ├── config.py                # Agent 配置（模型/turns/限流/L2阈值等）
│   │   ├── prompts.py               # System Prompt 模板（含 L2 参考指令）
│   │   ├── tools/                   # 6 个工具（关键词/取值检索/表结构/环境信息/获取历史SQL/SQL执行）
│   │   ├── sub_agents/              # 3 个 Sub-Agent（字段召回/指标召回/SQL生成）
│   │   └── backends/                # MinIOBackend（长期记忆持久化）
│   ├── services/                    # 业务服务层
│   │   ├── query_service.py         # Deep Agent 编排 + SSE 事件映射 + L2 追踪
│   │   ├── chart_service.py         # 图表分析服务（规则引擎 + ECharts 数据生成）
│   │   └── meta_knowledge_service.py  # 知识库构建
│   ├── repositories/                # 数据访问层 (MySQL/Qdrant/ES)
│   ├── models/                      # 数据模型 (ORM/Qdrant/ES)
│   ├── clients/                     # 客户端管理器 (ES/Qdrant/MySQL/Embedding/LLM)
│   ├── conf/                        # 配置加载模块
│   ├── core/                        # 日志 / 请求上下文 / 生命周期
│   ├── utils/                       # 工具函数（l2_matcher 向量语义匹配等）
│   └── scripts/
│       └── build_meta_knowledge.py  # 知识库构建脚本
├── skills/                          # Agent 渐进式加载的行为策略
│   ├── nl2sql/                      # NL2SQL 检索与 SQL 生成规范
│   │   ├── SKILL.md                 # 技能文档（检索引擎选择/字段过滤/指标匹配/SQL规范）
│   │   └── scripts/sql_rules.py     # SQL 安全校验与清洗程序
│   └── sql-quality/                 # SQL 质量保障技能
│       └── SKILL.md                 # 错误诊断/修复/重试策略/安全检查
├── web/                             # Vue3 前端项目
│   ├── src/
│   │   ├── views/                   # 页面（ChatView / ChartView / LoginView / HistoryView / SessionDetailView）
│   │   ├── components/              # 组件（SessionList / ChatMessage / ChatInput / ResultTable /
│   │   │                            #        ChartGrid / ChartConfigPanel / LineChartPanel / PieChartPanel）
│   │   ├── stores/                  # Pinia 状态管理
│   │   ├── api/                     # axios 封装
│   │   ├── router/                  # Vue Router
│   │   ├── types/                   # TypeScript 类型定义
│   │   └── utils/                   # 工具函数（Markdown 渲染等）
│   ├── vite.config.ts
│   └── package.json
├── scripts/
│   └── migrate_chat.sql             # 数据库迁移脚本
├── test/
│   ├── test_deep_agent/             # Deep Agent 测试套件
│   │   ├── test_agent.py            # Agent 集成测试
│   │   ├── test_tools.py            # 工具单元测试
│   │   ├── test_integration.py      # 端到端集成测试
│   │   ├── test_stress.py           # 压力测试
│   │   └── test_skills.py           # 技能测试
│   ├── plan/                        # Plan+Build 备选方案
│   │   ├── plan_sql.py              # SQL 计划生成
│   │   └── build_sql.py             # SQL 拼接执行
│   ├── simple_agent_test.py         # 简单 Agent 快速测试
│   └── debug_agent.py               # Agent 调试工具
└── docs/                            # 设计文档
    ├── architecture.svg             # 系统架构图
    ├── data_agent → Deep Agents 改造可行性分析报告.md
    ├── data_agent → Deep Agents 设计讲解.md
    ├── data_agent 查询 分页 图表 API 最终设计方案.md
    ├── 前端页面设计文档.md
    ├── 历史对话 API 设计文档.md
    ├── 历史对话 API 实现计划.md
    ├── 数据可视化能力评估与设计方案（v4）.md
    ├── 柱形图设计规则.md
    ├── 饼图设计规则.md
    ├── 折线图设计规则.md
    └── sql_generation_comparison.md
```

## 快速开始

### 前置依赖

确保以下服务已启动：

| 服务 | 端口 | 说明 |
|------|------|------|
| MySQL | 13888 | meta 库（元数据 + 对话历史）+ dw 库（业务数据） |
| Qdrant | 6333 | 向量数据库 |
| Elasticsearch | 9200 | 全文搜索（需安装 ik 分词插件） |
| HuggingFace TGI/TEI | 8081 | Embedding 服务 |
| DeepSeek API | — | LLM 推理（api.deepseek.com） |

### 1. 安装后端依赖

```bash
uv sync
```

### 2. 修改配置

编辑 `conf/app_config.yaml`，填入实际的数据库连接信息、Qdrant/ES 地址和 LLM API Key。

```yaml
# LLM 配置（支持 DeepSeek 直连 / 硅基流动 / 小米 Mimo）
llm:
  openai_api_base: https://api.deepseek.com
  main_model_name: deepseek-v4-pro
  fast_model_name: deepseek-v4-flash
  api_key: sk-your-key-here
  temperature: 0.0
```

### 3. 构建知识库

```bash
python -m app.scripts.build_meta_knowledge
```

此脚本从 `conf/meta_config.yaml` 读取表结构定义，自动完成：

- 从 DW 抽取字段类型和取值示例
- 写入 MySQL meta 库（元数据）
- 向量化写入 Qdrant（字段/指标语义索引）
- 写入 Elasticsearch（字段取值全文索引）

### 4. 启动后端服务

```bash
python main.py
# 或
uvicorn main:app --host 0.0.0.0 --port 8000
```

### 5. 启动前端开发服务

```bash
cd web
npm install
npm run dev        # Vite 开发服务器 :5173，自动 proxy 到后端 :8000
```

**生产构建：**

```bash
cd web && npm run build   # 产物输出到 web/dist/
```

FastAPI 启动时自动检测 `web/dist/`，如果存在则直接 serve 静态文件，前端无需单独部署。

## 核心架构

### Deep Agent 协作模式

项目使用 Deep Agents 框架，通过 **主 Agent + 3 个 Sub-Agent** 协作完成 NL2SQL 任务，并加载两个 Skills 做行为策略增强。查询入口有**两级缓存**加速（详见 [L1/L2 两级缓存](#l1l2-两级缓存)）：

```
用户自然语言 query
    │
    ▼
┌─── L1 精确缓存 ─────────────────────────────────────────────┐
│   query_text 完全匹配 chat_message 表                        │
│   ├─ 命中 → EXPLAIN 校验 → 直接执行历史 SQL (跳过 Agent)     │
│   └─ 未命中 ↓                                                │
└──────────────────────────────────────────────────────────────┘
    │ (未命中)
    ▼
┌─── L2 语义相似度 ───────────────────────────────────────────┐
│   程序化向量匹配 (cosine ≥ 0.75) + LLM 自主扫描双重路径       │
│   ├─ 命中 → 历史 SQL 注入 sql-generator 作为参考             │
│   └─ 未命中 → 正常生成                                       │
└──────────────────────────────────────────────────────────────┘
    │
    ▼
┌─── 主 Agent (DeepSeek-V4-Pro) ──────────────────────────────┐
│   理解用户意图，编排工具调用，决策 SQL 执行                     │
│                                                              │
│   关键工具（5 个）：                                           │
│   ├─ extract_keywords    → LLM 提取业务关键词                 │
│   ├─ search_values       → ES 全文检索字段取值                │
│   ├─ get_table_schema    → 获取表结构上下文                   │
│   ├─ get_db_context      → 注入日期/数据库版本等环境信息       │
│   └─ execute_sql         → 安全检查 + EXPLAIN + 人工审批       │
│                                                              │
│   Sub-Agent（3 个，使用 DeepSeek-V4-Flash）：                  │
│   ├─ column-recaller     → 字段语义检索（多路扩展）            │
│   ├─ metric-recaller     → 指标语义检索（多路扩展）            │
│   └─ sql-generator       → 基于上下文生成 SQL                  │
│                                                              │
│   Skills（2 个，渐进式加载的行为策略）：                         │
│   ├─ nl2sql              → 检索策略/字段过滤/指标匹配/SQL规范   │
│   └─ sql-quality         → 错误诊断/修复/重试策略/安全检查      │
└──────────────────────────────────────────────────────────────┘
    │
    ▼
SSE 流式输出（stage 进度 + result 数据）
```

> 主 Agent 使用 Pro 模型处理复杂推理，Sub-Agent 使用 Flash 模型降低延迟和成本。Skills 作为 Agent 的行为策略指南，在 Agent 创建时渐进式加载到上下文中。

### 查询 → 分页 → 图表 完整链路

```
POST /api/talk/query  ← 自然语言查询（SSE 流式返回首页 20 条 + session_id/task_id）
    │
    ├── GET /api/talk/query/page   ← 分页翻页（task_id + page + page_size）
    │
    └── POST /api/chart/analyze    ← 图表分析（task_id → 规则引擎 → ECharts 数据）
```

## API

### 对话查询

| 方法 | 路径 | 用途 |
|------|------|------|
| POST | `/api/talk/query` | 自然语言查询（SSE 流式） |
| POST | `/api/talk/query/approve` | 人在回路审批（execute_sql 中断确认） |
| GET | `/api/talk/query/page` | 分页翻页 |

**POST /api/talk/query 请求体：**

```json
{
  "query": "上月华东区 GMV 是多少",
  "session_id": "sess_a1b2c3",
  "disable_interrupt": false
}
```

| 参数 | 类型 | 说明 |
|------|------|------|
| `query` | string | 自然语言查询 |
| `session_id` | string | 会话 ID（可选，不传则自动生成） |
| `disable_interrupt` | bool | 是否跳过人在回路审批（默认 false，即启用审批） |

**POST /api/talk/query/approve 请求体：**

```json
{
  "approval_id": "hitl_a1b2c3d4",
  "approved": true,
  "reason": ""
}
```

| 参数 | 类型 | 说明 |
|------|------|------|
| `approval_id` | string | 审批 ID（来自 SSE `approval_required` 事件） |
| `approved` | bool | true=批准执行，false=拒绝 |
| `reason` | string | 拒绝原因（approved=false 时填写） |

> **工作流：** 查询 SSE 流中收到 `approval_required` 事件 → 前端弹窗显示 SQL → 用户点击"执行"调用 approve 接口 → Agent 恢复执行 (Command resume)。点击"取消"/关闭弹窗/30s 超时 → 自动拒绝。

**SSE 响应格式：**

```
data: {"stage": "提取业务关键词"}
data: {"stage": "提取业务关键词 ✓，耗时 1.3s"}
data: {"stage": "查询执行 ✓，返回 156 行"}
data: {"result": {"session_id":"sess_a1b2c3","task_id":"task_d4e5f6","result_json":[前20条数据],"page_info":{"total":156,"page":1,"page_size":20,"has_more":true}}}
```

**GET /api/talk/query/page 响应：**

```json
{
  "data": [...],
  "page": 2,
  "page_size": 20,
  "total": 156
}
```

### 图表分析

| 方法 | 路径 | 用途 |
|------|------|------|
| POST | `/api/chart/analyze` | 图表分析（返回 ECharts 数据） |

**请求：**

```json
{ "task_id": "task_d4e5f6" }
```

**响应（可图表化）：**

```json
{
  "analyzable": true,
  "charts": {
    "bar": { "label": "柱形图", "x_field": "地区", "y_fields": ["GMV"], "data": {...} },
    "pie": { "label": "饼图", "category_field": "地区", "value_field": "GMV", "data": [...] },
    "line": { "label": "折线图", "x_field": "月份", "y_fields": ["GMV"], "data": {...} }
  }
}
```

图表类型由**纯规则引擎**判定（不用 LLM）：柱形图（类别+数值）、折线图（时间+数值）、饼图（类别+数值），分别对应前端的 ChartConfigPanel、LineChartPanel、PieChartPanel 组件。

### 历史对话

| 方法 | 路径 | 用途 |
|------|------|------|
| GET | `/api/history/sessions_page` | 会话列表（分页） |
| GET | `/api/history/session_info/{session_id}` | 会话详情 |
| DELETE | `/api/history/delete_task/{task_id}` | 删除单轮对话 |
| DELETE | `/api/history/delete_session/{session_id}` | 删除整个会话 |

## 配置说明

### app_config.yaml

```yaml
logging:          # 日志（文件 + 控制台）
db_meta:          # 元数据库连接（meta 库）
db_dw:            # 数据仓库连接（dw 库）
qdrant:           # Qdrant 连接（embedding_size: 1024）
embedding:        # Embedding 服务连接
es:               # Elasticsearch 连接（index_name: data_agent）
llm:              # LLM 配置
  openai_api_base   # 支持 DeepSeek 直连 / SiliconFlow / 小米 Mimo
  main_model_name   # 主 Agent 模型（Pro）
  fast_model_name   # Sub-Agent 模型（Flash）
  api_key
  temperature       # 默认 0.0（确定性输出）
minio:            # MinIO 对象存储（长期记忆持久化）
  endpoint          # MinIO 服务地址
  bucket_name       # Bucket 名称（默认 data-agent）
  memories_dir      # 记忆文件目录（默认 memories/）
```

### meta_config.yaml

定义表的字段角色体系：

- `primary_key` — 主键
- `foreign_key` — 外键
- `dimension` — 维度字段
- `measure` — 度量字段
- `sync: true` — 该字段取值同步到 ES

### Agent 运行时配置（DeepAgentConfig）

```python
max_turns: 10              # 最大 Agent 循环轮数
recursion_limit: 150       # LangGraph 图执行步数上限
interrupt_on: dict         # 中断配置：{"execute_sql_tool": True} 默认启用审批，{} 跳过中断
enable_memory: True        # 长期记忆开关（MinIO 持久化）
memory_load_enabled: True  # 加载全部历史记忆文件
memory_sources: list       # 动态发现 MinIO 中所有 AGENTS-*.md 文件
l2_match_threshold: 0.75   # L2 向量匹配 cosine 阈值
recall_top_k: 5            # 向量召回结果数
score_threshold: 0.5        # 相似度阈值
sub_agent_max_turns: 1     # Sub-Agent 工具调用轮数上限
```

**中断控制：**

```python
# 默认：对 execute_sql_tool 启用人在回路审批
agent = create_nl2sql_agent()

# 禁用：跳过人工审批，SQL 直接执行（测试/调试用）
agent = create_nl2sql_agent(interrupt_on={})
```

## L1/L2 两级缓存

为加速重复和相似查询，系统实现了两级缓存：

```
用户查询 →
  ┌─ L1 精确缓存 ──────────────────────────────────────┐
  │  query_text 完全字符串匹配 chat_message 表            │
  │  ├─ 命中 → EXPLAIN 校验通过 → 直接执行 (跳过 Agent)  │
  │  └─ EXPLAIN 失败 → 回退到 Agent 流程                 │
  └─────────────────────────────────────────────────────┘
  │ (未命中)
  ▼
  ┌─ L2 语义相似度 ─────────────────────────────────────┐
  │  双重路径：                                          │
  │  ├─ 程序化：BAAI 向量 cosine 匹配 (阈值 0.75)        │
  │  │   SqlGeneratorLimitMiddleware 首次调用前自动注入   │
  │  └─ LLM 自主：主 Agent 扫描 <agent_memory>          │
  │      通过 get_sql_by_task_id 获取历史 SQL            │
  │  命中 → 【历史参考】注入 sql-generator task 描述      │
  └─────────────────────────────────────────────────────┘
```

**核心原则**：L1 返回结果、L2 返回参考——两者都不替代 LLM 的最终 SQL 生成权。

| 特性 | L1 精确缓存 | L2 语义参考 |
|------|-----------|-----------|
| **匹配方式** | query_text 完全字符串相等 | BAAI/bge embedding cosine ≥ 0.75 |
| **存储** | MySQL chat_message 表 | MinIO AGENTS-YYYY-MM-DD.md（仅存查询文本+task_id） |
| **命中后行为** | 跳过 Agent，直接执行历史 SQL | 历史 SQL 作为参考注入 sql-generator |
| **SSE 展示** | `命中缓存，直接执行 ✓` | `基于历史案例辅助生成 SQL` |
| **EXPLAIN 校验** | ✅ 执行前校验，失败回退 Agent | ✅ sql-generator 最终 SQL 仍需校验 |
| **记忆写入** | 命中时跳过 MinIO 写入（避免冗余） | 命中时跳过 MinIO 写入（已有相似记录） |

**长期记忆架构**：
- **MinIOBackend** — 实现 deepagents BackendProtocol，将 `/memories/` 虚拟文件持久化到 MinIO 对象存储
- **CompositeBackend** — `/memories/` 路由到 MinIO，其他文件路由到 StateBackend（临时）
- **按天分文件** — `AGENTS-YYYY-MM-DD.md`，每天独立，`_get_memory_sources()` 动态发现全部文件
- **精简格式** — 仅存 `查询文本 | task_id`（不含完整 SQL），完整 SQL 通过 task_id 从 MySQL 查询
- **条件写入** — `query_router` 代码级控制：L1 命中 / L2 命中 / 查询失败 → 均跳过 MinIO 写入
- **Nl2sqlMemoryOverrideMiddleware** — 覆盖 deepagents 默认 "one-time task 不保存" 规则，NL2SQL 查询优先保存
- **SqlGeneratorLimitMiddleware** — 首次 sql-generator 调用前自动执行 L2 向量匹配，硬限制最多 2 次调用

**L2 匹配器** (`app/utils/l2_matcher.py`)：
1. 从 MinIO 加载所有 `AGENTS-*.md` 记忆文件
2. 解析 `查询文本 | task_id` 条目
3. BAAI/bge-large-zh-v1.5 批量向量化 → cosine 排序
4. 阈值过滤（默认 0.75）→ 通过 task_id 从 MySQL 获取完整 SQL
5. 通过中间件注入到 sql-generator 的 task description

## 关键设计决策

- **Deep Agents 框架** — 主 Agent + 3 个 Sub-Agent 协作，替代手动编排的 12 节点 LangGraph 图。主 Agent 用 Pro 模型推理决策，Sub-Agent 用 Flash 模型执行专项任务
- **L1/L2 两级缓存** — L1 精确匹配直接执行（零延迟），L2 程序化向量匹配 + LLM 自主扫描双重路径提供历史参考，两级命中均抑制冗余记忆写入
- **Skills 行为策略** — 两个 Skills（nl2sql / sql-quality）作为 Agent 渐进式加载的行为策略，定义检索决策树、字段过滤原则、SQL 生成规范、错误诊断修复流程
- **混合检索** — 字段/指标用 Qdrant 向量搜索（语义匹配），字段取值用 ES 全文检索（精确匹配），三路并行召回
- **SQL 安全四层防线** — sanitize_sql 清洗不可见字符 → check_non_select 拦截非 SELECT → EXPLAIN 语法校验 → 人在回路审批（HumanInTheLoopMiddleware 拦截 execute_sql_tool）
- **人在回路审批** — 基于 deepagents `HumanInTheLoopMiddleware` 实现 Agent 级别中断，`agent.get_state()` 检测暂停态 → `asyncio.Event` 等待用户决策 → `Command(resume=...)` 恢复执行。支持 `disable_interrupt` 跳过审批、30s 前端超时 + 35s 后端超时自动取消、`beforeunload` + `sendBeacon` 标签页关闭自动兜底
- **长期记忆** — deepagents MemoryMiddleware + MinIOBackend 持久化 `/memories/AGENTS-YYYY-MM-DD.md`（按天分文件），跨 session 动态加载全量历史记忆，CompositeBackend 路由隔离持久化与临时文件
- **默认 LIMITED 返回** — execute_sql 先 COUNT(*) 获取总数，再 LIMIT 20 返回首页数据，通过进程级缓存传递结果给 QueryService
- **分页按需重查** — 每次分页重新 COUNT(*)，自动更新 row_count，应对底层数据变更
- **图表纯规则引擎** — 列类型推断（NUMERIC/TIME/CATEGORY/TEXT）+ 图表判定规则，不用 LLM，结果确定
- **确定性 UUID** — 知识库构建使用 uuid5，确保同一数据重复构建时向量 ID 不变，支持幂等 upsert
- **SSE 流式输出** — 整个查询过程实时推送进度，避免长时间等待
- **对话限制在入口** — API 入口处检查消息数（10 组对话上限），超限直接 429，不消耗 Agent 资源
- **不带 SQL 的历史** — 历史详情接口排除 sql/sql_hash 字段，防止泄露

## 前端页面

| 路由 | 页面 | 说明 |
|------|------|------|
| `/login` | LoginView | 模拟登录页 |
| `/` | ChatView | DeepSeek 风格对话页：左侧会话列表 + 右侧对话区 |
| `/chart/:taskId` | ChartView | 独立图表分析页（新标签打开，ECharts 图表 + 数据明细） |
| `/history` | HistoryView | 历史对话列表（备用入口） |
| `/session/:sessionId` | SessionDetailView | 历史会话详情 |

前端技术栈：Vue3 + TypeScript + Vite + Element Plus + ECharts + Pinia + Vue Router

## 图表系统

| 图表类型 | 前端组件 | 适用场景 |
|---------|---------|---------|
| 柱形图 | ChartConfigPanel | X 轴分类 + Y 轴数值多选，支持 TopN / dataZoom |
| 折线图 | LineChartPanel | 时间序列（S1/S2/S3 场景），支持双 Y 轴 / 时间聚合 |
| 饼图 | PieChartPanel | 类别占比分布 |

图表组件统一使用 ChartGrid 容器渲染，后端 ChartService 通过 ChartAnalyzer / LineChartAnalyzer 规则引擎自动推断图表类型和字段角色。

## 对话限制

| 限制项 | 值 | 说明 |
|--------|-----|------|
| 会话上限 | 10 组对话（20 条消息） | API 入口检查，超限返回 429 |
| 首页行数 | 20 条 | execute_sql 默认 LIMIT 20 |
| 分页上限 | page_size ≤ 100 | 防止单次查询过大 |
| task_id 有效期 | 24h（预留） | 设计完备，暂不实施 |

## 人在回路 (Human-in-the-Loop)

> 2026-07-04 初始实现 → 同日切到 deepagents `HumanInTheLoopMiddleware` 方案。

### 实现机制

使用 **deepagents 内置的 HumanInTheLoopMiddleware** 实现 Agent 级别的中断与恢复：

| 组件 | 角色 |
|------|------|
| `HumanInTheLoopMiddleware` | 自动拦截 `execute_sql_tool`，暂停 Agent 图执行 |
| `agent.get_state(agent_config)` | 检测 LangGraph 是否产生 pending `Interrupt` |
| `asyncio.Event` | 在中断点等待用户决策事件 |
| `_pending_hitl` (模块级 dict) | 中断层 ↔ 路由层通信桥梁 |
| `Command(resume={...})` | 携带用户决策恢复 Agent 执行 |

### 中断配置

```python
# config.py — 默认对 execute_sql_tool 启用中断
interrupt_on = {"execute_sql_tool": True}

# 禁用中断（测试/调试用）
agent = create_nl2sql_agent(interrupt_on={})
```

### 中断检测与恢复流程

```
astream_events 流式执行
    │
    ├── 正常结束（无中断）→ 直接返回结果
    │
    └── agent.get_state() 检测到 Interrupt
            │
            ├── 提取 SQL → 发射 SSE approval_required 事件
            │
            ├── asyncio.Event.wait(35s) 等待用户决策
            │       │
            │       ├── 用户批准 → Command(resume={"decisions": [{"type": "approve"}]})
            │       │              → Agent 恢复，继续执行 SQL
            │       │
            │       ├── 用户拒绝 → Command(resume={"decisions": [{"type": "reject", "message": "..."}]})
            │       │              → Agent 恢复，跳过 SQL 执行
            │       │
            │       └── 35s 超时 → 自动拒绝，"用户确认超时，已取消执行"
```

### 异常断开兜底

| 场景 | 处理方式 | error 内容 |
|------|---------|-----------|
| 弹窗等待期间关闭标签页 | `beforeunload` + `sendBeacon` 自动发送取消请求 | 异常断开，已取消执行 |
| 后端 35s 无决策（客户端崩溃/断网） | 后端超时自动取消 | 异常断开，已取消执行 |
| SQL 已生成但断开 | 保存 SQL + error | 异常断开，已取消执行 |
| SQL 未生成即断开 | 只保存 error，sql_text 为空 | 异常断开，已取消执行 |

> 前后端双重超时（前端 30s + 后端 35s）+ `sendBeacon` + `asyncio.shield` 多层保护，确保任何断开场景都能保存对话记录。

### 已废弃方案

最早的实现是将审批逻辑写在 `execute_sql_tool` 内部（工具内 `asyncio.Event` + progress_queue JSON 推送），后改为 deepagents 框架级别的 `HumanInTheLoopMiddleware` + `Command(resume=...)`，理由：
- 框架级中断更标准，LangGraph 原生支持 state 快照与恢复
- 工具内部方案耦合度高，难以复用
- `get_state()` 提供统一的暂停态检测入口

## SQL 生成规范

### 查询维度回显

**WHERE 中的每个过滤维度都必须在 SELECT 中输出**，让用户从结果中直接确认数据归属：

```
用户："统计华北地区2025年1月销售的商品、销量和销售金额"
结果列：地区 | 月份 | 商品 | 销量 | 销售金额
```

全局汇总查询（如"全公司总GMV"）不受此规则影响。

## 测试

```bash
# 运行所有测试
pytest test/ -v

# 仅运行工具单元测试（不需要外部服务）
pytest test/test_deep_agent/test_tools.py -v

# 运行 Agent 集成测试（需要外部服务）
pytest test/test_deep_agent/test_agent.py -v -m e2e

# 运行压力测试
pytest test/test_deep_agent/test_stress.py -v -m slow

# 快速调试 Agent
python test/debug_agent.py
```

## 开发

```bash
# 安装 Python 依赖
uv sync

# 启动后端（带热重载）
uvicorn main:app --host 0.0.0.0 --port 8000 --reload

# 启动前端开发服务器
cd web && npm run dev

# 构建前端生产版本
cd web && npm run build

# 构建知识库
python -m app.scripts.build_meta_knowledge
```
