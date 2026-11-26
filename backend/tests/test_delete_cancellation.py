"""分批删除终止回归测试（只操作临时 SQLite 数据库）。"""
import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from fastapi import HTTPException

import db
from adapters.sqlite_adapter import SQLiteAdapter
from models import DeleteRequest
from routers.delete import cancel_delete, delete_stream, get_delete_status, start_delete
from services import ConnectionService, HistoryService, task_manager


class DeleteCancellationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        path = Path(temp_dir.name)
        db_patch = patch.object(db, "DB_PATH", path / "etl_web.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        await db.init_db()
        self.data_path = path / "data.db"
        with closing(sqlite3.connect(self.data_path)) as conn, conn:
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
            conn.executemany("INSERT INTO items VALUES (?)", [(i,) for i in range(1, 7)])
        self.conn_id = await ConnectionService.create_connection({
            "name": "删除测试", "db_type": "sqlite", "env_tag": "test",
            "password": "", "db_name": str(self.data_path),
        })

    async def start(self):
        response = await start_delete(DeleteRequest(
            connection_id=self.conn_id, table_name="items", where_clause="id > 0",
            batch_size=2, dry_run_confirmed=True,
        ))
        self.addCleanup(task_manager.remove_task, response.task_id)
        return response.task_id

    async def terminal_event(self, task_id):
        async def read_stream():
            stream = await delete_stream(task_id)
            return [json.loads(event.removeprefix("data: "))
                    async for event in stream.body_iterator if event.startswith("data: ")][-1]

        return await asyncio.wait_for(read_stream(), timeout=5)

    def remaining_ids(self):
        with closing(sqlite3.connect(self.data_path)) as conn:
            return [row[0] for row in conn.execute("SELECT id FROM items ORDER BY id")]

    async def assert_cancelled(self, task_id, deleted, batches):
        result = await self.terminal_event(task_id)
        self.assertEqual((result["stage"], result["deleted"], result["batches"]),
                         ("cancelled", deleted, batches))
        self.assertEqual((await get_delete_status(task_id))["result"], result)
        history = await HistoryService.list_history(status="cancelled", task_type="delete")
        self.assertEqual(history["total"], 1)
        audit = history["items"][0]
        self.assertEqual((audit["status"], audit["rows_deleted"], audit["batches"]),
                         ("cancelled", deleted, batches))

    async def test_can_cancel_before_worker_starts(self):
        task_id = await self.start()
        self.assertEqual((await cancel_delete(task_id))["status"], "cancelling")
        await self.assert_cancelled(task_id, deleted=0, batches=0)
        self.assertEqual(self.remaining_ids(), [1, 2, 3, 4, 5, 6])

    async def cancel_during(self, method, deleted, batches):
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = Event()
        original = getattr(SQLiteAdapter, method)

        def pause_batch(adapter, *args, **kwargs):
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(timeout=5):
                raise TimeoutError("测试未及时释放批次")
            return original(adapter, *args, **kwargs)

        with patch.object(SQLiteAdapter, method, pause_batch):
            task_id = await self.start()
            try:
                await asyncio.wait_for(entered.wait(), timeout=5)
                self.assertEqual((await cancel_delete(task_id))["status"], "cancelling")
                self.assertEqual((await cancel_delete(task_id))["status"], "cancelling")
            finally:
                release.set()
            await self.assert_cancelled(task_id, deleted, batches)

    async def test_cancel_during_key_query_does_not_start_delete(self):
        await self.cancel_during("fetch_keys", deleted=0, batches=0)
        self.assertEqual(self.remaining_ids(), [1, 2, 3, 4, 5, 6])

    async def test_cancel_during_delete_finishes_only_current_batch(self):
        await self.cancel_during("delete_by_keys", deleted=2, batches=1)
        self.assertEqual(self.remaining_ids(), [3, 4, 5, 6])

    async def test_late_cancel_leaves_completed_result_unchanged(self):
        task_id = await self.start()
        result = await self.terminal_event(task_id)
        self.assertEqual((result["stage"], result["deleted"]), ("completed", 6))
        self.assertEqual((await cancel_delete(task_id))["status"], "completed")
        self.assertEqual(self.remaining_ids(), [])

    async def test_delete_cancel_rejects_other_task_types(self):
        task_manager.create_task("sync-test")
        self.addCleanup(task_manager.remove_task, "sync-test")
        with self.assertRaises(HTTPException) as caught:
            await cancel_delete("sync-test")
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(task_manager.get_status("sync-test")["status"], "running")
