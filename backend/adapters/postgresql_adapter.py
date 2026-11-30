"""PostgreSQL 适配器（按需导入 psycopg2）"""
from typing import List, Dict, Optional
from .base import BaseAdapter, ConnectionConfig, ColumnInfo


class PostgreSQLAdapter(BaseAdapter):
    """PostgreSQL 数据库适配器"""
    
    db_type = "postgresql"
    quote_char = '"'
    
    def get_primary_key_columns(self, conn, table: str) -> List[str]:
        """获取主键全部列（按 position 排序，支持复合主键）"""
        with conn.cursor() as cur:
            cur.execute("""
                SELECT a.attname AS column_name
                FROM pg_index i
                JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
                JOIN pg_class c ON c.oid = i.indrelid
                WHERE i.indrelid = %s::regclass
                AND i.indisprimary
                ORDER BY array_position(i.indkey, a.attnum)
            """, (table,))
            return [row['column_name'] for row in cur.fetchall()]
    
    def get_primary_key(self, conn, table: str) -> Optional[str]:
        cols = self.get_primary_key_columns(conn, table)
        return cols[0] if cols else None
    
    def truncate_table(self, conn, table: str):
        """PostgreSQL 支持 TRUNCATE"""
        with conn.cursor() as cur:
            cur.execute(f'TRUNCATE TABLE "{table}"')
        conn.commit()
    
    def _get_psycopg2(self):
        """延迟导入 psycopg2"""
        try:
            import psycopg2
            from psycopg2.extras import RealDictCursor
            return psycopg2, RealDictCursor
        except ImportError:
            raise ImportError(
                "PostgreSQL 适配器需要 psycopg2。"
                "安装: pip install psycopg2-binary"
            )
    
    def get_connection(self, config: ConnectionConfig):
        psycopg2, RealDictCursor = self._get_psycopg2()
        return psycopg2.connect(
            host=config.host,
            port=config.port or 5432,
            user=config.user,
            password=config.password,
            database=config.db_name,
            cursor_factory=RealDictCursor,
            connect_timeout=30,
        )
    
    def get_tables(self, conn) -> List[str]:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT table_name 
                FROM information_schema.tables 
                WHERE table_schema = 'public' 
                AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """)
            return [row['table_name'] for row in cur.fetchall()]
    
    def get_columns(self, conn, table: str) -> List[ColumnInfo]:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT 
                    column_name,
                    data_type,
                    is_nullable,
                    column_default,
                    column_key
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = %s
                ORDER BY ordinal_position
            """, (table,))
            
            columns = []
            for row in cur.fetchall():
                # PostgreSQL 的 key 信息需要单独查询
                key = ''
                if row['column_default'] and 'nextval' in str(row['column_default']):
                    key = 'PRI'
                
                columns.append(ColumnInfo(
                    name=row['column_name'],
                    type=row['data_type'],
                    nullable=row['is_nullable'] == 'YES',
                    default=str(row['column_default']) if row['column_default'] else None,
                    key=key,
                    extra=''
                ))
            return columns
    
    def count_table(self, conn, table: str, where: str = None) -> int:
        sql = f'SELECT COUNT(*) as cnt FROM "{table}"'
        if where:
            sql += f" WHERE {where}"
        with conn.cursor() as cur:
            cur.execute(sql)
            result = cur.fetchone()
            return result['cnt'] if result else 0
    
    def fetch_batch(self, conn, table: str, columns: List[str],
                    where: str = None, offset: int = 0, limit: int = 1000) -> List[Dict]:
        cols_str = ', '.join(f'"{c}"' for c in columns)
        sql = f'SELECT {cols_str} FROM "{table}"'
        if where:
            sql += f" WHERE {where}"
        sql += f" LIMIT {limit} OFFSET {offset}"
        
        with conn.cursor() as cur:
            cur.execute(sql)
            return cur.fetchall()
    
    def stream_query(self, conn, sql: str, batch_size: int = 1000):
        """用服务端(命名)游标流式读取,避免客户端一次性缓冲整个结果集

        psycopg2 的普通游标会把全部结果拉到客户端(甚至先到内存),
        命名游标则由服务端按 itersize 分批下发。
        """
        _psycopg2, RealDictCursor = self._get_psycopg2()
        cur = conn.cursor(name='data_ferry_stream', cursor_factory=RealDictCursor)
        cur.itersize = batch_size
        cur.execute(sql)
        columns = [desc[0] for desc in (cur.description or [])]

        def gen():
            try:
                for row in cur:
                    yield row
            finally:
                cur.close()

        return columns, gen()

    def insert_batch(self, conn, table: str, columns: List[str],
                     rows: List[tuple]) -> int:
        if not rows:
            return 0
        
        cols_str = ', '.join(f'"{c}"' for c in columns)
        placeholders = ', '.join(['%s'] * len(columns))
        sql = f'INSERT INTO "{table}" ({cols_str}) VALUES ({placeholders}) ON CONFLICT DO NOTHING'
        
        with conn.cursor() as cur:
            cur.executemany(sql, rows)
            conn.commit()
            return cur.rowcount
    
    def test_connection(self, config: ConnectionConfig) -> Dict:
        try:
            conn = self.get_connection(config)
            version = conn.server_version
            conn.close()
            # PostgreSQL version 是一个整数，如 150002 表示 15.0.2
            major = version // 10000
            minor = (version // 100) % 100
            return {"success": True, "version": f"PostgreSQL {major}.{minor}"}
        except Exception as e:
            return {"success": False, "message": str(e)}
