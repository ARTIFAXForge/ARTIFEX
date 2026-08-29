#!/usr/bin/env node
/*
 * Neo4j 读查询工作区隔离门禁。
 *
 * 图库里所有业务节点（Job / Field / Skill / Evidence / Source）都带 workspace_id，
 * 但这个约束只写在建模约定里，没有任何机制强制。只要有一条读查询的节点模式漏掉
 * workspace_id，跨工作区的数据就会顺着遍历流出来。
 *
 * 断言：读查询里每一个**带标签**的节点模式（MATCH / OPTIONAL MATCH 子句内，以及
 * RETURN 里的 pattern comprehension）都必须显式携带 workspace_id。不接受"从已作用域
 * 的变量遍历过去所以是安全的"这类隐式推理 —— 那依赖写入侧永不出错，是纵深防御的漏洞。
 *
 * 未带标签的模式（如复用已绑定变量的 `(job)`）不检查：它的作用域由首次绑定处决定。
 * 标签白名单：ArtifexMigration（迁移元数据节点，本就不属于任何工作区）。
 *
 * 写入查询（含 MERGE / CREATE / SET / DELETE 等子句）当前不在本门禁范围内，会被列为
 * skipped —— 它们的作用域由投影服务传入的参数保证，需要单独的一套断言。
 *
 * 纯 Node，无依赖。用法（cwd=仓库根）：node scripts/check-cypher-workspace.mjs
 */
import { readdirSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const queriesDir = path.resolve(scriptDir, '..', 'database', 'neo4j', 'queries')

const LABEL_ALLOWLIST = new Set(['ArtifexMigration'])

/** 会终止一个 MATCH 子句的关键字。出现即认为模式部分结束。 */
const CLAUSE_KEYWORDS = new Set([
  'MATCH',
  'OPTIONAL',
  'WHERE',
  'RETURN',
  'WITH',
  'UNWIND',
  'CALL',
  'MERGE',
  'CREATE',
  'SET',
  'DELETE',
  'DETACH',
  'REMOVE',
  'FOREACH',
  'ORDER',
  'SKIP',
  'LIMIT',
  'UNION',
  'YIELD',
])

/** 出现即判定为写入查询，本门禁跳过。 */
const WRITE_KEYWORDS = /\b(MERGE|CREATE|SET|DELETE|REMOVE|FOREACH)\b/i

/** 把注释替换成等长空白，保持后续 index→行号 的换算不失真。 */
function blankComments(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, (block) => block.replace(/[^\n]/g, ' '))
    .replace(/\/\/[^\n]*/g, (line) => ' '.repeat(line.length))
}

function lineOf(text, index) {
  let line = 1
  for (let i = 0; i < index; i += 1) {
    if (text[i] === '\n') line += 1
  }
  return line
}

/**
 * 从 startIndex 出发扫描一个模式区段，在括号全部闭合的层级上遇到子句关键字、
 * 或遇到会把花括号层级压到负数的 `}`（即退出了 CALL / EXISTS 块）时结束。
 */
function readPatternSpan(text, startIndex, stopAtPipe = false) {
  let round = 0
  let square = 0
  let curly = 0
  let index = startIndex

  while (index < text.length) {
    const char = text[index]
    if (char === '(') round += 1
    else if (char === ')') round -= 1
    else if (char === '[') square += 1
    else if (char === ']') {
      // 退出了 pattern comprehension 自身的中括号。
      if (square === 0) break
      square -= 1
    } else if (char === '{') curly += 1
    else if (char === '}') {
      if (curly === 0) break
      curly -= 1
    } else if (
      // 只有在所有括号都闭合时出现的 `|` 才是 comprehension 的分隔符；
      // `[:REQUIRES|PREFERS]` 里的那个在 square > 0 层级上，必须放过。
      stopAtPipe &&
      char === '|' &&
      round === 0 &&
      square === 0 &&
      curly === 0
    ) {
      break
    } else if (round === 0 && square === 0 && curly === 0 && /[A-Za-z]/.test(char)) {
      const word = /^[A-Za-z]+/.exec(text.slice(index))[0]
      if (CLAUSE_KEYWORDS.has(word.toUpperCase())) break
      index += word.length
      continue
    }
    index += 1
  }
  return { start: startIndex, end: index }
}

/** 定位所有需要检查的模式区段：MATCH / OPTIONAL MATCH 子句 + pattern comprehension。 */
function collectPatternSpans(text) {
  const spans = []

  const matchClause = /\b(?:OPTIONAL\s+)?MATCH\b/gi
  let hit
  while ((hit = matchClause.exec(text)) !== null) {
    spans.push(readPatternSpan(text, hit.index + hit[0].length))
  }

  // pattern comprehension：`[` 后紧跟一个节点模式，一直到分隔用的 `|`。
  const comprehension = /\[\s*(?=\()/g
  while ((hit = comprehension.exec(text)) !== null) {
    spans.push(readPatternSpan(text, hit.index + hit[0].length, true))
  }

  return spans
}

/*
 * 节点模式：(变量? :标签(:标签)* {属性})。属性映射里不含嵌套花括号，
 * 全仓查询都满足，因此 [^{}]* 足够。
 */
const NODE_PATTERN =
  /\(\s*(?:[A-Za-z_]\w*)?\s*((?::\s*[A-Za-z_]\w*\s*)+)(\{[^{}]*\})?\s*\)/g

/** 判断属性映射里是否真的绑定了 workspace_id（值可以是 $workspace_id 或 xxx.workspace_id）。 */
function hasWorkspaceBinding(props) {
  if (!props) return false
  return /\bworkspace_id\s*:\s*(\$[A-Za-z_]\w*|[A-Za-z_]\w*\.workspace_id)/.test(props)
}

const files = readdirSync(queriesDir)
  .filter((name) => name.endsWith('.cypher'))
  .sort()

const violations = []
const skipped = []
let checkedFiles = 0
let checkedPatterns = 0

for (const name of files) {
  const filePath = path.join(queriesDir, name)
  const raw = readFileSync(filePath, 'utf8')
  const text = blankComments(raw)

  if (WRITE_KEYWORDS.test(text)) {
    skipped.push(name)
    continue
  }
  checkedFiles += 1

  for (const span of collectPatternSpans(text)) {
    const segment = text.slice(span.start, span.end)
    NODE_PATTERN.lastIndex = 0
    let node
    while ((node = NODE_PATTERN.exec(segment)) !== null) {
      const labels = node[1]
        .split(':')
        .map((label) => label.trim())
        .filter(Boolean)
      if (labels.length === 0) continue
      if (labels.every((label) => LABEL_ALLOWLIST.has(label))) continue

      checkedPatterns += 1
      if (hasWorkspaceBinding(node[2])) continue

      const absolute = span.start + node.index
      violations.push({
        file: name,
        line: lineOf(text, absolute),
        labels: labels.join(':'),
        snippet: node[0].replace(/\s+/g, ' ').trim(),
      })
    }
  }
}

if (skipped.length > 0) {
  console.log(`check-cypher-workspace: 跳过 ${skipped.length} 条写入查询：${skipped.join(', ')}`)
}

if (violations.length > 0) {
  console.error('\ncheck-cypher-workspace: 以下读查询的节点模式缺少 workspace_id 约束\n')
  for (const item of violations) {
    console.error(`  ${item.file}:${item.line}  :${item.labels}`)
    console.error(`      ${item.snippet}`)
  }
  console.error(
    `\n共 ${violations.length} 处。每一处都能让另一个工作区的节点顺着遍历返回给调用方，` +
      '请补上 {workspace_id: $workspace_id}。',
  )
  process.exit(1)
}

console.log(
  `check-cypher-workspace: OK —— ${checkedFiles} 条读查询、${checkedPatterns} 个带标签节点模式均已绑定 workspace_id。`,
)
