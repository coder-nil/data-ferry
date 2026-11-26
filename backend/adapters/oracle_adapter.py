"""Oracle 适配器（按需导入 cx_Oracle）"""
from typing import List, Dict, Optional
from .base import BaseAdapter, ConnectionConfig, ColumnInfo


class OracleAdapter(BaseAdapter):
    """Oracle 数据库适配器"""
    
    db_type = "oracle"
    quote_char = '"'
    
    def fetch_keys(self, conn, table: str, pk_columns: List[str], where: str = None,
                   after=None, limit: int = 1000, max_rows: int = None) -> List:
        """Oracle 使用 ROWNUM 分页读取主键，支持复合主键"""
        limit = min(limit, max_rows) if max_rows else limit
        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        
        cols_str = ', '.join(f'"{c.upper()}"' for c in pk_columns)
        conditions = []
        params = {}
        if where:
            conditions.append(f"({where})")
        if after is not None:
            after_values = list(after) if isinstance(after, (list, tuple)) else [after]
            parts = []
            for i in range(len(pk_columns)):
                sub = [f'"{pk_columns[j].upper()}" = :a{j}' for j in range(i)]
                sub.append(f'"{pk_columns[i].upper()}" > :a{i}')
                parts.append("(" + " AND ".join(sub) + ")")
                for k in range(i + 1):
                    params[f'a{k}'] = after_values[k]
            conditions.append("(" + " OR ".join(parts) + ")")
        
        where_sql = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        order_str = ', '.join(f'"{c.upper()}"' for c in pk_columns)
        sql = (
            f'SELECT * FROM (SELECT {cols_str} FROM "{table.upper()}"{where_sql} '
            f'ORDER BY {order_str}) WHERE ROWNUM <= :max_row'
        )
        params['max_row'] = limit
        
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params)
            return [tuple(row[:len(pk_columns)]) for row in cursor.fetchall()]
        finally:
            cursor.close()
    
    def _get_cx_oracle(self):
        """延迟导入 cx_Oracle"""
        try:
            import cx_Oracle
            return cx_Oracle
        except ImportError:
            raise ImportError(
                "Oracle 适配器需要 cx_Oracle。"
                "安装: pip install cx_Oracle"
            )
        except Exception as e:
            raise ImportError(f"cx_Oracle 加载失败: {e}")
    
    def get_connection(self, config: ConnectionConfig):
        cx_Oracle = self._get_cx_oracle()
        dsn = cx_Oracle.makedsn(config.host, config.port or 1521, service_name=config.db_name)
        return cx_Oracle.connect(
            user=config.user,
            password=config.password,
            dsn=dsn,
            encoding='UTF-8'
        )
    
    def _dict_cursor(self, conn):
        """创建字典游标的简单实现"""
        cursor = conn.cursor()
        cursor.rowfactory = lambda *args: dict(zip([d[0] for d in cursor.description], args))
        return cursor
    
    def get_tables(self, conn) -> List[str]:
        cursor = self._dict_cursor(conn)
        cursor.execute("""
            SELECT table_name 
            FROM user_tables 
            ORDER BY table_name
        """)
        return [row['TABLE_NAME'] for row in cursor.fetchall()]
    
    def get_columns(self, conn, table: str) -> List[ColumnInfo]:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 
                column_name,
                data_type,
                data_length,
                data_precision,
                data_scale,
                nullable,
                data_default,
                column_id
            FROM user_tab_columns
            WHERE table_name = UPPER(:table_name)
            ORDER BY column_id
        """, {"table_name": table})
        
        # 查询主键
        pk_cursor = conn.cursor()
        pk_cursor.execute("""
            SELECT cols.column_name
            FROM user_constraints cons
            JOIN user_cons_columns cols ON cons.constraint_name = cols.constraint_name
            WHERE cons.constraint_type = 'P'
            AND cols.table_name = UPPER(:table_name)
        """, {"table_name": table})
        pk_cols = {row[0].lower() for row in pk_cursor.fetchall()}
        
        columns = []
        for row in cursor.fetchall():
            # 构建类型字符串
            data_type = row[1]
            if row[2]:  # data_length
                if row[1] in ('VARCHAR2', 'CHAR'):
                    data_type = f"{row[1]}({row[2]})"
                elif row[1] == 'NUMBER' and row[3] is not None:
                    scale = row[4] if row[4] else 0
                    data_type = f"NUMBER({row[3]},{scale})"
            
            columns.append(ColumnInfo(
                name=row[0].lower(),
                type=data_type,
                nullable=row[5] == 'Y',
                default=str(row[6]) if row[6] else None,
                key='PRI' if row[0].lower() in pk_cols else '',
                extra=''
            ))
        
        cursor.close()
        pk_cursor.close()
        return columns
    
    def count_table(self, conn, table: str, where: str = None) -> int:
        sql = f'SELECT COUNT(*) FROM "{table.upper()}"'
        if where:
            sql += f" WHERE {where}"
        cursor = conn.cursor()
        cursor.execute(sql)
        result = cursor.fetchone()
        cursor.close()
        return result[0] if result else 0
    
    def fetch_batch(self, conn, table: str, columns: List[str],
                    where: str = None, offset: int = 0, limit: int = 1000) -> List[Dict]:
        cols_str = ', '.join(f'"{c.upper()}"' for c in columns)
        # Oracle 使用 ROWNUM 分页
        sql = f'SELECT {cols_str} FROM "{table.upper()}"'
        if where:
            sql += f" WHERE {where}"
        
        # 使用子查询实现分页
        sql = f"""
            SELECT * FROM (
                SELECT a.*, ROWNUM rnum FROM (
                    {sql}
                ) a WHERE ROWNUM <= :max_row
            ) WHERE rnum > :offset
        """
        
        cursor = conn.cursor()
        cursor.execute(sql, {"max_row": offset + limit, "offset": offset})
        
        rows = []
        for row in cursor.fetchall():
            rows.append(dict(zip([c.lower() for c in columns], row)))
        
        cursor.close()
        return rows
    
    def insert_batch(self, conn, table: str, columns: List[str],
                     rows: List[tuple]) -> int:
        if not rows:
            return 0
        
        cols_str = ', '.join(f'"{c.upper()}"' for c in columns)
        placeholders = ', '.join([f':{i+1}' for i in range(len(columns))])
        sql = f'INSERT INTO "{table.upper()}" ({cols_str}) VALUES ({placeholders})'
        
        cursor = conn.cursor()
        try:
            # cx_Oracle 支持批量绑定
            cursor.executemany(sql, rows)
            conn.commit()
            return cursor.rowcount
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
    
    def get_primary_key_columns(self, conn, table: str) -> List[str]:
        """获取主键全部列（按 position 排序，支持复合主键）"""
        cursor = conn.cursor()
        try:
            cursor.execute("""
                SELECT cols.column_name
                FROM user_constraints cons
                JOIN user_cons_columns cols ON cons.constraint_name = cols.constraint_name
                WHERE cons.constraint_type = 'P'
                AND cols.table_name = UPPER(:table_name)
                ORDER BY cols.position
            """, {"table_name": table})
            return [row[0].lower() for row in cursor.fetchall()]
        finally:
            cursor.close()
    
    def get_primary_key(self, conn, table: str) -> Optional[str]:
        cols = self.get_primary_key_columns(conn, table)
        return cols[0] if cols else None
    
    def delete_by_keys(self, conn, table: str, pk_columns: List[str], keys: List) -> int:
        """Oracle 使用 :1,:2... 编号绑定参数；支持复合主键"""
        if not keys:
            return 0
        
        pk_columns = [pk_columns] if isinstance(pk_columns, str) else list(pk_columns)
        affected = 0
        cursor = conn.cursor()
        try:
            if len(pk_columns) == 1:
                # Oracle IN 列表上限 1000，超出时拆分
                values = [k[0] if isinstance(k, (list, tuple)) else k for k in keys]
                for i in range(0, len(values), 1000):
                    chunk = values[i:i + 1000]
                    binds = ', '.join([f':{j + 1}' for j in range(len(chunk))])
                    sql = (
                        f'DELETE FROM "{table.upper()}" '
                        f'WHERE "{pk_columns[0].upper()}" IN ({binds})'
                    )
                    cursor.execute(sql, tuple(chunk))
                    affected += cursor.rowcount
            else:
                # 复合主键：每行一个 AND 分组用 OR 连接；按绑定变量上限分批
                per_batch = max(1, 900 // len(pk_columns))
                for i in range(0, len(keys), per_batch):
                    chunk = keys[i:i + per_batch]
                    groups = []
                    params = []
                    idx = 1
                    for key in chunk:
                        values = key if isinstance(key, (list, tuple)) else (key,)
                        group = ' AND '.join(
                            f'"{c.upper()}" = :{idx + n}' for n, c in enumerate(pk_columns)
                        )
                        groups.append(f'({group})')
                        params.extend(values)
                        idx += len(pk_columns)
                    sql = f'DELETE FROM "{table.upper()}" WHERE ' + ' OR '.join(groups)
                    cursor.execute(sql, tuple(params))
                    affected += cursor.rowcount
            conn.commit()
            return affected
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
    
    def truncate_table(self, conn, table: str):
        """Oracle 支持 TRUNCATE TABLE"""
        cursor = conn.cursor()
        try:
            cursor.execute(f'TRUNCATE TABLE "{table.upper()}"')
        finally:
            cursor.close()
    
    def test_connection(self, config: ConnectionConfig) -> Dict:
        try:
            conn = self.get_connection(config)
            version = conn.version
            conn.close()
            return {"success": True, "version": version}
        except Exception as e:
            return {"success": False, "message": str(e)}
