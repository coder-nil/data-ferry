import React, { useEffect } from 'react'
import { useState } from 'react'
import { Modal, Form, Input, Select, Button, message, Alert, Collapse } from 'antd'
import { connectionApi } from '../api'
import DbTypeTag from './DbTypeTag'
import EnvTag from './EnvTag'

const DB_TYPE_OPTIONS = [
  { value: 'mysql', label: 'MySQL' },
  { value: 'postgresql', label: 'PostgreSQL' },
  { value: 'sqlserver', label: 'SQL Server' },
  { value: 'oracle', label: 'Oracle' },
  { value: 'sqlite', label: 'SQLite' },
]

const ENV_TAG_OPTIONS = [
  { value: 'dev', label: '开发环境' },
  { value: 'test', label: '测试环境' },
  { value: 'staging', label: '预发布环境' },
  { value: 'prod', label: '生产环境' },
]

const PORT_DEFAULTS = {
  mysql: 3306,
  postgresql: 5432,
  sqlserver: 1433,
  oracle: 1521,
}

/**
 * 从 URI 解析数据库连接参数
 * 支持格式:
 *   mysql://user:pass@host:port/database?charset=utf8mb4
 *   postgresql://user:pass@host:port/database?sslmode=require
 *   sqlserver://user:pass@host:port/database
 *   oracle://user:pass@host:port/service_name
 *   sqlite:///path/to/file.db
 */
function parseDatabaseUri(uri) {
  try {
    // 处理 sqlite 特殊格式
    if (uri.startsWith('sqlite:///')) {
      const dbPath = uri.slice('sqlite:///'.length)
      return {
        db_type: 'sqlite',
        host: null,
        port: null,
        user: null,
        password: null,
        db_name: dbPath,
        charset: null,
      }
    }
    
    // 解析标准 URI
    const url = new URL(uri)
    const protocol = url.protocol.replace(':', '')
    
    // 映射协议到 db_type
    const protocolMap = {
      'mysql': 'mysql',
      'mariadb': 'mysql',
      'postgresql': 'postgresql',
      'postgres': 'postgresql',
      'mssql': 'sqlserver',
      'sqlserver': 'sqlserver',
      'oracle': 'oracle',
      'oci': 'oracle',
    }
    
    const dbType = protocolMap[protocol]
    if (!dbType) {
      throw new Error(`不支持的数据库类型: ${protocol}`)
    }
    
    // SQLite 不需要更多解析
    if (dbType === 'sqlite') {
      return {
        db_type: dbType,
        host: null,
        port: null,
        user: null,
        password: null,
        db_name: url.pathname?.slice(1) || '',
        charset: null,
      }
    }
    
    // 解析用户名和密码
    const user = url.username ? decodeURIComponent(url.username) : ''
    const password = url.password ? decodeURIComponent(url.password) : ''
    
    // 解析主机和端口
    const host = url.hostname || ''
    let port = url.port ? parseInt(url.port, 10) : PORT_DEFAULTS[dbType]
    
    // 解析数据库名（去掉前导 /）
    const dbName = url.pathname ? decodeURIComponent(url.pathname.slice(1)) : ''
    
    // 解析查询参数
    const params = {}
    url.searchParams.forEach((value, key) => {
      params[key.toLowerCase()] = decodeURIComponent(value)
    })
    
    // 特殊参数处理
    let charset = params['charset'] || params['character_set'] || null
    
    // Oracle Service Name / SID
    if (dbType === 'oracle') {
      // Oracle 可以用 service_name 或 sid 参数
      const serviceName = params['service_name'] || params['sid'] || dbName
      return {
        db_type: dbType,
        host,
        port,
        user,
        password,
        db_name: serviceName,
        charset,
      }
    }
    
    return {
      db_type: dbType,
      host,
      port,
      user,
      password,
      db_name: dbName,
      charset,
    }
  } catch (e) {
    throw new Error(`URI 解析失败: ${e.message}`)
  }
}

export default function ConnectionForm({ open, onClose, onSuccess, editingConnection }) {
  const [form] = Form.useForm()
  const [loading, setLoading] = useState(false)
  const [testing, setTesting] = useState(false)
  const [uriInput, setUriInput] = useState('')
  const [uriError, setUriError] = useState('')
  
  useEffect(() => {
    if (open && editingConnection) {
      form.setFieldsValue({
        ...editingConnection,
        password: '', // 不回显密码
      })
    } else if (open) {
      form.resetFields()
      form.setFieldsValue({
        db_type: 'mysql',
        env_tag: 'dev',
        charset: 'utf8mb4',
      })
    }
    // 重置 URI 输入
    setUriInput('')
    setUriError('')
  }, [open, editingConnection, form])
  
  const handleDbTypeChange = (dbType) => {
    if (!editingConnection && PORT_DEFAULTS[dbType]) {
      form.setFieldsValue({ port: PORT_DEFAULTS[dbType] })
    }
  }
  
  const handleTest = async () => {
    try {
      const values = await form.validateFields()
      setTesting(true)
      
      // 先保存以获取 ID
      const connId = editingConnection?.id
      if (!connId) {
        const res = await connectionApi.create(values)
        // 测试新创建的连接
        const result = await connectionApi.test(res.data.id)
        // 如果成功就更新，失败就删除
        if (result.data.success) {
          message.success('连接成功！')
        } else {
          await connectionApi.delete(res.data.id)
          message.error(result.data.message || '连接失败')
        }
      } else {
        const result = await connectionApi.test(connId)
        if (result.data.success) {
          message.success('连接成功！')
        } else {
          message.error(result.data.message || '连接失败')
        }
      }
    } catch (error) {
      if (error.errorFields) {
        message.error('请填写必填字段')
      } else {
        message.error('测试连接失败')
      }
    } finally {
      setTesting(false)
    }
  }
  
  const handleParseUri = () => {
    if (!uriInput.trim()) {
      setUriError('请输入连接 URI')
      return
    }
    
    setUriError('')
    try {
      const parsed = parseDatabaseUri(uriInput.trim())
      
      // 更新表单字段
      const updateFields = {}
      if (parsed.db_type) updateFields.db_type = parsed.db_type
      if (parsed.host !== null) updateFields.host = parsed.host
      if (parsed.port !== null) updateFields.port = parsed.port
      if (parsed.user !== null) updateFields.user = parsed.user
      if (parsed.password !== null) updateFields.password = parsed.password
      if (parsed.db_name) updateFields.db_name = parsed.db_name
      if (parsed.charset) updateFields.charset = parsed.charset
      
      // 如果没有配置名称，根据数据库名生成一个
      const currentName = form.getFieldValue('name')
      if (!currentName && parsed.db_name) {
        updateFields.name = `${parsed.db_type} - ${parsed.db_name}`
      }
      
      form.setFieldsValue(updateFields)
      
      // 自动切换到非 SQLite 时设置默认端口
      if (parsed.db_type !== 'sqlite' && !parsed.port) {
        form.setFieldsValue({ port: PORT_DEFAULTS[parsed.db_type] })
      }
      
      message.success('URI 解析成功！已填充表单')
      setUriInput('')
    } catch (e) {
      setUriError(e.message)
    }
  }
  
  const handleSubmit = async () => {
    try {
      const values = await form.validateFields()
      setLoading(true)
      
      // 如果密码为空且是编辑模式，不发送 password 字段
      if (editingConnection && !values.password) {
        delete values.password
      }
      
      if (editingConnection) {
        await connectionApi.update(editingConnection.id, values)
        message.success('更新成功')
      } else {
        await connectionApi.create(values)
        message.success('创建成功')
      }
      
      onSuccess?.()
      onClose()
    } catch (error) {
      message.error(error.response?.data?.detail || '操作失败')
    } finally {
      setLoading(false)
    }
  }
  
  return (
    <Modal
      title={editingConnection ? '编辑数据源' : '新增数据源'}
      open={open}
      onCancel={onClose}
      footer={[
        <Button key="cancel" onClick={onClose}>
          取消
        </Button>,
        <Button key="test" onClick={handleTest} loading={testing}>
          测试连接
        </Button>,
        <Button key="submit" type="primary" onClick={handleSubmit} loading={loading}>
          {editingConnection ? '保存' : '创建'}
        </Button>,
      ]}
      width={560}
    >
      <Form
        form={form}
        layout="vertical"
        style={{ marginTop: '16px' }}
      >
        {/* URI 解析区域 */}
        <Collapse
          items={[{
            key: 'uri',
            label: '🔗 从 URI 解析参数',
            children: (
              <div>
                {uriError && (
                  <Alert
                    type="error"
                    message={uriError}
                    style={{ marginBottom: '12px' }}
                    showIcon
                  />
                )}
                <div style={{ display: 'flex', gap: '8px' }}>
                  <Input
                    placeholder="mysql://user:pass@10.18.66.173:2883/iflorens_bill_test?charset=utf8mb4"
                    value={uriInput}
                    onChange={(e) => setUriInput(e.target.value)}
                    onPressEnter={handleParseUri}
                    style={{ flex: 1 }}
                  />
                  <Button onClick={handleParseUri}>解析</Button>
                </div>
                <div style={{ marginTop: '8px', fontSize: '12px', color: '#888' }}>
                  支持: MySQL, PostgreSQL, SQL Server, Oracle, SQLite<br/>
                  例如: postgresql://user:pass@10.18.34.224:5432/mydb?sslmode=require
                </div>
              </div>
            ),
          }]}
          style={{ marginBottom: '16px' }}
          defaultActiveKey={[]}
        />
        
        <Form.Item
          name="name"
          label="配置名称"
          rules={[{ required: true, message: '请输入配置名称' }]}
        >
          <Input placeholder="例如: 测试环境-计费库" />
        </Form.Item>
        
        <div style={{ display: 'flex', gap: '16px' }}>
          <Form.Item
            name="db_type"
            label="数据库类型"
            style={{ flex: 1 }}
            rules={[{ required: true, message: '请选择数据库类型' }]}
          >
            <Select options={DB_TYPE_OPTIONS} onChange={handleDbTypeChange} />
          </Form.Item>
          
          <Form.Item
            name="env_tag"
            label="环境标签"
            style={{ flex: 1 }}
            rules={[{ required: true, message: '请选择环境标签' }]}
          >
            <Select options={ENV_TAG_OPTIONS} />
          </Form.Item>
        </div>
        
        <div style={{ display: 'flex', gap: '16px' }}>
          <Form.Item
            name="host"
            label="主机地址"
            style={{ flex: 2 }}
            rules={[{ required: true, message: '请输入主机地址' }]}
          >
            <Input placeholder="例如: 127.0.0.1" />
          </Form.Item>
          
          <Form.Item
            name="port"
            label="端口"
            style={{ flex: 1 }}
          >
            <Input type="number" placeholder="3306" />
          </Form.Item>
        </div>
        
        <div style={{ display: 'flex', gap: '16px' }}>
          <Form.Item
            name="user"
            label="用户名"
            style={{ flex: 1 }}
          >
            <Input placeholder="用户名" />
          </Form.Item>
          
          <Form.Item
            name="password"
            label={editingConnection ? '密码（留空不修改）' : '密码'}
            style={{ flex: 1 }}
            rules={editingConnection ? [] : [{ required: true, message: '请输入密码' }]}
          >
            <Input.Password placeholder={editingConnection ? '••••••••' : '密码'} />
          </Form.Item>
        </div>
        
        <div style={{ display: 'flex', gap: '16px' }}>
          <Form.Item
            name="db_name"
            label="数据库名"
            style={{ flex: 1 }}
            rules={[{ required: true, message: '请输入数据库名' }]}
          >
            <Input placeholder="数据库名或 SQLite 文件路径" />
          </Form.Item>
          
          <Form.Item
            name="charset"
            label="字符集"
            style={{ flex: 1 }}
          >
            <Input placeholder="utf8mb4" />
          </Form.Item>
        </div>
        
        <Form.Item
          name="description"
          label="描述（可选）"
        >
          <Input.TextArea rows={2} placeholder="备注信息" />
        </Form.Item>
      </Form>
    </Modal>
  )
}