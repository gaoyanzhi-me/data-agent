-- migrate_chat.sql — 会话与对话表 DDL
-- 数据库：meta 库
-- 用途：存储 NLP2SQL 查询的会话记录，支撑分页与图表分析接口

CREATE TABLE IF NOT EXISTS chat_session (
    id          VARCHAR(36) PRIMARY KEY    COMMENT 'UUID 主键',
    session_id  VARCHAR(64) NOT NULL UNIQUE COMMENT '会话标识符（前端管理）',
    title       VARCHAR(500) NOT NULL      COMMENT '会话标题（首次用户问题）',
    create_time BIGINT NOT NULL            COMMENT '创建时间（Unix时间戳秒）'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS chat_message (
    id          VARCHAR(36) PRIMARY KEY    COMMENT 'UUID 主键',
    session_id  VARCHAR(64) NOT NULL       COMMENT '所属会话',
    task_id     VARCHAR(64) NOT NULL       COMMENT '任务ID（分页/图表接口的查询键）',
    role        VARCHAR(16) NOT NULL       COMMENT '角色：user 或 assistant',
    query_text  TEXT                       COMMENT '用户自然语言问题（role=user 时）',
    sql_text    TEXT                       COMMENT '生成的 SQL（role=assistant 时）',
    sql_hash    VARCHAR(64)                COMMENT 'SQL 的 SHA256 值（防篡改校验）',
    error       TEXT                       COMMENT '错误信息（role=assistant 失败时）',
    row_count   INT                        COMMENT '结果总行数',
    create_time BIGINT NOT NULL            COMMENT '创建时间（Unix时间戳秒）',
    INDEX idx_session (session_id),
    INDEX idx_task (task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
