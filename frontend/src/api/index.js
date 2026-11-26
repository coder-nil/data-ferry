import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 60000,
})

// ============ 数据源 API ============

export const connectionApi = {
  list: (params = {}) => api.get('/connections', { params }),
  get: (id) => api.get(`/connections/${id}`),
  create: (data) => api.post('/connections', data),
  update: (id, data) => api.put(`/connections/${id}`, data),
  delete: (id) => api.delete(`/connections/${id}`),
  test: (id) => api.post(`/connections/${id}/test`),
}

// ============ 表 API ============

export const tableApi = {
  getTables: (connId) => api.get(`/connections/${connId}/tables`),
  analyzeDiff: (data) => api.post('/analyze-diff', data),
  preview: (data) => api.post('/preview', data),
}

// ============ 同步 API ============

export const syncApi = {
  start: (data) => api.post('/sync', data),
  getStatus: (taskId) => api.get(`/sync/${taskId}`),
  getStreamUrl: (taskId) => `/api/sync/${taskId}/stream`,
}

// ============ 删除 API ============

export const deleteApi = {
  // 预演（dry-run）：统计命中行数并抽样，无副作用
  preview: (data) => api.post('/delete/preview', data),
  // 执行分批删除（需先完成预演确认）
  start: (data) => api.post('/delete', data),
  cancel: (taskId) => api.post(`/delete/${taskId}/cancel`),
  getStatus: (taskId) => api.get(`/delete/${taskId}`),
  getStreamUrl: (taskId) => `/api/delete/${taskId}/stream`,
}

// ============ 历史记录 API ============

export const historyApi = {
  list: (params = {}) => api.get('/history', { params }),
  get: (id, taskType = 'sync') => api.get(`/history/${taskType}/${id}`),
  delete: (id, taskType = 'sync') => api.delete(`/history/${taskType}/${id}`),
  clear: (taskType) => api.delete('/history', { params: taskType ? { task_type: taskType } : {} }),
}

// ============ SSE 事件流 ============

export const createSSEConnection = (taskId, onMessage, onError, streamUrl) => {
  const eventSource = new EventSource(streamUrl || syncApi.getStreamUrl(taskId))
  let closed = false

  const close = () => {
    if (closed) return
    closed = true
    eventSource.close()
  }
  
  eventSource.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data)
      if (['completed', 'cancelled', 'error', 'done'].includes(data.stage)) {
        close()
      }
      onMessage(data)
    } catch (e) {
      close()
      onError(e)
    }
  }
  
  eventSource.onerror = (error) => {
    if (closed) return
    close()
    onError(error)
  }
  
  return close
}

export default api