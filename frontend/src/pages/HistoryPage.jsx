import React, { useState, useEffect } from 'react'
import { Card, Table, Select, Button, Drawer, message, Popconfirm, Space, Tag, Input, Tooltip } from 'antd'
import { SearchOutlined, ReloadOutlined, DeleteOutlined, ClearOutlined, SyncOutlined, ExportOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import dayjs from 'dayjs'
import { historyApi } from '../api'
import DbTypeTag from '../components/DbTypeTag'

const STATUS_OPTIONS = [
  { value: 'all', label: '全部状态' },
  { value: 'success', label: '成功' },
  { value: 'failed', label: '失败' },
  { value: 'running', label: '运行中' },
  { value: 'cancelled', label: '已终止' },
]

const TASK_TYPE_OPTIONS = [
  { value: 'all', label: '全部类型' },
  { value: 'sync', label: '同步' },
  { value: 'delete', label: '删除' },
]

const STATUS_COLORS = {
  success: 'green',
  failed: 'red',
  running: 'blue',
  cancelled: 'orange',
}

const STATUS_LABELS = {
  success: '成功',
  failed: '失败',
  running: '运行中',
  cancelled: '已终止',
}

const isPartialSync = (item) => item.task_type === 'sync' && item.status === 'failed' && item.rows_copied > 0

export default function HistoryPage() {
  const navigate = useNavigate()
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [filters, setFilters] = useState({
    status: 'all',
    taskType: 'all',
    search: '',
  })
  const [loading, setLoading] = useState(false)
  const [detailItem, setDetailItem] = useState(null)
  const [drawerOpen, setDrawerOpen] = useState(false)
  
  const loadHistory = async () => {
    setLoading(true)
    try {
      const res = await historyApi.list({
        page,
        page_size: pageSize,
        status: filters.status === 'all' ? undefined : filters.status,
        task_type: filters.taskType === 'all' ? undefined : filters.taskType,
      })
      let list = res.data.items
      
      // 客户端搜索过滤
      if (filters.search) {
        const s = filters.search.toLowerCase()
        list = list.filter(item => 
          item.table_name?.toLowerCase().includes(s) ||
          item.source_name?.toLowerCase().includes(s) ||
          item.target_name?.toLowerCase().includes(s) ||
          item.connection_name?.toLowerCase().includes(s)
        )
      }
      
      setItems(list)
      setTotal(res.data.total)
    } catch (error) {
      message.error('加载历史记录失败')
    } finally {
      setLoading(false)
    }
  }
  
  useEffect(() => {
    loadHistory()
  }, [page, pageSize, filters.status, filters.taskType])
  
  const handleFilterChange = (key, value) => {
    setFilters(prev => ({ ...prev, [key]: value }))
    setPage(1)
  }
  
  // 搜索框 debounce
  useEffect(() => {
    const debounce = setTimeout(() => {
      if (page === 1) {
        loadHistory()
      } else {
        setPage(1)
      }
    }, 300)
    return () => clearTimeout(debounce)
  }, [filters.search])
  
  const handleViewDetail = async (item) => {
    try {
      const res = await historyApi.get(item.id, item.task_type)
      setDetailItem(res.data)
      setDrawerOpen(true)
    } catch (error) {
      message.error('加载详情失败')
    }
  }
  
  const handleDelete = async (item) => {
    try {
      await historyApi.delete(item.id, item.task_type)
      message.success('删除成功')
      loadHistory()
    } catch (error) {
      message.error('删除失败')
    }
  }
  
  const handleClearAll = async () => {
    try {
      await historyApi.clear()
      message.success('已清空所有历史记录')
      loadHistory()
    } catch (error) {
      message.error('清空失败')
    }
  }
  
  const handleReuse = (item) => {
    // 存储复用数据到 sessionStorage
    sessionStorage.setItem('reuse_config', JSON.stringify({
      source_id: item.source_id,
      target_id: item.target_id,
      table_name: item.table_name,
      target_table: item.target_table,
      where_clause: item.where_clause,
    }))
    
    message.success('配置已载入，正在跳转至同步页面...')
    navigate('/sync')
  }
  
  const handleReuseDelete = (item) => {
    sessionStorage.setItem('reuse_delete_config', JSON.stringify({
      connection_id: item.connection_id,
      table_name: item.table_name,
      where_clause: item.where_clause,
    }))
    
    message.success('配置已载入，正在跳转至删除页面...')
    navigate('/delete')
  }
  
  const columns = [
    {
      title: '时间',
      dataIndex: 'created_at',
      key: 'created_at',
      width: 160,
      render: (text) => dayjs(text).format('YYYY-MM-DD HH:mm:ss'),
    },
    {
      title: '类型',
      dataIndex: 'task_type',
      key: 'task_type',
      width: 80,
      render: (t) => t === 'delete'
        ? <Tag color="red" icon={<DeleteOutlined />}>删除</Tag>
        : <Tag color="blue" icon={<SyncOutlined />}>同步</Tag>,
    },
    {
      title: '数据源',
      key: 'datasource',
      width: 240,
      render: (_, record) => {
        // 删除：只有一个数据源
        if (record.task_type === 'delete') {
          return (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <DbTypeTag type={record.db_type} showLabel={false} />
              <span>{record.connection_name}</span>
            </div>
          )
        }
        // 同步：源 → 目标
        return (
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <DbTypeTag type={record.source_db_type} showLabel={false} />
              <span>{record.source_name}</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
              <DbTypeTag type={record.target_db_type} showLabel={false} />
              <span>{record.target_name}</span>
            </div>
          </div>
        )
      },
    },
    {
      title: '表名',
      dataIndex: 'table_name',
      key: 'table_name',
      render: (name, record) => (
        <div>
          <div style={{ fontWeight: 500 }}>{name}</div>
          {record.target_table && record.target_table !== name && (
            <div style={{ fontSize: 12, color: '#999' }}>
              → {record.target_table}
            </div>
          )}
        </div>
      ),
      width: 160,
    },
    {
      title: 'WHERE',
      dataIndex: 'where_clause',
      key: 'where_clause',
      ellipsis: true,
      width: 160,
      render: (text) => text ? (
          <code style={{ fontSize: 12, background: '#f5f5f5', padding: '2px 6px', borderRadius: 4 }}>
            {text}
          </code>
        ) : <span style={{ color: '#ccc' }}>-</span>,
    },
    {
      title: '行数',
      key: 'rows',
      width: 110,
      render: (_, record) => {
        if (record.task_type === 'delete') {
          return (
            <div style={{ fontSize: 12 }}>
              <div>删除: <strong style={{ color: '#ff4d4f' }}>{(record.rows_deleted || 0).toLocaleString()}</strong></div>
              <div>命中: <span style={{ color: '#999' }}>{(record.matched_rows || 0).toLocaleString()}</span></div>
            </div>
          )
        }
        return (
          <div style={{ fontSize: 12 }}>
            <div>复制: <strong style={{ color: '#52c41a' }}>{(record.rows_copied || 0).toLocaleString()}</strong></div>
            <div>忽略: <strong style={{ color: '#fa8c16' }}>{(record.rows_ignored || 0).toLocaleString()}</strong></div>
          </div>
        )
      },
    },
    {
      title: '耗时',
      dataIndex: 'duration_ms',
      key: 'duration_ms',
      render: (ms) => ms ? `${(ms / 1000).toFixed(2)}s` : '-',
      width: 80,
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      render: (status, record) => (
        <Space size={4}>
          <Tag color={isPartialSync(record) ? 'orange' : STATUS_COLORS[status]}>
            {isPartialSync(record) ? '失败 · 部分写入' : (STATUS_LABELS[status] || status)}
          </Tag>
          {record.truncated ? (
            <Tooltip title="达到删除上限提前停止">
              <Tag color="orange">限幅</Tag>
            </Tooltip>
          ) : null}
        </Space>
      ),
      width: 145,
    },
    {
      title: '操作',
      key: 'actions',
      render: (_, record) => (
        <Space>
          <Button size="small" onClick={() => handleViewDetail(record)}>
            详情
          </Button>
          {record.task_type === 'sync' ? (
            <Button 
              size="small" 
              type="primary" 
              icon={<SyncOutlined />}
              onClick={() => handleReuse(record)}
            >
              复用
            </Button>
          ) : (
            <Button
              size="small"
              type="primary"
              icon={<ExportOutlined />}
              onClick={() => handleReuseDelete(record)}
            >
              复用
            </Button>
          )}
          <Popconfirm
            title="确认删除"
            onConfirm={() => handleDelete(record)}
            okText="确认"
            cancelText="取消"
          >
            <Button size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
      width: 180,
      fixed: 'right',
    },
  ]
  
  return (
    <div>
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 24 }}>
        <h2>历史记录</h2>
        <Popconfirm
          title="确认清空"
          description="将永久删除所有历史记录，是否继续？"
          onConfirm={handleClearAll}
          okText="确认"
          cancelText="取消"
        >
          <Button danger icon={<ClearOutlined />}>
            清空历史
          </Button>
        </Popconfirm>
      </div>
      
      <Card>
        <div style={{ display: 'flex', gap: 16, marginBottom: 16 }}>
          <Input
            placeholder="搜索表名/数据源..."
            prefix={<SearchOutlined />}
            style={{ width: 240 }}
            value={filters.search}
            onChange={(e) => handleFilterChange('search', e.target.value)}
            allowClear
          />
          <Select
            value={filters.status}
            onChange={(val) => handleFilterChange('status', val)}
            options={STATUS_OPTIONS}
            style={{ width: 140 }}
          />
          <Select
            value={filters.taskType}
            onChange={(val) => handleFilterChange('taskType', val)}
            options={TASK_TYPE_OPTIONS}
            style={{ width: 140 }}
          />
          <Button icon={<ReloadOutlined />} onClick={loadHistory}>
            刷新
          </Button>
          <div style={{ flex: 1, textAlign: 'right', color: '#999' }}>
            共 {total} 条记录
          </div>
        </div>
        
        <Table
          columns={columns}
          dataSource={items}
          rowKey="history_key"
          loading={loading}
          pagination={{
            current: page,
            pageSize: pageSize,
            total: total,
            showSizeChanger: true,
            pageSizeOptions: ['10', '20', '50', '100'],
            onChange: (p, ps) => {
              setPage(p)
              setPageSize(ps)
            },
          }}
          scroll={{ x: 'max-content' }}
          size="middle"
        />
      </Card>
      
      {/* 详情抽屉 */}
      <Drawer
        title={detailItem?.task_type === 'delete' ? '删除记录详情' : '同步记录详情'}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        width={560}
        extra={
          detailItem && (
            <Button
              type="primary"
              icon={detailItem.task_type === 'delete' ? <ExportOutlined /> : <SyncOutlined />}
              onClick={() => {
                if (detailItem.task_type === 'delete') {
                  handleReuseDelete(detailItem)
                } else {
                  handleReuse(detailItem)
                }
              }}
            >
              复用此配置
            </Button>
          )
        }
      >
        {detailItem && (
          <div>
            <div style={{ marginBottom: 16 }}>
              <Tag color={detailItem.task_type === 'delete' ? 'red' : 'blue'}>
                {detailItem.task_type === 'delete' ? '删除' : '同步'}
              </Tag>
              <Tag color={isPartialSync(detailItem) ? 'orange' : STATUS_COLORS[detailItem.status]}>
                {isPartialSync(detailItem) ? '失败 · 部分写入' : (STATUS_LABELS[detailItem.status] || detailItem.status)}
              </Tag>
              {detailItem.truncated ? <Tag color="orange">限幅提前停止</Tag> : null}
              <span style={{ color: '#999', fontSize: 13, marginLeft: 8 }}>
                {dayjs(detailItem.created_at).format('YYYY-MM-DD HH:mm:ss')}
              </span>
            </div>
            
            {detailItem.task_type === 'delete' ? (
              <>
                <Card size="small" title="数据源" style={{ marginBottom: 12 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '80px 1fr', rowGap: 8, columnGap: 12 }}>
                    <span style={{ color: '#666' }}>数据源:</span>
                    <span>
                      <DbTypeTag type={detailItem.db_type} />
                      <span style={{ marginLeft: 8 }}>{detailItem.connection_name}</span>
                    </span>
                  </div>
                </Card>
                
                <Card size="small" title="删除范围" style={{ marginBottom: 12 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '100px 1fr', rowGap: 8, columnGap: 12 }}>
                    <span style={{ color: '#666' }}>表名:</span>
                    <code>{detailItem.table_name}</code>
                    <span style={{ color: '#666' }}>WHERE:</span>
                    <span>
                      {detailItem.where_clause ? (
                        <code style={{ background: '#f5f5f5', padding: '2px 6px', borderRadius: 4 }}>
                          {detailItem.where_clause}
                        </code>
                      ) : <Tag color="red">无（整表删除）</Tag>}
                    </span>
                  </div>
                </Card>
                
                <Card size="small" title="执行结果" style={{ marginBottom: 12 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '100px 1fr', rowGap: 8, columnGap: 12 }}>
                    <span style={{ color: '#666' }}>命中行数:</span>
                    <strong>{(detailItem.matched_rows || 0).toLocaleString()}</strong>
                    <span style={{ color: '#666' }}>实际删除:</span>
                    <strong style={{ color: '#ff4d4f' }}>{(detailItem.rows_deleted || 0).toLocaleString()}</strong>
                    <span style={{ color: '#666' }}>删除批次:</span>
                    <strong>{(detailItem.batches || 0).toLocaleString()}</strong>
                    <span style={{ color: '#666' }}>是否限幅:</span>
                    <strong>{detailItem.truncated ? '是（达到上限提前停止）' : '否'}</strong>
                    <span style={{ color: '#666' }}>耗时:</span>
                    <strong>{((detailItem.duration_ms || 0) / 1000).toFixed(2)}秒</strong>
                  </div>
                </Card>
              </>
            ) : (
              <>
                <Card size="small" title="数据源" style={{ marginBottom: 12 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '80px 1fr', rowGap: 8, columnGap: 12 }}>
                    <span style={{ color: '#666' }}>源:</span>
                    <span>
                      <DbTypeTag type={detailItem.source_db_type} />
                        <span style={{ marginLeft: 8 }}>{detailItem.source_name}</span>
                    </span>
                    <span style={{ color: '#666' }}>目标:</span>
                    <span>
                      <DbTypeTag type={detailItem.target_db_type} />
                        <span style={{ marginLeft: 8 }}>{detailItem.target_name}</span>
                    </span>
                  </div>
                </Card>
                
                <Card size="small" title="数据表" style={{ marginBottom: 12 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '80px 1fr', rowGap: 8, columnGap: 12 }}>
                    <span style={{ color: '#666' }}>源表:</span>
                    <code>{detailItem.table_name}</code>
                    <span style={{ color: '#666' }}>目标表:</span>
                    <code>{detailItem.target_table || detailItem.table_name}</code>
                    <span style={{ color: '#666' }}>WHERE:</span>
                    <span>
                      {detailItem.where_clause ? (
                        <code style={{ background: '#f5f5f5', padding: '2px 6px', borderRadius: 4 }}>
                          {detailItem.where_clause}
                        </code>
                      ) : <span style={{ color: '#ccc' }}>无</span>}
                    </span>
                  </div>
                </Card>
                
                <Card size="small" title="执行结果" style={{ marginBottom: 12 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '120px 1fr', rowGap: 8, columnGap: 12 }}>
                    <span style={{ color: '#666' }}>源表行数:</span>
                    <strong>{detailItem.source_count?.toLocaleString() ?? '未知'}</strong>
                    <span style={{ color: '#666' }}>同步前行数:</span>
                    <strong>{detailItem.target_count_before?.toLocaleString() ?? '未知'}</strong>
                    <span style={{ color: '#666' }}>同步后行数:</span>
                    <strong>{detailItem.target_count_after?.toLocaleString() ?? '未知'}</strong>
                    <span style={{ color: '#666' }}>实际复制:</span>
                    <strong style={{ color: '#52c41a' }}>{(detailItem.rows_copied || 0).toLocaleString()}</strong>
                    <span style={{ color: '#666' }}>忽略行数:</span>
                    <strong style={{ color: '#fa8c16' }}>{(detailItem.rows_ignored || 0).toLocaleString()}</strong>
                    <span style={{ color: '#666' }}>耗时:</span>
                    <strong>{((detailItem.duration_ms || 0) / 1000).toFixed(2)}秒</strong>
                  </div>
                </Card>
              </>
            )}
            
            {detailItem.error_message && (
              <Card size="small" title="错误信息">
                <div style={{ color: '#ff4d4f', padding: '8px', background: '#fff1f0', borderRadius: 4 }}>
                  {detailItem.error_message}
                </div>
              </Card>
            )}
          </div>
        )}
      </Drawer>
    </div>
  )
}