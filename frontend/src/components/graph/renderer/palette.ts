/**
 * 主题令牌的帧外解析与缓存。
 *
 * PERFORMANCE_BUDGET.md 里「单帧 getComputedStyle 调用数 = 0」是零容忍项。
 * 旧实现的 `canvasToken()` 每次调用都执行
 * `getComputedStyle(documentElement).getPropertyValue(name)` 且无任何缓存，
 * 还在节点绘制循环内对每个有轴值的节点各调一次 —— 按技术栈着色时 1000 个技能节点
 * 就是每帧 1000 次强制样式重算，足以把 60fps 打到个位数。
 *
 * 这里只在挂载、主题切换、配色方案切换时各读一次，绘制期只读缓存数组。
 *
 * 本文件分两半：上半部分是纯函数（给任意 token 读取器用，无 DOM 也能测），
 * 下半部分才碰 document / matchMedia，且全部做了存在性降级。
 */

import { graphNodeKinds, type GraphNodeKind } from '../model/graphTypes.ts'

export type GraphPalette = {
  surfacePage: string
  surfaceCanvas: string
  surfacePanel: string
  surfaceDock: string
  surfaceDockInk: string
  onAccent: string
  nodeByKind: Record<GraphNodeKind, string>
  muted: string
  highlight: string
  selected: string
  /** 索引 0 对应 `--graph-axis-1`，共 12 项。 */
  axis: string[]
  edge: string
  edgeMuted: string
  edgeFocus: string
  ring: string
  ink: string
  fontSans: string
  fontMono: string
}

export type TokenReader = (name: string) => string | null | undefined

export const graphAxisTokenCount = 12

/** 29 个 `--graph-*` 令牌，与 src/styles/tokens.css 一一对应。 */
export const graphTokenNames: readonly string[] = [
  '--graph-surface-page',
  '--graph-surface-canvas',
  '--graph-surface-panel',
  '--graph-surface-dock',
  '--graph-surface-dock-ink',
  '--graph-on-accent',
  '--graph-job',
  '--graph-field',
  '--graph-skill',
  '--graph-evidence',
  '--graph-source',
  '--graph-unknown',
  '--graph-muted',
  '--graph-highlight',
  '--graph-selected',
  '--graph-edge',
  '--graph-edge-muted',
  '--graph-axis-1',
  '--graph-axis-2',
  '--graph-axis-3',
  '--graph-axis-4',
  '--graph-axis-5',
  '--graph-axis-6',
  '--graph-axis-7',
  '--graph-axis-8',
  '--graph-axis-9',
  '--graph-axis-10',
  '--graph-axis-11',
  '--graph-axis-12',
]

/** 连线与文字借用的中性 / 字体令牌，同样只在帧外读取。 */
export const graphAuxiliaryTokenNames: readonly string[] = [
  '--accent',
  '--accent-active',
  '--n-150',
  '--n-800',
  '--artifex-font-sans',
  '--artifex-font-mono',
]

export const graphPaletteTokenNames: readonly string[] = [
  ...graphTokenNames,
  ...graphAuxiliaryTokenNames,
]

const fallbackPalette: GraphPalette = {
  surfacePage: '#fafafa',
  surfaceCanvas: '#f5f5f5',
  surfacePanel: '#ffffff',
  surfaceDock: 'rgb(255 255 255 / 0.88)',
  surfaceDockInk: '#303030',
  onAccent: '#ffffff',
  nodeByKind: {
    Job: '#c68a35',
    Field: '#4f83c2',
    Skill: '#2da6a2',
    Evidence: '#7a8490',
    Source: '#936cbd',
    Unknown: '#a46767',
  },
  muted: '#a1a1a1',
  highlight: '#315f9d',
  selected: '#1f714b',
  axis: [
    '#4f83c2', '#2d8f89', '#936cbd', '#b27638',
    '#6f7f47', '#a46767', '#4e718d', '#826b55',
  ],
  edge: '#777777',
  edgeMuted: '#666666',
  edgeFocus: '#315f9d',
  ring: '#dddddd',
  ink: '#303030',
  fontSans: 'system-ui, sans-serif',
  fontMono: 'ui-monospace, monospace',
}

/**
 * 令牌字符串归一化：`getPropertyValue` 对未定义的自定义属性返回空串，
 * 对定义了的返回带前后空白的原样文本。空串必须落回兜底色，
 * 否则 fillStyle 会被赋成非法值而静默沿用上一次的颜色。
 */
export function normalizeTokenValue(
  value: string | null | undefined,
  fallback: string,
): string {
  if (typeof value !== 'string') return fallback
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : fallback
}

const kindTokenByKind: Record<GraphNodeKind, string> = {
  Job: '--graph-job',
  Field: '--graph-field',
  Skill: '--graph-skill',
  Evidence: '--graph-evidence',
  Source: '--graph-source',
  Unknown: '--graph-unknown',
}

/**
 * 纯函数：给定一个令牌读取器，产出一份完整调色板。
 * 读取器可以是 getComputedStyle 的包装，也可以是测试里的 Map 查询。
 */
export function resolveGraphPalette(read: TokenReader): GraphPalette {
  const token = (name: string, fallback: string): string => (
    normalizeTokenValue(read(name), fallback)
  )

  const nodeByKind = {} as Record<GraphNodeKind, string>
  for (const kind of [...graphNodeKinds, 'Unknown'] as GraphNodeKind[]) {
    nodeByKind[kind] = token(kindTokenByKind[kind], fallbackPalette.nodeByKind[kind])
  }

  const axis: string[] = []
  for (let index = 0; index < graphAxisTokenCount; index += 1) {
    axis.push(token(
      `--graph-axis-${index + 1}`,
      fallbackPalette.axis[index] ?? fallbackPalette.nodeByKind.Unknown,
    ))
  }

  return {
    surfacePage: token('--graph-surface-page', fallbackPalette.surfacePage),
    surfaceCanvas: token('--graph-surface-canvas', fallbackPalette.surfaceCanvas),
    surfacePanel: token('--graph-surface-panel', fallbackPalette.surfacePanel),
    surfaceDock: token('--graph-surface-dock', fallbackPalette.surfaceDock),
    surfaceDockInk: token('--graph-surface-dock-ink', fallbackPalette.surfaceDockInk),
    onAccent: token('--graph-on-accent', fallbackPalette.onAccent),
    nodeByKind,
    muted: token('--graph-muted', fallbackPalette.muted),
    highlight: token('--accent', fallbackPalette.highlight),
    selected: token('--accent-active', fallbackPalette.selected),
    axis,
    edge: token('--graph-edge', fallbackPalette.edge),
    edgeMuted: token('--graph-edge-muted', fallbackPalette.edgeMuted),
    edgeFocus: token('--accent', fallbackPalette.edgeFocus),
    ring: token('--n-150', fallbackPalette.ring),
    ink: token('--n-800', fallbackPalette.ink),
    fontSans: token('--artifex-font-sans', fallbackPalette.fontSans),
    fontMono: token('--artifex-font-mono', fallbackPalette.fontMono),
  }
}

/** 没有 DOM 时（SSR、node --test）的默认调色板，保证渲染逻辑仍可运行。 */
export function defaultGraphPalette(): GraphPalette {
  return resolveGraphPalette(() => null)
}

/**
 * 轴令牌取色。`tokenIndex` 用 model/axis.ts 的 `graphAxisTokenIndex`，范围 1..8；
 * 0 或越界表示「该节点在当前着色轴上没有取值」，退回按类型着色。
 */
export function axisColor(
  palette: GraphPalette,
  tokenIndex: number,
  fallback: string,
): string {
  if (!Number.isInteger(tokenIndex) || tokenIndex < 1) return fallback
  return palette.axis[(tokenIndex - 1) % graphAxisTokenCount] ?? fallback
}

export type GraphPaletteSource = {
  /** 绘制期只调这个：命中缓存时不接触 CSSOM。 */
  get(): GraphPalette
  /** 主动作废缓存，下一次 get 重新解析。 */
  invalidate(): void
  /** 缓存重建时回调，供上层触发重绘。 */
  subscribe(listener: () => void): () => void
  dispose(): void
}

const themeAttributes = ['data-theme', 'data-artifex-accent', 'class', 'style']

/**
 * 挂载期一次性解析 + 主题变更时失效的调色板源。
 *
 * 三个失效源：`prefers-color-scheme` 媒体查询、documentElement 上的
 * data-theme / data-artifex-accent 变更、以及调用方显式 invalidate。
 */
export function createGraphPaletteSource(
  element?: Element | null,
): GraphPaletteSource {
  const listeners = new Set<() => void>()
  const target = element
    ?? (typeof document === 'undefined' ? null : document.documentElement)
  let cached: GraphPalette | null = null
  let disposed = false

  const read: TokenReader = (name) => {
    if (target === null || typeof getComputedStyle !== 'function') return null
    return getComputedStyle(target).getPropertyValue(name)
  }

  const notify = (): void => {
    for (const listener of listeners) listener()
  }

  const invalidate = (): void => {
    if (disposed) return
    cached = null
    notify()
  }

  let mediaQuery: MediaQueryList | null = null
  let observer: MutationObserver | null = null

  const connect = (): void => {
    if (disposed || listeners.size === 0 || mediaQuery !== null || observer !== null) return
    // A source can exist during a discarded React render. External listeners
    // therefore start only once a committed consumer subscribes.
    cached = null
    if (typeof matchMedia === 'function') {
      mediaQuery = matchMedia('(prefers-color-scheme: dark)')
      mediaQuery.addEventListener('change', invalidate)
    }
    if (target !== null && typeof MutationObserver === 'function') {
      observer = new MutationObserver(invalidate)
      observer.observe(target, {
        attributes: true,
        attributeFilter: themeAttributes,
      })
    }
  }

  const disconnect = (): void => {
    mediaQuery?.removeEventListener('change', invalidate)
    observer?.disconnect()
    mediaQuery = null
    observer = null
  }

  return {
    get(): GraphPalette {
      if (cached === null) cached = resolveGraphPalette(read)
      return cached
    },
    invalidate,
    subscribe(listener: () => void): () => void {
      if (disposed) return () => {}
      listeners.add(listener)
      connect()
      let subscribed = true
      return () => {
        if (!subscribed) return
        subscribed = false
        listeners.delete(listener)
        if (listeners.size === 0) disconnect()
      }
    },
    dispose(): void {
      if (disposed) return
      disposed = true
      listeners.clear()
      disconnect()
      cached = null
    },
  }
}
