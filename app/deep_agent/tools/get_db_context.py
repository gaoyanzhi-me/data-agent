"""get_db_context_tool - 获取数据库环境信息。

输入：无
输出：数据库版本、方言、当前日期等信息（str，Markdown 格式）

用于 SQL 生成时注入数据库环境上下文。
"""

from __future__ import annotations

from datetime import datetime

from langchain_core.tools import tool

from app.clients.mysql_client_manager import mysql_client_manager_dw
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository


@tool
async def get_db_context_tool() -> str:
    """获取数据库环境信息。

    返回当前数据库版本、SQL 方言、当前日期等信息。
    这些信息用于 SQL 生成时确保语法兼容性和时间过滤正确性。

    无需输入参数。
    """
    # 确保 MySQL 连接已初始化
    if mysql_client_manager_dw.session_factory is None:
        mysql_client_manager_dw.init()

    # 从 session_factory 获取 session
    async with mysql_client_manager_dw.session_factory() as session:
        repo = DwMySQLRepository(session)

        try:
            db_info = await repo.get_db_info()
        except ConnectionError as e:
            return f"[ERROR] MySQL dw 库连接失败，无法获取数据库信息: {e}"
        except Exception as e:
            return f"[ERROR] 获取数据库信息异常: {type(e).__name__}: {e}"

    # 获取当前日期信息
    now = datetime.now()
    date_info = {
        "date": now.strftime("%Y-%m-%d"),
        "weekday": now.strftime("%A"),
        "quarter": f"Q{(now.month - 1) // 3 + 1}",
        "year": now.year,
        "month": now.month,
        "day": now.day,
    }

    # 格式化为 Markdown
    lines = [
        "## 数据库环境信息\n",
        f"- 数据库版本: {db_info.get('version', '未知')}",
        f"- SQL 方言: {db_info.get('dialect', 'MySQL')}",
        f"- 当前日期: {date_info['date']} ({date_info['weekday']})",
        f"- 当前季度: {date_info['quarter']}",
        f"- 年份: {date_info['year']}, 月份: {date_info['month']}, 日: {date_info['day']}",
        "",
        "## SQL 生成注意事项",
        "- 使用 MySQL 语法",
        "- 日期过滤使用 BETWEEN 或 >= / <=",  
        "- 表名和字段名使用反引号包裹（如有特殊字符）",
        "- 时间相关查询请基于当前日期计算",
    ]

    return "\n".join(lines)


__all__ = ["get_db_context_tool"]
