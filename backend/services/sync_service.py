"""同步执行服务"""
import asyncio
import logging
import time
import uuid
from typing import Dict, Optional

from adapters import get_adapter, build_connection_config
from services.connection_service import ConnectionService
from services.task_manager import task_manager
from db import get_db_path


logger = logging.getLogger(__name__)


class SyncService:
    """同步服务"""
    
    BATCH_SIZE = 1000
    
    @staticmethod
    async def start_sync(
        source_id: int,
        target_id: int,
        table_name: str,
        target_table: Optional[str] = None,
        where_clause: Optional[str] = None,
    ) -> str:
        """启动同步任务"""
        task_id = str(uuid.uuid4())
        task_manager.create_task(task_id)
        
        # 同步数据库驱动会阻塞事件循环，放到独立线程执行，保证 SSE 能持续发送事件
        asyncio.create_task(
            asyncio.to_thread(
                asyncio.run,
                SyncService._do_sync(
                    task_id, source_id, target_id, table_name,
                    target_table or table_name, where_clause
                )
            )
        )
        
        return task_id
    
    @staticmethod
    async def _do_sync(
        task_id: str,
        source_id: int,
        target_id: int,
        table_name: str,
        target_table: str,
        where_clause: Optional[str],
    ):
        """执行同步"""
        source_conn_obj = None
        target_conn_obj = None
        source_config = target_config = None
        source_count = target_count_before = target_count_after = None
        copied = rows_ignored = 0
        error_msg = None
        start_time = time.time()
        
        try:
            # 获取数据源配置
            source_config = await ConnectionService.get_connection_with_password(source_id)
            target_config = await ConnectionService.get_connection_with_password(target_id)
            
            if not source_config or not target_config:
                raise ValueError("数据源不存在")
            
            await task_manager.put_event(task_id, {
                "stage": "preparing",
                "message": "准备同步..."
            })
            
            # 获取适配器
            source_adapter = get_adapter(source_config["db_type"])
            target_adapter = get_adapter(target_config["db_type"])
            
            source_conn_config = build_connection_config(source_config)
            target_conn_config = build_connection_config(target_config)
            
            # 连接数据库
            source_conn_obj = source_adapter.get_connection(source_conn_config)
            target_conn_obj = target_adapter.get_connection(target_conn_config)
            
            await task_manager.put_event(task_id, {
                "stage": "counting",
                "message": "统计行数..."
            })
            
            # 统计源表行数
            source_count = source_adapter.count_table(source_conn_obj, table_name, where_clause)
            target_count_before = target_adapter.count_table(target_conn_obj, target_table)
            
            await task_manager.put_event(task_id, {
                "stage": "counting",
                "source_count": source_count,
                "target_count": target_count_before,
                "message": f"源表: {source_count} 行, 目标表: {target_count_before} 行"
            })
            
            # 获取共同字段
            source_columns = source_adapter.get_columns(source_conn_obj, table_name)
            target_columns = target_adapter.get_columns(target_conn_obj, target_table)
            
            source_names = {col.name for col in source_columns}
            target_names = {col.name for col in target_columns}
            common_columns = sorted(source_names & target_names)
            
            if not common_columns:
                raise ValueError("源表和目标表没有共同字段")

            # 单线程批量拷贝
            offset = 0
            
            while True:
                # 读取一批数据
                rows = source_adapter.fetch_batch(
                    source_conn_obj, table_name, common_columns,
                    where_clause, offset, SyncService.BATCH_SIZE
                )
                
                if not rows:
                    break
                
                # 提取值（转成 tuple）
                values = []
                for row in rows:
                    values.append(tuple(row.get(col) for col in common_columns))
                
                # 写入目标表
                inserted = target_adapter.insert_batch(
                    target_conn_obj, target_table, common_columns, values
                )
                
                copied += inserted
                rows_ignored += len(rows) - inserted
                offset += len(rows)
                
                # 计算进度
                progress = min(100, int(offset / source_count * 100)) if source_count > 0 else 100
                
                # 计算速率
                current_time = time.time()
                elapsed = current_time - start_time
                rate = int(copied / elapsed) if elapsed > 0 else 0
                remaining = (source_count - copied) / rate if rate > 0 else 0
                
                # 发送进度事件
                await task_manager.put_event(task_id, {
                    "stage": "copying",
                    "progress": progress,
                    "copied": copied,
                    "total": source_count,
                    "rate": rate,
                    "eta_seconds": int(remaining),
                    "rows_ignored": rows_ignored,
                })
            
            # 同步完成
            target_count_after = target_adapter.count_table(target_conn_obj, target_table)
        except Exception as exc:
            error_msg = str(exc) or type(exc).__name__
        finally:
            for connection in (source_conn_obj, target_conn_obj):
                if connection is not None:
                    try:
                        connection.close()
                    except Exception:
                        pass

        # 适配器按批次提交；失败时只统计已经返回成功的批次。
        # 若任务提前结束，未取得的总行数保留为空，不用 0 代替。
        duration_ms = int((time.time() - start_time) * 1000)
        history_saved = True
        try:
            await SyncService._save_history(
                source_id=source_id,
                target_id=target_id,
                source_name=(source_config or {}).get("name", "Unknown"),
                target_name=(target_config or {}).get("name", "Unknown"),
                source_db_type=(source_config or {}).get("db_type", "unknown"),
                target_db_type=(target_config or {}).get("db_type", "unknown"),
                table_name=table_name,
                target_table=target_table,
                where_clause=where_clause,
                source_count=source_count,
                target_count_before=target_count_before,
                target_count_after=target_count_after,
                rows_copied=copied,
                rows_ignored=rows_ignored,
                duration_ms=duration_ms,
                status="failed" if error_msg else "success",
                error_message=error_msg,
            )
        except Exception:
            history_saved = False
            logger.exception("同步历史保存失败，任务 ID：%s", task_id)

        result = {
            "copied": copied,
            "rows_ignored": rows_ignored,
            "total": source_count,
            "duration_ms": duration_ms,
            "target_count_after": target_count_after,
            "history_saved": history_saved,
        }
        if error_msg:
            message = f"同步失败: {error_msg}"
            if copied:
                message += f"（已提交 {copied:,} 行，不会自动回滚）"
            if not history_saved:
                message += "；历史记录保存失败"
            await task_manager.put_event(task_id, {**result, "stage": "error", "message": message})
            task_manager.fail_task(task_id, message)
        else:
            message = f"同步完成: 复制 {copied} 行, 忽略 {rows_ignored} 行"
            if not history_saved:
                message += "；历史记录保存失败"
            await task_manager.put_event(task_id, {
                **result, "stage": "completed", "progress": 100, "message": message,
            })
            task_manager.complete_task(task_id)
    
    @staticmethod
    async def _save_history(
        source_id: int,
        target_id: int,
        source_name: str,
        target_name: str,
        source_db_type: str,
        target_db_type: str,
        table_name: str,
        target_table: str,
        where_clause: Optional[str],
        source_count: Optional[int],
        target_count_before: Optional[int],
        target_count_after: Optional[int],
        rows_copied: int,
        rows_ignored: int,
        duration_ms: int,
        status: str,
        error_message: Optional[str] = None,
    ):
        """保存同步历史"""
        import aiosqlite
        async with aiosqlite.connect(get_db_path()) as db:
            await db.execute("""
                INSERT INTO sync_history (
                    source_id, target_id, source_name, target_name,
                    source_db_type, target_db_type, table_name, target_table,
                    where_clause, source_count, target_count_before,
                    target_count_after, rows_copied, rows_ignored,
                    duration_ms, status, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                source_id, target_id, source_name, target_name,
                source_db_type, target_db_type, table_name, target_table,
                where_clause, source_count, target_count_before,
                target_count_after, rows_copied, rows_ignored,
                duration_ms, status, error_message
            ))
            await db.commit()
    
    @staticmethod
    async def get_task_status(task_id: str) -> Optional[Dict]:
        """获取任务状态"""
        return task_manager.get_status(task_id)
    
    @staticmethod
    async def get_task_event(task_id: str) -> Optional[Dict]:
        """获取任务事件"""
        return await task_manager.get_event(task_id)