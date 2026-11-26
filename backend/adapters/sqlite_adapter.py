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
        conn.row_factory = sqlite3.Row
        return conn
    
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
    
    def get_columns(self, conn, table: str) -> List[ColumnInfo]:
        cursor = self._dict_cursor(conn)
        
        # SQLite 没有 DESCRIBE，使用 PRAGMA table_info
        cursor.execute(f'PRAGMA table_info("{table}")')
        
        # 同时查询主键
        cursor.execute(f'PRAGMA table_info("{table}")')
        rows = cursor.fetchall()
        
        columns = []
        for row in rows:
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
        
        cursor.close()
        return columns
    
    def count_table(self, conn, table: str, where: str = None) -> int:
        sql = f'SELECT COUNT(*) as cnt FROM "{table}"'
        if where:
            sql += f" WHERE {where}"
        cursor = self._dict_cursor(conn)
        cursor.execute(sql)
        result = cursor.fetchone()
        cursor.close()
        return result['cnt'] if result else 0
    
    def fetch_batch(self, conn, table: str, columns: List[str],
                    where: str = None, offset: int = 0, limit: int = 1000) -> List[Dict]:
        cols_str = ', '.join(f'"{c}"' for c in columns)
        sql = f'SELECT {cols_str} FROM "{table}"'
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
        
        cols_str = ', '.join(f'"{c}"' for c in columns)
        placeholders = ', '.join(['?'] * len(columns))
        # SQLite 的 INSERT OR IGNORE 相当于 INSERT IGNORE
        sql = f'INSERT OR IGNORE INTO "{table}" ({cols_str}) VALUES ({placeholders})'
        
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
        cursor = self._dict_cursor(conn)
        try:
            cursor.execute(f'PRAGMA table_info("{table}")')
            rows = cursor.fetchall()
        finally:
            cursor.close()
        pk_cols = sorted((r for r in rows if r['pk'] > 0), key=lambda r: r['pk'])
        return [r['name'] for r in pk_cols]
    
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
            after_values = list(after) if isinstance(after, (list, tuple)) else [after]
            parts = []
            for i in range(len(pk_columns)):
                sub = [f'{self.quote_ident(pk_columns[j])} = ?' for j in range(i)]
                sub.append(f'{self.quote_ident(pk_columns[i])} > ?')
                parts.append("(" + " AND ".join(sub) + ")")
                params.extend(after_values[:i + 1])
            conditions.append("(" + " OR ".join(parts) + ")")
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        order_str = ', '.join(self.quote_ident(c) for c in pk_columns)
        sql += f' ORDER BY {order_str} LIMIT {int(limit)}'
        
        cursor = self._dict_cursor(conn)
        try:
            cursor.execute(sql, tuple(params))
            return [tuple(list(row)[:len(pk_columns)]) for row in cursor.fetchall()]
        finally:
            cursor.close()
    
    def delete_by_keys(self, conn, table: str, pk_columns: List[str], keys: List) -> int:
        """SQLite 用 ? 占位，需显式提交；支持复合主键"""
        if not keys:
            return 0
        
        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        if len(pk_columns) == 1:
            values = [k[0] if isinstance(k, (list, tuple)) else k for k in keys]
            keys_str = ', '.join(['?'] * len(values))
            sql = (
                f'DELETE FROM {self.quote_ident(table)} '
                f'WHERE {self.quote_ident(pk_columns[0])} IN ({keys_str})'
            )
            params = tuple(values)
        else:
            cond_str = ' AND '.join(f'{self.quote_ident(c)} = ?' for c in pk_columns)
            sql = (
                f'DELETE FROM {self.quote_ident(table)} '
                f'WHERE (' + ') OR ('.join([cond_str] * len(keys)) + ')'
            )
            params = tuple(
                v for key in keys for v in (key if isinstance(key, (list, tuple)) else (key,))
            )
        
        cursor = self._dict_cursor(conn)
        try:
            cursor.execute(sql, params)
            affected = cursor.rowcount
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
            cursor.execute(f'DELETE FROM "{table}"')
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