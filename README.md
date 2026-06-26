# Data Agent

基于 LangGraph 的 NL2SQL 智能数据查询代理，将自然语言自动转换为 SQL 并执行，通过 SSE 流式返回结果。

![架构图](./docs/architecture.svg)

## 技术栈

| 组件 | 技术 | 用途 |
|------|------|------|
| Web 框架 | FastAPI 0.128 | HTTP API + SSE 流式响应 |
| 工作流编排 | LangGraph 1.0.7 | 12 节点状态机 |
| LLM | DeepSeek-V4-Pro (SiliconFlow) | 关键词提取、SQL 生成与纠错 |
| 向量检索 | Qdrant 1.16 | 字段和指标的语义召回 |
| 全文检索 | Elasticsearch 8.x | 字段取值的 IK 分词搜索 |
| 元数据存储 | MySQL (asyncmy) | 表/字段/指标元数据 |
| 数据仓库 | MySQL (asyncmy) | 业务数据存储与 SQL 执行 |
| Embedding | BAAI/bge-large-zh-v1.5 | 1024 维文本向量化 |
| 配置管理 | OmegaConf 2.3 | YAML 配置解析 |
| 日志 | Loguru 0.7 | 结构化请求级日志 |

## 项目结构

```
data_agent/
├── main.py                     # FastAPI 应用入口
├── pyproject.toml              # 依赖配置 (uv)
├── conf/
│   ├── app_config.yaml         # 服务配置
│   └── meta_config.yaml        # 表/字段/指标定义
├── app/
│   ├── agent/                  # LangGraph 核心
│   │   ├── graph.py            # 图构建
│   │   ├── state.py            # 状态定义
│   │   └── nodes/              # 12 个工作流节点
│   ├── api/                    # API 路由
│   │   └── routers/query_router.py
│   ├── clients/                # 客户端管理器 (ES/Qdrant/MySQL/Embedding/LLM)
│   ├── services/               # 业务服务层
│   │   ├── query_service.py
│   │   └── meta_knowledge_service.py
│   ├── repositories/           # 数据访问层 (MySQL/Qdrant/ES)
│   ├── models/                 # 数据模型 (ORM/TypedDict)
│   ├── prompt/                 # LLM 提示词模块
│   ├── conf/                   # 配置加载
│   └── scripts/
│       └── build_meta_knowledge.py  # 知识库构建脚本
└── test/
```

## 快速开始

### 前置依赖

确保以下服务已启动：

- MySQL（meta 库 + dw 库）
- Qdrant（向量数据库，6333 端口）
- Elasticsearch（全文搜索，9200 端口，需安装 ik 分词插件）
- HuggingFace TGI/TEI（Embedding 服务，8081 端口）
- SiliconFlow API（LLM 服务）

### 1. 安装依赖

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

### 4. 启动服务

```bash
python main.py
# 或
uvicorn main:app --host 0.0.0.0 --port 8000
```

### 5. 发起查询

```bash
curl -X POST http://localhost:8000/api/query \
  -H "Content-Type: application/json" \
  -d '{"query": "查询2025年销售额前三的地区"}'
```

响应为 SSE 事件流，依次推送处理进度和最终结果。

## 核心工作流

LangGraph 编排 12 个节点，按以下顺序执行：

```
提取关键词 → 并行召回(字段/取值/指标) → 合并信息 → 并行过滤(表/指标)
    → 添加上下文 → 生成 SQL → 校验 SQL → 执行 SQL（失败则纠错重试）
```

| 阶段 | 节点 | 说明 |
|------|------|------|
| 1 | `extract_keywords` | LLM 提取核心关键词 |
| 2 | `recall_column` | Qdrant 向量搜索召回字段信息 |
| 2 | `recall_value` | ES 全文检索召回字段取值 |
| 2 | `recall_metric` | Qdrant 向量搜索召回指标信息 |
| 3 | `merge_retrieved` | 合并三条召回路径，补充关联字段，按表分组 |
| 4 | `filter_table` | LLM 裁剪必需的表和字段（最小完备集） |
| 4 | `filter_metric` | LLM 裁剪必需的指标 |
| 5 | `add_extra_context` | 注入当前日期、数据库版本等上下文 |
| 6 | `generate_sql` | LLM 根据完整上下文生成 SQL |
| 7 | `validate_sql` | EXPLAIN 校验 SQL 语法 |
| 8 | `execute_sql` | 在 DW 上执行 SQL，返回结果 |
| 8 | `correct_sql` | 校验失败时 LLM 进行最小必要修复 |

> 阶段 2 的 3 个节点并行执行，阶段 4 的 2 个节点并行执行。

## API

### POST /api/query

发起自然语言查询。

**请求体：**

```json
{
  "query": "用户的自然语言问题"
}
```

**响应：** `text/event-stream`，事件格式 `data: {json}\n\n`

**事件类型：**

```json
{"stage": "提取关键字"}
{"stage": "召回字段信息"}
{"stage": "生成 SQL"}
{"stage": "执行sql"}
{"result": [{"col": "val", ...}]}
{"error": "错误描述"}
```

## 配置说明

### app_config.yaml

```yaml
logging:          # 日志（文件 + 控制台）
db_meta:          # 元数据库连接
db_dw:            # 数据仓库连接
qdrant:           # Qdrant 连接（embedding_size: 1024）
embedding:        # Embedding 服务连接
es:               # Elasticsearch 连接（index_name: data_agent）
llm:              # LLM API（SiliconFlow + DeepSeek-V4-Pro）
```

### meta_config.yaml

定义表的字段角色体系：

- `primary_key` — 主键
- `foreign_key` — 外键
- `dimension` — 维度字段
- `measure` — 度量字段
- `sync: true` — 该字段取值同步到 ES

## 关键设计决策

- **混合检索** — 字段/指标用 Qdrant 向量搜索（语义匹配），字段取值用 ES 全文检索（精确匹配），三路并行召回后合并
- **双模式 LLM** — JSON 模式用于关键词提取和过滤，文本模式用于 SQL 生成和纠错
- **SQL 自修复** — 生成后先用 EXPLAIN 校验，失败则将错误信息反馈给 LLM 进行一次性修复
- **确定性 UUID** — 知识库构建使用 uuid5，确保同一数据重复构建时向量 ID 不变，支持幂等 upsert
- **SSE 流式输出** — 整个查询过程实时推送进度，避免长时间等待
