import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  axisColor,
  createGraphPaletteSource,
  defaultGraphPalette,
  graphAxisTokenCount,
  graphPaletteTokenNames,
  graphTokenNames,
  normalizeTokenValue,
  resolveGraphPalette,
} from './palette.ts'

test('令牌清单覆盖全部 --graph-* 令牌，含八条着色轴和关系线', () => {
  assert.equal(graphTokenNames.length, 29)
  assert.equal(
    graphTokenNames.every((name) => name.startsWith('--graph-')),
    true,
  )
  for (let index = 1; index <= graphAxisTokenCount; index += 1) {
    assert.ok(graphTokenNames.includes(`--graph-axis-${index}`))
  }
  // 连线与字体借用的中性令牌也必须在帧外读取。
  assert.ok(graphPaletteTokenNames.includes('--artifex-font-sans'))
  assert.ok(graphPaletteTokenNames.includes('--accent'))
  assert.ok(graphPaletteTokenNames.includes('--accent-active'))
  assert.ok(graphPaletteTokenNames.length > graphTokenNames.length)
})

test('令牌归一化把空串与非字符串一并落回兜底值', () => {
  assert.equal(normalizeTokenValue('  #123456 ', '#000'), '#123456')
  assert.equal(normalizeTokenValue('', '#000'), '#000')
  assert.equal(normalizeTokenValue('   ', '#000'), '#000')
  assert.equal(normalizeTokenValue(null, '#000'), '#000')
  assert.equal(normalizeTokenValue(undefined, '#000'), '#000')
})

test('调色板解析是纯函数：读取器被每个令牌恰好问一次', () => {
  const asked: string[] = []
  const values = new Map<string, string>([
    ['--graph-skill', '#0a0a0a'],
    ['--graph-axis-3', '#030303'],
    ['--graph-surface-canvas', '#f0f0f0'],
    ['--graph-edge', '#707070'],
    ['--graph-edge-muted', '#a0a0a0'],
  ])

  const palette = resolveGraphPalette((name) => {
    asked.push(name)
    return values.get(name) ?? ''
  })

  assert.equal(palette.nodeByKind.Skill, '#0a0a0a')
  assert.equal(palette.axis[2], '#030303')
  assert.equal(palette.surfaceCanvas, '#f0f0f0')
  assert.equal(palette.edge, '#707070')
  assert.equal(palette.edgeMuted, '#a0a0a0')
  // 未定义的令牌落回兜底而不是空串，否则 fillStyle 会被静默忽略。
  assert.notEqual(palette.nodeByKind.Job, '')
  assert.equal(palette.axis.length, graphAxisTokenCount)

  // 读取次数有限且与令牌数同阶：绝不能出现「每个节点问一次」。
  assert.ok(asked.length <= graphPaletteTokenNames.length + 2)
})

test('无 DOM 环境下的默认调色板仍然完整可用', () => {
  const palette = defaultGraphPalette()
  assert.equal(palette.axis.length, graphAxisTokenCount)
  for (const color of palette.axis) assert.ok(color.length > 0)
  for (const kind of Object.keys(palette.nodeByKind)) {
    assert.ok(palette.nodeByKind[kind as keyof typeof palette.nodeByKind].length > 0)
  }
})

test('轴取色对越界与零序号退回按类型着色', () => {
  const palette = defaultGraphPalette()
  assert.equal(axisColor(palette, 1, '#fallback'), palette.axis[0])
  assert.equal(axisColor(palette, graphAxisTokenCount, '#fallback'), palette.axis[graphAxisTokenCount - 1])
  // 序号超过 8 时循环复用，与 graphAxisTokenIndex 的取模口径一致。
  assert.equal(axisColor(palette, graphAxisTokenCount + 1, '#fallback'), palette.axis[0])
  assert.equal(axisColor(palette, 0, '#fallback'), '#fallback')
  assert.equal(axisColor(palette, -3, '#fallback'), '#fallback')
})

test('调色板只在订阅期间连接外部监听器，并成对释放', () => {
  const matchMediaDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'matchMedia')
  const observerDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'MutationObserver')
  let mediaListener: () => void = () => {}
  let mediaAdds = 0
  let mediaRemoves = 0
  let observerStarts = 0
  let observerStops = 0

  Object.defineProperty(globalThis, 'matchMedia', {
    configurable: true,
    value: () => ({
      addEventListener: (_type: string, listener: () => void) => {
        mediaAdds += 1
        mediaListener = listener
      },
      removeEventListener: () => {
        mediaRemoves += 1
        mediaListener = () => {}
      },
    }),
  })
  Object.defineProperty(globalThis, 'MutationObserver', {
    configurable: true,
    value: class {
      observe() { observerStarts += 1 }
      disconnect() { observerStops += 1 }
    },
  })

  try {
    const source = createGraphPaletteSource({} as Element)
    assert.equal(mediaAdds, 0, 'construction must stay render-phase side-effect free')
    assert.equal(observerStarts, 0)

    let notifications = 0
    const unsubscribe = source.subscribe(() => { notifications += 1 })
    assert.equal(mediaAdds, 1)
    assert.equal(observerStarts, 1)
    mediaListener()
    assert.equal(notifications, 1)

    unsubscribe()
    unsubscribe()
    assert.equal(mediaRemoves, 1)
    assert.equal(observerStops, 1)
    source.dispose()
    assert.equal(mediaRemoves, 1)
    assert.equal(observerStops, 1)
  } finally {
    if (matchMediaDescriptor) {
      Object.defineProperty(globalThis, 'matchMedia', matchMediaDescriptor)
    } else {
      Reflect.deleteProperty(globalThis, 'matchMedia')
    }
    if (observerDescriptor) {
      Object.defineProperty(globalThis, 'MutationObserver', observerDescriptor)
    } else {
      Reflect.deleteProperty(globalThis, 'MutationObserver')
    }
  }
})
