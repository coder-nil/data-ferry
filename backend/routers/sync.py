"""同步任务 API"""
import asyncio
import json
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from typing import AsyncGenerator

from models import SyncRequest, SyncResponse, PreviewRequest, PreviewResponse
from services import SyncService, TableService, task_manager

router = APIRouter(prefix="/api", tags=["同步"])


@router.post("/preview", response_model=PreviewResponse)
async def preview(request: PreviewRequest):
    """预览数据（前 N 行）"""
    try:
        result = await TableService.preview(
            source_id=request.source_id,
            table_name=request.table_name,
            columns=request.columns,
            where=request.where_clause,
            limit=request.limit,
        )
        return PreviewResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/sync", response_model=SyncResponse)
async def start_sync(request: SyncRequest):
    """发起同步任务"""
    try:
        task_id = await SyncService.start_sync(
            source_id=request.source_id,
            target_id=request.target_id,
            table_name=request.table_name,
            target_table=request.target_table,
            where_clause=request.where_clause,
        )
        return SyncResponse(task_id=task_id, status="running")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/sync/{task_id}/stream")
async def sync_stream(task_id: str):
    """SSE 进度流"""
    
    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            # 等待任务创建完成
            max_wait = 50  # 最多等待 5 秒
            while max_wait > 0:
                if task_manager.get_status(task_id):
                    break
                await asyncio.sleep(0.1)
                max_wait -= 1
            
            if not task_manager.get_status(task_id):
                yield f"data: {json.dumps({'stage': 'error', 'message': '任务不存在'}, ensure_ascii=False)}\n\n"
                return
            
            # 持续获取事件
            while True:
                event = await task_manager.get_event(task_id)
                if event is None:
                    # 超时（30 秒无事件），返回心跳
                    yield ": heartbeat\n\n"
                    continue
                
                # 发送事件
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                
                # 检查是否结束
                if event.get("stage") in ("completed", "error", "done"):
                    break
            
            # 清理任务
            task_manager.remove_task(task_id)
        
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
        }
    )


@router.get("/sync/{task_id}")
async def get_sync_status(task_id: str):
    """获取同步任务状态"""
    status = await SyncService.get_task_status(task_id)
    if not status:
        raise HTTPException(status_code=404, detail="任务不存在")
    return status