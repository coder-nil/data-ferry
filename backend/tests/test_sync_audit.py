"""同步失败审计回归测试，仅使用临时 SQLite 数据库。"""
import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import db
from services import ConnectionService, HistoryService, SyncService, task_manager


class SyncAuditTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        db_path = patch.object(db, 'DB_PATH', root / 'metadata.db')
        db_path.start()
        self.addCleanup(db_path.stop)
        await db.init_db()
        self.target_path = root / 'target.db'
        source_path = root / 'source.db'
        for path, ids in ((source_path, [(1,), (2,), (3,)]), (self.target_path, [(1,)])):
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute('CREATE TABLE items (id INTEGER PRIMARY KEY)')
                conn.executemany('INSERT INTO items VALUES (?)', ids)
        self.source_id = await self.create_source('源数据', source_path)
        self.target_id = await self.create_source('目标数据', self.target_path)

    async def create_source(self, name, path):
        return await ConnectionService.create_connection({
            'name': name, 'db_type': 'sqlite', 'env_tag': 'test', 'password': '',
            'db_name': str(path),
        })

    async def sync(self):
        async def terminal_event(task_id):
            while True:
                event = await SyncService.get_task_event(task_id)
                if event and event['stage'] in ('completed', 'error'):
                    return event

        with patch.object(SyncService, 'BATCH_SIZE', 2):
            task_id = await SyncService.start_sync(self.source_id, self.target_id, 'items')
            self.addCleanup(task_manager.remove_task, task_id)
            return await asyncio.wait_for(terminal_event(task_id), timeout=5)

    def reject_insert(self, row_id):
        with closing(sqlite3.connect(self.target_path)) as conn, conn:
            conn.execute(f'''
                CREATE TRIGGER reject_insert BEFORE INSERT ON items WHEN NEW.id = {row_id}
                BEGIN SELECT RAISE(ABORT, 'test constraint'); END;
            ''')

    def target_ids(self):
        with closing(sqlite3.connect(self.target_path)) as conn:
            return [row[0] for row in conn.execute('SELECT id FROM items ORDER BY id')]

    async def test_later_batch_failure_reports_committed_and_ignored_rows(self):
        self.reject_insert(3)
        result = await self.sync()
        self.assertEqual((result['stage'], result['copied'], result['rows_ignored']), ('error', 1, 1))
        self.assertIn('已提交 1 行，不会自动回滚', result['message'])
        self.assertEqual(self.target_ids(), [1, 2])

        history = await HistoryService.list_history(status='failed', task_type='sync')
        self.assertEqual(history['total'], 1)
        record = history['items'][0]
        self.assertEqual((record['rows_copied'], record['rows_ignored']), (1, 1))
        self.assertEqual((record['source_name'], record['target_name']), ('源数据', '目标数据'))
        self.assertEqual((record['source_count'], record['target_count_before']), (3, 1))
        self.assertIsNone(record['target_count_after'])
        self.assertIn('test constraint', record['error_message'])

    async def test_first_batch_failure_does_not_claim_partial_writes(self):
        self.reject_insert(2)
        result = await self.sync()
        self.assertEqual((result['stage'], result['copied']), ('error', 0))
        self.assertNotIn('不会自动回滚', result['message'])
        self.assertEqual(self.target_ids(), [1])
        history = await HistoryService.list_history(status='failed', task_type='sync')
        self.assertEqual(history['items'][0]['rows_copied'], 0)

    async def test_success_history_exists_when_terminal_event_is_sent(self):
        result = await self.sync()
        self.assertEqual((result['stage'], result['copied'], result['rows_ignored']), ('completed', 2, 1))
        self.assertTrue(result['history_saved'])
        history = await HistoryService.list_history(status='success', task_type='sync')
        self.assertEqual(history['total'], 1)
        self.assertEqual(history['items'][0]['target_count_after'], 3)

    async def test_history_write_failure_does_not_report_data_sync_failure(self):
        with patch.object(SyncService, '_save_history', side_effect=OSError('test history error')):
            with self.assertLogs('services.sync_service', level='ERROR'):
                result = await self.sync()
        self.assertEqual((result['stage'], result['copied']), ('completed', 2))
        self.assertFalse(result['history_saved'])
        self.assertIn('历史记录保存失败', result['message'])
        self.assertEqual(self.target_ids(), [1, 2, 3])
