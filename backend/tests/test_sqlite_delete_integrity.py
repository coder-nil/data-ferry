"""SQLite 删除完整性回归测试，仅使用临时数据库。"""
import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch

import db
from adapters.base import ConnectionConfig
from adapters.sqlite_adapter import SQLiteAdapter
from services import ConnectionService, DeleteService, task_manager


class SQLiteDeleteIntegrityTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        db_path = patch.object(db, 'DB_PATH', root / 'metadata.db')
        db_path.start()
        self.addCleanup(db_path.stop)
        await db.init_db()
        self.config = ConnectionConfig(db_name=str(root / 'data.db'))
        self.adapter = SQLiteAdapter()
        self.connection_id = await ConnectionService.create_connection({
            'name': '测试数据', 'db_type': 'sqlite', 'env_tag': 'test',
            'password': '', 'db_name': self.config.db_name,
        })

    async def test_default_batch_deletes_composite_keys_across_pages(self):
        with closing(self.adapter.get_connection(self.config)) as conn, conn:
            conn.execute('CREATE TABLE "daily records" ("group" INTEGER, seq INTEGER, '
                         'PRIMARY KEY ("group", seq)) WITHOUT ROWID')
            conn.executemany('INSERT INTO "daily records" VALUES (?, ?)',
                             [(i // 400, i) for i in range(1005)])

        kwargs = dict(conn_id=self.connection_id, table_name='daily records', where_clause='seq < 1003')
        preview = await DeleteService.preview(**kwargs)
        self.assertTrue(preview['can_delete'])
        self.assertEqual(preview['will_delete'], 1003)
        task_id = await DeleteService.start_delete(**kwargs, dry_run_confirmed=True)
        self.addCleanup(task_manager.remove_task, task_id)

        async def terminal_event():
            while True:
                event = await DeleteService.get_task_event(task_id)
                if event and event['stage'] in ('completed', 'error'):
                    return event

        result = await asyncio.wait_for(terminal_event(), timeout=5)
        self.assertEqual((result['stage'], result.get('deleted'), result.get('batches')),
                         ('completed', 1003, 2), result)
        with closing(self.adapter.get_connection(self.config)) as conn:
            self.assertEqual([row[0] for row in conn.execute('SELECT seq FROM "daily records" ORDER BY seq')],
                             [1003, 1004])

    async def test_nullable_primary_keys_cannot_start_a_delete(self):
        with closing(self.adapter.get_connection(self.config)) as conn, conn:
            conn.execute('CREATE TABLE nullable_text (id TEXT PRIMARY KEY)')
            conn.execute('CREATE TABLE nullable_integer (id INTEGER PRIMARY KEY DESC)')
            conn.execute("INSERT INTO nullable_text VALUES (NULL), ('retained')")
            conn.execute('INSERT INTO nullable_integer VALUES (NULL), (1)')

        for table in ('nullable_text', 'nullable_integer'):
            with self.subTest(table=table):
                args = (self.connection_id, table, 'id IS NULL OR id IS NOT NULL')
                preview = await DeleteService.preview(*args)
                self.assertEqual(preview['matched_rows'], 2)
                self.assertEqual(preview['primary_key_columns'], ['id'])
                self.assertFalse(preview['can_delete'])
                self.assertEqual(preview['will_delete'], 0)
                self.assertTrue(any('非空' in warning for warning in preview['warnings']))
                with self.assertRaisesRegex(ValueError, '非空'):
                    await DeleteService.start_delete(*args, dry_run_confirmed=True)
                with closing(self.adapter.get_connection(self.config)) as conn:
                    self.assertEqual(self.adapter.count_table(conn, table), 2)

    def test_delete_respects_cascade_and_restrict(self):
        with closing(self.adapter.get_connection(self.config)) as conn:
            conn.executescript('''
                CREATE TABLE parents (id INTEGER PRIMARY KEY);
                CREATE TABLE cascade_children (id INTEGER REFERENCES parents(id) ON DELETE CASCADE);
                CREATE TABLE protected_children (id INTEGER REFERENCES parents(id) ON DELETE RESTRICT);
                INSERT INTO parents VALUES (1), (2);
                INSERT INTO cascade_children VALUES (1);
                INSERT INTO protected_children VALUES (2);
            ''')
            self.assertEqual(self.adapter.delete_by_keys(conn, 'parents', ['id'], [(1,)]), 1)
            self.assertEqual(self.adapter.count_table(conn, 'cascade_children'), 0)
            with self.assertRaises(sqlite3.IntegrityError):
                self.adapter.delete_by_keys(conn, 'parents', ['id'], [(2,)])
            self.assertEqual(self.adapter.count_table(conn, 'parents'), 1)
            self.assertEqual(self.adapter.count_table(conn, 'protected_children'), 1)

    @skipUnless(hasattr(sqlite3.Connection, 'setlimit'), '运行时不能设置绑定变量上限')
    def test_split_statements_roll_back_the_whole_batch_on_error(self):
        with closing(self.adapter.get_connection(self.config)) as conn:
            conn.executescript('''
                CREATE TABLE items (a INTEGER NOT NULL, b INTEGER NOT NULL, PRIMARY KEY (a, b));
                INSERT INTO items VALUES (1, 1), (1, 2), (1, 3);
                CREATE TRIGGER reject_last BEFORE DELETE ON items WHEN OLD.b = 3
                BEGIN SELECT RAISE(ABORT, 'protected'); END;
            ''')
            conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 4)
            keys = [(1, 1), (1, 2), (1, 3)]
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'protected'):
                self.adapter.delete_by_keys(conn, 'items', ['a', 'b'], keys)
            self.assertEqual(self.adapter.count_table(conn, 'items'), 3)
            conn.execute('DROP TRIGGER reject_last')
            self.assertEqual(self.adapter.delete_by_keys(conn, 'items', ['a', 'b'], keys), 3)
