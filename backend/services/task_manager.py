"""通用异步任务管理器

同一套机制被同步任务与删除任务复用：后台线程执行阻塞型数据库操作，
通过队列向 SSE 接口推送进度事件。
"""
import asyncio
from threading import Lock
from typing import Dict, Optional
from datetime import datetime


class TaskManager:
    """任务状态与事件队列管理器"""

    def __init__(self):
        self._tasks: Dict[str, Dict] = {}
        self._queues: Dict[str, asyncio.Queue] = {}
        self._loops: Dict[str, asyncio.AbstractEventLoop] = {}
        self._status_lock = Lock()

    def create_task(self, task_id: str, **initial) -> asyncio.Queue:
        """创建新任务，返回事件队列"""
        queue = asyncio.Queue()
        self._queues[task_id] = queue
        self._loops[task_id] = asyncio.get_running_loop()
        with self._status_lock:
            self._tasks[task_id] = {
                "status": "running",
                "stage": "preparing",
                "created_at": datetime.now(),
                **initial,
            }
        return queue

    def update_status(self, task_id: str, **kwargs):
        """更新任务状态"""
        with self._status_lock:
            if task_id in self._tasks:
                self._tasks[task_id].update(kwargs)

    def get_status(self, task_id: str) -> Optional[Dict]:
        """获取任务状态快照"""
        with self._status_lock:
            task = self._tasks.get(task_id)
            return task.copy() if task else None

    def request_cancel(self, task_id: str, task_type: str) -> Optional[Dict]:
        """发出协作式终止请求；重复或过晚的请求只返回当前状态。"""
        with self._status_lock:
            task = self._tasks.get(task_id)
            if not task or task.get("task_type") != task_type:
                return None
            if task["status"] == "running":
                task["status"] = "cancelling"
            return task.copy()

    def begin_finishing(self, task_id: str) -> bool:
        """关闭终止窗口，并返回是否已收到终止请求。"""
        with self._status_lock:
            task = self._tasks.get(task_id)
            if not task:
                return False
            cancelled = task["status"] == "cancelling"
            task["status"] = "finishing"
            return cancelled

    async def get_event(self, task_id: str) -> Optional[Dict]:
        """获取下一个事件（超时返回 None，由调用方发心跳）"""
        queue = self._queues.get(task_id)
        if not queue:
            return None
        try:
            return await asyncio.wait_for(queue.get(), timeout=30)
        except asyncio.TimeoutError:
            return None

    async def put_event(self, task_id: str, event: Dict):
        """向任务队列投递事件，兼容同/异事件循环"""
        queue = self._queues.get(task_id)
        loop = self._loops.get(task_id)
        if not queue or not loop:
            return

        if asyncio.get_running_loop() is loop:
            await queue.put(event)
        else:
            loop.call_soon_threadsafe(queue.put_nowait, event)

    def put_event_sync(self, task_id: str, event: Dict):
        """从同步工作线程安全地投递事件到事件循环"""
        queue = self._queues.get(task_id)
        loop = self._loops.get(task_id)
        if queue and loop:
            loop.call_soon_threadsafe(queue.put_nowait, event)

    def complete_task(self, task_id: str):
        """完成任务"""
        self.update_status(task_id, status="completed")
        if task_id in self._queues:
            self.put_event_sync(task_id, {"stage": "done"})

    def fail_task(self, task_id: str, error: str):
        """标记任务失败，并通知 SSE 流结束"""
        self.update_status(task_id, status="failed", error=error)
        self.put_event_sync(task_id, {"stage": "done"})

    def expire_task(self, task_id: str, delay: float):
        """短期保留结果，供 SSE 断线后的状态查询使用。"""
        loop = self._loops.get(task_id)
        if loop:
            loop.call_soon_threadsafe(loop.call_later, delay, self.remove_task, task_id)

    def remove_task(self, task_id: str):
        """移除任务"""
        with self._status_lock:
            self._tasks.pop(task_id, None)
        self._queues.pop(task_id, None)
        self._loops.pop(task_id, None)


# 全局单例：同步与删除共用，确保 SSE 路由能查到服务端创建的任务
task_manager = TaskManager()
