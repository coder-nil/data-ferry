"""数据查询与导出服务

只允许只读 SQL,支持:
- 预览查询:返回前 N 行(用于页面展示)
- CSV 导出:分批写入临时文件,内存占用恒定,不限行数
"""
import asyncio
import base64
import csv
import os
import re
import tempfile
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Dict, List, Tuple

from adapters import get_adapter, build_connection_config
from services.connection_service import ConnectionService


class QueryService:
    """SQL 查询与结果导出服务"""

    #: 允许作为语句开头的只读关键字
    READONLY_STARTERS = (
        'select', 'with', 'show', 'desc', 'describe',
        'explain', 'pragma', 'values', 'table',
    )
    #: 即使出现在 WITH ... / SELECT ... 中也不允许的写操作关键字
    WRITE_KEYWORDS = ('insert', 'update', 'delete', 'merge', 'truncate', 'upsert', 'into')

    #: 读库与写盘批大小
    BATCH_SIZE = 1000

    # ---------- SQL 校验 ----------

    @staticmethod
    def _strip_literals(sql: str) -> str:
        """去掉字符串字面量与注释,只保留可执行代码

        用于判断语句类型时避开字面量里的分号 / 关键字误判。
        """
        out: List[str] = []
        i, n = 0, len(sql)
        while i < n:
            ch = sql[i]
            nxt = sql[i + 1] if i + 1 < n else ''
            if ch in ("'", '"', '`'):
                quote = ch
                out.append(' ')
                i += 1
                while i < n:
                    if sql[i] == quote:
                        # 两个连续引号表示转义,继续往后看
                        if i + 1 < n and sql[i + 1] == quote:
                            i += 2
                            continue
                        i += 1
                        break
                    i += 1
                continue
            if ch == '-' and nxt == '-':
                while i < n and sql[i] != '\n':
                    i += 1
                continue
            if ch == '/' and nxt == '*':
                i += 2
                while i + 1 < n and not (sql[i] == '*' and sql[i + 1] == '/'):
                    i += 1
                i += 2
                continue
            out.append(ch)
            i += 1
        return ''.join(out)

    @staticmethod
    def validate_sql(sql: str) -> str:
        """校验并返回可执行的只读 SQL(去掉结尾分号)"""
        if not sql or not sql.strip():
            raise ValueError("SQL 不能为空")

        code = QueryService._strip_literals(sql)
        body = code.strip().rstrip(';').strip()
        if ';' in body:
            raise ValueError("一次只能执行一条 SQL,请去掉多余的分号")

        match = re.match(r'([A-Za-z_]+)', body)
        if not match:
            raise ValueError("无法识别的 SQL 语句")

        keyword = match.group(1).lower()
        if keyword not in QueryService.READONLY_STARTERS:
            raise ValueError(
                "仅支持只读查询({}),当前语句以 `{}` 开头".format(
                    "/".join(QueryService.READONLY_STARTERS), keyword
                )
            )

        # CTE / SELECT 中可能夹带写操作(如 WITH x AS (...) DELETE ...),
        # 因此对允许的语句再扫一遍写操作关键字。
        if keyword in ('with', 'values', 'select', 'table'):
            for word in QueryService.WRITE_KEYWORDS:
                if re.search(rf'\b{word}\b', body, re.IGNORECASE):
                    raise ValueError(f"检测到写操作关键字 `{word}`,数据查询仅支持只读语句")

        return sql.strip().rstrip(';').strip()

    # ---------- 数据源解析 ----------

    @staticmethod
    async def _resolve_connection(connection_id: int) -> Tuple[Any, str, Any]:
        """返回 (adapter, db_type, conn_config)"""
        config = await ConnectionService.get_connection_with_password(connection_id)
        if not config:
            raise ValueError(f"数据源不存在: {connection_id}")
        db_type = config["db_type"]
        adapter = get_adapter(db_type)
        return adapter, db_type, build_connection_config(config)

    # ---------- 预览查询 ----------

    @staticmethod
    async def run_query(connection_id: int, sql: str, limit: int = 200) -> Dict:
        """执行只读查询,最多返回 limit 行"""
        clean_sql = QueryService.validate_sql(sql)
        adapter, _db_type, conn_config = await QueryService._resolve_connection(connection_id)

        conn = adapter.get_connection(conn_config)
        try:
            columns, row_iter = adapter.stream_query(conn, clean_sql, QueryService.BATCH_SIZE)
            rows: List[Dict[str, Any]] = []
            truncated = False
            for row in row_iter:
                if len(rows) >= limit:
                    truncated = True
                    break
                rows.append(row)
            return {
                "columns": columns,
                "rows": rows,
                "returned": len(rows),
                "truncated": truncated,
            }
        finally:
            conn.close()

    # ---------- CSV 导出 ----------

    @staticmethod
    async def export_csv(connection_id: int, sql: str) -> Tuple[str, int]:
        """导出完整结果为 CSV,返回 (临时文件路径, 行数)

        SQL 校验与数据源解析在事件循环中完成(错误可直接返回 JSON),
        实际读库与写盘放到线程池执行,避免阻塞事件循环。
        """
        clean_sql = QueryService.validate_sql(sql)
        _adapter, db_type, conn_config = await QueryService._resolve_connection(connection_id)

        fd, path = tempfile.mkstemp(prefix="data_ferry_export_", suffix=".csv")
        os.close(fd)
        try:
            row_count = await asyncio.to_thread(
                QueryService.write_csv, db_type, conn_config, clean_sql, path
            )
        except Exception:
            QueryService.cleanup_file(path)
            raise
        return path, row_count

    @staticmethod
    def write_csv(db_type: str, conn_config, sql: str, path: str) -> int:
        """执行查询并分批写入 CSV(在线程池中运行),返回写入行数"""
        adapter = get_adapter(db_type)
        conn = adapter.get_connection(conn_config)
        total = 0
        try:
            columns, row_iter = adapter.stream_query(conn, sql, QueryService.BATCH_SIZE)
            with open(path, 'w', encoding='utf-8', newline='') as handle:
                # 前置 BOM,方便 Excel 直接识别 UTF-8 中文
                handle.write('\ufeff')
                writer = csv.writer(handle)
                writer.writerow(columns)

                buffer: List[List[Any]] = []
                for row in row_iter:
                    buffer.append([QueryService._to_cell(row.get(col)) for col in columns])
                    total += 1
                    if len(buffer) >= QueryService.BATCH_SIZE:
                        writer.writerows(buffer)
                        buffer.clear()
                if buffer:
                    writer.writerows(buffer)
            return total
        finally:
            conn.close()

    @staticmethod
    def _to_cell(value: Any) -> Any:
        """把数据库值转成 CSV 单元格文本"""
        if value is None:
            return ''
        if isinstance(value, bool):
            return 'true' if value else 'false'
        if isinstance(value, (bytes, bytearray, memoryview)):
            return base64.b64encode(bytes(value)).decode('ascii')
        if isinstance(value, datetime):
            return value.isoformat(sep=' ')
        if isinstance(value, (date, time)):
            return value.isoformat()
        if isinstance(value, Decimal):
            return format(value, 'f')
        return value

    @staticmethod
    def cleanup_file(path: str) -> None:
        """尽力删除临时导出文件"""
        try:
            os.remove(path)
        except OSError:
            pass
