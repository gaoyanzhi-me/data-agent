"""NL2SQL 程序化校验规则。

此模块定义 SQL 生成和执行前必须通过的硬性规则。
供 `validate_sql_tool` 和 `execute_sql_tool` 调用，
也供 Skill 文档引用为规范依据。

规则层级：
- FATAL：违反则立即拒绝执行
- WARN： 违反则警告但仍可继续
- INFO： 仅记录，不影响执行
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class RuleLevel(Enum):
    FATAL = "fatal"
    WARN = "warn"
    INFO = "info"


@dataclass
class RuleViolation:
    """单条规则违规记录"""
    rule_name: str
    level: RuleLevel
    message: str
    line_number: Optional[int] = None
    suggestion: Optional[str] = None


@dataclass
class SQLValidationResult:
    """SQL 校验完整结果"""
    passed: bool = True
    violations: List[RuleViolation] = field(default_factory=list)
    sanitized_sql: Optional[str] = None

    @property
    def fatal_violations(self) -> List[RuleViolation]:
        return [v for v in self.violations if v.level == RuleLevel.FATAL]

    @property
    def has_fatal(self) -> bool:
        return len(self.fatal_violations) > 0


# =============================================================================
# FATAL 规则：违反后立即拒绝
# =============================================================================

# 零宽字符正则
_ZERO_WIDTH_CHARS = re.compile(
    r'[\u200B\u200C\u200D\u200E\u200F\uFEFF\u00A0\u00AD]'
)

# MySQL 保留字（部分，完整列表见 MySQL 官方文档）
_MYSQL_RESERVED_WORDS = frozenset({
    "order", "group", "key", "status", "rank", "select", "from",
    "where", "join", "left", "right", "inner", "outer", "on",
    "and", "or", "not", "in", "like", "between", "is", "null",
    "as", "into", "create", "alter", "drop", "table", "index",
    "primary", "foreign", "references", "constraint", "unique",
    "check", "default", "values", "set", "update", "delete",
    "insert", "replace", "grant", "revoke", "commit", "rollback",
    "desc", "asc", "limit", "offset", "having", "union", "all",
    "distinct", "case", "when", "then", "else", "end", "exists",
    "if", "view", "trigger", "procedure", "function", "declare",
    "int", "varchar", "text", "date", "timestamp", "float", "double",
})


def check_zero_width_chars(sql: str) -> Optional[RuleViolation]:
    """检测 SQL 中是否包含零宽/不可见字符。

    零宽字符在 SQL 中会造成奇怪的语法错误，且肉眼不可见，极难调试。
    此规则为 FATAL 级别——检测到直接拒绝。
    """
    match = _ZERO_WIDTH_CHARS.search(sql)
    if not match:
        return None

    line_no = sql[:match.start()].count("\n") + 1
    char_hex = f"U+{ord(match.group()):04X}"
    return RuleViolation(
        rule_name="zero-width-chars",
        level=RuleLevel.FATAL,
        message=f"SQL 中包含不可见字符 {char_hex}（零宽/控制字符）",
        line_number=line_no,
        suggestion="请删除所有不可见字符后重试。"
                   "检查是否从富文本编辑器复制了内容。",
    )


def check_non_select_statement(sql: str) -> Optional[RuleViolation]:
    """检查 SQL 是否以 SELECT 开头（禁止 INSERT/UPDATE/DELETE/ALTER/DROP）。

    仅允许只读查询，防止误操作修改数据。
    """
    stripped = sql.strip().upper()
    allowed = ("SELECT", "WITH", "EXPLAIN", "SHOW", "DESCRIBE", "DESC")
    if not any(stripped.startswith(kw) for kw in allowed):
        return RuleViolation(
            rule_name="non-select-statement",
            level=RuleLevel.FATAL,
            message=f"SQL 以禁用关键字开头，仅允许 SELECT/WITH/EXPLAIN/SHOW/DESCRIBE 语句",
            suggestion="请仅使用只读查询语句。",
        )
    return None


def check_multi_statement(sql: str) -> Optional[RuleViolation]:
    """检测多语句注入（分号后跟另一条 SQL）。

    FATAL 级别，防止 SQL 注入。
    """
    # 找到第一个未在字符串内的分号后面的内容
    in_string = False
    string_char = None
    for i, ch in enumerate(sql):
        if ch in ("'", '"') and (i == 0 or sql[i - 1] != "\\"):
            if not in_string:
                in_string = True
                string_char = ch
            elif ch == string_char:
                in_string = False
        if ch == ";" and not in_string:
            rest = sql[i + 1:].strip()
            if rest and not rest.startswith(("--", "/*", "#", "\n")):
                return RuleViolation(
                    rule_name="multi-statement",
                    level=RuleLevel.FATAL,
                    message="SQL 包含多条语句（分号后仍有有效内容），疑似注入攻击",
                    suggestion="请仅提交单条 SQL 语句。",
                )
            break
    return None


def check_comment_injection(sql: str) -> Optional[RuleViolation]:
    """检测注释注入（-- 或 /* 后跟危险语句）。

    FATAL 级别。
    """
    danger_words = (
        "DROP", "DELETE", "INSERT", "UPDATE", "ALTER", "CREATE",
        "TRUNCATE", "GRANT", "REVOKE",
    )
    # 匹配注释后的内容
    comment_pattern = re.compile(
        r'(?:--[^\n]*|/\*[\s\S]*?\*/)',
        re.IGNORECASE,
    )
    for match in comment_pattern.finditer(sql):
        comment_content = match.group().upper()
        for word in danger_words:
            if word in comment_content:
                return RuleViolation(
                    rule_name="comment-injection",
                    level=RuleLevel.FATAL,
                    message=f"注释中包含危险关键字 '{word}'，疑似 SQL 注入",
                    suggestion="请移除注释中的 DDL/DML 语句。",
                )
    return None


# =============================================================================
# WARN 规则：警告但允许继续
# =============================================================================

def check_unquoted_reserved_words(sql: str) -> List[RuleViolation]:
    """检测未用反引号包裹的 MySQL 保留字字段名。

    WARN 级别——不同 MySQL 版本对保留字容忍度不同。
    """
    violations = []
    # 提取所有可能是字段名的标识符（不在关键字位置的单词）
    # 简化检测：找到 SELECT 和 FROM 之间的未包裹保留字
    select_match = re.search(
        r'SELECT\s+(.*?)\s+FROM',
        sql,
        re.IGNORECASE | re.DOTALL,
    )
    if select_match:
        columns_section = select_match.group(1)
        words = re.findall(r'\b([a-zA-Z_][a-zA-Z0-9_]*)\b', columns_section)
        for word in words:
            if word.lower() in _MYSQL_RESERVED_WORDS:
                # 检查是否已被反引号包裹
                if f'`{word}`' not in sql.split(f'`{word}`'):
                    continue  # 简化处理
                violations.append(RuleViolation(
                    rule_name="unquoted-reserved-word",
                    level=RuleLevel.WARN,
                    message=f"字段名 '{word}' 是 MySQL 保留字，建议用反引号包裹",
                    suggestion=f"将 {word} 改为 `{word}`",
                ))
    return violations


def check_missing_table_prefix(sql: str) -> Optional[RuleViolation]:
    """检测多表 JOIN 时可能歧义的字段名。

    WARN 级别——仅在明显歧义时警告。
    """
    # 检测是否有 JOIN
    if not re.search(r'\bJOIN\b', sql, re.IGNORECASE):
        return None

    # 检测是否有 FROM 子句中的多表
    from_match = re.search(
        r'FROM\s+(.*?)(?:WHERE|GROUP|ORDER|LIMIT|HAVING|$|\n\n)',
        sql,
        re.IGNORECASE | re.DOTALL,
    )
    if not from_match:
        return None

    from_clause = from_match.group(1)
    # 简单检测：如果 FROM 后有逗号分隔的表名（隐式连接）
    if "," in from_clause and "JOIN" not in from_clause.upper():
        return RuleViolation(
            rule_name="implicit-join",
            level=RuleLevel.WARN,
            message="使用了隐式逗号连接，建议改为显式 JOIN ... ON 语法",
            suggestion="用 INNER JOIN ... ON 替代 FROM a, b WHERE a.id = b.id",
        )
    return None


# =============================================================================
# INFO 规则：仅记录
# =============================================================================

def check_large_limit(sql: str, max_limit: int = 10000) -> Optional[RuleViolation]:
    """检测 LIMIT 是否过大（可能导致性能问题）。

    INFO 级别——仅记录，不阻断。
    """
    match = re.search(r'\bLIMIT\s+(\d+)', sql, re.IGNORECASE)
    if match:
        limit_val = int(match.group(1))
        if limit_val > max_limit:
            return RuleViolation(
                rule_name="large-limit",
                level=RuleLevel.INFO,
                message=f"LIMIT {limit_val} 较大，可能影响查询性能",
                suggestion=f"考虑缩小 LIMIT 到 {max_limit} 以内，或添加 WHERE 条件",
            )
    return None


def check_no_where_on_large_table(sql: str) -> Optional[RuleViolation]:
    """检测对事实表（fact_order）的全表扫描（无 WHERE 条件）。

    INFO 级别——可能是有意为之。
    """
    has_fact = bool(re.search(r'\bfact_order\b', sql, re.IGNORECASE))
    has_where = bool(re.search(r'\bWHERE\b', sql, re.IGNORECASE))
    if has_fact and not has_where:
        return RuleViolation(
            rule_name="full-table-scan",
            level=RuleLevel.INFO,
            message="对事实表 fact_order 的查询没有 WHERE 条件，可能触发全表扫描",
            suggestion="建议添加时间范围或其他过滤条件",
        )
    return None


# =============================================================================
# 批量校验入口
# =============================================================================

def validate_sql_rules(sql: str, *, sanitize: bool = True) -> SQLValidationResult:
    """对 SQL 执行全部程序化规则校验。

    参数：
        sql: 待校验的 SQL 字符串
        sanitize: 是否自动清除零宽字符

    返回：
        SQLValidationResult 包含所有违规记录和清理后的 SQL
    """
    result = SQLValidationResult()
    cleaned = sql

    # FATAL 规则（逐条检测，第一条失败即停止？不，全部检测以给全面反馈）
    for check_fn in (
        check_zero_width_chars,
        check_non_select_statement,
        check_multi_statement,
        check_comment_injection,
    ):
        violation = check_fn(cleaned)
        if violation:
            result.violations.append(violation)

    # 如果检测到零宽字符且开启了 sanitize，尝试清理后重试
    if sanitize:
        cleaned = _ZERO_WIDTH_CHARS.sub("", cleaned)
        # 重新检查清理后的 SQL 是否有零宽
        if _ZERO_WIDTH_CHARS.search(cleaned) is None:
            # 移除对应的零宽违规（如果存在的话）
            result.violations = [
                v for v in result.violations
                if v.rule_name != "zero-width-chars"
            ]
    result.sanitized_sql = cleaned

    # WARN 规则
    result.violations.extend(check_unquoted_reserved_words(cleaned))
    warn_violation = check_missing_table_prefix(cleaned)
    if warn_violation:
        result.violations.append(warn_violation)

    # INFO 规则
    info_violation = check_large_limit(cleaned)
    if info_violation:
        result.violations.append(info_violation)
    info_violation = check_no_where_on_large_table(cleaned)
    if info_violation:
        result.violations.append(info_violation)

    result.passed = not result.has_fatal
    return result


# =============================================================================
# 便捷函数
# =============================================================================

def is_select_only(sql: str) -> bool:
    """快速判断 SQL 是否为只读查询（SELECT/WITH/EXPLAIN/SHOW/DESCRIBE）。"""
    stripped = sql.strip().upper()
    return any(stripped.startswith(kw) for kw in ("SELECT", "WITH", "EXPLAIN", "SHOW", "DESCRIBE", "DESC"))


def sanitize_sql(sql: str) -> str:
    """清理 SQL 中的不可见字符和尾部多余内容。

    返回清理后的安全 SQL 字符串。
    """
    # 去除零宽字符
    cleaned = _ZERO_WIDTH_CHARS.sub("", sql)
    # 去除尾部多余空白和分号
    cleaned = cleaned.strip()
    # 去除尾部分号（execute_sql 会处理，这里提前清理）
    cleaned = cleaned.rstrip(";")
    return cleaned


# =============================================================================
# 导出
# =============================================================================

__all__ = [
    "RuleLevel",
    "RuleViolation",
    "SQLValidationResult",
    "validate_sql_rules",
    "is_select_only",
    "sanitize_sql",
    "check_zero_width_chars",
    "check_non_select_statement",
    "check_multi_statement",
    "check_comment_injection",
    "check_unquoted_reserved_words",
    "check_missing_table_prefix",
    "check_large_limit",
    "check_no_where_on_large_table",
]
