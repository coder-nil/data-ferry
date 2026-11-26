"""SQL Server 适配器（按需导入 pyodbc）"""
from typing import List, Dict, Optional
from .base import BaseAdapter, ConnectionConfig, ColumnInfo


class SQLServerAdapter(BaseAdapter):
    """SQL Server 数据库适配器"""
    
    db_type = "sqlserver"
    quote_char = '['
    
    def quote_ident(self, name: str) -> str:
        """SQL Server 用方括号，右括号需转义为 ]]
        """
        return '[' + str(name).replace(']', ']]') + ']'
    
    def placeholder(self) -> str:
        return '?'
    
    
    def _get_pyodbc(self):
        """延迟导入 pyodbc"""
        try:
            import pyodbc
            return pyodbc
        except ImportError:
            raise ImportError(
                "SQL Server 适配器需要 pyodbc。"
                "在 macOS 上安装: brew install unixodbc && pip install pyodbc"
            )
        except Exception as e:
            raise ImportError(
                f"pyodbc 加载失败: {e}。"
                f"在 macOS 上可能需要执行: brew install unixodbc"
            )
    
    def get_connection(self, config: ConnectionConfig):
        pyodbc = self._get_pyodbc()
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={config.host},{config.port or 1433};"
            f"DATABASE={config.db_name};"
            f"UID={config.user};"
            f"PWD={config.password};"
            f"Connection Timeout=30;"
        )
        return pyodbc.connect(conn_str)
    
    def _dict_cursor(self, conn):
        """创建字典游标的简单实现"""
        class DictCursor:
            def __init__(self, cursor):
                self.cursor = cursor
                self.columns = [column[0] for column in cursor.description] if cursor.description else []
            
            def execute(self, sql, params=None):
                if params:
                    self.cursor.execute(sql, params)
                else:
                    self.cursor.execute(sql)
                self.columns = [column[0] for column in cursor.description] if self.cursor.description else []
                return self
            
            def fetchall(self):
                rows = self.cursor.fetchall()
                return [dict(zip(self.columns, row)) for row in rows]
            
            def fetchone(self):
                row = self.cursor.fetchone()
                return dict(zip(self.columns, row)) if row else None
            
            def __enter__(self):
                return self
            
            def __exit__(self, exc_type, exc_val, exc_tb):
                self.cursor.close()
        
        return DictCursor(conn.cursor())
    
    def get_tables(self, conn) -> List[str]:
        with conn.cursor() as raw_cur:
            cur = self._dict_cursor(conn)
            with cur:
                cur.execute("""
                    SELECT TABLE_NAME 
                    FROM INFORMATION_SCHEMA.TABLES 
                    WHERE TABLE_TYPE = 'BASE TABLE'
                    AND TABLE_SCHEMA = 'dbo'
                    ORDER BY TABLE_NAME
                """)
                return [row['TABLE_NAME'] for row in cur.fetchall()]
    
    def get_primary_key_columns(self, conn, table: str) -> List[str]:
        """获取主键全部列（按 ORDINAL_POSITION 排序，支持复合主键）"""
        with conn.cursor() as raw_cur:
            cur = self._dict_cursor(conn)
            with cur:
                cur.execute("""
                    SELECT COLUMN_NAME
                    FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                    WHERE TABLE_NAME = ?
                    AND OBJECTPROPERTY(OBJECT_ID(CONSTRAINT_NAME), 'IsPrimaryKey') = 1
                    ORDER BY ORDINAL_POSITION
                """, (table,))
                return [row['COLUMN_NAME'] for row in cur.fetchall()]
    
    def get_primary_key(self, conn, table: str) -> Optional[str]:
        cols = self.get_primary_key_columns(conn, table)
        return cols[0] if cols else None
    
    def fetch_keys(self, conn, table: str, pk_columns: List[str], where: str = None,
                   after=None, limit: int = 1000, max_rows: int = None) -> List:
        """SQL Server 用 TOP 限制行数（不支持 LIMIT/OFFSET），支持复合主键"""
        limit = min(limit, max_rows) if max_rows else limit
        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        
        cols_str = ', '.join(f"[{c}]" for c in pk_columns)
        conditions = []
        params = []
        if where:
            conditions.append(f"({where})")
        if after is not None:
            after_values = list(after) if isinstance(after, (list, tuple)) else [after]
            parts = []
            for i in range(len(pk_columns)):
                sub = [f"[{pk_columns[j]}] = ?" for j in range(i)]
                sub.append(f"[{pk_columns[i]}] > ?")
                parts.append("(" + " AND ".join(sub) + ")")
                params.extend(after_values[:i + 1])
            conditions.append("(" + " OR ".join(parts) + ")")
        
        sql = f"SELECT TOP {int(limit)} {cols_str} FROM [{table}]"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        order_str = ', '.join(f"[{c}]" for c in pk_columns)
        sql += f' ORDER BY {order_str}'
        
        cursor = conn.cursor()
        try:
            cursor.execute(sql, tuple(params))
            return [tuple(row[:len(pk_columns)]) for row in cursor.fetchall()]
        finally:
            cursor.close()
    
    def delete_by_keys(self, conn, table: str, pk_columns: List[str], keys: List) -> int:
        """SQL Server 用 ? 占位，支持复合主键"""
        if not keys:
            return 0
        
        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        if len(pk_columns) == 1:
            values = [k[0] if isinstance(k, (list, tuple)) else k for k in keys]
            keys_str = ', '.join(['?'] * len(values))
            sql = f"DELETE FROM [{table}] WHERE [{pk_columns[0]}] IN ({keys_str})"
            params = tuple(values)
        else:
            cond_str = ' AND '.join(f"[{c}] = ?" for c in pk_columns)
            sql = f"DELETE FROM [{table}] WHERE (" + ") OR (".join([cond_str] * len(keys)) + ")"
            params = tuple(
                v for key in keys for v in (key if isinstance(key, (list, tuple)) else (key,))
            )
        
        cursor = conn.cursor()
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
        """SQL Server 支持 TRUNCATE"""
        cursor = conn.cursor()
        try:
            cursor.execute(f"TRUNCATE TABLE [{table}]")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
    
    def get_columns(self, conn, table: str) -> List[ColumnInfo]:
        with conn.cursor() as raw_cur:
            cur = self._dict_cursor(conn)
            with cur:
                cur.execute("""
                    SELECT 
                        COLUMN_NAME,
                        DATA_TYPE,
                        IS_NULLABLE,
                        COLUMN_DEFAULT,
                        CHARACTER_MAXIMUM_LENGTH
                    FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_NAME = ?
                    ORDER BY ORDINAL_POSITION
                """, (table,))
                
                # 单独查询主键
                pk_cur = self._dict_cursor(conn)
                with pk_cur:
                    pk_cur.execute("""
                        SELECT COLUMN_NAME
                        FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                        WHERE TABLE_NAME = ?
                        AND OBJECTPROPERTY(OBJECT_ID(CONSTRAINT_NAME), 'IsPrimaryKey') = 1
                    """, (table,))
                    pk_col = pk_cur.fetchone()
                    pk_name = pk_col['COLUMN_NAME'] if pk_col else None
                
                columns = []
                for row in cur.fetchall():
                    type_str = row['DATA_TYPE']
                    if row.get('CHARACTER_MAXIMUM_LENGTH') and row['CHARACTER_MAXIMUM_LENGTH'] != 'NULL':
                        type_str += f"({row['CHARACTER_MAXIMUM_LENGTH']})"
                    
                    columns.append(ColumnInfo(
                        name=row['COLUMN_NAME'],
                        type=type_str,
                        nullable=row['IS_NULLABLE'] == 'YES',
                        default=row['COLUMN_DEFAULT'],
                        key='PRI' if pk_name and row['COLUMN_NAME'] == pk_name else '',
                        extra=''
                    ))
                return columns
    
    def count_table(self, conn, table: str, where: str = None) -> int:
        sql = f"SELECT COUNT(*) as cnt FROM [{table}]"
        if where:
            sql += f" WHERE {where}"
        with conn.cursor() as raw_cur:
            cur = self._dict_cursor(conn)
            with cur:
                cur.execute(sql)
                result = cur.fetchone()
                return result['cnt'] if result else 0
    
    def fetch_batch(self, conn, table: str, columns: List[str],
                    where: str = None, offset: int = 0, limit: int = 1000) -> List[Dict]:
        cols_str = ', '.join(f"[{c}]" for c in columns)
        # SQL Server 使用 OFFSET ... FETCH NEXT 而不是 LIMIT
        sql = f"SELECT {cols_str} FROM [{table}]"
        if where:
            sql += f" WHERE {where}"
        sql += f" ORDER BY (SELECT NULL) OFFSET {offset} ROWS FETCH NEXT {limit} ROWS ONLY"
        
        with conn.cursor() as raw_cur:
            cur = self._dict_cursor(conn)
            with cur:
                cur.execute(sql)
                return cur.fetchall()
    
    def insert_batch(self, conn, table: str, columns: List[str],
                     rows: List[tuple]) -> int:
        if not rows:
            return 0
        
        cols_str = ', '.join(f"[{c}]" for c in columns)
        placeholders = ', '.join(['?'] * len(columns))
        sql = f"INSERT INTO [{table}] ({cols_str}) VALUES ({placeholders})"
        
        cursor = conn.cursor()
        try:
            total = 0
            for row in rows:
                cursor.execute(sql, row)
                total += cursor.rowcount
            conn.commit()
            return total
        except Exception:
            conn.rollback()
            raise
    
    def get_primary_key(self, conn, table: str) -> Optional[str]:
        with conn.cursor() as raw_cur:
            cur = self._dict_cursor(conn)
            with cur:
                cur.execute("""
                    SELECT COLUMN_NAME
                    FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                    WHERE TABLE_NAME = ?
                    AND OBJECTPROPERTY(OBJECT_ID(CONSTRAINT_NAME), 'IsPrimaryKey') = 1
                """, (table,))
                row = cur.fetchone()
                return row['COLUMN_NAME'] if row else None
    
    def test_connection(self, config: ConnectionConfig) -> Dict:
        try:
            conn = self.get_connection(config)
            with conn.cursor() as cur:
                cur.execute("SELECT @@VERSION")
                version = cur.fetchone()[0].split('\n')[0]
            conn.close()
            return {"success": True, "version": version}
        except Exception as e:
            return {"success": False, "message": str(e)}
