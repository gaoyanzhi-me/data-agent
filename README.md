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
├── main.py                     # FastAPI 应用入口
├── pyproject.toml              # 依赖配置 (uv)
├── conf/
│   ├── app_config.yaml         # 服务配置（DB/Qdrant/ES/LLM/Embedding）
│   └── meta_config.yaml        # 表/字段/指标定义
├── app/
│   ├── api/                    # API 层
│   │   ├── routers/            # query_router / chart_router / history_router
│   │   └── schemas/            # Pydantic 请求/响应模型
│   ├── deep_agent/             # Deep Agents 核心
│   │   ├── agent.py            # Agent 工厂函数
│   │   ├── prompts.py          # System Prompt 模板
│   │   ├── tools/              # 7 个工具（关键词/字段/取值/指标检索、SQL执行等）
│   │   └── sub_agents/         # 3 个 Sub-Agent（字段召回/指标召回/SQL生成）
│   ├── services/               # 业务服务层
│   │   ├── query_service.py    # Deep Agent 编排 + SSE 事件映射
│   │   ├── chart_service.py    # 图表分析服务（规则引擎 + ECharts 数据生成）
│   │   └── meta_knowledge_service.py  # 知识库构建
│   ├── repositories/           # 数据访问层 (MySQL/Qdrant/ES)
│   ├── models/                 # 数据模型 (ORM/Payload)
│   ├── clients/                # 客户端管理器 (ES/Qdrant/MySQL/Embedding/LLM)
│   ├── conf/                   # 配置加载模块
│   ├── core/                   # 日志 / 请求上下文 / 生命周期
│   └── scripts/
│       └── build_meta_knowledge.py  # 知识库构建脚本
├── web/                        # Vue3 前端项目
│   ├── src/
│   │   ├── views/              # 页面（ChatView / ChartView / LoginView / HistoryView）
│   │   ├── components/         # 组件（SessionList / ChatMessage / ChatInput / ResultTable / ChartGrid）
│   │   ├── stores/             # Pinia 状态管理
│   │   ├── api/                # axios 封装
│   │   └── router/             # Vue Router
│   ├── vite.config.ts
│   └── package.json
└── test/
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
| DeepSeek API | — | LLM 推理（SiliconFlow 兼容接口） |

### 1. 安装后端依赖

```bash
uv sync
```

### 2. 修改配置

编辑 `conf/app_config.yaml`，填入实际的数据库连接信息、Qdrant/ES 地址和 LLM API Key。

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

项目使用 Deep Agents 框架，通过 **主 Agent + 3 个 Sub-Agent** 协作完成 NL2SQL 任务：

```
用户自然语言 query
    │
    ▼
┌─── 主 Agent (DeepSeek-V4-Pro) ──────────────────────────────┐
│   理解用户意图，编排工具调用，决策 SQL 执行                     │
│                                                              │
│   关键工具（7个）：                                            │
│   ├─ extract_keywords    → LLM 提取业务关键词                 │
│   ├─ search_columns      → Qdrant 向量召回字段                │
│   ├─ search_metrics      → Qdrant 向量召回指标                │
│   ├─ search_values       → ES 全文检索字段取值                │
│   ├─ get_table_schema    → 获取表结构上下文                   │
│   ├─ get_db_context      → 注入日期/数据库版本等环境信息       │
│   └─ execute_sql         → 安全校验 + EXPLAIN + 执行 + 缓存   │
│                                                              │
│   Sub-Agent（3个，使用 DeepSeek-V4-Flash）：                    │
│   ├─ column_recaller     → 字段语义检索（多路扩展）            │
│   ├─ metric_recaller     → 指标语义检索（多路扩展）            │
│   └─ sql_generator       → 基于上下文生成 SQL                  │
└──────────────────────────────────────────────────────────────┘
    │
    ▼
SSE 流式输出（stage 进度 + result 数据）
```

> 主 Agent 使用 Pro 模型处理复杂推理，Sub-Agent 使用 Flash 模型降低延迟和成本。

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
| GET | `/api/talk/query/stream` | 流式查询（GET 参数方式，备用） |
| GET | `/api/talk/query/page` | 分页翻页 |
| POST | `/api/talk/query/approve` | 人在回路审批 |

**POST /api/talk/query 请求体：**

```json
{
  "query": "上月华东区 GMV 是多少",
  "session_id": "sess_a1b2c3"  // 可选，首次查询不需要传
}
```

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
    "pie": { "label": "饼图", "category_field": "地区", "value_field": "GMV", "data": [...] }
  }
}
```

图表类型由**纯规则引擎**判定（不用 LLM）：柱形图（类别+数值）、折线图（时间+数值）、饼图（类别+数值）。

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
llm:              # LLM（DeepSeek-V4-Pro 主模型 + V4-Flash 快速模型）
  openai_api_base
  main_model_name
  fast_model_name
  api_key
```

### meta_config.yaml

定义表的字段角色体系：

- `primary_key` — 主键
- `foreign_key` — 外键
- `dimension` — 维度字段
- `measure` — 度量字段
- `sync: true` — 该字段取值同步到 ES

## 关键设计决策

- **Deep Agents 框架** — 主 Agent + 3 个 Sub-Agent 协作，替代手动编排的 12 节点 LangGraph 图。主 Agent 用 Pro 模型推理决策，Sub-Agent 用 Flash 模型执行专项任务
- **混合检索** — 字段/指标用 Qdrant 向量搜索（语义匹配），字段取值用 ES 全文检索（精确匹配），三路并行召回
- **SQL 安全三层防线** — EXPLAIN 校验 → LLM 自动修复 → check_non_select_statement 拦截非 SELECT 语句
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
| `/login` | LoginView | 模拟登录页（任意用户名密码即可） |
| `/` | ChatView | DeepSeek 风格对话页：左侧会话列表 + 右侧对话区 |
| `/chart/:taskId` | ChartView | 独立图表分析页（新标签打开，ECharts 图表 + 数据明细） |
| `/history` | HistoryView | 历史对话列表（备用入口） |
| `/session/:sessionId` | SessionDetailView | 历史会话详情 |

前端技术栈：Vue3 + TypeScript + Vite + Element Plus + ECharts + Pinia + Vue Router

## 对话限制

| 限制项 | 值 | 说明 |
|--------|-----|------|
| 会话上限 | 10 组对话（20 条消息） | API 入口检查，超限返回 429 |
| 首页行数 | 20 条 | execute_sql 默认 LIMIT 20 |
| 分页上限 | page_size ≤ 100 | 防止单次查询过大 |
| task_id 有效期 | 24h（预留） | 设计完备，暂不实施 |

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
