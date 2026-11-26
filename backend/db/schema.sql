-- 数据源配置表
CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    db_type TEXT NOT NULL DEFAULT 'mysql',
    env_tag TEXT NOT NULL DEFAULT 'dev',
    host TEXT,
    port INTEGER,
    user TEXT,
    password TEXT NOT NULL,
    db_name TEXT NOT NULL,
    charset TEXT,
    extra_params TEXT,
    description TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 同步历史表
CREATE TABLE IF NOT EXISTS sync_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    source_name TEXT NOT NULL,
    target_name TEXT NOT NULL,
    source_db_type TEXT NOT NULL,
    target_db_type TEXT NOT NULL,
    table_name TEXT NOT NULL,
    target_table TEXT,
    where_clause TEXT,
    source_count INTEGER DEFAULT 0,
    target_count_before INTEGER DEFAULT 0,
    target_count_after INTEGER DEFAULT 0,
    rows_copied INTEGER DEFAULT 0,
    rows_ignored INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    error_message TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (source_id) REFERENCES connections(id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES connections(id) ON DELETE CASCADE
);

-- 删除审计表（破坏性操作留痕）
CREATE TABLE IF NOT EXISTS delete_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    connection_id INTEGER NOT NULL,
    connection_name TEXT NOT NULL,
    db_type TEXT NOT NULL,
    table_name TEXT NOT NULL,
    where_clause TEXT,
    matched_rows INTEGER DEFAULT 0,
    rows_deleted INTEGER DEFAULT 0,
    batches INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    truncated INTEGER DEFAULT 0,
    error_message TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 索引
CREATE INDEX IF NOT EXISTS idx_connections_env ON connections(env_tag);
CREATE INDEX IF NOT EXISTS idx_connections_db_type ON connections(db_type);
CREATE INDEX IF NOT EXISTS idx_sync_history_created ON sync_history(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sync_history_status ON sync_history(status);
CREATE INDEX IF NOT EXISTS idx_delete_history_created ON delete_history(created_at DESC);