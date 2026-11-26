"""SQLite 数据库初始化"""
import aiosqlite
import os
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data_ferry.db"


async def get_db():
    """获取数据库连接"""
    return await aiosqlite.connect(DB_PATH)


async def init_db():
    """初始化数据库

    schema.sql 全部使用 CREATE ... IF NOT EXISTS，因此可以幂等重复执行，
    便于已存在的库平滑升级（新增表会自动补齐）。
    """
    async with aiosqlite.connect(DB_PATH) as db:
        schema_path = Path(__file__).parent / "schema.sql"
        with open(schema_path, "r") as f:
            schema = f.read()
        
        # 分隔并执行每个 CREATE TABLE 语句
        for statement in schema.split(";"):
            statement = statement.strip()
            if statement:
                await db.execute(statement)
        
        await db.commit()


def get_db_path():
    """获取数据库路径"""
    return str(DB_PATH)