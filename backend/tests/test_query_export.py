"""数据查询与导出回归测试,仅使用临时 SQLite 数据库。"""
import csv
import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.responses import FileResponse

import db
from adapters.base import ConnectionConfig
from adapters.sqlite_adapter import SQLiteAdapter
from models import QueryRequest
from routers import query as query_routes
from services import ConnectionService, QueryService


class QueryExportTests(IsolatedAsyncioTestCase):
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
            'name': '查询测试', 'db_type': 'sqlite', 'env_tag': 'test',
            'password': '', 'db_name': self.config.db_name,
        })
        with closing(self.adapter.get_connection(self.config)) as conn, conn:
            conn.execute(
                'CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, '
                'price NUMERIC, blob_col BLOB)'
            )
            conn.executemany(
                'INSERT INTO items (id, name, price, blob_col) VALUES (?, ?, ?, ?)',
                [(i, f'name-{i}', i * 1.5, b'\x00\x01' if i == 1 else None)
                 for i in range(1, 6)]
            )

    def test_rejects_non_readonly_statements(self):
        statements = (
            'DELETE FROM items',
            'UPDATE items SET name = 1',
            'INSERT INTO items VALUES (1)',
            'DROP TABLE items',
            'TRUNCATE TABLE items',
            'WITH x AS (SELECT 1) DELETE FROM items',
            'SELECT 1; DELETE FROM items',
            'SELECT * INTO backup_items FROM items',
            '',
            '   ',
        )
        for sql in statements:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                QueryService.validate_sql(sql)

    def test_accepts_readonly_statements_and_keeps_literals(self):
        for sql in ('SELECT * FROM items',
                    'select 1',
                    'WITH x AS (SELECT 1) SELECT * FROM x',
                    'EXPLAIN SELECT 1',
                    "SELECT id FROM items WHERE name = 'a;b' -- 注释\n"):
            with self.subTest(sql=sql):
                cleaned = QueryService.validate_sql(sql)
                self.assertFalse(cleaned.endswith(';'))
                # 字面量中的内容不应被改动
                if 'a;b' in sql:
                    self.assertIn("'a;b'", cleaned)

    async def test_run_query_truncates_at_limit(self):
        result = await QueryService.run_query(
            self.connection_id, 'SELECT id, name FROM items ORDER BY id', limit=3
        )
        self.assertEqual(result['columns'], ['id', 'name'])
        self.assertEqual([row['id'] for row in result['rows']], [1, 2, 3])
        self.assertEqual(result['returned'], 3)
        self.assertTrue(result['truncated'])

    async def test_run_query_without_truncation(self):
        result = await QueryService.run_query(
            self.connection_id, 'SELECT id FROM items ORDER BY id', limit=100
        )
        self.assertEqual(result['returned'], 5)
        self.assertFalse(result['truncated'])

    async def test_export_csv_writes_bom_header_and_all_rows(self):
        path, row_count = await QueryService.export_csv(
            self.connection_id,
            'SELECT id, name, price, blob_col FROM items ORDER BY id',
        )
        self.addCleanup(QueryService.cleanup_file, path)
        self.assertEqual(row_count, 5)

        with open(path, 'rb') as handle:
            self.assertEqual(handle.read(3), b'\xef\xbb\xbf')  # UTF-8 BOM

        with open(path, 'r', encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], ['id', 'name', 'price', 'blob_col'])
        self.assertEqual(len(rows), 6)  # 表头 + 5 行
        self.assertEqual(rows[1][1], 'name-1')
        self.assertEqual(rows[3][2], '4.5')       # NUMERIC 定点输出
        self.assertEqual(rows[1][3], 'AAE=')      # BLOB 转 base64
        self.assertEqual(rows[2][3], '')          # NULL 转空字符串

    async def test_export_all_rows_ignores_preview_limit(self):
        """导出不受预览 limit 影响,全量写出"""
        _, row_count = await QueryService.export_csv(
            self.connection_id, 'SELECT id FROM items ORDER BY id'
        )
        self.assertEqual(row_count, 5)

    async def test_invalid_sql_does_not_leave_temp_file(self):
        import tempfile as _tempfile
        created = []
        original_mkstemp = _tempfile.mkstemp

        def spy_mkstemp(*args, **kwargs):
            result = original_mkstemp(*args, **kwargs)
            created.append(result[1])
            return result

        with patch.object(_tempfile, 'mkstemp', spy_mkstemp):
            with self.assertRaises(ValueError):
                await QueryService.export_csv(self.connection_id, 'DELETE FROM items')
        self.assertEqual(created, [])  # 校验失败时不应创建临时文件

    # ---------- 路由层 ----------

    async def test_query_route_returns_rows(self):
        response = await query_routes.run_query(
            QueryRequest(connection_id=self.connection_id,
                         sql='SELECT id FROM items ORDER BY id', limit=2)
        )
        self.assertEqual(response.returned, 2)
        self.assertTrue(response.truncated)

    async def test_query_route_maps_write_sql_to_400(self):
        with self.assertRaises(HTTPException) as ctx:
            await query_routes.run_query(
                QueryRequest(connection_id=self.connection_id, sql='DELETE FROM items')
            )
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_export_route_streams_csv_and_cleans_up(self):
        response = await query_routes.export_query(
            QueryRequest(connection_id=self.connection_id,
                         sql='SELECT id, name FROM items ORDER BY id')
        )
        self.assertIsInstance(response, FileResponse)
        self.assertEqual(response.headers['x-row-count'], '5')
        self.assertIn('attachment', response.headers['content-disposition'])
        self.assertTrue(response.path.endswith('.csv'))

        with open(response.path, 'rb') as handle:
            self.assertEqual(handle.read(3), b'\xef\xbb\xbf')

        await response.background()  # 触发临时文件清理
        self.assertFalse(os.path.exists(response.path))
