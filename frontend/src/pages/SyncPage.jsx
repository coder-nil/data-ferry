import React from 'react'
import { useState, useEffect } from 'react'
import { Card, Select, Button, Input, Space, message, Collapse, Alert, Table, Divider } from 'antd'
import { PlayCircleOutlined, ReloadOutlined, DatabaseOutlined, TableOutlined, DownOutlined } from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import { connectionApi, tableApi, syncApi, createSSEConnection } from '../api'
import DbTypeTag from '../components/DbTypeTag'
import EnvTag from '../components/EnvTag'
import FieldDiffTable from '../components/FieldDiffTable'
import PreviewTable from '../components/PreviewTable'
import SyncProgress from '../components/SyncProgress'

const renderTableOption = ({ label }) => (
  <span style={{ display: 'block', whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
    {label}
  </span>
)

export default function SyncPage() {
  const navigate = useNavigate()
  const location = useLocation()
  
  // 从 sessionStorage 读取复用配置
  useEffect(() => {
    const reuseConfig = sessionStorage.getItem('reuse_config')
    if (reuseConfig) {
      try {
        const config = JSON.parse(reuseConfig)
        if (config.source_id) setSourceId(config.source_id)
        if (config.target_id) setTargetId(config.target_id)
        if (config.table_name) {
          setTableName(config.table_name)
          setTargetTable(config.target_table || config.table_name)
        }
        if (config.where_clause) setWhereClause(config.where_clause)
        message.success('已从历史记录载入配置')
        sessionStorage.removeItem('reuse_config')
      } catch (error) {
        console.error('解析复用配置失败:', error)
      }
    }
  }, [])
  
  const [connections, setConnections] = useState([])
  const [sourceId, setSourceId] = useState(null)
  const [targetId, setTargetId] = useState(null)
  const [tables, setTables] = useState({ source: [], target: [] })
  const [tableName, setTableName] = useState(null)
  const [targetTable, setTargetTable] = useState(null)
  const [whereClause, setWhereClause] = useState('')
  const [diffResult, setDiffResult] = useState(null)
  const [preview, setPreview] = useState(null)
  const [collapses, setCollapses] = useState({ diff: ['1'], preview: ['1'] }) // 管理折叠面板状态
  const [loading, setLoading] = useState({ connections: false, tables: false, diff: false, preview: false, sync: false })
  const [syncProgress, setSyncProgress] = useState(null)
  const [syncStatus, setSyncStatus] = useState(null)
  const [lastSyncConfigKey, setLastSyncConfigKey] = useState(null)

  const syncConfig = {
    source_id: sourceId,
    target_id: targetId,
    table_name: tableName,
    target_table: targetTable || tableName,
    where_clause: whereClause || undefined,
  }
  const syncConfigKey = JSON.stringify(syncConfig)
  const isCurrentSync = lastSyncConfigKey === syncConfigKey
  const visibleSyncProgress = isCurrentSync && syncStatus ? syncProgress : null
  
  // 加载数据源列表
  useEffect(() => {
    loadConnections()
  }, [])
  
  const loadConnections = async () => {
    setLoading(prev => ({ ...prev, connections: true }))
    try {
      const res = await connectionApi.list()
      setConnections(res.data.connections)
    } catch (error) {
      message.error('加载数据源失败')
    } finally {
      setLoading(prev => ({ ...prev, connections: false }))
    }
  }
  
  // 加载源表的表列表
  useEffect(() => {
    if (sourceId) {
      loadTables(sourceId, 'source')
    } else {
      setTables(prev => ({ ...prev, source: [] }))
    }
  }, [sourceId])
  
  // 加载目标表的表列表
  useEffect(() => {
    if (targetId) {
      loadTables(targetId, 'target')
    } else {
      setTables(prev => ({ ...prev, target: [] }))
    }
  }, [targetId])
  
  const loadTables = async (connId, side) => {
    setLoading(prev => ({ ...prev, tables: true }))
    try {
      const res = await tableApi.getTables(connId)
      setTables(prev => ({ ...prev, [side]: res.data }))
    } catch (error) {
      message.error(`加载${side === 'source' ? '源' : '目标'}表列表失败`)
    } finally {
      setLoading(prev => ({ ...prev, tables: false }))
    }
  }
  
  // 分析差异
  const analyzeDiff = async () => {
    if (!sourceId || !targetId || !tableName) {
      message.warning('请选择源数据源、目标数据源和表名')
      return
    }
    
    setLoading(prev => ({ ...prev, diff: true }))
    setDiffResult(null)
    setPreview(null)
    
    try {
      const res = await tableApi.analyzeDiff({
        source_id: sourceId,
        target_id: targetId,
        table_name: tableName,
        target_table: targetTable || tableName,
        where_clause: whereClause || undefined,
      })
      setDiffResult(res.data)
      setTargetTable(targetTable || tableName) // 未选择目标表时默认与源表相同
    } catch (error) {
      message.error(error.response?.data?.detail || '分析差异失败')
    } finally {
      setLoading(prev => ({ ...prev, diff: false }))
    }
  }
  
  // 预览数据
  const handlePreview = async () => {
    if (!sourceId || !tableName) {
      message.warning('请选择源数据源和表名')
      return
    }
    
    setLoading(prev => ({ ...prev, preview: true }))
    try {
      const res = await tableApi.preview({
        source_id: sourceId,
        table_name: tableName,
        where_clause: whereClause || undefined,
        limit: 100,
      })
      setPreview(res.data)
    } catch (error) {
      message.error('预览失败')
    } finally {
      setLoading(prev => ({ ...prev, preview: false }))
    }
  }
  
  // 开始同步
  const startSync = async () => {
    if (!sourceId || !targetId || !tableName) {
      message.warning('请选择源数据源、目标数据源和表名')
      return
    }
    
    if (syncStatus === 'running') return

    const syncLabel = `${sourceConn?.name || sourceId} / ${tableName} → ${targetConn?.name || targetId} / ${syncConfig.target_table}`
    setLastSyncConfigKey(syncConfigKey)
    setLoading(prev => ({ ...prev, sync: true }))
    setSyncProgress(null)
    setSyncStatus('running')
    
    try {
      const res = await syncApi.start(syncConfig)
      
      const taskId = res.data.task_id
      
      // 建立 SSE 连接
      const cleanup = createSSEConnection(
        taskId,
        (event) => {
          if (event.stage === 'completed') {
            setSyncProgress(event)
            setSyncStatus('completed')
            if (event.history_saved === false) message.warning(`${syncLabel}：${event.message}`)
            else message.success(`同步完成：${syncLabel}`)
          } else if (event.stage === 'error') {
            setSyncProgress({ ...event, errorMessage: event.message })
            setSyncStatus('error')
            message.error(`${syncLabel}：${event.message}`)
          } else {
            setSyncProgress(event)
          }
        },
        (error) => {
          setSyncStatus('error')
          message.error(`同步连接中断：${syncLabel}`)
        }
      )
      
      // 存储 cleanup 函数以便后续清理
      setSyncProgress({ cleanup, stage: 'connecting' })
      
    } catch (error) {
      message.error(`启动同步失败：${syncLabel}`)
      setSyncStatus(null)
    } finally {
      setLoading(prev => ({ ...prev, sync: false }))
    }
  }
  
  const sourceConn = connections.find(c => c.id === sourceId)
  const targetConn = connections.find(c => c.id === targetId)
  
  return (
    <div>
      <div className="page-header">
        <h2>数据同步</h2>
      </div>
      
      {/* 数据源选择 */}
      <Card title="选择数据源" style={{ marginBottom: 16 }}>
        <Space size="large" wrap>
          <div>
            <label style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>源数据源</label>
            <Select
              placeholder="选择源数据源"
              style={{ width: 280 }}
              value={sourceId}
              onChange={(val) => { setSourceId(val); setTableName(null) }}
              loading={loading.connections}
              showSearch
              filterOption={(input, option) =>
                option.children.props.children[1].props.children.toLowerCase().includes(input.toLowerCase())
              }
            >
              {connections.map(conn => (
                <Select.Option key={conn.id} value={conn.id}>
                  <Space>
                    <DbTypeTag type={conn.db_type} showLabel={false} />
                    <span>{conn.name}</span>
                    <EnvTag env={conn.env_tag} />
                  </Space>
                </Select.Option>
              ))}
            </Select>
          </div>
          
          <div>
            <label style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>目标数据源</label>
            <Select
              placeholder="选择目标数据源"
              style={{ width: 280 }}
              value={targetId}
              onChange={(val) => setTargetId(val)}
              loading={loading.connections}
              showSearch
            >
              {connections.filter(c => c.id !== sourceId).map(conn => (
                <Select.Option key={conn.id} value={conn.id}>
                  <Space>
                    <DbTypeTag type={conn.db_type} showLabel={false} />
                    <span>{conn.name}</span>
                    <EnvTag env={conn.env_tag} />
                  </Space>
                </Select.Option>
              ))}
            </Select>
          </div>
        </Space>
      </Card>
      
      {/* 表选择和配置 */}
      <Card title="选择数据表" style={{ marginBottom: 16 }}>
        <div style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 220px), 1fr))',
          gap: 16,
        }}>
          <div>
            <label style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>源表名</label>
            <Select
              placeholder="选择源表"
              style={{ width: '100%' }}
              optionRender={renderTableOption}
              value={tableName}
              onChange={(val) => {
                setTableName(val)
                setTargetTable(val)
                setDiffResult(null)
                setPreview(null)
              }}
              loading={loading.tables}
              showSearch
              filterOption={(input, option) =>
                option.children.toLowerCase().includes(input.toLowerCase())
              }
            >
              {tables.source.map(t => (
                <Select.Option key={t} value={t}>{t}</Select.Option>
              ))}
            </Select>
          </div>
          
          <div>
            <label style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>目标表名</label>
            <Select
              placeholder="选择目标表"
              style={{ width: '100%' }}
              optionRender={renderTableOption}
              value={targetTable}
              onChange={setTargetTable}
              loading={loading.tables}
              showSearch
              allowClear
              filterOption={(input, option) =>
                option.children.toLowerCase().includes(input.toLowerCase())
              }
            >
              {tables.target.map(t => (
                <Select.Option key={t} value={t}>{t}</Select.Option>
              ))}
            </Select>
          </div>

          <div>
            <label style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>WHERE 条件（可选）</label>
            <Input
              placeholder="例如: id > 100"
              value={whereClause}
              onChange={(e) => setWhereClause(e.target.value)}
            />
          </div>
        </div>
        
        <Divider />
        
        <Space>
          <Button
            icon={<ReloadOutlined />}
            onClick={analyzeDiff}
            loading={loading.diff}
            disabled={!sourceId || !targetId || !tableName}
          >
            分析差异
          </Button>
          <Button
            icon={<TableOutlined />}
            onClick={handlePreview}
            loading={loading.preview}
            disabled={!sourceId || !tableName}
          >
            预览数据
          </Button>
          <Button
            type="primary"
            icon={<PlayCircleOutlined />}
            onClick={startSync}
            loading={loading.sync}
            disabled={!sourceId || !targetId || !tableName || syncStatus === 'running'}
          >
            开始同步
          </Button>
        </Space>
      </Card>
      
      {/* 差异分析结果 */}
      {diffResult && (
        <Collapse
          bordered={false}
          style={{ marginBottom: 16, border: '1px solid #f0f0f0', borderRadius: 8 }}
          activeKey={collapses.diff}
          onChange={(keys) => setCollapses(prev => ({ ...prev, diff: keys }))}
          items={[
            {
              key: '1',
              label: (
                <Space>
                  <span>字段差异分析</span>
                  <span style={{ color: '#999', fontSize: 12 }}>
                    源表:<strong>{diffResult.source_count?.toLocaleString()}</strong> 行 |
                    目标表:<strong>{diffResult.target_count?.toLocaleString()}</strong> 行 |
                    共同字段:<strong>{diffResult.common_columns?.length}</strong> 个
                    {diffResult.where && (
                      <span style={{ color: '#1677ff' }} title={`统计条件是满足 WHERE 的行数:${diffResult.where}`}>
                        {" "}| 条件:{diffResult.where}(以上行数为满足条件的行数)
                      </span>
                    )}
                    {diffResult.source_only?.length > 0 && (
                      <span style={{ color: '#fa8c16' }}> | 源表独有：{diffResult.source_only.length} 个</span>
                    )}
                    {diffResult.target_only?.length > 0 && (
                      <span style={{ color: '#722ed1' }}> | 目标表独有：{diffResult.target_only.length} 个</span>
                    )}
                  </span>
                </Space>
              ),
              children: (
                <div>
                  {diffResult.cross_db_type && (
                    <Alert
                      message="跨数据库类型同步"
                      description={
                        <div>
                          <div style={{ marginBottom: 4 }}>检测到源数据库和目标数据库类型不同：</div>
                          <div style={{ fontSize: 12 }}>
                            {diffResult.source_info.db_type} → {diffResult.target_info.db_type}
                          </div>
                        </div>
                      }
                      type="warning"
                      style={{ marginBottom: 16 }}
                    />
                  )}
                  <FieldDiffTable diffResult={diffResult} />
                </div>
              )
            }
          ]}
        />
      )}
      
      {/* 预览结果 */}
      {preview && (
        <Collapse
          bordered={false}
          style={{ marginBottom: 16, border: '1px solid #f0f0f0', borderRadius: 8 }}
          activeKey={collapses.preview}
          onChange={(keys) => setCollapses(prev => ({ ...prev, preview: keys }))}
          items={[
            {
              key: '1',
              label: (
                <Space>
                  <span>数据预览</span>
                  <span style={{ color: '#999', fontSize: 12 }}>
                    共 {preview.rows?.length || 0} 行
                  </span>
                </Space>
              ),
              children: <PreviewTable preview={preview} />
            }
          ]}
        />
      )}
      
      {/* 同步按钮和进度 */}
      <Card title="执行同步">
        {visibleSyncProgress && (
          <SyncProgress
            progress={visibleSyncProgress}
            status={syncStatus}
            errorMessage={visibleSyncProgress.errorMessage}
          />
        )}

        {!isCurrentSync && syncStatus === 'running' ? (
          <Alert
            message="之前发起的同步仍在运行，结束后可同步当前配置。"
            type="info"
            showIcon
          />
        ) : !visibleSyncProgress && (
          <Alert
            message="配置说明"
            description={
              <ul style={{ margin: '8px 0 0 0', paddingLeft: 20 }}>
                <li>仅同步源表和目标表的共同字段</li>
                <li>使用 INSERT IGNORE 写入，已存在的数据会被跳过</li>
                <li>可以添加 WHERE 条件限制要同步的数据范围</li>
              </ul>
            }
            type="info"
            showIcon
          />
        )}
      </Card>
    </div>
  )
}