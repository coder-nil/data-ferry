"""API 路由"""
from .connections import router as connections_router
from .tables import router as tables_router
from .sync import router as sync_router
from .delete import router as delete_router
from .history import router as history_router
from .query import router as query_router

__all__ = [
    "connections_router",
    "tables_router",
    "sync_router",
    "delete_router",
    "history_router",
    "query_router",
]