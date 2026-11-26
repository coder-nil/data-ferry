import React from 'react'
import { Table, Empty } from 'antd'

export default function PreviewTable({ preview }) {
  if (!preview || !preview.rows || preview.rows.length === 0) {
    return <Empty description="无预览数据" />
  }
  
  const { columns, rows, total_matched, limit } = preview
  
  const tableColumns = columns.map(col => ({
    title: col,
    dataIndex: col,
    key: col,
    ellipsis: true,
    width: 120,
  }))
  
  return (
    <div>
      <div style={{ marginBottom: 12, color: '#666', fontSize: 13 }}>
        共匹配 <strong style={{ color: '#1677ff' }}>{total_matched.toLocaleString()}</strong> 条记录，
        显示前 {limit} 条
      </div>
      <div className="preview-table-container">
        <Table
          columns={tableColumns}
          dataSource={rows.map((row, idx) => ({ ...row, key: idx }))}
          size="small"
          bordered
          pagination={false}
          scroll={{ x: 'max-content' }}
        />
      </div>
    </div>
  )
}