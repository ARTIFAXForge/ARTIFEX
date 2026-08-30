/*
 * 图谱模块死 CSS 审计：只盯 features/graphs 下的 GraphsPage.css 与 GraphExplorer.css。
 *
 * 仓库里已有的 scripts/find-dead-css.mjs 依赖 postcss，而本机 node_modules 里没有装，
 * 跑不起来。这份脚本是纯 Node（零依赖）实现，用花括号深度扫描代替 AST：
 *   - 逐字符走 CSS，跳过注释与字符串，按大括号深度切出「选择器 -> 声明块」；
 *   - at-rule（@media/@supports/@layer 等）只作为上下文前缀记录，不当规则；
 *   - 每条规则拆成逗号分隔的分支，分支里出现的类名全部提取出来。
 *
 * 判定：
 *   - 类名「有引用」= 在参考代码（src 下 .ts/.tsx + index.html + tests/）中字面出现；
 *   - 类名「疑似动态」= 命中代码里 `前缀${...}` 拼接出来的前缀（如 `is-axis-${i}`、
 *     `graph-canvas__node--${kind}`），这类不能按死规则处理，单独列出交人工判断；
 *   - 分支「永不匹配」= 分支里至少有一个类名既无引用又不疑似动态；
 *   - 规则「可整条删除」= 所有分支都永不匹配。
 *
 * 用法：
 *   node scripts/find-dead-graph-css.mjs            # 人类可读报告（默认两份图谱 CSS）
 *   node scripts/find-dead-graph-css.mjs --all      # 扫 src 下全部 .css
 *   node scripts/find-dead-graph-css.mjs a.css b.css  # 指定文件
 *   node scripts/find-dead-graph-css.mjs --json     # 机器可读
 *   node scripts/find-dead-graph-css.mjs --summary  # 只要统计数字（用于删除前后对比）
 *   node scripts/find-dead-graph-css.mjs --apply    # 按上述判定实际删除
 *
 * 默认只报告不改文件。--apply 会自检：改完花括号必须仍然配对，且「所有类名都存活的
 * 选择器分支」集合必须与改前逐字节一致，否则报错退出、不算通过。
 */
import { readFileSync, writeFileSync, readdirSync, statSync, existsSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// 始终以 frontend 根目录为基准，允许从任意位置调用
const ROOT = fileURLToPath(new URL('..', import.meta.url))
process.chdir(ROOT)

/** 默认目标；GraphCanvas.css 归属渲染内核，后续阶段单独处理，这里不碰。 */
const DEFAULT_TARGETS = [
  'src/features/graphs/GraphsPage.css',
  'src/features/graphs/GraphExplorer.css',
]

/*
 * 命令行上给出的 .css 路径覆盖默认目标；`--all` 扫 src 下全部 .css。
 * 这两个开关是为了顶掉 scripts/find-dead-css.mjs——那份基于 postcss，而 postcss
 * 从来不在 package.json 里，`npm ci` 之后照样跑不起来。本脚本零依赖。
 */
const argvTargets = process.argv.slice(2).filter((arg) => arg.endsWith('.css'))
const TARGETS = process.argv.includes('--all')
  ? walk('src', (p) => p.endsWith('.css')).sort()
  : argvTargets.length > 0
    ? argvTargets
    : DEFAULT_TARGETS

const CLASS_RE = /\.(-?[a-zA-Z_][a-zA-Z0-9_-]*)/g

function walk(dir, filter, out = []) {
  if (!existsSync(dir)) return out
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry)
    if (statSync(p).isDirectory()) {
      if (entry === 'node_modules') continue
      walk(p, filter, out)
    } else if (filter(p)) {
      out.push(p)
    }
  }
  return out
}

// ---------------------------------------------------------------- 参考代码集
// 比对范围刻意放宽到整个 src（而非只有 features/graphs），宁可漏删也不误删：
// 这两个样式表理论上可能被别处的组件引用。
const codeFiles = walk('src', (p) => /\.(tsx?|mts|mjs)$/.test(p))
const testFiles = walk('tests', () => true)
// mocks/ 与 scripts/ 也可能出现类名（预览用的 HTML 片段、审计脚本的白名单）。
// 它们不在 src 下，漏掉就会把那里引用的类名判成死类。
const auxFiles = [...walk('mocks', () => true), ...walk('scripts', () => true)]
const codeText = [...codeFiles, ...testFiles, ...auxFiles]
  .map((p) => readFileSync(p, 'utf8'))
  .concat(existsSync('index.html') ? [readFileSync('index.html', 'utf8')] : [])
  .join('\n')

// features/graphs 自身的引用，用来区分「本模块在用」和「别处在用」
const graphsText = codeFiles
  .filter((p) => p.replace(/\\/g, '/').includes('src/features/graphs/'))
  .map((p) => readFileSync(p, 'utf8'))
  .join('\n')

/**
 * 动态拼接前缀：`is-axis-${i}` / `graph-canvas__node--${kind}` / `graph-explorer__legend-swatch--${n}`。
 *
 * 报告里只列「至少两个字母数字段」的前缀：单段前缀（`graph-`）太宽，列出来会把
 * .graph-record-summary 之类完全无关的类名一起说成疑似动态，掩盖真正的死规则。
 *
 * 但**判定能不能删**必须用宽的那份。全仓扫描时这不是学术问题：
 * DashboardPanoramaPage 有 `className={`is-${item.severity}`}`，只认双段前缀就会把
 * `.insight-board__attention li.is-critical` 判成死规则删掉。宁可漏删也不误删。
 */
const DYNAMIC_PREFIX_RE = /^[a-zA-Z][a-zA-Z0-9]*(?:[-_]+[a-zA-Z0-9]+)+[-_]+$/
const GUARD_PREFIX_RE = /^[a-zA-Z][a-zA-Z0-9]*(?:[-_]+[a-zA-Z0-9]+)*[-_]+$/

/** 模板串 `前缀${...}` 与字符串拼接 `'前缀' + x` 两种写法都要认。 */
const rawPrefixes = [
  ...new Set([
    ...[...codeText.matchAll(/([a-zA-Z][a-zA-Z0-9_-]*[-_])\$\{/g)].map((m) => m[1]),
    ...[...codeText.matchAll(/['"`]([a-zA-Z][a-zA-Z0-9_-]*[-_])['"`]\s*\+/g)].map((m) => m[1]),
  ]),
]

const dynamicPrefixes = rawPrefixes.filter((p) => DYNAMIC_PREFIX_RE.test(p)).sort()
const guardPrefixes = rawPrefixes.filter((p) => GUARD_PREFIX_RE.test(p)).sort()

function isReferenced(name) {
  return codeText.includes(name)
}

function dynamicPrefixFor(name) {
  // 前缀必须真的短于类名，否则等价于字面命中
  return guardPrefixes.find((p) => name.length > p.length && name.startsWith(p)) ?? null
}

// -------------------------------------------------------------------- CSS 扫描
/**
 * 把一个 CSS 文件切成规则列表。返回 { line, selector, branches, atContext }。
 * 逐字符扫描，跳过 /* *\/ 注释与引号内文本，靠 { } 深度判断块边界。
 */
function parseRules(source, file) {
  const rules = []
  const atStack = []
  let buf = ''
  let line = 1
  // 选择器正文（第一个非空白字符）在原文里的偏移与行号。注释会被跳过且不计入 buf，
  // 所以不能用 buf 的长度反推偏移，必须在真正写入非空白字符时记录。
  let contentStart = -1
  let contentLine = 1
  let i = 0

  const flushStart = () => {
    buf = ''
    contentStart = -1
  }

  const noteContent = () => {
    if (contentStart === -1) {
      contentStart = i
      contentLine = line
    }
  }

  while (i < source.length) {
    const ch = source[i]

    if (ch === '\n') line += 1

    // 注释
    if (ch === '/' && source[i + 1] === '*') {
      const end = source.indexOf('*/', i + 2)
      const stop = end === -1 ? source.length : end + 2
      for (let k = i; k < stop; k += 1) if (source[k] === '\n') line += 1
      i = stop
      continue
    }

    // 字符串
    if (ch === '"' || ch === "'") {
      const quote = ch
      noteContent()
      buf += ch
      i += 1
      while (i < source.length) {
        if (source[i] === '\\') {
          buf += source.slice(i, i + 2)
          i += 2
          continue
        }
        buf += source[i]
        if (source[i] === '\n') line += 1
        if (source[i] === quote) {
          i += 1
          break
        }
        i += 1
      }
      continue
    }

    if (ch === '{') {
      const prelude = buf.trim()
      if (prelude.startsWith('@')) {
        atStack.push({ at: prelude.replace(/\s+/g, ' ') })
      } else if (prelude) {
        // 选择器在原文里的起止偏移，供 --apply 精确切片
        const preludeStart = contentStart
        const rule = {
          file,
          line: contentLine,
          selector: prelude.replace(/\s+/g, ' '),
          branches: splitSelector(prelude),
          atContext: atStack.map((f) => f.at).filter(Boolean),
          preludeStart,
          preludeEnd: i, // 指向 '{'
          preludeRaw: source.slice(preludeStart, i),
          start: preludeStart,
          end: -1,
        }
        rules.push(rule)
        atStack.push({ at: null, rule }) // 普通规则的块，块内不再产生规则
      } else {
        atStack.push({ at: null })
      }
      i += 1
      flushStart()
      continue
    }

    if (ch === '}') {
      const frame = atStack.pop()
      if (frame?.rule) frame.rule.end = i + 1
      i += 1
      flushStart()
      continue
    }

    if (ch === ';' && atStack[atStack.length - 1]?.at) {
      // at-rule 上下文里的裸声明（如 @import）——丢弃
      i += 1
      flushStart()
      continue
    }

    if (!/\s/.test(ch)) noteContent()
    buf += ch
    i += 1
  }

  return rules
}



/** 按顶层逗号拆分选择器，括号（:is()/:has()/:not()）内的逗号不拆。 */
function splitSelector(selector) {
  const out = []
  let depth = 0
  let cur = ''
  for (const ch of selector) {
    if (ch === '(' || ch === '[') depth += 1
    else if (ch === ')' || ch === ']') depth -= 1
    if (ch === ',' && depth === 0) {
      out.push(cur.trim())
      cur = ''
      continue
    }
    cur += ch
  }
  if (cur.trim()) out.push(cur.trim())
  return out.filter(Boolean).map((s) => s.replace(/\s+/g, ' '))
}

function classesIn(branch) {
  return [...new Set([...branch.matchAll(CLASS_RE)].map((m) => m[1]))]
}

/**
 * 这两个样式表是 CRLF。扫描与偏移一律按 LF 归一化处理，回写时再还原原本的行尾，
 * 否则改写过的那几行会变成 LF、整个文件混行尾。
 */
function readCss(file) {
  const raw = readFileSync(file, 'utf8')
  return { text: raw.replace(/\r\n/g, '\n'), eol: raw.includes('\r\n') ? '\r\n' : '\n' }
}

// -------------------------------------------------------------------- 分析
const dead = []
const partial = [] // 选择器列表里只有部分分支死掉：不能整条删，只能删分支
const dynamicSuspects = new Map() // 类名 -> { prefix, hits: [{file, line, selector}] }
const allClasses = new Set()
let totalRules = 0

for (const file of TARGETS) {
  if (!existsSync(file)) {
    console.error(`跳过（不存在）：${file}`)
    continue
  }
  const rules = parseRules(readCss(file).text, file)
  totalRules += rules.length

  for (const rule of rules) {
    let allBranchesDead = rule.branches.length > 0
    const reasons = new Set()
    const deadBranches = []

    for (const branch of rule.branches) {
      const names = classesIn(branch)
      names.forEach((n) => allClasses.add(n))
      const missing = names.filter((n) => !isReferenced(n))
      const trulyDead = missing.filter((n) => !dynamicPrefixFor(n))
      const suspects = missing.filter((n) => dynamicPrefixFor(n))

      for (const n of suspects) {
        if (!dynamicSuspects.has(n)) {
          dynamicSuspects.set(n, { prefix: dynamicPrefixFor(n), hits: [] })
        }
        dynamicSuspects.get(n).hits.push({ file: rule.file, line: rule.line, selector: branch })
      }

      if (names.length === 0 || trulyDead.length === 0) {
        allBranchesDead = false
      } else {
        trulyDead.forEach((n) => reasons.add(n))
        deadBranches.push(branch)
      }
    }

    if (!allBranchesDead && deadBranches.length > 0) {
      partial.push({
        rule,
        file: rule.file,
        line: rule.line,
        selector: rule.selector,
        atContext: rule.atContext.filter(Boolean),
        deadBranches,
        liveBranches: rule.branches.filter((b) => !deadBranches.includes(b)),
      })
    }

    if (allBranchesDead) {
      dead.push({
        rule,
        file: rule.file,
        line: rule.line,
        selector: rule.selector,
        atContext: rule.atContext.filter(Boolean),
        missing: [...reasons].sort(),
        // 只在 features/graphs 之外被引用的情况，另行提示（当前恒为空，保留字段便于排查）
        usedOutsideGraphs: [...reasons].filter((n) => !graphsText.includes(n) && isReferenced(n)),
      })
    }
  }
}

// -------------------------------------------------------------------- 应用删除
/**
 * --apply：按上面的判定实际改写文件。
 *   - 整条死规则连同紧贴在它上面的说明注释一起删；
 *   - 部分死分支只重写选择器列表，声明块原样保留；
 *   - 选择器列表内部夹着注释的（罕见，但本文件里确实有）不自动改写，留给人工。
 * 改完自检：花括号必须仍然配对，且「所有分支都存活的规则」集合必须与改前完全一致。
 */
function liveBranchInventory(files) {
  const found = []
  for (const file of files) {
    for (const rule of parseRules(readCss(file).text, file)) {
      for (const branch of rule.branches) {
        const names = classesIn(branch)
        const isLive =
          names.length === 0 || !names.some((n) => !isReferenced(n) && !dynamicPrefixFor(n))
        if (isLive) found.push(`${file.replace(/\\/g, '/')} || ${branch}`)
      }
    }
  }
  return found.sort()
}

/**
 * 删干净之后的收尾：删空后的缩进残留、连续空行、以及整块被掏空的 @media/@supports。
 * 掏空的 at-rule 必须循环删，因为删掉内层可能又让外层变空。
 */
function tidy(text) {
  let out = text.replace(/^[ \t]+$/gm, '')
  for (let pass = 0; pass < 10; pass += 1) {
    const next = out.replace(/@[a-zA-Z-]+[^{}]*\{\s*\}[ \t]*\n?/g, '')
    if (next === out) break
    out = next
  }
  return out
    .replace(/\{\n\s*\n/g, '{\n') // 块首空行
    .replace(/\n\s*\n(\s*\})/g, '\n$1') // 块尾空行
    .replace(/\n{3,}/g, '\n\n')
}

/** 紧贴规则上方、之间没有空行的注释块，视为这条规则的说明，一并删除。 */
function commentStartFor(source, ruleStart) {
  const before = source.slice(0, ruleStart)
  const closeAt = before.lastIndexOf('*/')
  if (closeAt === -1) return ruleStart
  const gap = source.slice(closeAt + 2, ruleStart)
  if (!/^\s*$/.test(gap) || (gap.match(/\n/g) ?? []).length > 1) return ruleStart
  const openAt = before.lastIndexOf('/*', closeAt)
  if (openAt === -1) return ruleStart
  // 注释必须独占若干行（前面只有空白），否则可能是选择器行尾注释
  const lineHead = source.slice(source.lastIndexOf('\n', openAt) + 1, openAt)
  return /^\s*$/.test(lineHead) ? source.lastIndexOf('\n', openAt) + 1 : ruleStart
}

if (process.argv.includes('--apply')) {
  const present = TARGETS.filter((f) => existsSync(f))
  const inventoryBefore = liveBranchInventory(present)
  const manual = []
  let removed = 0
  let trimmed = 0
  let linesSaved = 0

  for (const file of present) {
    const { text: source, eol } = readCss(file)
    const edits = []

    for (const d of dead.filter((x) => x.file === file)) {
      let start = commentStartFor(source, d.rule.start)
      // 规则起点是第一个非空白字符，行首缩进要一并吃掉，否则会留下半行空白
      while (start > 0 && (source[start - 1] === ' ' || source[start - 1] === '\t')) start -= 1
      let end = d.rule.end
      while (end < source.length && (source[end] === ' ' || source[end] === '\t')) end += 1
      if (source[end] === '\n') end += 1
      edits.push({ start, end, text: '' })
      removed += 1
    }

    for (const p of partial.filter((x) => x.file === file)) {
      if (p.rule.preludeRaw.includes('/*')) {
        manual.push(`${file}:${p.line}: ${p.selector}（选择器列表内夹注释，未自动改写）`)
        continue
      }
      const indent = /(^|\n)([ \t]*)$/.exec(source.slice(0, p.rule.preludeStart))?.[2] ?? ''
      edits.push({
        start: p.rule.preludeStart,
        end: p.rule.preludeEnd,
        text: p.liveBranches.join(`,\n${indent}`) + ' ',
      })
      trimmed += 1
    }

    edits.sort((a, b) => b.start - a.start)
    let out = source
    for (const e of edits) out = out.slice(0, e.start) + e.text + out.slice(e.end)
    out = tidy(out)

    linesSaved += source.split('\n').length - out.split('\n').length
    writeFileSync(file, eol === '\n' ? out : out.replace(/\n/g, '\r\n'), 'utf8')
  }

  // 自检
  const balance = (s) => (s.match(/\{/g) ?? []).length - (s.match(/\}/g) ?? []).length
  for (const file of present) {
    const b = balance(readCss(file).text)
    if (b !== 0) {
      console.error(`自检失败：${file} 花括号不配对（差 ${b}）`)
      process.exit(1)
    }
  }
  const inventoryAfter = liveBranchInventory(present)
  const lost = inventoryBefore.filter((x) => !inventoryAfter.includes(x))
  const gained = inventoryAfter.filter((x) => !inventoryBefore.includes(x))
  if (lost.length || gained.length) {
    console.error('自检失败：存活选择器分支集合发生变化')
    lost.forEach((x) => console.error(`  少了 ${x}`))
    gained.forEach((x) => console.error(`  多了 ${x}`))
    process.exit(1)
  }

  console.log(`已删除整条规则 ${removed} 条 / 改写选择器 ${trimmed} 条 / 净减 ${linesSaved} 行`)
  console.log('自检通过：花括号配对，存活选择器分支集合未变。')
  if (manual.length) {
    console.log('\n需人工处理：')
    manual.forEach((m) => console.log(`  ${m}`))
  }
  process.exit(0)
}

// -------------------------------------------------------------------- 输出
const deadClassNames = [...new Set(dead.flatMap((d) => d.missing))].sort()
const summary = {
  targets: TARGETS,
  totalRules,
  totalClasses: allClasses.size,
  deadRules: dead.length,
  partialRules: partial.length,
  deadClassNames: deadClassNames.length,
  dynamicSuspects: dynamicSuspects.size,
}

if (process.argv.includes('--json')) {
  console.log(
    JSON.stringify(
      {
        summary,
        dead,
        partial,
        dynamicSuspects: [...dynamicSuspects].map(([name, v]) => ({ name, ...v })),
        dynamicPrefixes,
      },
      (key, value) => (key === 'rule' ? undefined : value),
      2,
    ),
  )
} else if (process.argv.includes('--summary')) {
  console.log(
    [
      `规则总数      ${summary.totalRules}`,
      `类名总数      ${summary.totalClasses}`,
      `无引用规则    ${summary.deadRules}`,
      `含死分支规则  ${summary.partialRules}`,
      `无引用类名    ${summary.deadClassNames}`,
      `疑似动态类名  ${summary.dynamicSuspects}`,
    ].join('\n'),
  )
} else {
  console.log('== 无引用规则（file:line:selector）==\n')
  for (const d of dead) {
    const ctx = d.atContext.length ? `  [${d.atContext.join(' > ')}]` : ''
    console.log(`${relative(ROOT, d.file).replace(/\\/g, '/')}:${d.line}: ${d.selector}${ctx}`)
    console.log(`    未被引用的类：${d.missing.join(', ')}`)
  }
  console.log('\n== 只有部分分支无引用的规则（不能整条删，只能删分支）==\n')
  if (partial.length === 0) {
    console.log('  （无）')
  } else {
    for (const p of partial) {
      const ctx = p.atContext.length ? `  [${p.atContext.join(' > ')}]` : ''
      console.log(`${relative(ROOT, p.file).replace(/\\/g, '/')}:${p.line}:${ctx}`)
      for (const b of p.deadBranches) console.log(`    - 删 ${b}`)
      for (const b of p.liveBranches) console.log(`      留 ${b}`)
    }
  }
  console.log(`\n== 疑似动态拼接类名（需人工判断，脚本不判死）==\n`)
  if (dynamicSuspects.size === 0) {
    console.log('  （无）')
  } else {
    for (const [name, v] of [...dynamicSuspects].sort()) {
      console.log(`  .${name}  <- 命中前缀 \`${v.prefix}\${...}\`（${v.hits.length} 处）`)
      for (const h of v.hits) {
        console.log(`      ${relative(ROOT, h.file).replace(/\\/g, '/')}:${h.line}: ${h.selector}`)
      }
    }
  }
  console.log('\n== 统计 ==')
  console.log(`  规则总数 ${summary.totalRules} / 类名总数 ${summary.totalClasses}`)
  console.log(
    `  无引用规则 ${summary.deadRules} / 含死分支规则 ${summary.partialRules} / 无引用类名 ${summary.deadClassNames}`,
  )
  console.log(`  疑似动态类名 ${summary.dynamicSuspects}`)
  console.log(`  代码里识别到的动态前缀：${dynamicPrefixes.join(', ') || '（无）'}`)
}
