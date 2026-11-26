"""SQLite 适配器"""
import sqlite3
from typing import List, Dict, Optional
from .base import BaseAdapter, ConnectionConfig, ColumnInfo


class SQLiteAdapter(BaseAdapter):
    """SQLite 数据库适配器"""
    
    db_type = "sqlite"
    quote_char = '"'
    
    def placeholder(self) -> str:
        return '?'
    
    def get_connection(self, config: ConnectionConfig):
        """SQLite 直接使用 db_name 作为文件路径"""
        conn = sqlite3.connect(config.db_name, timeout=30)
        try:
            conn.execute('PRAGMA foreign_keys = ON').close()
            with_pragma = conn.execute('PRAGMA foreign_keys')
            try:
                if with_pragma.fetchone() != (1,):
                    raise RuntimeError('无法启用 SQLite 外键检查')
            finally:
                with_pragma.close()
            conn.row_factory = sqlite3.Row
            return conn
        except Exception:
            conn.close()
            raise
    
    def _dict_cursor(self, conn):
        """返回原始 cursor（已经设置了 row_factory）"""
        return conn.cursor()
    
    def _row_to_dict(self, row) -> Dict:
        return {key: row[key] for key in row.keys()}
    
    def get_tables(self, conn) -> List[str]:
        cursor = self._dict_cursor(conn)
        cursor.execute("""
            SELECT name FROM sqlite_master 
            WHERE type='table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """)
        result = [row['name'] for row in cursor.fetchall()]
        cursor.close()
        return result
    
    def _table_info(self, conn, table: str):
        cursor = conn.execute(f'PRAGMA table_info({self.quote_ident(table)})')
        try:
            return cursor.fetchall()
        finally:
            cursor.close()

    def get_columns(self, conn, table: str) -> List[ColumnInfo]:
        columns = []
        for row in self._table_info(conn, table):
            # row: cid, name, type, notnull, default_value, pk
            is_pk = row['pk'] > 0
            columns.append(ColumnInfo(
                name=row['name'],
                type=row['type'] or 'TEXT',
                nullable=not bool(row['notnull']),  # notnull=1 表示 NOT NULL
                default=row['dflt_value'],
                key='PRI' if is_pk else '',
                extra='AUTO_INCREMENT' if is_pk and 'INTEGER' in (row['type'] or '') else ''
            ))
        
        return columns
    
    def count_table(self, conn, table: str, where: str = None) -> int:
        sql = f'SELECT COUNT(*) as cnt FROM {self.quote_ident(table)}'
        if where:
            sql += f" WHERE {where}"
        cursor = self._dict_cursor(conn)
        cursor.execute(sql)
        result = cursor.fetchone()
        cursor.close()
        return result['cnt'] if result else 0
    
    def fetch_batch(self, conn, table: str, columns: List[str],
                    where: str = None, offset: int = 0, limit: int = 1000) -> List[Dict]:
        cols_str = ', '.join(self.quote_ident(c) for c in columns)
        sql = f'SELECT {cols_str} FROM {self.quote_ident(table)}'
        if where:
            sql += f" WHERE {where}"
        sql += f" LIMIT {limit} OFFSET {offset}"
        
        cursor = self._dict_cursor(conn)
        cursor.execute(sql)
        rows = [self._row_to_dict(row) for row in cursor.fetchall()]
        cursor.close()
        return rows
    
    def insert_batch(self, conn, table: str, columns: List[str],
                     rows: List[tuple]) -> int:
        if not rows:
            return 0
        
        cols_str = ', '.join(self.quote_ident(c) for c in columns)
        placeholders = ', '.join(['?'] * len(columns))
        # SQLite 的 INSERT OR IGNORE 相当于 INSERT IGNORE
        sql = f'INSERT OR IGNORE INTO {self.quote_ident(table)} ({cols_str}) VALUES ({placeholders})'
        
        cursor = self._dict_cursor(conn)
        try:
            cursor.executemany(sql, rows)
            conn.commit()
            return cursor.rowcount
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
    
    def get_primary_key_columns(self, conn, table: str) -> List[str]:
        """获取主键全部列（PRAGMA pk 序号 > 0，按 pk 序号排序）"""
        pk_cols = sorted(
            (r for r in self._table_info(conn, table) if r['pk'] > 0),
            key=lambda r: r['pk'],
        )
        return [r['name'] for r in pk_cols]

    def validate_delete_key(self, conn, table: str, pk_columns: List[str]) -> None:
        pk_rows = [r for r in self._table_info(conn, table) if r['name'] in pk_columns]
        if len(pk_rows) == len(pk_columns):
            if all(r['notnull'] for r in pk_rows):
                return
            if len(pk_rows) == 1 and pk_rows[0]['type'].upper() == 'INTEGER':
                # INTEGER PRIMARY KEY 是非空的 rowid 别名，但列级 DESC 声明除外。
                # 有独立主键索引的 INTEGER 主键不是 rowid 别名。
                cursor = conn.execute(f'PRAGMA index_list({self.quote_ident(table)})')
                try:
                    if not any(index['origin'] == 'pk' for index in cursor):
                        return
                finally:
                    cursor.close()
        raise ValueError(f'表 `{table}` 的 SQLite 主键必须保证非空，才能安全分页删除')
    
    def get_primary_key(self, conn, table: str) -> Optional[str]:
        cols = self.get_primary_key_columns(conn, table)
        return cols[0] if cols else None
    
    def fetch_keys(self, conn, table: str, pk_columns: List[str], where: str = None,
                   after=None, limit: int = 1000, max_rows: int = None) -> List:
        """按主键游标分页读取主键值（sqlite3 Cursor 不支持 with 语法）"""
        limit = min(limit, max_rows) if max_rows else limit
        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        
        cols_str = ', '.join(self.quote_ident(c) for c in pk_columns)
        sql = f'SELECT {cols_str} FROM {self.quote_ident(table)}'
        conditions = []
        params = []
        if where:
            conditions.append(f"({where})")
        if after is not None:
            placeholders = ', '.join('?' for _ in pk_columns)
            conditions.append(f'({cols_str}) > ({placeholders})')
            params.extend(after if isinstance(after, (list, tuple)) else (after,))
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        order_str = ', '.join(self.quote_ident(c) for c in pk_columns)
        sql += f' ORDER BY {order_str} LIMIT {int(limit)}'
        
        cursor = self._dict_cursor(conn)
        try:
            cursor.execute(sql, tuple(params))
            keys = [tuple(row) for row in cursor.fetchall()]
            if any(None in key for key in keys):
                raise ValueError('SQLite 主键含 NULL，无法安全分页删除')
            return keys
        finally:
            cursor.close()
    
    def delete_by_keys(self, conn, table: str, pk_columns: List[str], keys: List) -> int:
        """按绑定变量上限拆分语句，但整批只提交一次。"""
        if not keys:
            return 0

        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        column_count = len(pk_columns)
        variable_limit = (
            conn.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER) if hasattr(conn, 'getlimit') else 999
        )
        chunk_size = variable_limit // column_count
        if not chunk_size:
            raise ValueError('SQLite 绑定变量上限不足以处理该主键')

        quoted_table = self.quote_ident(table)
        cols_str = ', '.join(self.quote_ident(c) for c in pk_columns)
        cursor = self._dict_cursor(conn)
        try:
            affected = 0
            for offset in range(0, len(keys), chunk_size):
                chunk = keys[offset:offset + chunk_size]
                params = tuple(
                    value for key in chunk for value in (key if isinstance(key, (tuple, list)) else (key,))
                )
                if column_count == 1:
                    rhs = ', '.join(['?'] * len(chunk))
                    predicate = f'{cols_str} IN ({rhs})'
                else:
                    row = '(' + ', '.join(['?'] * column_count) + ')'
                    rhs = ', '.join([row] * len(chunk))
                    predicate = f'({cols_str}) IN (VALUES {rhs})'
                cursor.execute(f'DELETE FROM {quoted_table} WHERE {predicate}', params)
                affected += cursor.rowcount
            conn.commit()
            return affected
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
    
    def truncate_table(self, conn, table: str):
        """SQLite 不支持 TRUNCATE，用 DELETE FROM"""
        cursor = self._dict_cursor(conn)
        try:
            cursor.execute(f'DELETE FROM {self.quote_ident(table)}')
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
    
    def test_connection(self, config: ConnectionConfig) -> Dict:
        try:
            conn = self.get_connection(config)
            version = sqlite3.sqlite_version
            conn.close()
            return {"success": True, "version": f"SQLite {version}"}
        except Exception as e:
            return {"success": False, "message": str(e)}