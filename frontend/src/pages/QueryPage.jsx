import React, { useEffect, useRef, useState } from 'react'
import {
  Alert, Button, Card, Empty, InputNumber, Popconfirm, Select,
  Space, Table, Tabs, Tag, Tooltip, message,
} from 'antd'
import {
  ClearOutlined, DownloadOutlined, PlayCircleOutlined, ReloadOutlined,
} from '@ant-design/icons'

import { connectionApi, queryApi, tableApi } from '../api'
import DbTypeTag from '../components/DbTypeTag'
import EnvTag from '../components/EnvTag'
import SqlEditor from '../components/SqlEditor'
import { resolveStatementsToRun } from '../components/sqlStatements'

const DEFAULT_SQL = 'SELECT * FROM '
// 加载字段提示时的并发数与表数量上限,避免打开页面就打爆数据源
const COLUMN_FETCH_CONCURRENCY = 4
const COLUMN_FETCH_TABLE_LIMIT = 200

/** 从 Content-Disposition 中解析文件名 */
function parseFilename(disposition) {
  if (!disposition) return null
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
  if (!match) return null
  try {
    return decodeURIComponent(match[1])
  } catch {
    return match[1]
  }
}

/** 导出接口的错误响应是 blob,这里解出 detail 文本 */
async function readBlobError(error) {
  const data = error?.response?.data
  if (data && typeof data.text === 'function') {
    try {
      const text = await data.text()
      const parsed = JSON.parse(text)
      return parsed?.detail || text || '导出失败'
    } catch {
      return '导出失败'
    }
  }
  return error?.response?.data?.detail || error?.message || '导出失败'
}

export default function QueryPage() {
  const editorRef = useRef(null)
  const [connections, setConnections] = useState([])
  const [connectionId, setConnectionId] = useState(null)
  const [tables, setTables] = useState([])
  const [schema, setSchema] = useState(null)          // { 表名: [字段, ...] } —— 编辑器补全数据源
  const [schemaProgress, setSchemaProgress] = useState({ done: 0, total: 0 })
  const [sql, setSql] = useState(DEFAULT_SQL)
  const [limit, setLimit] = useState(200)
  // 多语句结果:每条语句一个 tab
  // { key, sql, status: 'success'|'error', data?, error?, durationMs? }
  const [results, setResults] = useState([])
  const [activeTab, setActiveTab] = useState(null)
  const [loading, setLoading] = useState({ connections: false, tables: false, schema: false, run: false, export: false })

  const currentConn = connections.find(c => c.id === connectionId)

  useEffect(() => {
    loadConnections()
  }, [])

  useEffect(() => {
    if (!connectionId) {
      setTables([])
      setSchema(null)
      setSchemaProgress({ done: 0, total: 0 })
      return
    }
    loadTables(connectionId)
  }, [connectionId])

  const loadConnections = async () => {
    setLoading(prev => ({ ...prev, connections: true }))
    try {
      const res = await connectionApi.list()
      setConnections(res.data.connections)
    } catch {
      message.error('加载数据源失败')
    } finally {
      setLoading(prev => ({ ...prev, connections: false }))
    }
  }

  const loadTables = async (connId) => {
    setLoading(prev => ({ ...prev, tables: true }))
    setSchema(null)
    try {
      const res = await tableApi.getTables(connId)
      setTables(res.data)
      loadSchema(connId, res.data)
    } catch (e) {
      setTables([])
      message.error(e.response?.data?.detail || '加载表列表失败')
    } finally {
      setLoading(prev => ({ ...prev, tables: false }))
    }
  }

  /** 后台并发拉取各表字段,用于编辑器补全(限流 + 上限) */
  const loadSchema = async (connId, tableList) => {
    const targets = tableList.slice(0, COLUMN_FETCH_TABLE_LIMIT)
    if (targets.length === 0) return

    setLoading(prev => ({ ...prev, schema: true }))
    setSchemaProgress({ done: 0, total: targets.length })
    const collected = {}
    let cursor = 0
    let done = 0

    const worker = async () => {
      while (cursor < targets.length) {
        const table = targets[cursor]
        cursor += 1
        try {
          const res = await tableApi.getColumns(connId, table)
          collected[table] = res.data.map(col => col.name)
        } catch {
          // 单表失败不影响其他表,补全里直接缺失该表
        } finally {
          done += 1
          setSchemaProgress({ done, total: targets.length })
          setSchema({ ...collected })
        }
      }
    }

    try {
      await Promise.all(
        Array.from({ length: Math.min(COLUMN_FETCH_CONCURRENCY, targets.length) }, worker)
      )
    } finally {
      setLoading(prev => ({ ...prev, schema: false }))
    }
  }

  const retrySchema = () => {
    if (connectionId && tables.length) loadSchema(connectionId, tables)
  }

  const reloadTables = () => {
    if (connectionId) loadTables(connectionId)
  }

  const canRun = Boolean(connectionId && sql.trim())

  /** 根据选中/光标位置算出本次要执行的语句列表 */
  const getStatementsToRun = () => resolveStatementsToRun(sql, {
    selectedText: editorRef.current?.getSelectedText?.() ?? '',
    cursorPos: editorRef.current?.getCursorPos?.() ?? 0,
  })

  const runQuery = async () => {
    if (!connectionId) {
      message.warning('请先选择数据源')
      return
    }
    const { statements, source } = getStatementsToRun()
    if (statements.length === 0) {
      message.warning('没有可执行的 SQL')
      return
    }

    setLoading(prev => ({ ...prev, run: true }))
    // 执行前清空上次结果,避免旧结果与新语句错位
    const initial = statements.map((text, idx) => ({
      key: String(idx), sql: text, status: 'running',
    }))
    setResults(initial)
    setActiveTab('0')

    const outcome = [...initial]
    for (let i = 0; i < statements.length; i += 1) {
      const started = Date.now()
      try {
        const res = await queryApi.run({
          connection_id: connectionId,
          sql: statements[i],
          limit,
        })
        outcome[i] = {
          ...outcome[i],
          status: 'success',
          data: res.data,
          durationMs: Date.now() - started,
        }
        setResults([...outcome])
      } catch (e) {
        outcome[i] = {
          ...outcome[i],
          status: 'error',
          error: e.response?.data?.detail || e.message || '查询失败',
          durationMs: Date.now() - started,
        }
        setResults([...outcome])
        setActiveTab(String(i))
        message.error(`第 ${i + 1} 条语句执行失败`)
        break  // 遇错停止,保留已成功的结果
      }
    }

    setLoading(prev => ({ ...prev, run: false }))

    const done = outcome.filter(r => r.status === 'success')
    const totalRows = done.reduce((sum, r) => sum + (r.data?.returned || 0), 0)
    if (done.length === outcome.length) {
      message.success(
        statements.length === 1
          ? (totalRows === 0 ? '查询成功,没有匹配的数据' : `查询成功,返回 ${totalRows.toLocaleString()} 行`)
          : `${source === 'selection' ? '选中内容' : '光标所在'}共 ${statements.length} 条语句执行完成,返回 ${totalRows.toLocaleString()} 行`,
      )
    }
  }

  const exportCsv = async () => {
    if (!connectionId) {
      message.warning('请先选择数据源')
      return
    }
    const { statements } = getStatementsToRun()
    if (statements.length === 0) {
      message.warning('没有可导出的 SQL')
      return
    }
    if (statements.length > 1) {
      message.warning('导出一次只支持一条语句,请选中单条或把光标放到要导出的语句上')
      return
    }
    const targetSql = statements[0]
    setLoading(prev => ({ ...prev, export: true }))
    try {
      const res = await queryApi.export({ connection_id: connectionId, sql: targetSql })
      const blob = res.data instanceof Blob ? res.data : new Blob([res.data], { type: 'text/csv' })
      const filename = parseFilename(res.headers?.['content-disposition'])
        || `query_${Date.now()}.csv`

      const url = window.URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      window.URL.revokeObjectURL(url)

      const rowCount = res.headers?.['x-row-count']
      message.success(rowCount ? `已导出 ${Number(rowCount).toLocaleString()} 行` : '导出完成')
    } catch (e) {
      message.error(await readBlobError(e))
    } finally {
      setLoading(prev => ({ ...prev, export: false }))
    }
  }

  /** 根据结果列名构建 antd 表格列 */
  const buildColumns = (cols) => (cols || []).map(col => ({
    title: col,
    dataIndex: col,
    key: col,
    ellipsis: true,
    width: 160,
    render: (value) => (value === null || value === undefined)
      ? <span style={{ color: '#bbb' }}>NULL</span>
      : <Tooltip title={String(value)}>{String(value)}</Tooltip>,
  }))

  const loadedTables = schema ? Object.keys(schema).length : 0

  return (
    <div>
      <div className="page-header">
        <h2>数据查询</h2>
      </div>

      <Alert
        type="info"
        showIcon
        message="只读查询"
        description={
          <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
            <li>仅支持只读语句(SELECT / WITH / SHOW / EXPLAIN 等),写操作会被拒绝</li>
            <li>一次只能执行一条 SQL;字段值中的 NULL 导出为空,二进制字段按 base64 输出</li>
            <li>导出为完整结果(不受预览行数限制),使用 UTF-8 BOM,Excel 可直接打开</li>
          </ul>
        }
        style={{ marginBottom: 16 }}
      />

      <Card title="查询设置" style={{ marginBottom: 16 }}>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Space wrap size="large" align="end">
            <div>
              <label style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>数据源</label>
              <Select
                placeholder="选择数据源"
                style={{ width: 300 }}
                value={connectionId}
                onChange={setConnectionId}
                loading={loading.connections}
                showSearch
                optionFilterProp="label"
                options={connections.map(conn => ({ value: conn.id, label: conn.name, conn }))}
                optionRender={({ data }) => (
                  <Space>
                    <DbTypeTag type={data.conn.db_type} showLabel={false} />
                    <span>{data.conn.name}</span>
                    <EnvTag env={data.conn.env_tag} />
                  </Space>
                )}
              />
            </div>

            <div>
              <label style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>预览行数上限</label>
              <InputNumber
                min={1}
                max={5000}
                value={limit}
                onChange={(val) => setLimit(val || 200)}
                style={{ width: 140 }}
              />
            </div>

            {/* 与上面两个 32px 高的控件基线对齐 */}
            <div>
              <Tooltip title="重新加载表与字段列表">
                <Button
                  icon={<ReloadOutlined />}
                  disabled={!connectionId}
                  loading={loading.tables || loading.schema}
                  onClick={reloadTables}
                  style={{ height: 32, width: 32 }}
                />
              </Tooltip>
            </div>
          </Space>

          <div>
            <div style={{
              marginBottom: 6, display: 'flex', alignItems: 'center',
              gap: 12, flexWrap: 'wrap',
            }}>
              <label style={{ fontWeight: 500 }}>SQL 语句</label>
              {tables.length > 0 && (
                <Select
                  size="small"
                  placeholder="插入表名"
                  style={{ width: 220 }}
                  showSearch
                  value={null}
                  onSelect={(table) => editorRef.current?.insertText(table)}
                  options={tables.map(t => ({ value: t, label: t }))}
                />
              )}
              {loading.schema ? (
                <Tag color="processing">
                  正在加载字段提示 {schemaProgress.done}/{schemaProgress.total}
                </Tag>
              ) : loadedTables > 0 ? (
                <Tooltip title="输入表名或表名前缀会提示字段;输入 表名. 后提示该表字段">
                  <Tag color="blue" style={{ cursor: 'default' }}>
                    提示已就绪 ({loadedTables} 张表)
                  </Tag>
                </Tooltip>
              ) : connectionId ? (
                <Button size="small" type="link" onClick={retrySchema} loading={loading.schema}>
                  加载字段提示
                </Button>
              ) : null}
            </div>
            <SqlEditor
              ref={editorRef}
              value={sql}
              onChange={setSql}
              onRun={runQuery}
              schema={schema}
              dialect={currentConn?.db_type}
              height={220}
            />
          </div>

          <Space wrap>
            <Button
              type="primary"
              icon={<PlayCircleOutlined />}
              loading={loading.run}
              disabled={!canRun}
              onClick={runQuery}
            >
              查询
            </Button>
            <Popconfirm
              title="导出完整结果"
              description="将执行该 SQL 并把全部结果导出为 CSV(不限行数),大表可能耗时较长。"
              okText="导出"
              cancelText="取消"
              onConfirm={exportCsv}
              disabled={!canRun}
            >
              <Button icon={<DownloadOutlined />} loading={loading.export} disabled={!canRun}>
                导出 CSV
              </Button>
            </Popconfirm>
            <Button
              icon={<ClearOutlined />}
              onClick={() => { setSql(''); setResults([]); setActiveTab(null) }}
            >
              清空
            </Button>
            <span style={{ color: '#999', fontSize: 12 }}>
              选中则执行选中部分;未选中则执行光标所在语句;按 Ctrl/Cmd + Enter 执行
            </span>
          </Space>
        </Space>
      </Card>

      <Card
        title="查询结果"
        extra={
          results.length > 0 && (
            <span style={{ color: '#666', fontSize: 13 }}>
              {currentConn && <span style={{ marginRight: 12 }}>{currentConn.name}</span>}
              {results.length > 1 && <span style={{ marginRight: 12 }}>{results.length} 条语句</span>}
              共返回{' '}
              <strong style={{ color: '#1677ff' }}>
                {results.reduce((sum, r) => sum + (r.data?.returned || 0), 0).toLocaleString()}
              </strong>{' '}
              行
            </span>
          )
        }
      >
        {results.length === 0 ? (
          <Empty description="执行查询后可在此查看结果" />
        ) : (
          <Tabs
            activeKey={activeTab ?? '0'}
            onChange={setActiveTab}
            // 结果很多时不把 tab 撑爆
            tabBarStyle={{ marginBottom: 12 }}
            items={results.map((item, idx) => ({
              key: item.key,
              label: (
                <Space size={6}>
                  <span>语句 {idx + 1}</span>
                  {item.status === 'running' && <Tag color="processing">执行中</Tag>}
                  {item.status === 'success' && <Tag color="green">{item.data?.returned ?? 0} 行</Tag>}
                  {item.status === 'error' && <Tag color="red">失败</Tag>}
                </Space>
              ),
              children: (
                <div>
                  <div style={{
                    marginBottom: 12, padding: '8px 12px', background: '#fafafa',
                    borderRadius: 6, fontFamily: 'Menlo, Monaco, Consolas, monospace',
                    fontSize: 12, color: '#555', whiteSpace: 'pre-wrap',
                    wordBreak: 'break-all', maxHeight: 84, overflow: 'auto',
                  }}>
                    {item.sql}
                  </div>

                  {item.status === 'error' && (
                    <Alert
                      type="error"
                      showIcon
                      message="执行失败"
                      description={String(item.error)}
                    />
                  )}

                  {item.status === 'running' && <Empty description="执行中…" />}

                  {item.status === 'success' && (
                    <>
                      {item.data?.truncated && (
                        <Alert
                          type="warning"
                          showIcon
                          message={`结果已按预览上限截断(仅显示前 ${limit} 行),点击「导出 CSV」可获取完整结果`}
                          style={{ marginBottom: 12 }}
                        />
                      )}
                      {item.data && item.data.rows.length > 0 ? (
                        <Table
                          columns={buildColumns(item.data.columns)}
                          dataSource={item.data.rows.map((row, i) => ({ ...row, __key: i }))}
                          rowKey="__key"
                          size="small"
                          bordered
                          pagination={false}
                          // 用表格自带的纵向滚动:表头随 scroll.y 固定,只滚动表体
                          scroll={{ x: 'max-content', y: 420 }}
                          sticky
                        />
                      ) : (
                        <Empty description="没有匹配的数据" />
                      )}
                    </>
                  )}
                </div>
              ),
            }))}
          />
        )}
      </Card>
    </div>
  )
}
