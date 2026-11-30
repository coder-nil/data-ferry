"""Pydantic 请求/响应模型"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum


# ============ 数据源相关模型 ============

class DbType(str, Enum):
    """支持的数据库类型"""
    MYSQL = "mysql"
    POSTGRESQL = "postgresql"
    SQLSERVER = "sqlserver"
    ORACLE = "oracle"
    SQLITE = "sqlite"


class EnvTag(str, Enum):
    """环境标签"""
    DEV = "dev"
    TEST = "test"
    STAGING = "staging"
    PROD = "prod"


class ConnectionBase(BaseModel):
    """数据源基础模型"""
    name: str = Field(..., min_length=1, max_length=100, description="配置名称")
    db_type: DbType = Field(default=DbType.MYSQL, description="数据库类型")
    env_tag: EnvTag = Field(default=EnvTag.DEV, description="环境标签")
    host: Optional[str] = Field(None, description="主机地址")
    port: Optional[int] = Field(None, ge=1, le=65535, description="端口")
    user: Optional[str] = Field(None, description="用户名")
    password: str = Field("", description="密码（SQLite 不需要）")
    db_name: str = Field(..., description="数据库名/文件路径")
    charset: Optional[str] = Field(None, description="字符集")
    description: Optional[str] = Field(None, description="描述")
    
    def model_post_init(self, __context):
        """根据数据库类型调整必填字段"""
        # 验证非 SQLite 类型需要连接信息
        if self.db_type != DbType.SQLITE:
            if not self.host:
                raise ValueError("非 SQLite 数据库需要填写主机地址")
            if not self.user:
                raise ValueError("非 SQLite 数据库需要填写用户名")
            if not self.password:
                raise ValueError("非 SQLite 数据库需要填写密码")


class ConnectionCreate(ConnectionBase):
    """创建数据源请求"""
    pass


class ConnectionUpdate(BaseModel):
    """更新数据源请求"""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    db_type: Optional[DbType] = None
    env_tag: Optional[EnvTag] = None
    host: Optional[str] = None
    port: Optional[int] = Field(None, ge=1, le=65535)
    user: Optional[str] = None
    password: Optional[str] = Field(None, description="留空则不修改密码")
    db_name: Optional[str] = None
    charset: Optional[str] = None
    description: Optional[str] = None


class ConnectionResponse(BaseModel):
    """数据源响应（密码脱敏）"""
    id: int
    name: str
    db_type: str
    env_tag: str
    host: Optional[str]
    port: Optional[int]
    user: Optional[str]
    db_name: str
    charset: Optional[str]
    description: Optional[str]
    created_at: datetime
    updated_at: datetime


class ConnectionListResponse(BaseModel):
    """数据源列表响应"""
    connections: List[ConnectionResponse]
    env_tags: List[str]
    db_types: List[str]


class ConnectionTestResponse(BaseModel):
    """测试连接响应"""
    success: bool
    message: str
    version: Optional[str] = None


# ============ 表分析相关模型 ============

class ColumnInfoResponse(BaseModel):
    """字段信息"""
    name: str
    type: str
    nullable: bool
    default: Optional[str]
    key: str
    extra: str


class ConnectionInfoResponse(BaseModel):
    """数据源简要信息"""
    id: int
    name: str
    db_type: str
    env_tag: str


class DiffDetail(BaseModel):
    """差异详情"""
    type: Optional[str] = None
    nullable: Optional[bool] = None
    default: Optional[str] = None


class FieldDiff(BaseModel):
    """字段差异"""
    name: str
    source: DiffDetail
    target: DiffDetail
    diffs: List[str]  # 差异类型列表：type, nullable, default


class AnalyzeDiffResponse(BaseModel):
    """分析差异响应"""
    table_name: str
    target_table: Optional[str] = None
    source_info: ConnectionInfoResponse
    target_info: ConnectionInfoResponse
    source_columns: List[ColumnInfoResponse]
    target_columns: List[ColumnInfoResponse]
    source_only: List[str]  # 源表独有字段
    target_only: List[str]   # 目标表独有字段
    common_columns: List[str]  # 共同字段
    diff_fields: List[FieldDiff]  # 有差异的字段
    source_count: int
    target_count: int
    cross_db_type: bool = False
    type_mapping_notes: Optional[List[str]] = None


# ============ 预览相关模型 ============

class PreviewRequest(BaseModel):
    """预览请求"""
    source_id: int
    table_name: str
    columns: Optional[List[str]] = None
    where_clause: Optional[str] = None
    limit: int = Field(default=100, ge=1, le=1000)


class PreviewResponse(BaseModel):
    """预览响应"""
    columns: List[str]
    rows: List[Dict[str, Any]]
    total_matched: int
    limit: int


# ============ 数据查询相关模型 ============

class QueryRequest(BaseModel):
    """SQL 查询请求(仅支持只读语句)"""
    connection_id: int = Field(..., description="数据源 ID")
    sql: str = Field(..., min_length=1, description="只读 SQL 语句")
    limit: int = Field(default=200, ge=1, le=5000, description="预览页最多返回的行数")


class QueryResponse(BaseModel):
    """SQL 查询响应"""
    columns: List[str]
    rows: List[Dict[str, Any]]
    returned: int
    truncated: bool = Field(False, description="结果是否因 limit 被截断")


# ============ 同步相关模型 ============

class SyncRequest(BaseModel):
    """同步请求"""
    source_id: int
    target_id: int
    table_name: str
    target_table: Optional[str] = None
    where_clause: Optional[str] = None


class SyncResponse(BaseModel):
    """同步任务响应"""
    task_id: str
    status: str


class SyncProgressEvent(BaseModel):
    """SSE 进度事件"""
    stage: str  # preparing, counting, copying, completed, error
    message: Optional[str] = None
    source_count: Optional[int] = None
    target_count: Optional[int] = None
    progress: Optional[int] = None
    copied: Optional[int] = None
    total: Optional[int] = None
    rate: Optional[int] = None
    eta_seconds: Optional[int] = None
    rows_ignored: Optional[int] = None
    duration_ms: Optional[int] = None
    target_count_after: Optional[int] = None


class SyncStatusResponse(BaseModel):
    """同步状态响应"""
    task_id: str
    status: str
    source_id: int
    target_id: int
    table_name: str
    source_count: int = 0
    target_count_before: int = 0
    target_count_after: int = 0
    rows_copied: int = 0
    rows_ignored: int = 0
    duration_ms: int = 0


# ============ 删除相关模型 ============

class DeletePreviewRequest(BaseModel):
    """删除预演（dry-run）请求"""
    connection_id: int = Field(..., description="目标数据源 ID")
    table_name: str = Field(..., min_length=1, description="表名")
    where_clause: Optional[str] = Field(None, description="删除条件；为空表示全表删除")
    limit: int = Field(default=20, ge=1, le=200, description="抽样预览行数")
    max_rows: Optional[int] = Field(
        None, ge=1, description="本次删除上限；超出部分不删"
    )


class DeletePreviewResponse(BaseModel):
    """删除预演响应"""
    connection_id: int
    db_type: str
    table_name: str
    where_clause: Optional[str]
    primary_key: Optional[str]
    primary_key_columns: List[str] = []
    is_composite_key: bool = False
    can_delete: bool
    matched_rows: int
    max_rows: Optional[int]
    will_delete: int
    truncated: bool
    columns: List[str]
    sample_rows: List[Dict[str, Any]]
    warnings: List[str]


class DeleteRequest(BaseModel):
    """执行删除请求"""
    connection_id: int = Field(..., description="目标数据源 ID")
    table_name: str = Field(..., min_length=1, description="表名")
    where_clause: Optional[str] = Field(None, description="删除条件；为空表示全表删除")
    batch_size: int = Field(default=1000, ge=1, le=10000, description="每批删除行数")
    max_rows: Optional[int] = Field(None, ge=1, description="本次删除上限")
    confirm_table_name: Optional[str] = Field(
        None, description="无条件删除时必须回填完整表名"
    )
    dry_run_confirmed: bool = Field(
        False, description="是否已完成预演确认（必须为 true）"
    )


class DeleteResponse(BaseModel):
    """删除任务响应"""
    task_id: str
    status: str


class DeleteStatusResponse(BaseModel):
    """删除任务状态响应"""
    task_id: str
    status: str
    connection_id: Optional[int] = None
    table_name: Optional[str] = None
    where_clause: Optional[str] = None
    error: Optional[str] = None


# ============ 历史记录相关模型 ============

class HistoryListResponse(BaseModel):
    """历史记录列表响应"""
    items: List[Dict[str, Any]]
    total: int
    page: int
    page_size: int


class HistoryDetailResponse(BaseModel):
    """历史记录详情"""
    id: int
    source_id: int
    target_id: int
    source_name: str
    target_name: str
    source_db_type: str
    target_db_type: str
    table_name: str
    target_table: Optional[str]
    where_clause: Optional[str]
    source_count: int
    target_count_before: int
    target_count_after: int
    rows_copied: int
    rows_ignored: int
    duration_ms: int
    status: str
    error_message: Optional[str]
    created_at: datetime
