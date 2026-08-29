import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  createLabelGrid,
  defaultLabelHeight,
  estimateLabelWidth,
  labelBoxAt,
  layoutLabels,
  type LabelCandidate,
} from './labelLayout.ts'

function candidate(
  id: string,
  x: number,
  y: number,
  overrides: Partial<LabelCandidate> = {},
): LabelCandidate {
  const text = overrides.text ?? `标签${id}`
  return {
    id,
    x,
    y,
    text,
    width: overrides.width ?? estimateLabelWidth(text),
    height: overrides.height ?? defaultLabelHeight,
    priority: overrides.priority ?? 0,
    force: overrides.force ?? false,
  }
}

test('CJK 与拉丁字符的宽度估算区分开来', () => {
  assert.ok(estimateLabelWidth('数据工程') > estimateLabelWidth('data'))
  assert.equal(estimateLabelWidth(''), 0)
  assert.ok(estimateLabelWidth('数据', 22) > estimateLabelWidth('数据', 11))
})

test('互不重叠的标签全部放置', () => {
  const candidates = Array.from({ length: 20 }, (_, index) => (
    candidate(`n${index}`, 20, 40 + index * 60)
  ))
  const result = layoutLabels(candidates, { width: 800, height: 1400 })

  assert.equal(result.placed.length, 20)
  assert.equal(result.droppedCount, 0)
})

test('堆叠在一起的标签只留下一个，其余计入 dropped', () => {
  const candidates = Array.from({ length: 20 }, (_, index) => (
    candidate(`n${index}`, 100, 200 + index)
  ))
  const result = layoutLabels(candidates, { width: 800, height: 600 })

  assert.equal(result.placed.length, 1)
  assert.equal(result.droppedCount, 19)
  assert.equal(result.placed.length + result.droppedCount, candidates.length)
})

test('高优先级先占位，低优先级被挤掉', () => {
  const result = layoutLabels([
    candidate('low', 100, 200, { priority: 1 }),
    candidate('high', 104, 203, { priority: 99 }),
  ], { width: 800, height: 600 })

  assert.deepEqual(result.placed.map((label) => label.id), ['high'])
})

test('force 标签无条件入场，即使与已放置标签重叠', () => {
  const result = layoutLabels([
    candidate('normal', 100, 200, { priority: 99 }),
    candidate('forced', 102, 201, { priority: 0, force: true }),
  ], { width: 800, height: 600 })

  const ids = result.placed.map((label) => label.id)
  assert.ok(ids.includes('forced'))
  // force 先入场，普通标签随后被它挡下。
  assert.equal(ids[0], 'forced')
  assert.equal(result.droppedCount, 1)
})

test('预算上限被严格遵守', () => {
  const candidates = Array.from({ length: 200 }, (_, index) => (
    candidate(`n${index}`, (index % 20) * 120, Math.floor(index / 20) * 60 + 30, {
      priority: index,
    })
  ))
  const result = layoutLabels(candidates, { budget: 48, width: 2600, height: 700 })

  assert.equal(result.placed.length, 48)
  assert.equal(result.droppedCount, 152)
  // 预算内保留的是优先级最高的那批。
  assert.equal(result.placed[0]?.id, 'n199')
})

test('完全落在视口外的标签直接丢弃', () => {
  const result = layoutLabels([
    candidate('inside', 100, 200),
    candidate('above', 100, -400),
    candidate('right', 5000, 200),
  ], { width: 800, height: 600 })

  assert.deepEqual(result.placed.map((label) => label.id), ['inside'])
  assert.equal(result.droppedCount, 2)
})

test('放置结果的包围盒两两不相交', () => {
  const candidates = Array.from({ length: 300 }, (_, index) => (
    candidate(`n${index}`, (index * 37) % 900, ((index * 53) % 500) + 20)
  ))
  const result = layoutLabels(candidates, { width: 900, height: 560, gap: 2 })

  for (let i = 0; i < result.placed.length; i += 1) {
    for (let j = i + 1; j < result.placed.length; j += 1) {
      const a = result.placed[i]?.box
      const b = result.placed[j]?.box
      if (a === undefined || b === undefined) continue
      const overlaps = a.left < b.right && a.right > b.left
        && a.top < b.bottom && a.bottom > b.top
      assert.equal(overlaps, false, `标签 ${i} 与 ${j} 重叠`)
    }
  }
})

test('网格把标签分散到多个桶里，而不是退化成一条链', () => {
  const grid = createLabelGrid(60, 16)
  for (let index = 0; index < 40; index += 1) {
    grid.insert(labelBoxAt(index * 100, index * 40 + 20, 80))
  }
  // 40 个分散的标签必须落进远多于一个的格子，否则分桶没有起到作用。
  assert.ok(grid.cellCount() > 40, `只用了 ${grid.cellCount()} 个格子`)
})

test('网格碰撞判定与朴素两两比较结果一致', () => {
  const boxes = Array.from({ length: 120 }, (_, index) => (
    labelBoxAt((index * 29) % 700, ((index * 41) % 400) + 20, 70)
  ))
  const grid = createLabelGrid(70, 16)
  const accepted: ReturnType<typeof labelBoxAt>[] = []
  const gap = 2

  for (const box of boxes) {
    const naive = accepted.some((existing) => (
      box.left < existing.right + gap
      && box.right + gap > existing.left
      && box.top < existing.bottom + gap
      && box.bottom + gap > existing.top
    ))
    assert.equal(grid.collides(box, gap), naive)
    if (!naive) {
      grid.insert(box)
      accepted.push(box)
    }
  }
  assert.ok(accepted.length > 0)
})

test('空候选集不会因为求平均格子尺寸而除零', () => {
  const result = layoutLabels([])
  assert.deepEqual(result, { placed: [], droppedCount: 0 })
})
