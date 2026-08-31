import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  CENTER_MIN,
  DETAILS_DEFAULT,
  DETAILS_MIN,
  SIDEBAR_COLLAPSED,
  SIDEBAR_DEFAULT,
  SIDEBAR_MAX,
  SIDEBAR_MIN,
  clampWidth,
  computeColumns,
} from './columns.ts'

describe('column solver', () => {
  it('gives everyone their preferred width when the frame is wide enough', () => {
    const cols = computeColumns(1920, SIDEBAR_DEFAULT, DETAILS_DEFAULT)

    assert.deepEqual(cols, {
      sidebar: SIDEBAR_DEFAULT,
      center: 1920 - SIDEBAR_DEFAULT - DETAILS_DEFAULT,
      details: DETAILS_DEFAULT,
    })
  })

  /*
   * 让位顺序是契约：先压详情栏保住中栏，压到下限还不够才收掉它。
   * 侧栏永远不让位——它的宽度是用户直接拖出来的，被系统改掉最容易被察觉。
   */
  it('shrinks details before the centre column, and never the sidebar', () => {
    const cols = computeColumns(
      SIDEBAR_DEFAULT + CENTER_MIN + DETAILS_MIN + 20,
      SIDEBAR_DEFAULT,
      DETAILS_DEFAULT,
    )

    assert.equal(cols.sidebar, SIDEBAR_DEFAULT)
    assert.equal(cols.center, CENTER_MIN)
    assert.equal(cols.details, DETAILS_MIN + 20)
  })

  it('closes details rather than pushing the centre under its floor', () => {
    const cols = computeColumns(
      SIDEBAR_DEFAULT + CENTER_MIN + DETAILS_MIN - 40,
      SIDEBAR_DEFAULT,
      DETAILS_DEFAULT,
    )

    assert.equal(cols.details, 0)
    assert.equal(cols.sidebar, SIDEBAR_DEFAULT)
  })

  /*
   * 这一步的 0 是**派生**的，不回写偏好——所以窗口一变宽就自己恢复。
   * 求解器是纯函数、没有迟滞，这条性质才成立。
   */
  it('restores the closed details column as soon as the frame widens again', () => {
    const narrow = computeColumns(900, SIDEBAR_DEFAULT, DETAILS_DEFAULT)
    const wide = computeColumns(1920, SIDEBAR_DEFAULT, DETAILS_DEFAULT)

    assert.equal(narrow.details, 0)
    assert.equal(wide.details, DETAILS_DEFAULT)
  })

  it('resolves a closed sidebar to the fixed rail, not to zero', () => {
    const cols = computeColumns(1920, 0, 0)

    assert.equal(cols.sidebar, SIDEBAR_COLLAPSED)
    assert.equal(cols.center, 1920 - SIDEBAR_COLLAPSED)
  })

  it('re-clamps stale preferences that cross the store boundary', () => {
    const cols = computeColumns(1920, 9999, 9999)

    assert.equal(cols.sidebar, SIDEBAR_MAX)
    assert.equal(clampWidth(10, SIDEBAR_MIN, SIDEBAR_MAX), SIDEBAR_MIN)
  })

  it('lets the centre absorb the last deficit instead of going negative', () => {
    const cols = computeColumns(120, SIDEBAR_DEFAULT, DETAILS_DEFAULT)

    assert.equal(cols.center, 0)
    assert.equal(cols.details, 0)
  })
})
