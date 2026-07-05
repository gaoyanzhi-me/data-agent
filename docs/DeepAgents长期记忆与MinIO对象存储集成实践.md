# DeepAgents 长期记忆与 MinIO 对象存储集成实践

## 1. 概述

DeepAgents 是 LangChain 团队推出的专用于构建**自主、长期运行智能体**的 Agent Harness（智能体工具包）。其 0.2 版本推出的**可插拔后端（Pluggable Backends）** 机制，允许将智能体的“文件系统”从默认的临时状态存储，替换为任意存储方案——包括本地磁盘、LangGraph Store，以及兼容 S3 协议的对象存储（如 MinIO）。这一机制为实现**跨会话、跨设备的长期记忆**提供了坚实的技术基础。

------

## 2. 可插拔后端架构

### 2.1 核心思想

DeepAgents 此前使用的文件系统是基于 LangGraph State 的“虚拟文件系统”，数据仅在单个线程内有效。0.2 版本引入了 `BackendProtocol` 抽象接口，将文件操作与具体存储实现解耦，使开发者可以自由选择或自定义存储后端。

### 2.2 内置后端类型

| 后端类型              | 用途                    | 持久化范围   | 适用场景                         |
| :-------------------- | :---------------------- | :----------- | :------------------------------- |
| **StateBackend**      | 基于 LangGraph 状态存储 | 单线程内     | 临时草稿、工具结果缓存           |
| **FilesystemBackend** | 本地真实文件系统        | 本地磁盘     | 本地项目文件读写、CLI 助手       |
| **StoreBackend**      | 基于 LangGraph Store    | 跨线程持久化 | 长期记忆、多用户数据、跨会话资料 |
| **S3Backend**         | S3 兼容对象存储         | 远程持久化   | 分布式环境、跨设备文件共享       |

### 2.3 复合后端（CompositeBackend）

复合后端允许**按路径前缀将文件操作路由到不同的存储后端**，是实现“混合存储”和“分层记忆”的关键机制。

典型应用场景：`/memories/` 目录下的文件使用持久化存储，其他路径使用临时存储。

python

```
composite_backend = lambda rt: CompositeBackend(
    default=StateBackend(rt),          # 默认使用临时存储
    routes={
        "/memories/": StoreBackend(rt), # 长期记忆使用持久化存储
        "/assets/": S3Backend(config),  # 资产文件使用对象存储
    }
)
```



------

## 3. 长期记忆机制

### 3.1 实现方式

长期记忆在 DeepAgents 中通过以下两种方式实现：

1. **StoreBackend + LangGraph Store**：将文件写入 LangGraph 提供的 `BaseStore`，实现跨线程持久化。本地开发可用 `InMemoryStore` 测试，生产环境可对接 Redis、Postgres 或 LangSmith Deployment 自动配置的存储。
2. **自定义 S3 后端**：通过实现 `BackendProtocol` 接口，将文件存储到任何兼容 S3 协议的对象存储服务（如 MinIO）。

### 3.2 记忆存储路径约定

DeepAgents 社区实践推荐将记忆文件存储在 `/memories/` 目录下。通过复合后端将 `/memories/` 路由到持久化存储，即可实现：

- 智能体在 `/memories/` 中写入“记忆”（如用户偏好、项目规范）
- 跨会话、跨线程可检索这些记忆
- 其他目录的文件仍保持临时性，节省上下文空间

------

## 4. MinIO 对象存储集成

### 4.1 MinIO 作为 S3 兼容后端

`deepagents-backends` 扩展包提供了 `S3Backend` 实现，支持连接任何兼容 S3 协议的对象存储服务，**MinIO 是官方明确列出的典型场景之一**。

### 4.2 完整配置示例

python

```
import asyncio
from deepagents import create_deep_agent
from deepagents_backends import S3Backend, S3Config
from langchain_anthropic import ChatAnthropic

async def main():
    # 1. 配置 MinIO 连接参数
    config = S3Config(
        bucket="my-agent-bucket",              # MinIO Bucket 名称
        prefix="agent-workspace",              # 文件在 Bucket 中的路径前缀
        endpoint_url="http://localhost:9000",  # MinIO 服务地址
        access_key_id="minioadmin",            # MinIO 访问密钥
        secret_access_key="minioadmin",        # MinIO 私有密钥
        use_ssl=False,                         # 本地测试建议关闭 SSL
        region="us-east-1",                    # 区域（MinIO 可忽略）
        max_retries=3,                         # 重试次数
    )

    # 2. 创建 Agent 并指定 S3Backend
    agent = create_deep_agent(
        model=ChatAnthropic(model="claude-sonnet-4-5-20250929"),
        backend=S3Backend(config),             # 核心：使用 S3 后端
        system_prompt="You are a helpful assistant. Files persist in S3.",
    )

    # 3. Agent 的所有文件操作将读写到 MinIO
    result = await agent.ainvoke({
        "messages": [{"role": "user", "content": "在 /memories/ 目录下记录用户偏好：偏好 Python 和简洁代码"}]
    })

    print(result)

asyncio.run(main())
```



**代码说明**：

- `S3Config` 中的 `endpoint_url` 指向 MinIO 服务地址，移除该参数则默认使用 AWS S3
- `bucket` 需在 MinIO 中预先创建
- 支持设置超时时间（`connect_timeout`、`read_timeout`）和连接池大小（`max_pool_connections`）

### 4.3 与长期记忆结合的复合后端配置

python

```
from deepagents.backends import CompositeBackend, StateBackend
from deepagents_backends import S3Backend, S3Config

# MinIO S3 配置
s3_config = S3Config(
    bucket="memories-bucket",
    endpoint_url="http://minio.example.com:9000",
    access_key_id="your-key",
    secret_access_key="your-secret",
)

s3_backend = S3Backend(s3_config)

# 复合后端：/memories/ 映射到 MinIO，其他路径使用临时存储
composite_backend = lambda rt: CompositeBackend(
    default=StateBackend(rt),          # 临时存储
    routes={
        "/memories/": s3_backend,      # 长期记忆持久化到 MinIO
    }
)

agent = create_deep_agent(
    model=model,
    backend=composite_backend,
)
```



------

## 5. 上下文管理协同机制

MinIO 集成的长期记忆与以下上下文管理机制协同工作：

| 机制                                      | 作用                           | 与 MinIO 的关系                               |
| :---------------------------------------- | :----------------------------- | :-------------------------------------------- |
| **工具结果回收（Large Result Eviction）** | 超长工具输出自动转储到文件系统 | 可配置回收目录指向 MinIO，实现持久化存储      |
| **对话历史压缩（Summarization）**         | 对话过长时自动生成摘要         | 摘要可写入 MinIO 的 `/memories/` 供跨会话复用 |
| **子代理隔离（Subagent）**                | 子代理独立上下文，仅返回结果   | 子代理可通过复合后端读写 MinIO 共享文件       |

------

## 6. 总结

| 维度           | 核心价值                                                     |
| :------------- | :----------------------------------------------------------- |
| **可插拔后端** | 将文件系统从内存状态解耦，支持灵活替换为任意存储方案         |
| **长期记忆**   | 通过 StoreBackend 或 S3Backend 实现跨会话、跨设备的持久化记忆 |
| **MinIO 集成** | 使用 S3Backend 连接 MinIO，实现低成本、自托管的分布式对象存储后端 |
| **复合后端**   | 按路径路由，实现“临时工作区 + 持久化记忆区”的分层存储架构    |

通过上述机制，开发者可以构建具备**长期记忆能力、可跨设备同步、支持分布式部署**的自主智能体。