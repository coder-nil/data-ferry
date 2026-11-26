"""分页删除服务

安全模型（三道闸门）：
1. dry-run 预演：先统计命中行数并抽样返回，用户看到「删多少、删哪几行」后才决定执行
2. 强制 WHERE：无条件删除必须回填完整表名确认，避免手滑清库
3. 分批执行：按主键游标（keyset pagination）每批 N 行删除并回报进度，
   避免长事务锁表，也让用户能中途看到速度与剩余量
"""
import asyncio
import re
import time
import uuid
from typing import Dict, List, Optional

from adapters import get_adapter, build_connection_config
from services.connection_service import ConnectionService
from services.task_manager import task_manager
from db import get_db_path


# 删除任务与同步任务共用同一套 SSE 推送机制（全局单例见 services.task_manager）

# WHERE 子句危险模式：语句终止符与注释符
_DANGEROUS_WHERE = re.compile(r'(;|--|#|/\*)')


class DeleteService:
    """数据删除服务"""

    DEFAULT_BATCH_SIZE = 1000
    MAX_BATCH_SIZE = 10000
    PREVIEW_ROWS = 20

    # ---------------- 参数校验 ----------------

    @staticmethod
    def validate_where(where_clause: Optional[str]) -> Optional[str]:
        """校验 WHERE 子句，返回规范化后的值（None 表示无条件）"""
        if where_clause is None:
            return None
        where_clause = where_clause.strip()
        if not where_clause:
            return None
        if _DANGEROUS_WHERE.search(where_clause):
            raise ValueError(
                "WHERE 条件中不允许出现分号(;)或注释符(-- # /*)，防止 SQL 注入"
            )
        return where_clause

    # ---------------- Dry-run 预演 ----------------

    @staticmethod
    async def preview(
        conn_id: int,
        table_name: str,
        where_clause: Optional[str] = None,
        limit: int = 20,
        max_rows: Optional[int] = None,
    ) -> Dict:
        """预演：统计命中行数并抽样，不产生任何写操作"""
        where_clause = DeleteService.validate_where(where_clause)
        limit = max(1, min(limit, 200))

        config = await ConnectionService.get_connection_with_password(conn_id)
        if not config:
            raise ValueError(f"数据源不存在: {conn_id}")

        adapter = get_adapter(config["db_type"])
        conn = adapter.get_connection(build_connection_config(config))
        try:
            columns = [col.name for col in adapter.get_columns(conn, table_name)]
            if not columns:
                raise ValueError(f"表 `{table_name}` 不存在或无字段")

            pk_columns = adapter.get_primary_key_columns(conn, table_name)
            pk = pk_columns[0] if pk_columns else None
            total = adapter.count_table(conn, table_name, where_clause)

            sample_columns = columns
            rows = adapter.fetch_batch(
                conn, table_name, sample_columns, where_clause, 0, limit
            )

            warnings = []
            can_delete = bool(pk_columns)
            if not pk_columns:
                warnings.append(
                    "该表没有主键，无法按主键分页删除，请先在表上创建主键"
                )
            else:
                try:
                    adapter.validate_delete_key(conn, table_name, pk_columns)
                except ValueError as exc:
                    warnings.append(str(exc))
                    can_delete = False
            if can_delete and len(pk_columns) > 1:
                warnings.append(
                    f"该表为复合主键（{'、'.join(pk_columns)}），"
                    f"将以完整主键值精确删除，请核对抽样数据"
                )
            if can_delete and not where_clause:
                warnings.append(
                    "未指定 WHERE 条件，将删除表中全部数据，需在确认时回填完整表名"
                )
            truncated = bool(can_delete and max_rows and total > max_rows)
            if truncated:
                warnings.append(
                    f"命中 {total:,} 行，超过本次上限 {max_rows:,} 行，"
                    f"执行时将只删除前 {max_rows:,} 行"
                )

            return {
                "connection_id": conn_id,
                "db_type": config["db_type"],
                "table_name": table_name,
                "where_clause": where_clause,
                "primary_key": pk,
                "primary_key_columns": pk_columns,
                "is_composite_key": len(pk_columns) > 1,
                "can_delete": can_delete,
                "matched_rows": total,
                "max_rows": max_rows,
                "will_delete": (max_rows if truncated else total) if can_delete else 0,
                "truncated": truncated,
                "columns": sample_columns,
                "sample_rows": rows,
                "warnings": warnings,
            }
        finally:
            conn.close()

    # ---------------- 启动删除任务 ----------------

    @staticmethod
    async def start_delete(
        conn_id: int,
        table_name: str,
        where_clause: Optional[str] = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_rows: Optional[int] = None,
        confirm_table_name: Optional[str] = None,
        dry_run_confirmed: bool = False,
    ) -> str:
        """启动分页删除任务，返回 task_id"""
        where_clause = DeleteService.validate_where(where_clause)
        batch_size = max(1, min(int(batch_size or DeleteService.DEFAULT_BATCH_SIZE),
                                DeleteService.MAX_BATCH_SIZE))

        if not dry_run_confirmed:
            raise ValueError("必须先执行预演（dry-run）并确认结果才能删除")
        if max_rows is not None and max_rows <= 0:
            max_rows = None

        # 无条件删除：必须回填完整表名
        if not where_clause:
            if (confirm_table_name or "").strip() != table_name:
                raise ValueError(
                    "无条件删除整表时，必须回填完整表名以确认（表名不匹配）"
                )

        # 创建任务前拒绝没有安全分页主键的表（返回 400）。
        config = await ConnectionService.get_connection_with_password(conn_id)
        if not config:
            raise ValueError(f"数据源不存在: {conn_id}")

        adapter = get_adapter(config["db_type"])
        probe_conn = adapter.get_connection(build_connection_config(config))
        try:
            DeleteService._require_delete_key(adapter, probe_conn, table_name)
        finally:
            probe_conn.close()

        task_id = str(uuid.uuid4())
        task_manager.create_task(
            task_id,
            task_type="delete",
            connection_id=conn_id,
            table_name=table_name,
            where_clause=where_clause,
        )

        # 数据库驱动会阻塞事件循环，放到独立线程执行，保证 SSE 持续推送
        asyncio.create_task(
            asyncio.to_thread(
                asyncio.run,
                DeleteService._do_delete(
                    task_id, conn_id, config, table_name, where_clause,
                    batch_size, max_rows,
                )
            )
        )
        return task_id

    # ---------------- 分批删除执行体 ----------------

    @staticmethod
    def _require_delete_key(adapter, conn, table_name: str) -> List[str]:
        pk_columns = adapter.get_primary_key_columns(conn, table_name)
        if not pk_columns:
            raise ValueError(f"表 `{table_name}` 没有主键，无法按主键分页删除")
        adapter.validate_delete_key(conn, table_name, pk_columns)
        return pk_columns

    @staticmethod
    async def _do_delete(
        task_id: str,
        conn_id: int,
        config: Dict,
        table_name: str,
        where_clause: Optional[str],
        batch_size: int,
        max_rows: Optional[int],
    ):
        conn = None
        start_time = time.time()
        total = target = deleted = batches = 0

        def cancel_requested():
            return (task_manager.get_status(task_id) or {}).get("status") == "cancelling"

        try:
            if not cancel_requested():
                adapter = get_adapter(config["db_type"])
                conn = adapter.get_connection(build_connection_config(config))

                pk_columns = DeleteService._require_delete_key(adapter, conn, table_name)

                if not cancel_requested():
                    total = adapter.count_table(conn, table_name, where_clause)
                    target = min(total, max_rows) if max_rows else total

                    await task_manager.put_event(task_id, {
                        "stage": "counting",
                        "total": total,
                        "target": target,
                        "primary_key": pk_columns[0],
                        "primary_key_columns": pk_columns,
                        "message": f"命中 {total:,} 行，计划删除 {target:,} 行，"
                                   f"每批 {batch_size:,} 行",
                    })

                after = None
                while not cancel_requested():
                    remaining = (target - deleted) if max_rows else None
                    if max_rows and remaining <= 0:
                        break

                    keys = adapter.fetch_keys(
                        conn, table_name, pk_columns, where_clause,
                        after=after, limit=batch_size, max_rows=remaining,
                    )
                    # 查询游标或删除批次可能阻塞；终止后不再提交新的批次。
                    if not keys or cancel_requested():
                        break

                    affected = adapter.delete_by_keys(conn, table_name, pk_columns, keys)
                    deleted += affected
                    batches += 1
                    after = keys[-1]

                    elapsed = time.time() - start_time
                    rate = int(deleted / elapsed) if elapsed > 0 else 0
                    eta = int((target - deleted) / rate) if rate > 0 else 0

                    await task_manager.put_event(task_id, {
                        "stage": "deleting",
                        "deleted": deleted,
                        "total": total,
                        "target": target,
                        "progress": min(100, int(deleted / target * 100)) if target else 100,
                        "rate": rate,
                        "eta_seconds": eta,
                        "batches": batches,
                    })

            cancelled = task_manager.begin_finishing(task_id)
            # 终止后不再做全表统计，直接保存已提交的实际行数。
            remaining_after = None if cancelled else adapter.count_table(conn, table_name, where_clause)
            truncated = bool(not cancelled and max_rows and remaining_after > 0)
            status = "cancelled" if cancelled else "completed"
            duration_ms = int((time.time() - start_time) * 1000)
            if cancelled:
                message = f"删除已终止：已删除 {deleted:,} 行，已提交的数据不会恢复。"
            else:
                message = f"删除完成：共删除 {deleted:,} 行，耗时 {duration_ms / 1000:.1f} 秒"
                if truncated:
                    message += (f"，因达到上限 {max_rows:,} 行而提前停止，"
                                f"表中仍剩 {remaining_after:,} 行符合条件的记录")

            result = {
                "stage": status,
                "deleted": deleted,
                "total": total,
                "target": target,
                "progress": min(100, int(deleted / target * 100)) if target else 0,
                "remaining_after": remaining_after,
                "batches": batches,
                "duration_ms": duration_ms,
                "truncated": truncated,
                "message": message,
            }
            await DeleteService._save_history(
                conn_id=conn_id,
                conn_name=config["name"],
                db_type=config["db_type"],
                table_name=table_name,
                where_clause=where_clause,
                matched_rows=total,
                rows_deleted=deleted,
                batches=batches,
                duration_ms=duration_ms,
                status="cancelled" if cancelled else "success",
                truncated=truncated,
            )

        except Exception as e:
            task_manager.begin_finishing(task_id)
            status = "failed"
            error_msg = str(e)
            result = {
                "stage": "error",
                "message": f"删除失败: {error_msg}（已删除 {deleted:,} 行）",
            }
            try:
                await DeleteService._save_history(
                    conn_id=conn_id,
                    conn_name=config["name"],
                    db_type=config["db_type"],
                    table_name=table_name,
                    where_clause=where_clause,
                    matched_rows=total,
                    rows_deleted=deleted,
                    batches=batches,
                    duration_ms=int((time.time() - start_time) * 1000),
                    status="failed",
                    error_message=error_msg,
                )
            except Exception:
                pass

        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

        task_manager.update_status(task_id, status=status, stage=result["stage"], result=result)
        await task_manager.put_event(task_id, result)
        task_manager.expire_task(task_id, delay=300)

    # ---------------- 审计记录 ----------------

    @staticmethod
    async def _save_history(
        conn_id: int,
        conn_name: str,
        db_type: str,
        table_name: str,
        where_clause: Optional[str],
        matched_rows: int,
        rows_deleted: int,
        batches: int,
        duration_ms: int,
        status: str,
        truncated: bool = False,
        error_message: Optional[str] = None,
    ):
        """保存删除审计记录（删除是破坏性操作，必须留痕）"""
        import aiosqlite
        async with aiosqlite.connect(get_db_path()) as db:
            await db.execute("""
                INSERT INTO delete_history (
                    connection_id, connection_name, db_type, table_name,
                    where_clause, matched_rows, rows_deleted, batches,
                    duration_ms, status, truncated, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                conn_id, conn_name, db_type, table_name, where_clause,
                matched_rows, rows_deleted, batches, duration_ms, status,
                1 if truncated else 0, error_message,
            ))
            await db.commit()

    @staticmethod
    async def get_task_status(task_id: str) -> Optional[Dict]:
        status = task_manager.get_status(task_id)
        return status if status and status.get("task_type") == "delete" else None

    @staticmethod
    async def get_task_event(task_id: str) -> Optional[Dict]:
        return await task_manager.get_event(task_id)
