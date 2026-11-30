"""表查询 API"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional

from models import ColumnInfoResponse
from services import TableService

router = APIRouter(prefix="/api", tags=["表"])


@router.get("/connections/{conn_id}/tables", response_model=List[str])
async def get_tables(conn_id: int):
    """列出数据源的所有表"""
    try:
        tables = await TableService.get_tables(conn_id)
        return tables
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/connections/{conn_id}/tables/{table_name}/columns",
            response_model=List[ColumnInfoResponse])
async def get_table_columns(conn_id: int, table_name: str):
    """列出指定表的字段(用于查询编辑器的补全提示)"""
    try:
        return await TableService.get_columns(conn_id, table_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class AnalyzeDiffRequest(BaseModel):
    """分析差异请求"""
    source_id: int
    target_id: int
    table_name: str
    target_table: Optional[str] = None
    where_clause: Optional[str] = None


@router.post("/analyze-diff")
async def analyze_diff(request: AnalyzeDiffRequest):
    """分析两个数据源之间表的差异"""
    try:
        result = await TableService.analyze_diff(
            source_id=request.source_id,
            target_id=request.target_id,
            table_name=request.table_name,
            target_table=request.target_table,
            where=request.where_clause,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))