"""MySQL 适配器"""
import pymysql
from typing import List, Dict, Optional
from .base import BaseAdapter, ConnectionConfig, ColumnInfo


class MySQLAdapter(BaseAdapter):
    """MySQL 数据库适配器"""
    
    db_type = "mysql"
    
    def get_connection(self, config: ConnectionConfig):
        return pymysql.connect(
            host=config.host,
            port=config.port or 3306,
            user=config.user,
            password=config.password,
            database=config.db_name,
            charset=config.charset or 'utf8mb4',
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=30,
            read_timeout=300,
            write_timeout=300,
        )
    
    def get_tables(self, conn) -> List[str]:
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES")
            return [list(row.values())[0] for row in cur.fetchall()]
    
    def get_columns(self, conn, table: str) -> List[ColumnInfo]:
        with conn.cursor() as cur:
            # 使用 DESCRIBE 获取字段信息
            cur.execute(f"DESCRIBE `{table}`")
            columns = []
            for row in cur.fetchall():
                columns.append(ColumnInfo(
                    name=row['Field'],
                    type=row['Type'],
                    nullable=row['Null'] == 'YES',
                    default=row['Default'],
                    key=row['Key'],
                    extra=row['Extra']
                ))
            return columns
    
    def count_table(self, conn, table: str, where: str = None) -> int:
        sql = f"SELECT COUNT(*) as cnt FROM `{table}`"
        if where:
            sql += f" WHERE {where}"
        with conn.cursor() as cur:
            cur.execute(sql)
            result = cur.fetchone()
            return result['cnt'] if result else 0
    
    def fetch_batch(self, conn, table: str, columns: List[str],
                    where: str = None, offset: int = 0, limit: int = 1000) -> List[Dict]:
        cols_str = ', '.join(f"`{c}`" for c in columns)
        sql = f"SELECT {cols_str} FROM `{table}`"
        if where:
            sql += f" WHERE {where}"
        sql += f" LIMIT {limit} OFFSET {offset}"
        
        with conn.cursor() as cur:
            cur.execute(sql)
            return cur.fetchall()
    
    def stream_query(self, conn, sql: str, batch_size: int = 1000):
        """用 SSCursor 流式读取结果集

        PyMySQL 默认游标(FetchAll)会在 execute 时把整个结果集读进内存,
        导出大表时会撑爆内存,因此显式使用服务端流式游标。
        """
        cur = conn.cursor(pymysql.cursors.SSDictCursor)
        cur.execute(sql)
        columns = [desc[0] for desc in (cur.description or [])]

        def gen():
            try:
                while True:
                    batch = cur.fetchmany(batch_size)
                    if not batch:
                        break
                    for row in batch:
                        yield row
            finally:
                cur.close()

        return columns, gen()

    def insert_batch(self, conn, table: str, columns: List[str],
                     rows: List[tuple]) -> int:
        if not rows:
            return 0
        
        cols_str = ', '.join(f"`{c}`" for c in columns)
        placeholders = ', '.join(['%s'] * len(columns))
        sql = f"INSERT IGNORE INTO `{table}` ({cols_str}) VALUES ({placeholders})"
        
        with conn.cursor() as cur:
            cur.executemany(sql, rows)
            conn.commit()
            return cur.rowcount
    
    def get_primary_key_columns(self, conn, table: str) -> List[str]:
        """获取主键的全部列（复合主键返回多列，按主键定义顺序）"""
        with conn.cursor() as cur:
            # 用 DATABASE() 而非 conn.database：pymysql 的连接只有 .db 属性
            # （且为 bytes），没有 .database
            cur.execute(
                "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
                "AND CONSTRAINT_NAME = 'PRIMARY' "
                "ORDER BY ORDINAL_POSITION",
                (table,)
            )
            return [row['COLUMN_NAME'] for row in cur.fetchall()]
    
    def get_primary_key(self, conn, table: str) -> Optional[str]:
        cols = self.get_primary_key_columns(conn, table)
        return cols[0] if cols else None
    
    def truncate_table(self, conn, table: str):
        """MySQL 支持 TRUNCATE（隐式提交，会重置自增）"""
        with conn.cursor() as cur:
            cur.execute(f"TRUNCATE TABLE `{table}`")
        conn.commit()
    
    def test_connection(self, config: ConnectionConfig) -> Dict:
        try:
            conn = self.get_connection(config)
            version = conn.get_server_info()
            conn.close()
            return {"success": True, "version": version}
        except Exception as e:
            return {"success": False, "message": str(e)}
