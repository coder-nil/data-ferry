"""数据源管理服务"""
import base64
import aiosqlite
from typing import List, Optional, Dict
from datetime import datetime

from db import get_db, get_db_path


# 密码简单混淆（base64）
def encode_password(pwd: str) -> str:
    if not pwd:
        return ""
    return base64.b64encode(pwd.encode()).decode()


def decode_password(encoded: str) -> str:
    if not encoded:
        return ""
    try:
        return base64.b64decode(encoded.encode()).decode()
    except Exception:
        return ""


SUPPORTED_DB_TYPES = ['mysql', 'postgresql', 'sqlserver', 'oracle', 'sqlite']
SUPPORTED_ENV_TAGS = ['dev', 'test', 'staging', 'prod']


class ConnectionService:
    """数据源管理服务"""
    
    @staticmethod
    async def list_connections(
        env_tag: Optional[str] = None,
        db_type: Optional[str] = None,
    ) -> Dict:
        """列出所有数据源"""
        async with aiosqlite.connect(get_db_path()) as db:
            db.row_factory = aiosqlite.Row
            
            conditions_sql = []
            params = []
            
            if env_tag:
                conditions_sql.append("env_tag = ?")
                params.append(env_tag)
            
            if db_type:
                conditions_sql.append("db_type = ?")
                params.append(db_type)
            
            where_clause = " WHERE " + " AND ".join(conditions_sql) if conditions_sql else ""
            sql = f"SELECT * FROM connections{where_clause} ORDER BY env_tag, name"
            
            async with db.execute(sql, params) as cursor:
                rows = await cursor.fetchall()
            
            connections = []
            for row in rows:
                row_dict = dict(row)
                connections.append({
                    "id": row_dict["id"],
                    "name": row_dict["name"],
                    "db_type": row_dict["db_type"],
                    "env_tag": row_dict["env_tag"],
                    "host": row_dict["host"],
                    "port": row_dict["port"],
                    "user": row_dict["user"],
                    "db_name": row_dict["db_name"],
                    "charset": row_dict["charset"],
                    "description": row_dict["description"],
                    "created_at": row_dict["created_at"],
                    "updated_at": row_dict["updated_at"],
                })
            
            return {
                "connections": connections,
                "env_tags": SUPPORTED_ENV_TAGS,
                "db_types": SUPPORTED_DB_TYPES,
            }
    
    @staticmethod
    async def get_connection(conn_id: int, with_password: bool = False) -> Optional[Dict]:
        """获取单个数据源详情"""
        async with aiosqlite.connect(get_db_path()) as db:
            db.row_factory = aiosqlite.Row
            
            async with db.execute(
                "SELECT * FROM connections WHERE id = ?", (conn_id,)
            ) as cursor:
                row = await cursor.fetchone()
            
            if not row:
                return None
            
            result = dict(row)
            if not with_password:
                # 不返回密码字段
                result.pop("password", None)
            return result
    
    @staticmethod
    async def create_connection(data: dict) -> int:
        """创建数据源"""
        async with aiosqlite.connect(get_db_path()) as db:
            try:
                cursor = await db.execute("""
                    INSERT INTO connections (
                        name, db_type, env_tag, host, port, user, password,
                        db_name, charset, description
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    data["name"],
                    data["db_type"],
                    data["env_tag"],
                    data.get("host"),
                    data.get("port"),
                    data.get("user"),
                    encode_password(data["password"]),
                    data["db_name"],
                    data.get("charset"),
                    data.get("description"),
                ))
                await db.commit()
                return cursor.lastrowid
            except aiosqlite.IntegrityError as e:
                raise ValueError(f"配置名称已存在: {data['name']}")
    
    @staticmethod
    async def update_connection(conn_id: int, data: dict) -> bool:
        """更新数据源"""
        # 先获取现有数据
        existing = await ConnectionService.get_connection(conn_id, with_password=True)
        if not existing:
            return False
        
        # 合并数据
        update_fields = []
        update_values = []
        
        for key in ["name", "db_type", "env_tag", "host", "port", "user",
                    "db_name", "charset", "description"]:
            if key in data and data[key] is not None:
                update_fields.append(f"{key} = ?")
                update_values.append(data[key])
        
        # 处理密码：如果提供则更新，否则保持原密码
        if "password" in data and data["password"]:
            update_fields.append("password = ?")
            update_values.append(encode_password(data["password"]))
        
        if not update_fields:
            return True
        
        # 更新 updated_at
        update_fields.append("updated_at = CURRENT_TIMESTAMP")
        update_values.append(conn_id)
        
        async with aiosqlite.connect(get_db_path()) as db:
            try:
                await db.execute(
                    f"UPDATE connections SET {', '.join(update_fields)} WHERE id = ?",
                    update_values
                )
                await db.commit()
            except aiosqlite.IntegrityError as e:
                if str(e) == "UNIQUE constraint failed: connections.name":
                    raise ValueError(f"配置名称已存在: {data['name']}") from e
                raise
        
        return True
    
    @staticmethod
    async def delete_connection(conn_id: int) -> bool:
        """删除数据源"""
        async with aiosqlite.connect(get_db_path()) as db:
            cursor = await db.execute(
                "DELETE FROM connections WHERE id = ?", (conn_id,)
            )
            await db.commit()
            return cursor.rowcount > 0
    
    @staticmethod
    async def get_connection_with_password(conn_id: int) -> Optional[Dict]:
        """获取带密码的数据源（用于连接数据库）"""
        async with aiosqlite.connect(get_db_path()) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM connections WHERE id = ?", (conn_id,)
            ) as cursor:
                row = await cursor.fetchone()
            
            if not row:
                return None
            
            result = dict(row)
            # 解码密码
            result["password"] = decode_password(result.get("password", ""))
            return result