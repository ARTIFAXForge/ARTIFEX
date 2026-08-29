import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import {
  contrastRatio,
  nonTextContrastFloor,
  parseHexColor,
  relativeLuminance,
} from './contrast.ts'

test('十六进制解析覆盖缩写与非法输入', () => {
  assert.deepEqual(parseHexColor('#fff'), { r: 255, g: 255, b: 255 })
  assert.deepEqual(parseHexColor(' #315F9D '), { r: 49, g: 95, b: 157 })
  assert.equal(parseHexColor('rgb(0 0 0)'), null)
  assert.equal(parseHexColor('var(--n-50)'), null)
  assert.equal(parseHexColor('#12345'), null)
})

test('相对亮度与对比度符合 WCAG 定义', () => {
  assert.equal(relativeLuminance({ r: 0, g: 0, b: 0 }), 0)
  assert.equal(relativeLuminance({ r: 255, g: 255, b: 255 }), 1)
  assert.equal(contrastRatio('#000000', '#ffffff'), 21)
  assert.equal(contrastRatio('#ffffff', '#000000'), 21)
  assert.equal(contrastRatio('#abcdef', 'rgb(0 0 0)'), null)
})

type TokenBlocks = Map<string, string[]>

/**
 * 按声明顺序取出每个令牌的全部取值。tokens.css 里每个主题块都完整重声明一遍
 * 图谱令牌，所以同一索引位置的取值属于同一个主题（0 亮色、1 媒体查询暗色、
 * 2 显式 data-theme 暗色）。
 */
function readTokenBlocks(names: readonly string[]): TokenBlocks {
  const css = readFileSync(
    new URL('../../../styles/tokens.css', import.meta.url),
    'utf8',
  )
  const blocks: TokenBlocks = new Map()
  for (const name of names) {
    const pattern = new RegExp(`${name}\\s*:\\s*([^;]+);`, 'g')
    blocks.set(name, [...css.matchAll(pattern)].map((match) => (
      (match[1] ?? '').trim()
    )))
  }
  return blocks
}

function resolve(value: string, index: number): string {
  const reference = /^var\(\s*(--[\w-]+)\s*\)$/.exec(value)
  if (reference === null) return value
  const name = reference[1] ?? ''
  const values = readTokenBlocks([name]).get(name) ?? []
  return values[index] ?? values[0] ?? value
}

test('键盘焦点环在亮/暗主题下对画布底色的对比度都不低于 3:1', () => {
  const blocks = readTokenBlocks(['--graph-highlight', '--graph-surface-canvas'])
  const highlights = blocks.get('--graph-highlight') ?? []
  const canvases = blocks.get('--graph-surface-canvas') ?? []

  assert.ok(highlights.length >= 2, '至少要有亮色与暗色两套焦点色')
  assert.equal(
    highlights.length,
    canvases.length,
    '每个主题块都必须同时重声明焦点色与画布底色',
  )

  for (let index = 0; index < highlights.length; index += 1) {
    const highlight = resolve(highlights[index] ?? '', index)
    const canvas = resolve(canvases[index] ?? '', index)
    const ratio = contrastRatio(highlight, canvas)
    assert.ok(
      ratio !== null,
      `第 ${index + 1} 个主题块的焦点色或底色不是十六进制：${highlight} / ${canvas}`,
    )
    assert.ok(
      ratio >= nonTextContrastFloor,
      `第 ${index + 1} 个主题块焦点环对比度只有 ${ratio.toFixed(2)}:1`,
    )
  }
})
