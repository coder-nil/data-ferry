/**
 * SQL 上下文感知补全源
 *
 * @codemirror/lang-sql 自带的 schema 补全不区分子句:光标停在 `SELECT ` 或
 * `FROM ` 后面都会给出「表名 + 关键字」的同一份混合列表。这里改为按当前所在
 * 子句决定候选:
 *
 * - FROM / JOIN 后        → 表名
 * - SELECT / WHERE / ON / HAVING / ORDER BY 等 → 字段名(+ 表别名)
 * - `表名.` 或 `别名.` 后 → 该表的字段名
 *
 * 补全仍然走 CodeMirror 的 autocompletion 扩展,只替换其中的 override 源。
 */

/** 出现在这些关键字之后,光标处于「期望表名」的位置 */
const TABLE_POSITION_KEYWORDS = new Set([
  'from', 'join', 'into', 'update', 'table',
])

/** 出现在这些关键字之后,光标处于「期望字段名或表达式」的位置 */
const COLUMN_POSITION_KEYWORDS = new Set([
  'select', 'where', 'on', 'having', 'by', 'set', 'and', 'or', 'not',
  'case', 'when', 'then', 'else', 'using', 'distinct',
])

// 逗号 / 括号 / 运算符之后需要回溯到更早的关键字才能判断子句
const BACKTRACK_DELIMITERS = new Set([',', '(', ')', 'and', 'or', 'not', 'as'])

/**
 * 从光标向前扫描,找出决定当前位置语义的关键字。
 *
 * 遇到逗号、括号、AND 等分隔符时继续向前回溯(例如
 * `SELECT id, |` 要回溯到 SELECT;`FROM a, |` 要回溯到 FROM),
 * 直到遇到真正决定子句的关键字。
 */
function findGoverningKeyword(before) {
  // 先剥掉末尾的空白和标点,便于逐 token 回看
  const tokens = before
    .replace(/[`'"[\]]/g, ' ')
    .split(/[\s]+/)
    .filter(Boolean)

  for (let i = tokens.length - 1; i >= 0; i -= 1) {
    const raw = tokens[i]
    const lower = raw.toLowerCase().replace(/[(),;]+$/g, '')
    if (!lower) continue

    // 跳过纯符号 token(逗号、运算符等),让循环继续向前找
    if (/^[(),;.*=<>+\-/|]+$/.test(lower)) continue

    if (TABLE_POSITION_KEYWORDS.has(lower)) return { kind: 'table', keyword: lower }
    if (COLUMN_POSITION_KEYWORDS.has(lower)) return { kind: 'column', keyword: lower }

    // 逗号等分隔符:继续回溯以找到真正的子句关键字
    if (BACKTRACK_DELIMITERS.has(lower)) continue

    // 遇到别的词(标识符、数字、别名),说明紧邻上下文不是关键字,
    // 继续向前仍然可能找到 SELECT/FROM,因此不中断
  }
  return { kind: 'unknown', keyword: null }
}

/**
 * 解析出 `表名.` 或 `别名.` 前缀,返回 { qualifier, from } 或 null。
 * from 是限定符在文档中的起始偏移。
 */
function resolveQualifier(textBeforeCursor) {
  const match = /([A-Za-z_][\w$]*|`[^`]+`|"[^"]+")\s*\.\s*[\w$]*$/.exec(textBeforeCursor)
  if (!match) return null
  const qualifier = match[1].replace(/^[`"[]|[`"\]]$/g, '')
  return { qualifier, from: match.index }
}

/**
 * 从 `FROM` / `JOIN` 之后的文本中解析表别名映射 { 别名/表名: 表名 }。
 * 例如 `FROM users u JOIN orders AS o ON ...` → { users:'users', u:'users', orders:'orders', o:'orders' }
 */
function parseAliases(documentText) {
  const aliases = {}
  const reserved = new Set([
    ...COLUMN_POSITION_KEYWORDS, ...TABLE_POSITION_KEYWORDS,
    'left', 'right', 'inner', 'outer', 'full', 'cross', 'natural', 'lateral',
    'where', 'group', 'order', 'limit', 'offset', 'union', 'except', 'intersect',
    'having', 'window', 'returning', 'values', 'set',
  ])
  // 逐个扫描 FROM / JOIN 后的表名与可能的别名。
  // 不用“表名 + 紧跟一个词”的整体正则:那会把 `FROM users JOIN orders`
  // 里的 JOIN 当成 users 的别名消费掉,导致 orders 丢失。
  const re = /\b(from|join)\b/gi
  let m
  while ((m = re.exec(documentText)) !== null) {
    // 从关键字之后继续匹配:表名,可能跟着 AS 别名或裸别名
    const rest = documentText.slice(m.index + m[0].length)
    const nameMatch = /^\s+([A-Za-z_][\w$]*)(?:\s+(?:as\s+)?([A-Za-z_][\w$]*))?/i.exec(rest)
    if (!nameMatch) continue

    const table = nameMatch[1]
    const alias = nameMatch[2]
    aliases[table] = table

    if (alias && !reserved.has(alias.toLowerCase())) {
      aliases[alias] = table
      // 有真实别名时跳过它,避免被后续 from/join 重复扫描
      re.lastIndex = m.index + m[0].length + nameMatch[0].length
    } else {
      // 没有真实别名(下一个词是关键字):只跳过表名本身
      re.lastIndex = m.index + m[0].length + nameMatch[0].indexOf(table) + table.length
    }
  }
  return aliases
}

/** 把名字包装成补全项,必要时加引号 */
function toOption(name, type, quoteChar) {
  if (/^[A-Za-z_][\w$]*$/.test(name)) return { label: name, type }
  const closing = quoteChar === '[' ? ']' : quoteChar
  return { label: name, type, apply: `${quoteChar}${name}${closing}` }
}

/**
 * 创建上下文感知补全源。
 *
 * @param {() => object|null} getSchema  返回 { 表名: [字段...] }
 * @param {() => string} getDialectQuote 返回标识符引号字符
 * @param {() => Array} getKeywordOptions 返回关键字补全项(作为兜底)
 */
export function createSqlCompletionSource(getSchema, getDialectQuote, getKeywordOptions) {
  return (context) => {
    const schema = getSchema()
    if (!schema) return null

    const quoteChar = getDialectQuote() || '"'
    const textBefore = context.state.sliceDoc(0, context.pos)
    // 只在当前词上匹配前缀
    const word = context.matchBefore(/[\w$]*/)
    if (!word) return null
    // 光标刚过一个空格时 from==to,仍应给出候选(用户就是想看该写什么),
    // 因此不做“空输入就门控”的处理。

    const tableNames = Object.keys(schema)
    const docText = context.state.doc.toString()
    const aliases = parseAliases(docText)

    // 1) `限定符.` 之后 → 该表的字段
    const qualifierInfo = resolveQualifier(textBefore)
    if (qualifierInfo) {
      const tableName = aliases[qualifierInfo.qualifier] || qualifierInfo.qualifier
      const columns = schema[tableName]
      if (columns) {
        return {
          from: word.from,
          options: columns.map(col => toOption(col, 'property', quoteChar)),
          validFor: /^[\w$]*$/,
        }
      }
    }

    const { kind } = findGoverningKeyword(textBefore)

    // 2) 期望表名的位置 → 只给表名
    if (kind === 'table') {
      return {
        from: word.from,
        options: tableNames.map(t => toOption(t, 'type', quoteChar)),
        validFor: /^[\w$]*$/,
      }
    }

    // 3) 期望字段名的位置 → 字段名 + 表名(便于写 表名.字段)+ 别名
    if (kind === 'column') {
      // 单表查询时直接列出该表字段,最常见也最省事
      const tablesInQuery = Object.keys(aliases).filter(k => aliases[k] === k)
      const soleTable = tablesInQuery.length === 1 ? tablesInQuery[0] : null

      const options = []
      const seen = new Set()

      if (soleTable && schema[soleTable]) {
        // 单表:直接把字段摆在最前面,输入体验最好
        for (const col of schema[soleTable]) {
          if (seen.has(col)) continue
          seen.add(col)
          options.push(toOption(col, 'property', quoteChar))
        }
      } else if (tablesInQuery.length > 1) {
        // 多表:按表分组给出字段,并以 表名.字段 形式插入
        for (const table of tablesInQuery) {
          const columns = schema[table]
          if (!columns) continue
          for (const col of columns) {
            const label = `${table}.${col}`
            if (seen.has(label)) continue
            seen.add(label)
            options.push({ label, type: 'property', apply: `${table}.${col}` })
          }
        }
      } else {
        // 还没写 FROM(如刚输入 `SELECT `):把所有表的字段都列出来,
        // 让用户先把要查的字段写下来,而不是只看到表名
        for (const table of tableNames) {
          const columns = schema[table]
          if (!columns) continue
          for (const col of columns) {
            if (seen.has(col)) continue
            seen.add(col)
            options.push(toOption(col, 'property', quoteChar))
          }
        }
      }

      // 追加表名与别名(用户可能想继续写 表名.)
      for (const table of tableNames) {
        if (seen.has(table)) continue
        seen.add(table)
        options.push(toOption(table, 'type', quoteChar))
      }
      for (const alias of Object.keys(aliases)) {
        if (aliases[alias] !== alias || seen.has(alias)) continue
        seen.add(alias)
        options.push({ label: alias, type: 'variable' })
      }

      if (options.length === 0) return null
      return {
        from: word.from,
        options,
        validFor: /^[\w$]*$/,
      }
    }

    // 4) 其他位置(语句开头等)→ 关键字 + 表名
    const keywordOptions = getKeywordOptions()
    const options = [
      ...tableNames.map(t => toOption(t, 'type', quoteChar)),
      ...keywordOptions,
    ]
    return {
      from: word.from,
      options,
      validFor: /^[\w$]*$/,
    }
  }
}