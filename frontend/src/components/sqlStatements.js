/**
 * SQL 语句切分工具
 *
 * 把编辑器里的整段文本按分号切成独立语句,并且:
 * - 忽略字符串字面量、引号标识符、行注释与块注释中的分号
 * - 记录每条语句在原文中的起止偏移,便于定位「光标所在语句」
 * - 去掉只有空白/注释的片段,避免执行空语句
 *
 * 注意:这里只做「切分」,不做语义校验;只读校验仍由后端负责。
 */

/**
 * @typedef {Object} SqlSegment
 * @property {string} text   语句原文(已去掉首尾空白)
 * @property {number} from   在原文中的起始偏移
 * @property {number} to     在原文中的结束偏移(不含)
 */

/**
 * 扫描整段 SQL,返回所有非空语句及其偏移。
 *
 * @param {string} sql
 * @returns {SqlSegment[]}
 */
export function splitSqlStatements(sql) {
  const segments = []
  if (!sql) return segments

  const len = sql.length
  let start = 0          // 当前语句的起始偏移
  let i = 0

  const pushSegment = (end) => {
    const raw = sql.slice(start, end)
    const trimmed = raw.trim()
    if (trimmed) {
      // 定位 trim 后真实起点,保证偏移准确
      const leading = raw.length - raw.trimStart().length
      const from = start + leading
      segments.push({ text: trimmed, from, to: from + trimmed.length })
    }
  }

  while (i < len) {
    const ch = sql[i]
    const next = sql[i + 1]

    // 行注释 -- ... 到行尾
    if (ch === '-' && next === '-') {
      while (i < len && sql[i] !== '\n') i += 1
      continue
    }

    // 块注释 /* ... */,允许跨行
    if (ch === '/' && next === '*') {
      i += 2
      while (i < len && !(sql[i] === '*' && sql[i + 1] === '/')) i += 1
      i += 2
      continue
    }

    // 字符串与引号标识符:成对引号表示转义
    if (ch === "'" || ch === '"' || ch === '`') {
      const quote = ch
      i += 1
      while (i < len) {
        if (sql[i] === quote) {
          if (sql[i + 1] === quote) {
            i += 2
            continue
          }
          i += 1
          break
        }
        i += 1
      }
      continue
    }

    // 分号:语句结束
    if (ch === ';') {
      pushSegment(i)
      i += 1
      start = i
      continue
    }

    i += 1
  }

  // 最后一条可能没有分号结尾
  pushSegment(len)
  return segments
}

/**
 * 找出光标所在的语句。
 *
 * 规则:
 * - 光标落在某条语句内部 → 返回该条
 * - 光标落在语句之间的空白/分号区(如刚写完分号后的位置,或空行)→
 *   优先返回光标之前最近的一条,便于「写完分号立刻执行」
 * - 文档为空 → null
 *
 * @param {string} sql
 * @param {number} pos 光标偏移
 * @returns {SqlSegment|null}
 */
export function statementAtCursor(sql, pos) {
  const segments = splitSqlStatements(sql)
  if (segments.length === 0) return null

  // 区间包含(取光标前一个位置,处理光标紧贴语句末尾的情况)
  const probe = Math.max(0, Math.min(pos, sql.length))
  const inside = segments.find(
    seg => probe >= seg.from && probe <= seg.to,
  )
  if (inside) return inside

  // 光标在语句之间:取之前最近的一条;若在最前面则取第一条
  let previous = null
  for (const seg of segments) {
    if (seg.to <= probe) previous = seg
    else break
  }
  return previous || segments[0]
}

/**
 * 决定这次执行应该跑哪些语句。
 *
 * 优先级:
 * 1. 有选中文本 → 只执行选中部分(其中若含多条则以分号切分)
 * 2. 无选中 → 执行光标所在的那一条
 *
 * @param {string} sql 编辑器全文
 * @param {{selectedText: string, cursorPos: number}} ctx
 * @returns {{ statements: string[], source: 'selection'|'statement'|'none' }}
 */
export function resolveStatementsToRun(sql, { selectedText, cursorPos }) {
  const selection = (selectedText || '').trim()
  if (selection) {
    const statements = splitSqlStatements(selection).map(seg => seg.text)
    return { statements, source: statements.length ? 'selection' : 'none' }
  }

  const seg = statementAtCursor(sql, cursorPos)
  if (!seg) return { statements: [], source: 'none' }
  return { statements: [seg.text], source: 'statement' }
}