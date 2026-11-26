import React, { useEffect, useRef, useState } from 'react'
import {
  Card, Select, Button, Input, InputNumber, Space, message,
  Alert, Table, Divider, Modal, Tag, Descriptions, Steps,
} from 'antd'
import {
  DeleteOutlined, EyeOutlined, WarningOutlined, ReloadOutlined, StopOutlined,
} from '@ant-design/icons'
import { connectionApi, tableApi, deleteApi, createSSEConnection } from '../api'
import DbTypeTag from '../components/DbTypeTag'
import EnvTag from '../components/EnvTag'
import DeleteProgress from '../components/DeleteProgress'

// 仅当数据源显式标记为生产环境时才告警（staging/dev/test 不提示）
const PROD_ENV = 'prod'

export default function DeletePage() {
  const [connections, setConnections] = useState([])
  const [connId, setConnId] = useState(null)
  const [tables, setTables] = useState([])
  const [tableName, setTableName] = useState(null)
  const [whereClause, setWhereClause] = useState('')
  const [batchSize, setBatchSize] = useState(1000)
  const [maxRows, setMaxRows] = useState(null)

  const [preview, setPreview] = useState(null)
  const [confirmInput, setConfirmInput] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [taskId, setTaskId] = useState(null)
  const [requestingStop, setRequestingStop] = useState(false)
  const [streamLost, setStreamLost] = useState(false)
  const activeTask = useRef(null)
  const stopRequest = useRef(null)

  const [progress, setProgress] = useState(null)
  const [status, setStatus] = useState(null)
  const executing = ['running', 'cancelling', 'finishing'].includes(status)

  const [loading, setLoading] = useState({
    connections: false, tables: false, preview: false,
  })

  const conn = connections.find(c => c.id === connId)
  const hasWhere = whereClause.trim().length > 0
  // 预演结果是否仍然有效（改了条件就要重新预演）
  const [previewKey, setPreviewKey] = useState(null)
  const currentKey = JSON.stringify({ connId, tableName, whereClause: whereClause.trim(), maxRows })
  const previewFresh = preview && previewKey === currentKey

  useEffect(() => {
    loadConnections()
    // 从历史记录复用删除配置
    const reuse = sessionStorage.getItem('reuse_delete_config')
    if (reuse) {
      try {
        const cfg = JSON.parse(reuse)
        if (cfg.connection_id) setConnId(cfg.connection_id)
        if (cfg.table_name) setTableName(cfg.table_name)
        if (cfg.where_clause) setWhereClause(cfg.where_clause)
        message.success('已从历史记录载入删除配置，请重新预演')
      } catch (e) {
        console.error('解析复用配置失败:', e)
      } finally {
        sessionStorage.removeItem('reuse_delete_config')
      }
    }
  }, [])

  useEffect(() => {
    if (connId) loadTables(connId)
    else setTables([])
  }, [connId])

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

  const loadTables = async (id) => {
    setLoading(prev => ({ ...prev, tables: true }))
    try {
      const res = await tableApi.getTables(id)
      setTables(res.data)
    } catch (error) {
      message.error('加载表列表失败')
    } finally {
      setLoading(prev => ({ ...prev, tables: false }))
    }
  }

  const resetPreview = () => {
    setPreview(null)
    setPreviewKey(null)
    setConfirmInput('')
  }

  useEffect(() => {
    if (!taskId) return

    let disposed = false
    let pollTimer
    const handleEvent = (event) => {
      if (disposed || activeTask.current !== taskId) return
      setProgress(event)
      if (!['completed', 'cancelled', 'error'].includes(event.stage)) return

      activeTask.current = null
      setTaskId(null)
      setStatus(event.stage)
      setRequestingStop(false)
      setStreamLost(false)
      resetPreview()
      if (event.stage === 'completed') message.success(event.message || '删除完成')
      else if (event.stage === 'cancelled') message.warning(event.message || '删除已终止')
      else message.error(event.message)
    }

    // 断线不代表后端已停止，查询到最终结果前保持删除按钮锁定。
    const pollStatus = async () => {
      try {
        const { data } = await deleteApi.getStatus(taskId)
        if (disposed) return
        if (data.result) {
          handleEvent(data.result)
          return
        }
        if (['cancelling', 'finishing'].includes(data.status)) setStatus(data.status)
      } catch (error) {
        if (disposed) return
        if (error.response?.status === 404) {
          handleEvent({ stage: 'error', message: '无法确认删除结果，请先核对历史记录，再重新预演。' })
          return
        }
      }
      pollTimer = setTimeout(pollStatus, 2000)
    }

    const close = createSSEConnection(taskId, handleEvent, () => {
      setStreamLost(true)
      pollStatus()
    }, deleteApi.getStreamUrl(taskId))

    return () => {
      disposed = true
      close()
      clearTimeout(pollTimer)
    }
  }, [taskId])

  // 闸门 1：dry-run 预演
  const handlePreview = async () => {
    if (activeTask.current !== null) return
    if (!connId || !tableName) {
      message.warning('请先选择数据源和表名')
      return
    }
    setLoading(prev => ({ ...prev, preview: true }))
    setProgress(null)
    setStatus(null)
    try {
      const res = await deleteApi.preview({
        connection_id: connId,
        table_name: tableName,
        where_clause: whereClause.trim() || undefined,
        limit: 20,
        max_rows: maxRows || undefined,
      })
      setPreview(res.data)
      setPreviewKey(currentKey)
      setConfirmInput('')
      if (res.data.matched_rows === 0) {
        message.info('没有符合条件的记录，无需删除')
      }
    } catch (error) {
      resetPreview()
      message.error(error.response?.data?.detail || '预演失败')
    } finally {
      setLoading(prev => ({ ...prev, preview: false }))
    }
  }

  const handleOpenConfirm = () => {
    if (activeTask.current !== null || loading.preview) return
    if (!previewFresh) {
      message.warning('条件已变更，请重新预演')
      return
    }
    if (!preview.can_delete) {
      message.error('该表没有可用于分页删除的主键，请查看预演警告')
      return
    }
    if (preview.will_delete === 0) {
      message.info('没有可删除的记录')
      return
    }
    if (!hasWhere && confirmInput.trim() !== tableName) {
      message.error(`请先回填完整表名「${tableName}」以确认全表删除`)
      return
    }
    setModalOpen(true)
  }

  // 闸门 2 + 3：确认后执行，SSE 实时进度
  const handleExecute = async () => {
    if (activeTask.current !== null || !previewFresh || loading.preview ||
        !preview.can_delete || preview.will_delete === 0 ||
        (!hasWhere && confirmInput.trim() !== tableName)) return

    // 用同步锁挡住 React 重新渲染之前的重复确认。
    activeTask.current = 'starting'
    setModalOpen(false)
    setProgress(null)
    setStatus('running')

    try {
      const res = await deleteApi.start({
        connection_id: connId,
        table_name: tableName,
        where_clause: whereClause.trim() || undefined,
        batch_size: batchSize,
        max_rows: maxRows || undefined,
        confirm_table_name: hasWhere ? undefined : confirmInput.trim(),
        dry_run_confirmed: true,
      })

      activeTask.current = res.data.task_id
      setTaskId(res.data.task_id)
    } catch (error) {
      activeTask.current = null
      setStatus('error')
      resetPreview()
      setProgress({ message: error.response?.data?.detail || '未能确认删除任务是否启动，请先核对历史记录。' })
    }
  }

  const handleStop = async () => {
    if (!taskId || activeTask.current !== taskId || status !== 'running' || stopRequest.current === taskId) return
    stopRequest.current = taskId
    setRequestingStop(true)
    try {
      const { data } = await deleteApi.cancel(taskId)
      if (activeTask.current === taskId) {
        setStatus(data.status === 'cancelling' ? 'cancelling' : 'finishing')
      }
    } catch (error) {
      if (activeTask.current === taskId) {
        message.error(error.response?.data?.detail || '未能确认终止请求，可重试。')
      }
    } finally {
      if (stopRequest.current === taskId) stopRequest.current = null
      if (activeTask.current === taskId) setRequestingStop(false)
    }
  }

  const isProd = conn?.env_tag === PROD_ENV

  const sampleColumns = preview?.columns?.map(col => ({
    title: col,
    dataIndex: col,
    key: col,
    ellipsis: true,
    width: 140,
  })) || []

  // 执行中、失败或终止时，步骤条停留在分批删除阶段。
  const currentStep = status === 'completed' ? 3 : status ? 2 : previewFresh ? 1 : 0

  return (
    <div>
      <div className="page-header">
        <h2>数据删除</h2>
      </div>

      <Alert
        type="warning"
        showIcon
        icon={<WarningOutlined />}
        message="删除为不可逆操作"
        description={
          <ul style={{ margin: '8px 0 0 0', paddingLeft: 20 }}>
            <li>删除前必须执行预演，确认命中行数与抽样数据，避免误删</li>
            <li>按主键分批删除，避免长事务锁表，进度实时回报</li>
            <li>执行中可在「删除进度」中终止后续批次，已提交的删除不会恢复</li>
            <li>复合主键表按完整主键值精确匹配删除，不会误删条件外的行</li>
            <li>不填写 WHERE 条件时将删除整表，必须回填完整表名二次确认</li>
            <li>每次删除都会写入审计记录（delete_history）</li>
          </ul>
        }
        style={{ marginBottom: 16 }}
      />

      <Steps
        size="small"
        current={currentStep}
        style={{ marginBottom: 16 }}
        items={[
          { title: '配置条件' },
          { title: '预演确认' },
          { title: '分批删除' },
          { title: '完成' },
        ]}
      />

      {/* 选择数据源与条件 */}
      <Card title="选择要删除的数据" style={{ marginBottom: 16 }}>
        <Space size="large" wrap align="start">
          <div>
            <label style={labelStyle}>数据源</label>
            <Select
              placeholder="选择数据源（源/目标均可）"
              style={{ width: 280 }}
              value={connId}
              onChange={(id) => {
                setConnId(id)
                setTables([])
                setTableName(null)
                resetPreview()
              }}
              loading={loading.connections}
              disabled={executing}
              showSearch
              optionFilterProp="label"
            >
              {connections.map(c => (
                <Select.Option key={c.id} value={c.id} label={c.name}>
                  <Space>
                    <DbTypeTag type={c.db_type} showLabel={false} />
                    <span>{c.name}</span>
                    <EnvTag env={c.env_tag} />
                  </Space>
                </Select.Option>
              ))}
            </Select>
          </div>

          <div>
            <label style={labelStyle}>表名</label>
            <Select
              placeholder="选择表"
              style={{ width: 240 }}
              value={tableName}
              onChange={(val) => { setTableName(val); resetPreview() }}
              loading={loading.tables}
              showSearch
              disabled={executing || !connId}
            >
              {tables.map(t => (
                <Select.Option key={t} value={t}>{t}</Select.Option>
              ))}
            </Select>
          </div>

          <div>
            <label style={labelStyle}>WHERE 条件（留空 = 删除整表）</label>
            <Input
              placeholder="例如: created_at < '2024-01-01'"
              style={{ width: 320 }}
              value={whereClause}
              disabled={executing}
              onChange={(e) => { setWhereClause(e.target.value); resetPreview() }}
            />
          </div>

          <div>
            <label style={labelStyle}>每批行数</label>
            <InputNumber
              min={1}
              max={10000}
              value={batchSize}
              disabled={executing}
              onChange={(val) => setBatchSize(val || 1000)}
              style={{ width: 120 }}
            />
          </div>

          <div>
            <label style={labelStyle}>删除上限（可选）</label>
            <InputNumber
              min={1}
              placeholder="不限"
              value={maxRows}
              disabled={executing}
              onChange={(val) => { setMaxRows(val); resetPreview() }}
              style={{ width: 120 }}
            />
          </div>
        </Space>

        {isProd && connId && (
          <Alert
            type="error"
            showIcon
            style={{ marginTop: 16 }}
            message={`当前数据源已标记为生产环境（${conn.name}），删除前请务必确认！`}
          />
        )}

        <Divider />

        <Space>
          <Button
            icon={<EyeOutlined />}
            onClick={handlePreview}
            loading={loading.preview}
            disabled={executing || !connId || !tableName}
          >
            预演（dry-run）
          </Button>
          <Button
            icon={<ReloadOutlined />}
            onClick={resetPreview}
            disabled={executing || !preview}
          >
            重置
          </Button>
        </Space>
      </Card>

      {/* 预演结果 */}
      {preview && (
        <Card
          title={
            <Space>
              <span>预演结果</span>
              {previewFresh
                ? <Tag color="green">条件未变更</Tag>
                : <Tag color="orange">条件已变更，请重新预演</Tag>}
            </Space>
          }
          style={{ marginBottom: 16 }}
        >
          {preview.warnings.map((warn, idx) => (
            <Alert
              key={idx}
              type="warning"
              showIcon
              message={warn}
              style={{ marginBottom: 8 }}
            />
          ))}

          <Descriptions bordered size="small" column={4} style={{ marginBottom: 16 }}>
            <Descriptions.Item label="数据源">
              <Space>
                <DbTypeTag type={preview.db_type} showLabel={false} />
                {conn?.name}
              </Space>
            </Descriptions.Item>
            <Descriptions.Item label="表名">{preview.table_name}</Descriptions.Item>
            <Descriptions.Item label="主键">
              {preview.primary_key_columns?.length > 0 ? (
                <Space size={4} wrap>
                  <span>{preview.primary_key_columns.join('、')}</span>
                  {preview.is_composite_key && <Tag color="purple">复合主键</Tag>}
                </Space>
              ) : (
                <span style={{ color: '#ff4d4f' }}>无主键</span>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="命中行数">
              <strong style={{ color: '#ff4d4f' }}>
                {preview.matched_rows.toLocaleString()}
              </strong>
            </Descriptions.Item>
            <Descriptions.Item label="本次将删除" span={2}>
              <strong style={{ color: '#ff4d4f' }}>
                {preview.will_delete.toLocaleString()}
              </strong>
              {preview.truncated && (
                <Tag color="orange" style={{ marginLeft: 8 }}>受删除上限限制</Tag>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="WHERE 条件" span={2}>
              {preview.where_clause
                ? <code style={codeStyle}>{preview.where_clause}</code>
                : <Tag color="red">无（整表删除）</Tag>}
            </Descriptions.Item>
          </Descriptions>

          {preview.sample_rows.length > 0 && (
            <>
              <div style={{ marginBottom: 8, color: '#666', fontSize: 13 }}>
                抽样预览（前 {preview.sample_rows.length} 行，仅用于核对删除范围）
              </div>
              <Table
                columns={sampleColumns}
                dataSource={preview.sample_rows.map((row, i) => ({ ...row, key: i }))}
                size="small"
                bordered
                pagination={false}
                scroll={{ x: 'max-content' }}
                style={{ marginBottom: 16 }}
              />
            </>
          )}

          {/* 无条件删除：可删除时才显示回填表名 */}
          {preview.can_delete && !hasWhere && (
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 16 }}
              message="即将删除整表数据"
              description={
                <div>
                  <div style={{ marginBottom: 8 }}>
                    请输入完整表名 <code style={codeStyle}>{preview.table_name}</code> 以解锁删除按钮：
                  </div>
                  <Input
                    placeholder={preview.table_name}
                    value={confirmInput}
                    disabled={executing}
                    onChange={(e) => setConfirmInput(e.target.value)}
                    style={{ width: 280 }}
                  />
                </div>
              }
            />
          )}

          <Button
            type="primary"
            danger
            size="large"
            icon={<DeleteOutlined />}
            disabled={
              executing || loading.preview ||
              !previewFresh ||
              !preview.can_delete ||
              preview.will_delete === 0 ||
              (!hasWhere && confirmInput.trim() !== tableName)
            }
            onClick={handleOpenConfirm}
          >
            执行删除
          </Button>
        </Card>
      )}

      {/* 执行进度 */}
      {(progress || status) && (
        <Card
          title="删除进度"
          extra={executing && (
            <Button
              danger
              icon={<StopOutlined />}
              onClick={handleStop}
              loading={requestingStop || status === 'cancelling'}
              disabled={!taskId || status !== 'running'}
            >
              {status === 'cancelling' ? '正在终止' : '终止删除'}
            </Button>
          )}
        >
          {streamLost && (
            <Alert type="warning" showIcon style={{ marginBottom: 16 }}
              message="实时进度连接中断，正在查询任务状态。" />
          )}
          <DeleteProgress progress={progress} status={status} />
        </Card>
      )}

      {/* 闸门 2：二次确认 */}
      <Modal
        title={<Space><WarningOutlined style={{ color: '#ff4d4f' }} />确认删除</Space>}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={handleExecute}
        okText="确认删除"
        okButtonProps={{ danger: true, disabled: executing }}
        cancelText="取消"
      >
        {preview && (
          <div>
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 16 }}
              message="此操作不可撤销，请再次核对："
            />
            <Descriptions bordered size="small" column={1}>
              <Descriptions.Item label="数据源">
                {conn?.name}
                {conn && <EnvTag env={conn.env_tag} />}
              </Descriptions.Item>
              <Descriptions.Item label="表名">{preview.table_name}</Descriptions.Item>
              <Descriptions.Item label="WHERE">
                {preview.where_clause
                  ? <code style={codeStyle}>{preview.where_clause}</code>
                  : <Tag color="red">无（整表删除）</Tag>}
              </Descriptions.Item>
              <Descriptions.Item label="将删除行数">
                <strong style={{ color: '#ff4d4f' }}>
                  {preview.will_delete.toLocaleString()}
                </strong>
              </Descriptions.Item>
            </Descriptions>
          </div>
        )}
      </Modal>
    </div>
  )
}

const labelStyle = {
  display: 'block',
  marginBottom: 4,
  fontWeight: 500,
}

const codeStyle = {
  fontSize: 12,
  background: '#f5f5f5',
  padding: '2px 6px',
  borderRadius: 4,
}
