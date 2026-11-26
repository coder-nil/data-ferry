"""数据源管理 API"""
from typing import Optional
from fastapi import APIRouter, HTTPException, Query

from models import (
    ConnectionCreate,
    ConnectionUpdate,
    ConnectionResponse,
    ConnectionListResponse,
    ConnectionTestResponse,
)
from services import ConnectionService
from adapters import get_adapter, build_connection_config

router = APIRouter(prefix="/api/connections", tags=["数据源管理"])


@router.get("", response_model=ConnectionListResponse)
async def list_connections(
    env_tag: Optional[str] = Query(None, description="环境标签筛选"),
    db_type: Optional[str] = Query(None, description="数据库类型筛选"),
):
    """列出所有数据源"""
    try:
        result = await ConnectionService.list_connections(
            env_tag=env_tag, db_type=db_type
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("", response_model=ConnectionResponse)
async def create_connection(data: ConnectionCreate):
    """创建数据源"""
    try:
        conn_id = await ConnectionService.create_connection(data.model_dump())
        result = await ConnectionService.get_connection(conn_id)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{conn_id}", response_model=ConnectionResponse)
async def get_connection(conn_id: int):
    """获取数据源详情"""
    result = await ConnectionService.get_connection(conn_id)
    if not result:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return result


@router.put("/{conn_id}", response_model=ConnectionResponse)
async def update_connection(conn_id: int, data: ConnectionUpdate):
    """更新数据源"""
    update_data = data.model_dump(exclude_none=True)

    try:
        success = await ConnectionService.update_connection(conn_id, update_data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if not success:
        raise HTTPException(status_code=404, detail="数据源不存在")
    
    result = await ConnectionService.get_connection(conn_id)
    return result


@router.delete("/{conn_id}")
async def delete_connection(conn_id: int):
    """删除数据源"""
    success = await ConnectionService.delete_connection(conn_id)
    if not success:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return {"message": "删除成功"}


@router.post("/{conn_id}/test", response_model=ConnectionTestResponse)
async def test_connection(conn_id: int):
    """测试连接"""
    config = await ConnectionService.get_connection_with_password(conn_id)
    if not config:
        raise HTTPException(status_code=404, detail="数据源不存在")
    
    try:
        adapter = get_adapter(config["db_type"])
        conn_config = build_connection_config(config)
        result = adapter.test_connection(conn_config)
        
        if not result["success"]:
            raise HTTPException(status_code=400, detail=result["message"])
        
        return ConnectionTestResponse(
            success=True,
            message="连接成功",
            version=result.get("version", "Unknown")
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))