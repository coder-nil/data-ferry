"""数据库适配器基类"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Dict, Any, Optional, Iterator, Tuple


@dataclass
class ColumnInfo:
    """列信息"""
    name: str
    type: str
    nullable: bool
    default: Optional[str]
    key: str  # PRI, UNI, MUL, etc.
    extra: str  # auto_increment, etc.


@dataclass
class ConnectionConfig:
    """连接配置"""
    host: Optional[str] = None
    port: Optional[int] = None
    user: Optional[str] = None
    password: str = ""
    db_name: str = ""
    charset: Optional[str] = None
    extra_params: Optional[Dict[str, Any]] = None


# 类型别名映射（用于跨数据库类型对比）
TYPE_ALIASES: Dict[str, List[str]] = {
    'int': ['int', 'integer', 'smallint', 'tinyint', 'mediumint', 'bigint', 'number'],
    'varchar': ['varchar', 'char', 'nvarchar', 'character varying', 'text'],
    'text': ['text', 'varchar', 'longtext', 'mediumtext', 'clob', 'ntext'],
    'datetime': ['datetime', 'timestamp', 'date', 'time'],
    'decimal': ['decimal', 'numeric', 'number', 'float', 'double', 'real'],
    'blob': ['blob', 'bytea', 'binary', 'varbinary', 'raw', 'long raw', 'image'],
}


def normalize_type(type_str: str) -> str:
    """标准化字段类型（去除长度等细节，返回基础类型）"""
    type_lower = type_str.lower().split('(')[0].split(' ')[0].strip()
    
    # 查找最基础的类型
    for base_type, aliases in TYPE_ALIASES.items():
        if type_lower in aliases:
            return base_type
    
    return type_lower


def types_compatible(type1: str, type2: str) -> bool:
    """检查两个类型是否兼容（跨数据库时）"""
    norm1 = normalize_type(type1)
    norm2 = normalize_type(type2)
    
    if norm1 == norm2:
        return True
    
    # 检查是否在同一类型组
    for base_type, aliases in TYPE_ALIASES.items():
        if norm1 in aliases and norm2 in aliases:
            return True
    
    return False


class BaseAdapter(ABC):
    """数据库适配器基类"""
    
    db_type: str = ""
    
    @abstractmethod
    def get_connection(self, config: ConnectionConfig):
        """建立数据库连接"""
        pass
    
    @abstractmethod
    def get_tables(self, conn) -> List[str]:
        """获取所有表名"""
        pass
    
    @abstractmethod
    def get_columns(self, conn, table: str) -> List[ColumnInfo]:
        """获取表字段信息"""
        pass
    
    @abstractmethod
    def count_table(self, conn, table: str, where: str = None) -> int:
        """统计表行数"""
        pass
    
    @abstractmethod
    def fetch_batch(self, conn, table: str, columns: List[str],
                    where: str = None, offset: int = 0, limit: int = 1000) -> List[Dict]:
        """批量读取数据"""
        pass
    
    @abstractmethod
    def insert_batch(self, conn, table: str, columns: List[str],
                     rows: List[tuple]) -> int:
        """批量写入数据,返回实际写入行数"""
        pass

    # ---------- 只读查询(数据查询与导出) ----------

    def stream_query(self, conn, sql: str, batch_size: int = 1000
                     ) -> Tuple[List[str], Iterator[Dict[str, Any]]]:
        """执行只读 SQL,返回 (列名列表, 惰性行迭代器)。

        行以 dict 形式逐个产出,用 fetchmany 分批读取,内存占用只与批大小相关,
        因此可以安全地导出超大结果集。MySQL / PostgreSQL 覆盖本方法以使用
        服务端流式游标(驱动默认游标会把整个结果集缓冲到客户端内存)。
        """
        cur = conn.cursor()
        cur.execute(sql)
        columns = [desc[0] for desc in (cur.description or [])]
        return columns, self._iter_dict_rows(cur, columns, batch_size)

    def _iter_dict_rows(self, cur, columns: List[str], batch_size: int
                        ) -> Iterator[Dict[str, Any]]:
        """按批读取游标,并把每一行统一转换为 dict"""
        while True:
            batch = cur.fetchmany(batch_size)
            if not batch:
                break
            for row in batch:
                yield self._as_row_dict(row, columns)

    @staticmethod
    def _as_row_dict(row, columns: List[str]) -> Dict[str, Any]:
        """把各驱动返回的行(dict / sqlite3.Row / 元组)统一转成 dict"""
        if isinstance(row, dict):
            return row
        keys = getattr(row, 'keys', None)
        if callable(keys):
            try:
                return {key: row[key] for key in keys()}
            except (TypeError, IndexError, KeyError):
                pass
        return dict(zip(columns, row))
    
    @abstractmethod
    def get_primary_key(self, conn, table: str) -> Optional[str]:
        """获取主键字段名"""
        pass

    def get_primary_key_columns(self, conn, table: str) -> List[str]:
        """获取主键的全部列（复合主键返回多列）

        默认退化为单列实现，各适配器应覆盖为返回完整主键列。
        """
        pk = self.get_primary_key(conn, table)
        return [pk] if pk else []

    # ---------- 分页删除原语（各适配器可覆盖） ----------

    def validate_delete_key(self, conn, table: str, pk_columns: List[str]) -> None:
        """必要时拒绝不能用于分页删除的主键。"""

    #: 标识符包裹字符，MySQL/SQLite 用反引号，PG/Oracle/SQL Server 用双引号
    quote_char: str = '`'

    def quote_ident(self, name: str) -> str:
        """转义标识符（表名、字段名）"""
        ch = self.quote_char
        return ch + str(name).replace(ch, ch * 2) + ch

    def placeholder(self) -> str:
        """参数占位符"""
        return '%s'

    def fetch_keys(
        self,
        conn,
        table: str,
        pk_columns: List[str],
        where: str = None,
        after=None,
        limit: int = 1000,
        max_rows: int = None,
    ) -> List[tuple]:
        """按主键游标分页读取主键值（keyset pagination，避免 OFFSET 越删越慢）

        支持复合主键：游标条件展开为字典序比较，兼容所有方言
        （不依赖元组比较语法，SQL Server / 旧版 Oracle 也适用）。

        Args:
            pk_columns: 主键列（可为多列）
            after: 上一批的最后一个主键值元组，只读取其后的行
            max_rows: 本次最多读取多少行（用于限制单次删除上限）

        Returns:
            主键值元组列表，按主键升序。单列主键也返回 1 元组，便于统一处理。
        """
        limit = min(limit, max_rows) if max_rows else limit
        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        if not pk_columns:
            raise ValueError("必须提供至少一个主键列")

        cols_str = ', '.join(self.quote_ident(c) for c in pk_columns)
        sql = f"SELECT {cols_str} FROM {self.quote_ident(table)}"
        conditions = []
        params = []

        if where:
            conditions.append(f"({where})")

        if after is not None:
            after_values = list(after) if isinstance(after, (list, tuple)) else [after]
            # 字典序游标：(a > ?) OR (a = ? AND b > ?) OR ...
            parts = []
            for i in range(len(pk_columns)):
                sub = [
                    f"{self.quote_ident(pk_columns[j])} = {self.placeholder()}"
                    for j in range(i)
                ]
                sub.append(
                    f"{self.quote_ident(pk_columns[i])} > {self.placeholder()}"
                )
                parts.append("(" + " AND ".join(sub) + ")")
                params.extend(after_values[:i + 1])
            conditions.append("(" + " OR ".join(parts) + ")")

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        order_str = ', '.join(self.quote_ident(c) for c in pk_columns)
        sql += f" ORDER BY {order_str} LIMIT {int(limit)}"

        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()

        keys = []
        for row in rows:
            if isinstance(row, dict):
                values = list(row.values())
            else:
                values = list(row)
            keys.append(tuple(values[:len(pk_columns)]))
        return keys

    def delete_by_keys(self, conn, table: str, pk_columns: List[str], keys: List) -> int:
        """按主键值批量删除，返回实际删除行数

        单列主键用 `IN (...)`；复合主键展开为 `(a=? AND b=?) OR ...`，
        后者在所有方言上语义等价且无需元组 IN 支持。

        适配器负责提交事务；失败由调用方决定是否回滚。
        """
        if not keys:
            return 0

        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        ph = self.placeholder()

        if len(pk_columns) == 1:
            # 单列：用 IN 更高效
            values = [k[0] if isinstance(k, (list, tuple)) else k for k in keys]
            keys_str = ', '.join([ph] * len(values))
            sql = (
                f"DELETE FROM {self.quote_ident(table)} "
                f"WHERE {self.quote_ident(pk_columns[0])} IN ({keys_str})"
            )
            params = tuple(values)
        else:
            # 复合主键：展开为 OR 连接的 AND 分组，逐行精确匹配
            cond_str = ' AND '.join(
                f"{self.quote_ident(c)} = {ph}" for c in pk_columns
            )
            sql = (
                f"DELETE FROM {self.quote_ident(table)} "
                f"WHERE (" + ") OR (".join([cond_str] * len(keys)) + ")"
            )
            params = tuple(
                v for key in keys for v in (key if isinstance(key, (list, tuple)) else (key,))
            )

        with conn.cursor() as cur:
            cur.execute(sql, params)
            affected = cur.rowcount
        conn.commit()
        return affected

    def truncate_table(self, conn, table: str):
        """清空整表（无 WHERE 条件时使用，比逐批 DELETE 快得多）"""
        with conn.cursor() as cur:
            cur.execute(f"TRUNCATE TABLE {self.quote_ident(table)}")
        conn.commit()

    def count_deletable(self, conn, table: str, pk: str, where: str = None) -> int:
        """统计符合删除条件的行数"""
        return self.count_table(conn, table, where)

    @abstractmethod
    def test_connection(self, config: ConnectionConfig) -> Dict:
        """测试连接"""
        pass
    
    def get_version(self, conn) -> str:
        """获取数据库版本"""
        try:
            return conn.get_server_info()
        except Exception:
            return "Unknown"
    
    def normalize_type(self, type_str: str) -> str:
        """标准化字段类型"""
        return normalize_type(type_str)
