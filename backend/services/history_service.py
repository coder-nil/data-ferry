"""历史记录服务

同步与删除的记录各自存放在 sync_history / delete_history：
- 同步天然有源库与目标库两个数据源
- 删除只作用于一个数据源，且需要 matched_rows / batches 等独特字段

强行合并进一张表会让字段语义互相污染，因此这里保留两张表，
在查询层用 UNION ALL 对齐列后统一分页返回，对前端表现为一份历史记录。
"""
import aiosqlite
from typing import Optional, Dict, List
from db import get_db_path


# 两表对齐到同一套列（顺序必须完全一致，UNION ALL 依赖位置匹配）
_SYNC_SELECT = """
    id,
    'sync'            AS task_type,
    NULL              AS connection_id,
    NULL              AS connection_name,
    source_db_type    AS db_type,
    source_id,
    target_id,
    source_name,
    target_name,
    source_db_type,
    target_db_type,
    table_name,
    target_table,
    where_clause,
    source_count,
    target_count_before,
    target_count_after,
    rows_copied,
    rows_ignored,
    NULL              AS matched_rows,
    NULL              AS rows_deleted,
    NULL              AS batches,
    0                 AS truncated,
    duration_ms,
    status,
    error_message,
    created_at
"""

_DELETE_SELECT = """
    id,
    'delete'          AS task_type,
    connection_id,
    connection_name,
    db_type,
    NULL, NULL, NULL, NULL, NULL, NULL,
    table_name,
    NULL              AS target_table,
    where_clause,
    NULL, NULL, NULL,
    NULL              AS rows_copied,
    NULL              AS rows_ignored,
    matched_rows,
    rows_deleted,
    batches,
    truncated,
    duration_ms,
    status,
    error_message,
    created_at
"""


def _build_union(
    status: Optional[str] = None,
    connection_id: Optional[int] = None,
    task_type: Optional[str] = None,
):
    """构建 sync + delete 的 UNION ALL 查询，返回 (sql, params)"""
    parts = []
    params = []

    if task_type in (None, "", "all", "sync"):
        sync_where = []
        sync_params = []
        if status and status != "all":
            sync_where.append("status = ?")
            sync_params.append(status)
        if connection_id:
            sync_where.append("(source_id = ? OR target_id = ?)")
            sync_params.extend([connection_id, connection_id])
        sql = f"SELECT {_SYNC_SELECT} FROM sync_history"
        if sync_where:
            sql += " WHERE " + " AND ".join(sync_where)
        parts.append(sql)
        params.extend(sync_params)

    if task_type in (None, "", "all", "delete"):
        del_where = []
        del_params = []
        if status and status != "all":
            del_where.append("status = ?")
            del_params.append(status)
        if connection_id:
            del_where.append("connection_id = ?")
            del_params.append(connection_id)
        sql = f"SELECT {_DELETE_SELECT} FROM delete_history"
        if del_where:
            sql += " WHERE " + " AND ".join(del_where)
        parts.append(sql)
        params.extend(del_params)

    if not parts:
        parts.append(f"SELECT {_SYNC_SELECT} FROM sync_history WHERE 0")

    return " UNION ALL ".join(parts), params


class HistoryService:
    """历史记录服务（同步 + 删除）"""

    @staticmethod
    async def list_history(
        page: int = 1,
        page_size: int = 20,
        status: Optional[str] = None,
        connection_id: Optional[int] = None,
        task_type: Optional[str] = None,
    ) -> Dict:
        """分页查询历史记录（合并同步与删除）"""
        union_sql, params = _build_union(status, connection_id, task_type)

        async with aiosqlite.connect(get_db_path()) as db:
            db.row_factory = aiosqlite.Row

            # 总数
            count_sql = f"SELECT COUNT(*) AS total FROM ({union_sql})"
            async with db.execute(count_sql, params) as cursor:
                row = await cursor.fetchone()
                total = row["total"] if row else 0

            # 列表（同一时间戳下用 task_type + id 做稳定排序，避免翻页重复）
            offset = (page - 1) * page_size
            list_sql = f"""
                SELECT * FROM ({union_sql})
                ORDER BY created_at DESC, task_type ASC, id DESC
                LIMIT ? OFFSET ?
            """
            async with db.execute(list_sql, [*params, page_size, offset]) as cursor:
                rows = await cursor.fetchall()

            items = [dict(row) for row in rows]
            # 两表 id 会重复，补一个全局唯一 key 供前端使用
            for item in items:
                item["history_key"] = f"{item['task_type']}-{item['id']}"

            return {
                "items": items,
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    @staticmethod
    async def get_history(history_id: int, task_type: str = "sync") -> Optional[Dict]:
        """获取历史记录详情"""
        table = "delete_history" if task_type == "delete" else "sync_history"
        async with aiosqlite.connect(get_db_path()) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                f"SELECT * FROM {table} WHERE id = ?", (history_id,)
            ) as cursor:
                row = await cursor.fetchone()

            if not row:
                return None

            result = dict(row)
            result["task_type"] = "delete" if task_type == "delete" else "sync"
            result["history_key"] = f"{result['task_type']}-{result['id']}"
            return result

    @staticmethod
    async def delete_history(history_id: int, task_type: str = "sync") -> bool:
        """删除单条历史记录"""
        table = "delete_history" if task_type == "delete" else "sync_history"
        async with aiosqlite.connect(get_db_path()) as db:
            cursor = await db.execute(
                f"DELETE FROM {table} WHERE id = ?", (history_id,)
            )
            await db.commit()
            return cursor.rowcount > 0

    @staticmethod
    async def clear_history(task_type: Optional[str] = None) -> int:
        """清空历史记录（task_type 为空时两表都清）"""
        tables = []
        if task_type in (None, "", "all", "sync"):
            tables.append("sync_history")
        if task_type in (None, "", "all", "delete"):
            tables.append("delete_history")

        total = 0
        async with aiosqlite.connect(get_db_path()) as db:
            for table in tables:
                cursor = await db.execute(f"DELETE FROM {table}")
                total += cursor.rowcount
            await db.commit()
        return total
