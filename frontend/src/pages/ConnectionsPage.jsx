import React from 'react'
import { useState, useEffect } from 'react'
import { Card, Button, Space, message, Select, Input } from 'antd'
import { PlusOutlined, SearchOutlined } from '@ant-design/icons'
import { connectionApi } from '../api'
import ConnectionList from '../components/ConnectionList'
import ConnectionForm from '../components/ConnectionForm'

export default function ConnectionsPage() {
  const [connections, setConnections] = useState([])
  const [loading, setLoading] = useState(false)
  const [formOpen, setFormOpen] = useState(false)
  const [editingConnection, setEditingConnection] = useState(null)
  const [filters, setFilters] = useState({
    env_tag: undefined,
    search: '',
  })
  
  const loadConnections = async () => {
    setLoading(true)
    try {
      const res = await connectionApi.list()
      let conns = res.data.connections
      
      // 客户端过滤
      if (filters.env_tag) {
        conns = conns.filter(c => c.env_tag === filters.env_tag)
      }
      if (filters.search) {
        const s = filters.search.toLowerCase()
        conns = conns.filter(c => 
          c.name.toLowerCase().includes(s) ||
          c.db_name.toLowerCase().includes(s) ||
          (c.host || '').toLowerCase().includes(s)
        )
      }
      
      setConnections(conns)
    } catch (error) {
      message.error('加载数据源失败')
    } finally {
      setLoading(false)
    }
  }
  
  useEffect(() => {
    loadConnections()
  }, [])
  
  const handleAdd = () => {
    setEditingConnection(null)
    setFormOpen(true)
  }
  
  const handleEdit = (conn) => {
    setEditingConnection(conn)
    setFormOpen(true)
  }
  
  const handleDelete = async (conn) => {
    try {
      await connectionApi.delete(conn.id)
      message.success('删除成功')
      loadConnections()
    } catch (error) {
      message.error('删除失败')
    }
  }
  
  const handleTest = async (conn) => {
    try {
      const res = await connectionApi.test(conn.id)
      if (res.data.success) {
        message.success(`连接成功 (${res.data.version})`)
      } else {
        message.error(res.data.message || '连接失败')
      }
    } catch (error) {
      message.error(error.response?.data?.detail || '测试连接失败')
    }
  }
  
  const handleFilterChange = (key, value) => {
    setFilters(prev => ({ ...prev, [key]: value }))
  }
  
  // 监听筛选变化
  useEffect(() => {
    const loadData = async () => {
      setLoading(true)
      try {
        const res = await connectionApi.list()
        let conns = res.data.connections
        
        if (filters.env_tag) {
          conns = conns.filter(c => c.env_tag === filters.env_tag)
        }
        if (filters.search) {
          const s = filters.search.toLowerCase()
          conns = conns.filter(c => 
            c.name.toLowerCase().includes(s) ||
            c.db_name.toLowerCase().includes(s) ||
            (c.host || '').toLowerCase().includes(s)
          )
        }
        
        setConnections(conns)
      } catch (error) {
        message.error('加载数据源失败')
      } finally {
        setLoading(false)
      }
    }
    
    const debounce = setTimeout(loadData, 300)
    return () => clearTimeout(debounce)
  }, [filters.env_tag, filters.search])
  
  return (
    <div>
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 24 }}>
        <h2>数据源配置</h2>
        <Button type="primary" icon={<PlusOutlined />} onClick={handleAdd}>
          新增数据源
        </Button>
      </div>
      
      <Card>
        <div style={{ display: 'flex', gap: 16, marginBottom: 16 }}>
          <Input
            placeholder="搜索名称/数据库/主机..."
            prefix={<SearchOutlined />}
            style={{ width: 240 }}
            value={filters.search}
            onChange={(e) => handleFilterChange('search', e.target.value)}
            allowClear
          />
          <Select
            placeholder="筛选环境"
            style={{ width: 140 }}
            value={filters.env_tag}
            onChange={(val) => handleFilterChange('env_tag', val)}
            allowClear
          >
            <Select.Option value="dev">开发环境</Select.Option>
            <Select.Option value="test">测试环境</Select.Option>
            <Select.Option value="staging">预发布环境</Select.Option>
            <Select.Option value="prod">生产环境</Select.Option>
          </Select>
          <div style={{ flex: 1, textAlign: 'right', color: '#999' }}>
            共 {connections.length} 个数据源
          </div>
        </div>
        
        <ConnectionList
          connections={connections}
          loading={loading}
          onEdit={handleEdit}
          onDelete={handleDelete}
          onTest={handleTest}
        />
      </Card>
      
      <ConnectionForm
        open={formOpen}
        onClose={() => setFormOpen(false)}
        onSuccess={loadConnections}
        editingConnection={editingConnection}
      />
    </div>
  )
}