import React from 'react'
import { Progress, Alert, Space, Tag } from 'antd'

export default function DeleteProgress({ progress, status }) {
  if (status === 'error') {
    return (
      <Alert
        type="error"
        message="删除失败"
        description={progress?.message || '未知错误'}
        showIcon
      />
    )
  }

  const isStopping = status === 'cancelling'
  const isFinishing = status === 'finishing'
  const isCancelled = status === 'cancelled'
  const pendingMessage = isStopping ? '正在终止：当前批次结束后，不再执行后续批次。'
    : isFinishing ? '删除任务正在收尾，请等待最终结果。' : null

  if (!progress) {
    return <Alert type="info" message={pendingMessage || '正在准备删除任务…'} showIcon />
  }

  const isCompleted = status === 'completed'
  const isTruncated = isCompleted && progress.truncated
  const progressMessage = pendingMessage || progress.message
  const alertType = isCancelled || isTruncated ? 'warning' : isCompleted ? 'success' : 'info'

  return (
    <div className="sync-progress">
      {progressMessage && (
        <Alert
          message={progressMessage}
          type={alertType}
          showIcon
          style={{ marginBottom: 16 }}
        />
      )}

      <Progress
        percent={isCompleted ? 100 : (progress.progress || 0)}
        status={isCancelled ? 'normal' : isCompleted ? (isTruncated ? 'exception' : 'success') : 'active'}
        size={12}
      />

      <div className="sync-stats">
        <div className="sync-stat-item">
          <span className="sync-stat-label">已删除</span>
          <span className="sync-stat-value">
            {(progress.deleted || 0).toLocaleString()}
            <span style={{ fontSize: 14, color: '#999', marginLeft: 4 }}>
              / {(progress.target || progress.total || 0).toLocaleString()}
            </span>
          </span>
        </div>

        <div className="sync-stat-item">
          <span className="sync-stat-label">批次</span>
          <span className="sync-stat-value">
            {(progress.batches || 0).toLocaleString()}
          </span>
        </div>

        {status === 'running' && progress.rate > 0 && (
          <div className="sync-stat-item">
            <span className="sync-stat-label">速度</span>
            <span className="sync-stat-value">
              {progress.rate.toLocaleString()}
              <span style={{ fontSize: 14, color: '#999', marginLeft: 4 }}>行/秒</span>
            </span>
          </div>
        )}

        {status === 'running' && progress.eta_seconds > 0 && (
          <div className="sync-stat-item">
            <span className="sync-stat-label">预计剩余</span>
            <span className="sync-stat-value">{progress.eta_seconds}s</span>
          </div>
        )}

        {(isCompleted || isCancelled) && progress.duration_ms !== undefined && (
          <div className="sync-stat-item">
            <span className="sync-stat-label">耗时</span>
            <span className="sync-stat-value">
              {(progress.duration_ms / 1000).toFixed(2)}s
            </span>
          </div>
        )}

        {isCompleted && (
          <div className="sync-stat-item">
            <span className="sync-stat-label">表中剩余</span>
            <span className="sync-stat-value">
              {(progress.remaining_after || 0).toLocaleString()}
            </span>
          </div>
        )}
      </div>

      {isTruncated && (
        <Space style={{ marginTop: 12 }}>
          <Tag color="orange">已达上限提前停止</Tag>
          <span style={{ color: '#999', fontSize: 12 }}>
            表中仍有符合条件的数据，可再次预演并继续删除
          </span>
        </Space>
      )}
    </div>
  )
}
