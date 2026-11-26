import React from 'react'
import { Table, Tag, Empty } from 'antd'

export default function FieldDiffTable({ diffResult }) {
  if (!diffResult) {
    return <Empty description="请先选择数据源和表并分析差异" />
  }
  
  const { source_columns, target_columns, source_only, target_only, diff_fields } = diffResult
  
  // 构建对比数据
  const sourceMap = Object.fromEntries(source_columns.map(c => [c.name, c]))
  const targetMap = Object.fromEntries(target_columns.map(c => [c.name, c]))
  const allNames = [...new Set([
    ...source_columns.map(c => c.name),
    ...target_columns.map(c => c.name),
  ])]
  
  const diffMap = Object.fromEntries(diff_fields.map(d => [d.name, d]))
  
  const dataSource = allNames.map(name => {
    const src = sourceMap[name]
    const tgt = targetMap[name]
    const diff = diffMap[name]
    
    let status = 'common'
    if (!src) status = 'target_only'
    else if (!tgt) status = 'source_only'
    else if (diff) status = 'diff'
    
    return {
      key: name,
      name,
      source_type: src?.type || '-',
      target_type: tgt?.type || '-',
      source_nullable: src ? (src.nullable ? 'YES' : 'NO') : '-',
      target_nullable: tgt ? (tgt.nullable ? 'YES' : 'NO') : '-',
      source_default: src?.default ?? '-',
      target_default: tgt?.default ?? '-',
      status,
      diffs: diff?.diffs || [],
    }
  })
  
  const columns = [
    {
      title: '字段名',
      dataIndex: 'name',
      key: 'name',
      width: 160,
      render: (name, record) => (
        <div>
          <span style={{ fontWeight: 500 }}>{name}</span>
          {record.status === 'source_only' && (
            <Tag color="orange" style={{ marginLeft: 4 }}>仅源表</Tag>
          )}
          {record.status === 'target_only' && (
            <Tag color="purple" style={{ marginLeft: 4 }}>仅目标表</Tag>
          )}
        </div>
      ),
    },
    {
      title: '源类型',
      dataIndex: 'source_type',
      key: 'source_type',
      width: 140,
    },
    {
      title: '目标类型',
      dataIndex: 'target_type',
      key: 'target_type',
      width: 140,
      render: (type, record) => (
        <span style={{ color: record.diffs.includes('type') ? '#ff4d4f' : 'inherit' }}>
          {type}
        </span>
      ),
    },
    {
      title: '源可空',
      dataIndex: 'source_nullable',
      key: 'source_nullable',
      width: 80,
    },
    {
      title: '目标可空',
      dataIndex: 'target_nullable',
      key: 'target_nullable',
      width: 80,
      render: (val, record) => (
        <span style={{ color: record.diffs.includes('nullable') ? '#fa8c16' : 'inherit' }}>
          {val}
        </span>
      ),
    },
    {
      title: '源默认值',
      dataIndex: 'source_default',
      key: 'source_default',
      width: 140,
      ellipsis: true,
    },
    {
      title: '目标默认值',
      dataIndex: 'target_default',
      key: 'target_default',
      width: 140,
      ellipsis: true,
      render: (val, record) => (
        <span style={{ color: record.diffs.includes('default') ? '#722ed1' : 'inherit' }}>
          {val === null || val === undefined ? '-' : String(val)}
        </span>
      ),
    },
  ]
  
  return (
    <Table
      columns={columns}
      dataSource={dataSource}
      pagination={false}
      size="small"
      bordered
      scroll={{ x: 'max-content' }}
    />
  )
}