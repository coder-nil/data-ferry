"""历史记录 API（同步 + 删除）"""
from fastapi import APIRouter, HTTPException, Query
from typing import Optional

from services import HistoryService

router = APIRouter(prefix="/api/history", tags=["历史记录"])


@router.get("")
async def list_history(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    status: Optional[str] = Query(None, description="状态筛选: running/success/failed/cancelled/all"),
    connection_id: Optional[int] = Query(None, description="数据源 ID"),
    task_type: Optional[str] = Query(
        None, description="任务类型筛选: sync/delete/all"
    ),
):
    """分页查询历史记录（默认包含同步与删除）"""
    try:
        result = await HistoryService.list_history(
            page=page,
            page_size=page_size,
            status=status,
            connection_id=connection_id,
            task_type=task_type,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{task_type}/{history_id}")
async def get_history(task_type: str, history_id: int):
    """获取历史记录详情

    task_type: sync（同步）| delete（删除）
    """
    if task_type not in ("sync", "delete"):
        raise HTTPException(status_code=400, detail="task_type 只能是 sync 或 delete")

    result = await HistoryService.get_history(history_id, task_type)
    if not result:
        raise HTTPException(status_code=404, detail="历史记录不存在")
    return result


@router.delete("/{task_type}/{history_id}")
async def delete_history(task_type: str, history_id: int):
    """删除单条历史记录"""
    if task_type not in ("sync", "delete"):
        raise HTTPException(status_code=400, detail="task_type 只能是 sync 或 delete")

    success = await HistoryService.delete_history(history_id, task_type)
    if not success:
        raise HTTPException(status_code=404, detail="历史记录不存在")
    return {"message": "删除成功"}


@router.delete("")
async def clear_history(
    task_type: Optional[str] = Query(
        None, description="只清空指定类型: sync/delete；不传则全部清空"
    ),
):
    """清空历史记录"""
    if task_type not in (None, "sync", "delete", "all"):
        raise HTTPException(status_code=400, detail="task_type 只能是 sync/delete/all")

    count = await HistoryService.clear_history(task_type)
    return {"message": f"已清空 {count} 条记录"}
