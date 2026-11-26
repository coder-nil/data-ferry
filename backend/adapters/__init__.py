"""数据库适配器工厂"""
from typing import Dict, Type
from .base import BaseAdapter, ConnectionConfig

# 基础适配器 - 内置，无需额外依赖
from .mysql_adapter import MySQLAdapter
from .sqlite_adapter import SQLiteAdapter


def _load_postgresql_adapter():
    """延迟加载 PostgreSQL 适配器"""
    # 先检查依赖是否可用
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except ImportError:
        raise ImportError(
            "PostgreSQL 适配器需要 psycopg2。"
            "安装: pip install psycopg2-binary"
        )
    
    from .postgresql_adapter import PostgreSQLAdapter
    return PostgreSQLAdapter()


def _load_sqlserver_adapter():
    """延迟加载 SQL Server 适配器"""
    # 先检查依赖是否可用
    try:
        import pyodbc
    except ImportError:
        raise ImportError(
            "SQL Server 适配器需要 pyodbc。"
            "在 macOS 上安装: brew install unixodbc && pip install pyodbc"
        )
    except Exception as e:
        # pyodbc 加载时缺少系统库（如 macOS 上的 unixodbc）
        raise ImportError(
            f"SQL Server 适配器加载失败: {e}。"
            f"在 macOS 上可能需要执行: brew install unixodbc"
        )
    
    from .sqlserver_adapter import SQLServerAdapter
    return SQLServerAdapter()


def _load_oracle_adapter():
    """延迟加载 Oracle 适配器"""
    # 先检查依赖是否可用
    try:
        import cx_Oracle
    except ImportError:
        raise ImportError(
            "Oracle 适配器需要 cx_Oracle。"
            "安装: pip install cx_Oracle"
        )
    except Exception as e:
        raise ImportError(f"Oracle 适配器加载失败: {e}")
    
    from .oracle_adapter import OracleAdapter
    return OracleAdapter()


# 内置适配器 - 始终可用
BUILTIN_ADAPTERS: Dict[str, Type[BaseAdapter]] = {
    'mysql': MySQLAdapter,
    'sqlite': SQLiteAdapter,
}

# 可选适配器 - 需要额外依赖
OPTIONAL_ADAPTERS: Dict[str, callable] = {
    'postgresql': _load_postgresql_adapter,
    'sqlserver': _load_sqlserver_adapter,
    'oracle': _load_oracle_adapter,
}

# 完整适配器映射（首次访问时动态解析）
_adapter_cache: Dict[str, Type[BaseAdapter]] = {}


def get_adapter(db_type: str) -> BaseAdapter:
    """获取指定类型的数据库适配器"""
    db_type = db_type.lower()
    
    # 先检查缓存（缓存类）
    if db_type in _adapter_cache:
        adapter_class = _adapter_cache[db_type]
        return adapter_class()
    
    # 内置适配器
    if db_type in BUILTIN_ADAPTERS:
        adapter_class = BUILTIN_ADAPTERS[db_type]
        _adapter_cache[db_type] = adapter_class
        return adapter_class()
    
    # 可选适配器 - 尝试加载（可能抛出 ImportError）
    if db_type in OPTIONAL_ADAPTERS:
        adapter_instance = OPTIONAL_ADAPTERS[db_type]()  # 已经返回实例
        # 保存类到缓存
        _adapter_cache[db_type] = adapter_instance.__class__
        return adapter_instance
    
    raise ValueError(f"不支持的数据库类型: {db_type}")


def get_adapter_for_config(config_dict: dict) -> BaseAdapter:
    """根据配置字典获取对应的适配器"""
    db_type = config_dict.get('db_type', 'mysql')
    return get_adapter(db_type)


def build_connection_config(config_dict: dict) -> ConnectionConfig:
    """将数据源配置字典转换为 ConnectionConfig 对象"""
    return ConnectionConfig(
        host=config_dict.get('host'),
        port=config_dict.get('port'),
        user=config_dict.get('user'),
        password=config_dict.get('password'),
        db_name=config_dict.get('db_name'),
        charset=config_dict.get('charset'),
        extra_params=None,
    )


def is_adapter_available(db_type: str) -> bool:
    """检查指定数据库类型的适配器是否可用（依赖已安装）"""
    db_type = db_type.lower()
    
    if db_type in BUILTIN_ADAPTERS:
        return True
    
    if db_type in OPTIONAL_ADAPTERS:
        try:
            # 尝试实例化（会触发 _get_xxx 中的导入检查）
            instance = OPTIONAL_ADAPTERS[db_type]()
            # 立即关闭，释放资源
            del instance
            return True
        except ImportError:
            return False
    
    return False


def get_available_db_types() -> Dict[str, bool]:
    """获取所有数据库类型的可用状态"""
    result = {}
    for db_type in BUILTIN_ADAPTERS:
        result[db_type] = True
    for db_type in OPTIONAL_ADAPTERS:
        result[db_type] = is_adapter_available(db_type)
    return result