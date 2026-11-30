"""数据查询与导出 API

- POST /api/query         → 执行只读 SQL,返回前 N 行(预览)
- POST /api/query/export  → 执行只读 SQL,全量导出 CSV(不限行数)
"""
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from models import QueryRequest, QueryResponse
from services import QueryService

router = APIRouter(prefix="/api", tags=["数据查询"])


@router.post("/query", response_model=QueryResponse)
async def run_query(request: QueryRequest):
    """执行只读 SQL 并返回前 N 行"""
    try:
        result = await QueryService.run_query(
            connection_id=request.connection_id,
            sql=request.sql,
            limit=request.limit,
        )
        return QueryResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/query/export")
async def export_query(request: QueryRequest):
    """执行只读 SQL 并全量导出为 CSV 文件"""
    try:
        path, row_count = await QueryService.export_csv(
            connection_id=request.connection_id,
            sql=request.sql,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出失败: {e}")

    filename = f"query_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return FileResponse(
        path,
        media_type="text/csv; charset=utf-8",
        filename=filename,
        background=BackgroundTask(QueryService.cleanup_file, path),
        headers={
            "X-Row-Count": str(row_count),
            "Access-Control-Expose-Headers": "Content-Disposition, X-Row-Count",
        },
    )
