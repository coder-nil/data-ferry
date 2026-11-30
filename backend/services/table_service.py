"""表分析服务"""
import time
from typing import List, Dict, Optional, Tuple

from adapters import get_adapter, build_connection_config
from adapters.base import ColumnInfo, normalize_type, types_compatible
from services.connection_service import ConnectionService


class TableService:
    """表分析服务"""
    
    # 跨数据库类型兼容性说明
    TYPE_MAPPING_NOTES = {
        ("mysql", "postgresql"): [
            "MySQL `int` -> PostgreSQL `integer` (兼容)",
            "MySQL `varchar(n)` -> PostgreSQL `character varying(n)` (兼容)",
            "MySQL `datetime` -> PostgreSQL `timestamp without time zone` (需注意时区)",
            "MySQL `bigint` -> PostgreSQL `bigint` (兼容)",
            "MySQL `tinyint` -> PostgreSQL `smallint` (可能丢失数据)",
        ],
        ("mysql", "sqlserver"): [
            "MySQL `int` -> SQL Server `int` (兼容)",
            "MySQL `varchar(n)` -> SQL Server `nvarchar(n)` (兼容)",
            "MySQL `datetime` -> SQL Server `datetime` (兼容)",
            "MySQL `bigint` -> SQL Server `bigint` (兼容)",
            "MySQL `tinyint` -> SQL Server `tinyint` (兼容)",
        ],
        ("postgresql", "mysql"): [
            "PostgreSQL `integer` -> MySQL `int` (兼容)",
            "PostgreSQL `character varying` -> MySQL `varchar` (兼容)",
            "PostgreSQL `timestamp without time zone` -> MySQL `datetime` (需注意时区)",
            "PostgreSQL `bigint` -> MySQL `bigint` (兼容)",
        ],
        ("postgresql", "sqlserver"): [
            "PostgreSQL `integer` -> SQL Server `int` (兼容)",
            "PostgreSQL `character varying` -> SQL Server `nvarchar` (兼容)",
            "PostgreSQL `timestamp` -> SQL Server `datetime` (兼容)",
        ],
    }
    
    @staticmethod
    async def get_tables(conn_id: int) -> List[str]:
        """获取数据源的所有表"""
        config = await ConnectionService.get_connection_with_password(conn_id)
        if not config:
            raise ValueError(f"数据源不存在: {conn_id}")
        
        adapter = get_adapter(config["db_type"])
        conn_config = build_connection_config(config)
        
        conn = adapter.get_connection(conn_config)
        try:
            tables = adapter.get_tables(conn)
            return sorted(tables)
        finally:
            conn.close()
    
    @staticmethod
    async def get_columns(conn_id: int, table_name: str) -> List[Dict]:
        """获取指定表的字段信息(用于查询编辑器的补全提示)"""
        config = await ConnectionService.get_connection_with_password(conn_id)
        if not config:
            raise ValueError(f"数据源不存在: {conn_id}")

        adapter = get_adapter(config["db_type"])
        conn_config = build_connection_config(config)

        conn = adapter.get_connection(conn_config)
        try:
            columns = adapter.get_columns(conn, table_name)
            if not columns:
                # 表不存在或无字段时明确报错,避免前端静默拿不到补全
                raise ValueError(f"表不存在或无字段: {table_name}")
            return [
                {
                    "name": col.name,
                    "type": col.type,
                    "nullable": col.nullable,
                    "default": col.default,
                    "key": col.key,
                    "extra": col.extra,
                }
                for col in columns
            ]
        finally:
            conn.close()

    @staticmethod
    async def analyze_diff(
        source_id: int,
        target_id: int,
        table_name: str,
        target_table: Optional[str] = None,
        where: Optional[str] = None,
    ) -> Dict:
        """分析两个数据源之间表的差异(带 WHERE 条件时统计的是满足条件的行数)"""
        target_table = target_table or table_name
        # 获取数据源配置
        source_config = await ConnectionService.get_connection(source_id)
        target_config = await ConnectionService.get_connection(target_id)
        
        if not source_config or not target_config:
            raise ValueError("数据源不存在")
        
        source_config_full = await ConnectionService.get_connection_with_password(source_id)
        target_config_full = await ConnectionService.get_connection_with_password(target_id)
        
        source_adapter = get_adapter(source_config["db_type"])
        target_adapter = get_adapter(target_config["db_type"])
        
        source_conn_config = build_connection_config(source_config_full)
        target_conn_config = build_connection_config(target_config_full)
        
        # 连接数据库
        source_conn = source_adapter.get_connection(source_conn_config)
        target_conn = target_adapter.get_connection(target_conn_config)
        
        try:
            # 获取字段信息
            source_columns = source_adapter.get_columns(source_conn, table_name)
            target_columns = target_adapter.get_columns(target_conn, target_table)
            
            # 获取行数(带 WHERE 条件时统计满足条件的行数,否则为整表行数)
            source_count = source_adapter.count_table(source_conn, table_name, where)
            target_count = target_adapter.count_table(target_conn, target_table, where)
            
            # 分析差异
            source_names = {col.name for col in source_columns}
            target_names = {col.name for col in target_columns}
            
            source_only = sorted(source_names - target_names)
            target_only = sorted(target_names - source_names)  # 修复: 之前是 target_names - target_names
            common_names = sorted(source_names & target_names)
            
            # 构建字段映射
            source_col_map = {col.name: col for col in source_columns}
            target_col_map = {col.name: col for col in target_columns}
            
            # 找出有差异的字段
            diff_fields = []
            for name in common_names:
                src_col = source_col_map[name]
                tgt_col = target_col_map[name]
                
                diffs = []
                
                # 类型差异
                if normalize_type(src_col.type) != normalize_type(tgt_col.type):
                    diffs.append("type")
                
                # 可空差异
                if src_col.nullable != tgt_col.nullable:
                    diffs.append("nullable")
                
                # 默认值差异
                src_default = str(src_col.default) if src_col.default else None
                tgt_default = str(tgt_col.default) if tgt_col.default else None
                if src_default != tgt_default:
                    diffs.append("default")
                
                if diffs:
                    diff_fields.append({
                        "name": name,
                        "source": {
                            "type": src_col.type,
                            "nullable": src_col.nullable,
                            "default": src_col.default,
                        },
                        "target": {
                            "type": tgt_col.type,
                            "nullable": tgt_col.nullable,
                            "default": tgt_col.default,
                        },
                        "diffs": diffs,
                    })
            
            # 检查是否跨数据库类型
            cross_db_type = source_config["db_type"] != target_config["db_type"]
            type_mapping_notes = None
            
            if cross_db_type:
                key = (source_config["db_type"], target_config["db_type"])
                type_mapping_notes = TableService.TYPE_MAPPING_NOTES.get(key, [])
            
            return {
                "table_name": table_name,
                "target_table": target_table,
                "source_info": {
                    "id": source_id,
                    "db_type": source_config["db_type"],
                    "env_tag": source_config["env_tag"],
                },
                "target_info": {
                    "id": target_id,
                    "name": target_config["name"],
                    "db_type": target_config["db_type"],
                    "env_tag": target_config["env_tag"],
                },
                "source_columns": [
                    {"name": col.name, "type": col.type, "nullable": col.nullable,
                     "default": col.default, "key": col.key, "extra": col.extra}
                    for col in source_columns
                ],
                "target_columns": [
                    {"name": col.name, "type": col.type, "nullable": col.nullable,
                     "default": col.default, "key": col.key, "extra": col.extra}
                    for col in target_columns
                ],
                "source_only": source_only,
                "target_only": target_only,
                "common_columns": common_names,
                "diff_fields": diff_fields,
                "source_count": source_count,
                "target_count": target_count,
                "where": where,
                "cross_db_type": cross_db_type,
                "type_mapping_notes": type_mapping_notes,
            }
        
        finally:
            source_conn.close()
            target_conn.close()
    
    @staticmethod
    async def preview(
        source_id: int,
        table_name: str,
        columns: Optional[List[str]] = None,
        where: Optional[str] = None,
        limit: int = 100,
    ) -> Dict:
        """预览数据"""
        config = await ConnectionService.get_connection_with_password(source_id)
        if not config:
            raise ValueError(f"数据源不存在: {source_id}")
        
        adapter = get_adapter(config["db_type"])
        conn_config = build_connection_config(config)
        
        conn = adapter.get_connection(conn_config)
        try:
            # 如果没有指定列，先获取所有列
            if not columns:
                all_columns = adapter.get_columns(conn, table_name)
                columns = [col.name for col in all_columns]
            
            # 统计匹配行数
            total_matched = adapter.count_table(conn, table_name, where)
            
            # 获取数据
            rows = adapter.fetch_batch(conn, table_name, columns, where, 0, limit)
            
            return {
                "columns": columns,
                "rows": rows,
                "total_matched": total_matched,
                "limit": limit,
            }
        finally:
            conn.close()