/*
 * 死 CSS 规则识别与删除，基于 PostCSS AST。
 *
 * 上一版用手写行扫描器，把「含 `{` 的那一行」当作规则起点，因此多行选择器列表
 * （`.a,\n.b {`）的前置分支被整体忽略：既会留下孤立的选择器行，也可能只按最后
 * 一个分支判定就整条误删。AST 不存在这个问题。
 *
 * 判定：
 *   - 类名「无引用」= 在 src 的 .ts/.tsx、tests、index.html、scripts 中都不字面
 *     出现，且不匹配任何 `前缀--${...}` 动态拼接前缀；
 *   - 选择器分支「永不匹配」= 其要求的类里至少有一个无引用；
 *   - 规则可整条删除 = 所有分支都永不匹配；
 *   - 部分分支存活 = 只删掉死分支，保留规则（脚本会逐条报告）。
 */
import postcss from 'postcss'
import { readFileSync, writeFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

// 始终以 frontend 根目录为基准，允许从任意位置调用
process.chdir(fileURLToPath(new URL('..', import.meta.url)))

const CLASS_RE = /\.([a-zA-Z][a-zA-Z0-9_-]{2,})/g

function walk(dir, filter, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry)
    if (statSync(p).isDirectory()) walk(p, filter, out)
    else if (filter(p)) out.push(p)
  }
  return out
}

const codeText = walk('src', (p) => /\.(tsx?|mts)$/.test(p))
  .map((p) => readFileSync(p, 'utf8'))
  .join('\n')

let extraText = ''
for (const dir of ['tests', 'scripts', 'mocks']) {
  try {
    extraText += walk(dir, () => true).map((p) => readFileSync(p, 'utf8')).join('\n')
  } catch {
    // 目录不存在时忽略
  }
}
try {
  extraText += readFileSync('index.html', 'utf8')
} catch {
  // 忽略
}

const dynamicPrefixes = new Set(
  [...codeText.matchAll(/([a-zA-Z][a-zA-Z0-9_-]*)--\$\{/g)].map((m) => m[1]),
)

function isDead(name) {
  if (codeText.includes(name) || extraText.includes(name)) return false
  for (const prefix of dynamicPrefixes) {
    if (name.startsWith(prefix + '--')) return false
  }
  return true
}

function classesIn(selector) {
  return [...selector.matchAll(CLASS_RE)].map((m) => m[1])
}

function branchIsDead(branch) {
  const names = classesIn(branch)
  return names.length > 0 && names.some(isDead)
}

const cssFiles = walk('src', (p) => p.endsWith('.css'))
const mode = process.argv[2]

/** 所有类名都存活的选择器分支：这些必须在删除前后完全一致。 */
function liveBranches() {
  const found = []
  for (const file of cssFiles) {
    const root = postcss.parse(readFileSync(file, 'utf8'), { from: file })
    root.walkRules((rule) => {
      for (const branch of rule.selectors) {
        const names = classesIn(branch)
        if (names.length > 0 && !names.some(isDead)) {
          found.push(`${file.replace(/\\/g, '/')} || ${branch.replace(/\s+/g, ' ')}`)
        }
      }
    })
  }
  return found.sort()
}

if (mode === 'inventory') {
  console.log(JSON.stringify(liveBranches()))
} else if (mode === 'report' || mode === 'delete') {
  let removedRules = 0
  let trimmedRules = 0
  const perFile = []
  for (const file of cssFiles) {
    const source = readFileSync(file, 'utf8')
    const root = postcss.parse(source, { from: file })
    let removed = 0
    let trimmed = 0
    root.walkRules((rule) => {
      const branches = rule.selectors
      const dead = branches.filter(branchIsDead)
      if (dead.length === 0) return
      if (dead.length === branches.length) {
        rule.remove()
        removed += 1
      } else {
        rule.selectors = branches.filter((b) => !branchIsDead(b))
        trimmed += 1
      }
    })
    if (removed || trimmed) {
      const out = root.toString().replace(/\n{3,}/g, '\n\n')
      if (mode === 'delete') writeFileSync(file, out, 'utf8')
      const savedLines = source.split('\n').length - out.split('\n').length
      perFile.push({ file: file.replace(/\\/g, '/'), removed, trimmed, savedLines })
      removedRules += removed
      trimmedRules += trimmed
    }
  }
  for (const r of perFile) {
    console.log(
      `  整条删除 ${String(r.removed).padStart(3)} 条 / 改写选择器 ${String(r.trimmed).padStart(2)} 条 / 净减 ${String(r.savedLines).padStart(4)} 行   ${r.file}`,
    )
  }
  console.log(`\n${mode === 'delete' ? '已删除' : '将删除'}：规则 ${removedRules} 条，改写选择器 ${trimmedRules} 条`)
}
