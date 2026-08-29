#!/usr/bin/env node
/*
 * 图谱令牌暗色覆盖门禁。
 *
 * 背景：--graph-* 族是画布的可视化语言，画布底色在暗色下是 #202020。凡是只在
 * 亮色 :root 里定义、没在暗色里重新定义的令牌，都会把亮色值直接铺到暗色画布
 * 上，对比度失守。--graph-axis-1..8 就是这么漏掉的。
 *
 * 断言：:root（亮色）里每一个 --graph-* 令牌，在
 *   1) @media (prefers-color-scheme: dark) 内的 :root:not([data-theme='light'])
 *   2) 顶层 :root[data-theme='dark']
 * 两处都有对应定义。缺一即失败。
 *
 * 纯 Node，无依赖。用法（cwd=frontend）：node scripts/check-graph-tokens.mjs
 */
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const tokensPath = path.resolve(scriptDir, '..', 'src', 'styles', 'tokens.css')

/** 去掉 /* *\/ 注释，避免注释里的令牌名被当成真实定义。 */
function stripComments(css) {
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

/** 选择器归一化：压缩空白、统一引号，便于精确比对。 */
function normalizeSelector(selector) {
  return selector.replace(/\s+/g, ' ').replace(/"/g, "'").trim()
}

/**
 * 极简的花括号扫描器。只需要区分三类上下文，不做完整 CSS 解析：
 * 返回 [{ selector, media, body }]，media 是最近一层 @media 的前奏（无则 null）。
 */
function collectRuleBlocks(css) {
  const blocks = []
  const stack = []
  let cursor = 0

  for (let index = 0; index < css.length; index += 1) {
    const char = css[index]
    if (char === '{') {
      const prelude = normalizeSelector(css.slice(cursor, index))
      stack.push({ prelude, bodyStart: index + 1 })
      cursor = index + 1
      continue
    }
    if (char === '}') {
      const frame = stack.pop()
      if (!frame) continue
      if (!frame.prelude.startsWith('@')) {
        const parent = stack[stack.length - 1]
        blocks.push({
          selector: frame.prelude,
          media: parent && parent.prelude.startsWith('@media') ? parent.prelude : null,
          body: css.slice(frame.bodyStart, index),
        })
      }
      cursor = index + 1
    }
  }
  return blocks
}

/** 抽出一段声明体里所有 --graph-* 自定义属性名。 */
function graphTokensIn(body) {
  const names = new Set()
  const pattern = /(--graph-[a-z0-9-]+)\s*:/gi
  let match
  while ((match = pattern.exec(body)) !== null) {
    names.add(match[1])
  }
  return names
}

const DARK_MEDIA = '@media (prefers-color-scheme: dark)'
const DARK_MEDIA_SELECTOR = ":root:not([data-theme='light'])"
const DARK_ATTR_SELECTOR = ":root[data-theme='dark']"

const css = stripComments(readFileSync(tokensPath, 'utf8'))
const blocks = collectRuleBlocks(css)

const lightTokens = new Set()
const darkMediaTokens = new Set()
const darkAttrTokens = new Set()

for (const block of blocks) {
  const tokens = graphTokensIn(block.body)
  if (tokens.size === 0) continue

  if (block.media === null && block.selector === ':root') {
    for (const name of tokens) lightTokens.add(name)
    continue
  }
  if (block.media === DARK_MEDIA && block.selector === DARK_MEDIA_SELECTOR) {
    for (const name of tokens) darkMediaTokens.add(name)
    continue
  }
  if (block.media === null && block.selector === DARK_ATTR_SELECTOR) {
    for (const name of tokens) darkAttrTokens.add(name)
  }
}

if (lightTokens.size === 0) {
  console.error(
    `check-graph-tokens: 在 ${tokensPath} 的 :root 里没找到任何 --graph-* 令牌，` +
      '门禁自身可能已经和文件结构脱节，请检查解析逻辑。',
  )
  process.exit(1)
}

const missing = []
for (const name of [...lightTokens].sort()) {
  const gaps = []
  if (!darkMediaTokens.has(name)) gaps.push(`${DARK_MEDIA} > ${DARK_MEDIA_SELECTOR}`)
  if (!darkAttrTokens.has(name)) gaps.push(DARK_ATTR_SELECTOR)
  if (gaps.length > 0) missing.push({ name, gaps })
}

if (missing.length > 0) {
  console.error('check-graph-tokens: 以下 --graph-* 令牌缺少暗色覆盖\n')
  for (const { name, gaps } of missing) {
    console.error(`  ${name}`)
    for (const gap of gaps) console.error(`      缺: ${gap}`)
  }
  console.error(
    `\n共 ${missing.length} 个令牌失守。` +
      '亮色值会直接铺到暗色画布（--graph-surface-canvas: #202020）上，对比度不足。',
  )
  process.exit(1)
}

console.log(
  `check-graph-tokens: OK —— ${lightTokens.size} 个 --graph-* 令牌在两处暗色作用域中均有定义。`,
)
