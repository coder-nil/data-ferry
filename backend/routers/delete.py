"""分页删除任务 API

三道闸门对应关系：
- POST /api/delete/preview  → 闸门 1：dry-run 预演（只读，无副作用）
- POST /api/delete          → 闸门 2：确认后提交（校验 dry_run_confirmed 与表名回填）
- GET  /api/delete/{id}/stream → 闸门 3：分批执行 + SSE 实时进度
- POST /api/delete/{id}/cancel → 请求在批次边界终止
"""
import asyncio
import json
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from typing import AsyncGenerator

from models import (
    DeletePreviewRequest,
    DeletePreviewResponse,
    DeleteRequest,
    DeleteResponse,
)
from services import DeleteService, task_manager

router = APIRouter(prefix="/api", tags=["删除"])


@router.post("/delete/preview", response_model=DeletePreviewResponse)
async def preview_delete(request: DeletePreviewRequest):
    """预演删除（dry-run）：统计命中行数并抽样，不产生任何写操作"""
    try:
        result = await DeleteService.preview(
            conn_id=request.connection_id,
            table_name=request.table_name,
            where_clause=request.where_clause,
            limit=request.limit,
            max_rows=request.max_rows,
        )
        return DeletePreviewResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/delete", response_model=DeleteResponse)
async def start_delete(request: DeleteRequest):
    """发起分页删除任务（必须先完成预演确认）"""
    try:
        task_id = await DeleteService.start_delete(
            conn_id=request.connection_id,
            table_name=request.table_name,
            where_clause=request.where_clause,
            batch_size=request.batch_size,
            max_rows=request.max_rows,
            confirm_table_name=request.confirm_table_name,
            dry_run_confirmed=request.dry_run_confirmed,
        )
        return DeleteResponse(task_id=task_id, status="running")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/delete/{task_id}/cancel")
async def cancel_delete(task_id: str):
    """请求终止删除。已经开始的批次不回滚。"""
    status = task_manager.request_cancel(task_id, task_type="delete")
    if not status:
        raise HTTPException(status_code=404, detail="删除任务不存在")
    return {"task_id": task_id, "status": status["status"]}


@router.get("/delete/{task_id}/stream")
async def delete_stream(task_id: str):
    """SSE 删除进度流"""

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            while True:
                status = await DeleteService.get_task_status(task_id)
                if not status:
                    yield f"data: {json.dumps({'stage': 'error', 'message': '任务不存在'}, ensure_ascii=False)}\n\n"
                    return
                if status.get("result"):
                    yield f"data: {json.dumps(status['result'], ensure_ascii=False)}\n\n"
                    return

                event = await task_manager.get_event(task_id)
                if event is None:
                    # 30 秒无事件，发送心跳保活
                    yield ": heartbeat\n\n"
                    continue

                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

                if event.get("stage") in ("completed", "cancelled", "error", "done"):
                    return

        except asyncio.CancelledError:
            # 客户端断开连接
            pass
        except Exception as e:
            yield f"data: {json.dumps({'stage': 'error', 'message': str(e)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/delete/{task_id}")
async def get_delete_status(task_id: str):
    """获取删除任务状态"""
    status = await DeleteService.get_task_status(task_id)
    if not status:
        raise HTTPException(status_code=404, detail="任务不存在")
    return status
