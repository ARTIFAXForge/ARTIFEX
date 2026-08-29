import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  clampPanelGeometry,
  getGraphPanelAriaMaxWidth,
  graphCanvasMinWidth,
  graphPanelMinWidth,
  graphSplitDividerWidth,
} from './graphLayout.ts'

const splitWidth = 1200
// 1200 - 10 - 360 = 830；超过它画布就没有可用宽度了。
const expandedMaxWidth =
  splitWidth - graphSplitDividerWidth - graphCanvasMinWidth
const collapsedMaxWidth = splitWidth - graphSplitDividerWidth

describe('graph panel geometry', () => {
  it('keeps the canvas expanded while the request fits its minimum width', () => {
    const geometry = clampPanelGeometry(splitWidth, 480)

    assert.equal(geometry.width, 480)
    assert.equal(geometry.collapsed, false)
    assert.equal(geometry.ariaMax, expandedMaxWidth)
  })

  it('never lets the panel fall below its own minimum width', () => {
    const geometry = clampPanelGeometry(splitWidth, 12)

    assert.equal(geometry.width, graphPanelMinWidth)
    assert.equal(geometry.collapsed, false)
  })

  it('collapses the canvas instead of squeezing it past its minimum', () => {
    const boundary = clampPanelGeometry(splitWidth, expandedMaxWidth)
    const beyond = clampPanelGeometry(splitWidth, expandedMaxWidth + 1)

    assert.equal(boundary.collapsed, false)
    assert.equal(boundary.width, expandedMaxWidth)
    assert.equal(beyond.collapsed, true)
    assert.equal(beyond.width, expandedMaxWidth + 1)
    assert.equal(beyond.ariaMax, collapsedMaxWidth)
  })

  it('caps a collapsed panel at the full split minus the divider', () => {
    const geometry = clampPanelGeometry(splitWidth, 99_999)

    assert.equal(geometry.width, collapsedMaxWidth)
    assert.equal(geometry.collapsed, true)
  })

  it('collapses immediately when the container cannot host both columns', () => {
    // 500 - 10 - 360 = 130，已经低于页面栏下限：两栏无论如何都放不下。
    const narrow = 500
    const geometry = clampPanelGeometry(narrow, graphPanelMinWidth)

    assert.equal(geometry.collapsed, true)
    assert.equal(geometry.width, graphPanelMinWidth)
    assert.equal(geometry.ariaMax, narrow - graphSplitDividerWidth)
  })

  it('rounds fractional pointer positions to whole pixels', () => {
    assert.equal(clampPanelGeometry(splitWidth, 480.4).width, 480)
    assert.equal(clampPanelGeometry(splitWidth, 480.6).width, 481)
  })

  it('degrades to the minimum width when the split has not been measured yet', () => {
    const geometry = clampPanelGeometry(0, 480)

    assert.equal(geometry.width, graphPanelMinWidth)
    assert.equal(geometry.collapsed, true)
    assert.equal(geometry.ariaMax, graphPanelMinWidth)
  })

  it('reports a wider ceiling once the canvas is collapsed', () => {
    assert.equal(
      getGraphPanelAriaMaxWidth(splitWidth, false),
      expandedMaxWidth,
    )
    assert.equal(
      getGraphPanelAriaMaxWidth(splitWidth, true),
      collapsedMaxWidth,
    )
    assert.equal(getGraphPanelAriaMaxWidth(0, true), graphPanelMinWidth)
  })
})
