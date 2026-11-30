import React, { useEffect, useImperativeHandle, useMemo, useRef } from 'react'
import { EditorState, Compartment } from '@codemirror/state'
import {
  EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter,
} from '@codemirror/view'
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands'
import {
  autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap,
} from '@codemirror/autocomplete'
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { tags as t } from '@lezer/highlight'
import { sql, SQLDialect } from '@codemirror/lang-sql'
import { createSqlCompletionSource } from './sqlCompletion'

// 各数据库对应的 CodeMirror SQL 方言(影响关键字与类型的高亮)
const DIALECTS = {
  mysql: SQLDialect.define({
    keywords: 'select from where group by order having limit offset join left right inner outer on as and or not null is in exists like between case when then else end distinct union all insert into values update set delete create table alter drop index primary key foreign references default auto_increment desc asc count sum avg min max if',
    builtin: 'concat coalesce ifnull now date_format substring trim upper lower length',
    types: 'int integer bigint smallint tinyint mediumint decimal numeric float double varchar char text longtext mediumtext blob datetime timestamp date time json enum',
    identifierQuotes: '`',
  }),
  // PostgreSQL / SQL Server / Oracle 关键字与引号基本一致,共用一个方言
  ansi: SQLDialect.define({
    keywords: 'select from where group by order having limit offset fetch join left right inner outer full cross on as and or not null is in exists like ilike between case when then else end distinct union all intersect except insert into values update set delete create table alter drop index primary key foreign references default returning desc asc count sum avg min max coalesce nullif greatest least',
    builtin: 'now current_timestamp current_date substring trim upper lower length cast extract to_char',
    types: 'int integer bigint smallint decimal numeric float double precision real varchar char text boolean bool date time timestamp timestamptz bytea uuid serial json jsonb number',
    identifierQuotes: '"',
  }),
}

function getDialect(dbType) {
  return dbType === 'mysql' ? DIALECTS.mysql : DIALECTS.ansi
}

/** 从方言定义里生成关键字补全项(仅用于语句开头等位置的兼底提示) */
function buildKeywordOptions(dbType) {
  const spec = dbType === 'mysql' ? DIALECTS.mysql.spec : DIALECTS.ansi.spec
  const words = `${spec.keywords || ''} ${spec.builtin || ''} ${spec.types || ''}`
    .split(/\s+/)
    .filter(Boolean)
  const seen = new Set()
  const options = []
  for (const word of words) {
    const label = word.toUpperCase()
    if (seen.has(label)) continue
    seen.add(label)
    options.push({ label, type: 'keyword' })
  }
  return options.sort((a, b) => a.label.localeCompare(b.label))
}

/**
 * 语法高亮配色。
 *
 * lang-sql 的 styleTags 只给节点打上 tag(关键字/字符串/数字…),
 * 必须通过 syntaxHighlighting(HighlightStyle.define(...)) 才能变成真实颜色,
 * 否则整段文字都是普通黑色。
 */
const sqlHighlightStyle = HighlightStyle.define([
  // 关键字:SELECT / FROM / WHERE …
  { tag: t.keyword, color: '#1677ff', fontWeight: '600' },
  // 内置函数 / 标准名
  { tag: t.standard(t.name), color: '#722ed1' },
  { tag: t.function(t.name), color: '#722ed1' },
  // 类型名(INT / VARCHAR / DATE …)
  { tag: t.typeName, color: '#d46b08' },
  // 字符串
  { tag: t.string, color: '#389e0d' },
  // 数字
  { tag: t.number, color: '#cf1322' },
  { tag: t.bool, color: '#cf1322' },
  { tag: t.null, color: '#cf1322', fontWeight: '600' },
  // 运算符与标点
  { tag: t.operator, color: '#8c8c8c' },
  { tag: t.punctuation, color: '#8c8c8c' },
  { tag: t.paren, color: '#bfbfbf' },
  { tag: t.squareBracket, color: '#bfbfbf' },
  { tag: t.brace, color: '#bfbfbf' },
  // 标识符(表名/字段名)
  { tag: t.name, color: '#262626' },
  // 引号标识符 / 特殊变量
  { tag: t.special(t.string), color: '#08979c' },
  { tag: t.special(t.name), color: '#08979c' },
  // 注释
  { tag: t.lineComment, color: '#8c8c8c', fontStyle: 'italic' },
  { tag: t.blockComment, color: '#8c8c8c', fontStyle: 'italic' },
])

const baseTheme = EditorView.theme({
  '&': { fontSize: '13px', border: '1px solid #d9d9d9', borderRadius: '6px', background: '#fff' },
  '&.cm-focused': { outline: 'none', borderColor: '#1677ff', boxShadow: '0 0 0 2px rgba(5,145,255,0.1)' },
  '.cm-scroller': {
    fontFamily: 'Menlo, Monaco, Consolas, "Courier New", monospace',
    lineHeight: '1.6',
  },
  '.cm-content': { padding: '8px 0' },
  '.cm-gutters': { background: '#fafafa', color: '#bbb', border: 'none', borderRight: '1px solid #f0f0f0' },
  '.cm-activeLine': { background: 'rgba(22,119,255,0.04)' },
  '.cm-activeLineGutter': { background: '#f0f5ff', color: '#1677ff' },
  // 补全弹层需要压过 antd 的层级
  '.cm-tooltip': { zIndex: 1100 },
  '.cm-tooltip-autocomplete > ul > li[aria-selected]': { background: '#e6f4ff', color: '#1677ff' },
})

// 可编辑 / 只读 / 语言(方言+schema)分别用 Compartment 控制,便于运行时重配而不重建编辑器
const editableCompartment = new Compartment()
const readOnlyCompartment = new Compartment()
const languageCompartment = new Compartment()
const heightCompartment = new Compartment()

/**
 * SQL 编辑器:语法高亮 + 表名/字段名补全 + 行号
 *
 * schema 形如 { users: ['id', 'name'], orders: ['id', 'amount'] },
 * 来自当前数据源的表与字段,交给 @codemirror/lang-sql 生成补全项
 * (表名、`表名.` 后的字段名、以及 SELECT 中出现的字段名)。
 */
const SqlEditor = React.forwardRef(function SqlEditor({
  value = '',
  onChange,
  onRun,
  schema = null,
  dialect = 'mysql',
  height = 220,
  placeholder = '',
}, ref) {
  const hostRef = useRef(null)
  const viewRef = useRef(null)
  // 用 ref 保存回调与最新配置,避免它们变化时重建编辑器(会丢失光标与撤销历史)
  const callbacks = useRef({ onChange, onRun })
  callbacks.current = { onChange, onRun }
  // 补全源在创建编辑器时注入,后续通过 ref 读到最新值
  const schemaRef = useRef(schema)
  const dialectRef = useRef(dialect)
  schemaRef.current = schema
  dialectRef.current = dialect

  // 关键字候选(依据方言生成一次,供“其他位置”兼底使用)
  const keywordOptionsRef = useRef([])
  keywordOptionsRef.current = useMemo(
    () => buildKeywordOptions(dialect),
    [dialect],
  )

  useImperativeHandle(ref, () => ({
    getValue: () => viewRef.current?.state.doc.toString() ?? '',
    focus: () => viewRef.current?.focus(),
    /** 当前选中的文本(无选中时为空字符串) */
    getSelectedText: () => {
      const view = viewRef.current
      if (!view) return ''
      const { from, to } = view.state.selection.main
      return from === to ? '' : view.state.doc.sliceString(from, to)
    },
    /** 主光标位置(用于定位光标所在语句) */
    getCursorPos: () => {
      const view = viewRef.current
      if (!view) return 0
      return view.state.selection.main.head
    },
    insertText: (text) => {
      const view = viewRef.current
      if (!view) return
      const { from, to } = view.state.selection.main
      view.dispatch({
        changes: { from, to, insert: text },
        selection: { anchor: from + text.length },
      })
      view.focus()
    },
  }), [])

  // 只在挂载时创建编辑器一次
  useEffect(() => {
    if (!hostRef.current) return undefined

    const state = EditorState.create({
      doc: value,
      extensions: [
        lineNumbers(),
        highlightActiveLine(),
        highlightActiveLineGutter(),
        history(),
        closeBrackets(),
        keymap.of([
          // Mod-Enter 执行查询(需排在默认键位之前)
          { key: 'Mod-Enter', preventDefault: true, run: () => { callbacks.current.onRun?.(); return true } },
          ...completionKeymap,
          ...closeBracketsKeymap,
          ...historyKeymap,
          ...defaultKeymap,
          indentWithTab,
        ]),
        autocompletion({
          activateOnTyping: true,
          // 用自定义的上下文补全源替换 lang-sql 自带的通用 schema 补全:
          // SELECT 后给字段名、FROM 后给表名
          override: [createSqlCompletionSource(
            () => schemaRef.current,
            () => (dialectRef.current === 'mysql' ? '`' : '"'),
            () => keywordOptionsRef.current,
          )],
        }),
        languageCompartment.of(sql({
          dialect: getDialect(dialect),
          upperCaseKeywords: true,
        })),
        // 必须有这个扩展,styleTags 标记的关键字/字符串/数字等才会着色
        syntaxHighlighting(sqlHighlightStyle),
        editableCompartment.of(EditorView.editable.of(true)),
        readOnlyCompartment.of(EditorState.readOnly.of(false)),
        EditorView.lineWrapping,
        EditorView.updateListener.of((update) => {
          if (update.docChanged) callbacks.current.onChange?.(update.state.doc.toString())
        }),
        baseTheme,
        // 固定高度:不足时也撑满,超出时内部滚动,避免输入时框体跳动
        heightCompartment.of(EditorView.theme({
          '.cm-scroller': { height: `${height}px`, overflow: 'auto' },
        })),
      ],
    })

    const view = new EditorView({ state, parent: hostRef.current })
    viewRef.current = view
    return () => {
      view.destroy()
      viewRef.current = null
    }
    // 初始值/初始方言只在挂载时生效,后续由下方同步 effect 处理
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 外部 value 变化时同步文档(「清空」按钮、插入表名等)
  useEffect(() => {
    const view = viewRef.current
    if (!view) return
    const current = view.state.doc.toString()
    if (current !== value) {
      view.dispatch({
        changes: { from: 0, to: current.length, insert: value },
      })
    }
  }, [value])

  // 数据源切换:重配方言与补全 schema(不重建编辑器,保留文档)
  useEffect(() => {
    const view = viewRef.current
    if (!view) return
    view.dispatch({
      effects: languageCompartment.reconfigure(sql({
        dialect: getDialect(dialect),
        upperCaseKeywords: true,
      })),
    })
  }, [schema, dialect])

  // 高度变化时热更新
  useEffect(() => {
    const view = viewRef.current
    if (!view) return
    view.dispatch({
      effects: heightCompartment.reconfigure(EditorView.theme({
        '.cm-scroller': { height: `${height}px`, overflow: 'auto' },
      })),
    })
  }, [height])

  return (
    <div ref={hostRef} />
  )
})

export default SqlEditor