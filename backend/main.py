"""FastAPI 应用入口"""
from contextlib import asynccontextmanager
from fastapi import FastAPI

from db import init_db
from routers import (
    connections_router,
    tables_router,
    sync_router,
    delete_router,
    history_router,
    query_router,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时初始化数据库
    await init_db()
    yield
    # 关闭时清理


app = FastAPI(
    title="ETL Web",
    description="数据拷贝工具 Web 版",
    version="1.0.0",
    lifespan=lifespan,
)

# 前端通过同源 /api 代理访问后端，不开放跨域访问。
# 注册路由
app.include_router(connections_router)
app.include_router(tables_router)
app.include_router(sync_router)
app.include_router(delete_router)
app.include_router(history_router)
app.include_router(query_router)


@app.get("/")
async def root():
    """根路径"""
    return {
        "name": "ETL Web",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health")
async def health():
    """健康检查"""
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)