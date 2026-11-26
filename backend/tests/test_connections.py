"""数据源重命名回归测试。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from fastapi import HTTPException

import db
from models import ConnectionUpdate
from routers.connections import update_connection
from services import ConnectionService


class ConnectionRenameTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        db_path_patch = patch.object(db, "DB_PATH", Path(temp_dir.name) / "etl_web.db")
        db_path_patch.start()
        self.addCleanup(db_path_patch.stop)
        await db.init_db()
        self.conn_id = await ConnectionService.create_connection({
            "name": "原配置",
            "db_type": "mysql",
            "env_tag": "dev",
            "host": "localhost",
            "user": "test",
            "password": "test-password",
            "db_name": "test_db",
        })

    async def test_rename_keeps_id_and_password(self):
        result = await update_connection(self.conn_id, ConnectionUpdate(name="新配置"))

        self.assertEqual(result["id"], self.conn_id)
        self.assertEqual(result["name"], "新配置")
        self.assertNotIn("password", result)
        stored = await ConnectionService.get_connection_with_password(self.conn_id)
        self.assertEqual(stored["password"], "test-password")

    async def test_duplicate_name_returns_400_without_changing_configuration(self):
        await ConnectionService.create_connection({
            "name": "已有配置",
            "db_type": "sqlite",
            "env_tag": "test",
            "password": "",
            "db_name": "test.db",
        })
        before = await ConnectionService.get_connection_with_password(self.conn_id)

        with self.assertRaises(HTTPException) as caught:
            await update_connection(
                self.conn_id, ConnectionUpdate(name="已有配置", description="不会保存")
            )

        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.detail, "配置名称已存在: 已有配置")
        self.assertEqual(
            await ConnectionService.get_connection_with_password(self.conn_id), before
        )

    async def test_saving_current_name_succeeds(self):
        result = await update_connection(
            self.conn_id, ConnectionUpdate(name="原配置", description="新描述")
        )

        self.assertEqual(result["name"], "原配置")
        self.assertEqual(result["description"], "新描述")

    async def test_missing_connection_returns_404(self):
        with self.assertRaises(HTTPException) as caught:
            await update_connection(self.conn_id + 1, ConnectionUpdate(name="新配置"))

        self.assertEqual(caught.exception.status_code, 404)
