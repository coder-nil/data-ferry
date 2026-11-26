import React from 'react'
import { Table, Tag, Space, Button, Popconfirm } from 'antd'
import { EditOutlined, DeleteOutlined, ApiOutlined } from '@ant-design/icons'
import DbTypeTag from './DbTypeTag'
import EnvTag from './EnvTag'

export default function ConnectionList({ 
  connections, 
  onEdit, 
  onDelete, 
  onTest,
  loading = false 
}) {
  const columns = [
    {
      title: '名称',
      dataIndex: 'name',
      key: 'name',
      render: (name, record) => (
        <div>
          <div style={{ fontWeight: 500 }}>{name}</div>
          {record.description && (
            <div style={{ fontSize: '12px', color: '#999', marginTop: '2px' }}>
              {record.description}
            </div>
          )}
        </div>
      ),
    },
    {
      title: '数据库',
      dataIndex: 'db_type',
      key: 'db_type',
      render: (type) => <DbTypeTag type={type} />,
      width: 140,
    },
    {
      title: '环境',
      dataIndex: 'env_tag',
      key: 'env_tag',
      render: (env) => <EnvTag env={env} />,
      width: 90,
    },
    {
      title: '主机',
      dataIndex: 'host',
      key: 'host',
      render: (host, record) => (
        <span style={{ fontFamily: 'monospace', fontSize: '13px' }}>
          {host || '-'}
          {record.port ? `:${record.port}` : ''}
        </span>
      ),
      width: 200,
    },
    {
      title: '数据库',
      dataIndex: 'db_name',
      key: 'db_name',
      ellipsis: true,
      width: 200,
    },
    {
      title: '操作',
      key: 'actions',
      render: (_, record) => (
        <Space size="small">
          <Button
            size="small"
            icon={<ApiOutlined />}
            onClick={() => onTest(record)}
          >
            测试
          </Button>
          <Button
            size="small"
            icon={<EditOutlined />}
            onClick={() => onEdit(record)}
          >
            编辑
          </Button>
          <Popconfirm
            title="确认删除"
            description="删除数据源将同时清除相关的历史记录，是否继续？"
            onConfirm={() => onDelete(record)}
            okText="确认"
            cancelText="取消"
          >
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
            >
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
      width: 200,
      fixed: 'right',
    },
  ]
  
  return (
    <Table
      columns={columns}
      dataSource={connections}
      rowKey="id"
      loading={loading}
      pagination={{ pageSize: 10, showSizeChanger: false }}
      scroll={{ x: 'max-content' }}
      size="middle"
    />
  )
}