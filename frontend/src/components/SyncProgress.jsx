import React from 'react'
import { Progress, Statistic, Card, Alert } from 'antd'

export default function SyncProgress({ progress, status, errorMessage }) {
  if (status === 'error') {
    return (
      <Alert
        type="error"
        message="同步失败"
        description={errorMessage || '未知错误'}
        showAction="true"
      />
    )
  }
  
  if (!progress) {
    return null
  }
  
  const isCompleted = status === 'completed'
  
  return (
    <div className="sync-progress">
      {progress.message && (
        <Alert
          message={progress.message}
          type={isCompleted ? 'success' : 'info'}
          showIcon
          style={{ marginBottom: 16 }}
        />
      )}
      
      <Progress
        percent={progress.progress || 0}
        status={
          status === 'error' ? 'exception' :
          isCompleted ? 'success' :
          'active'
        }
        size={12}
      />
      
      <div className="sync-stats">
        <div className="sync-stat-item">
          <span className="sync-stat-label">已复制</span>
          <span className="sync-stat-value">
            {(progress.copied || 0).toLocaleString()} 
            <span style={{ fontSize: 14, color: '#999', marginLeft: 4 }}>
              / {(progress.total || 0).toLocaleString()}
            </span>
          </span>
        </div>
        
        <div className="sync-stat-item">
          <span className="sync-stat-label">忽略</span>
          <span className="sync-stat-value">
            {(progress.rows_ignored || 0).toLocaleString()}
          </span>
        </div>
        
        <div className="sync-stat-item">
          <span className="sync-stat-label">速度</span>
          <span className="sync-stat-value">
            {(progress.rate || 0).toLocaleString()}
            <span style={{ fontSize: 14, color: '#999', marginLeft: 4 }}>条/秒</span>
          </span>
        </div>
        
        {progress.eta_seconds !== undefined && progress.eta_seconds > 0 && (
          <div className="sync-stat-item">
            <span className="sync-stat-label">预计剩余</span>
            <span className="sync-stat-value">{progress.eta_seconds}s</span>
          </div>
        )}
        
        {isCompleted && progress.duration_ms !== undefined && (
          <div className="sync-stat-item">
            <span className="sync-stat-label">耗时</span>
            <span className="sync-stat-value">
              {(progress.duration_ms / 1000).toFixed(1)}s
            </span>
          </div>
        )}
      </div>
    </div>
  )
}