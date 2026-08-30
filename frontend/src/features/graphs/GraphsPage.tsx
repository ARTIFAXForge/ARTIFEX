import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from 'react'
import {
  Download,
  GripVertical,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Search,
  X,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import { getWorkspaceHref } from '../../components/navigation/workspaceLocation'
import { getGraphSnapshotExport } from './api'
import { CreateSnapshotDialog } from './CreateSnapshotDialog.tsx'
import { GraphApiErrorNotice } from './GraphApiErrorNotice.tsx'
import { GraphCanvas } from './GraphCanvas'
import { GraphsDialog } from './GraphsDialog.tsx'
import {
  buildSnapshotComposition,
  snapshotTechnologyLimit,
  type SnapshotDistribution,
  type SnapshotDistributionItem,
} from './graphAxis'
import {
  clampPanelGeometry,
  getGraphPanelAriaMaxWidth,
  graphPanelDefaultWidth,
  graphPanelMinWidth,
} from './graphLayout'
import {
  getSnapshotDownloadFileName,
  serializeSnapshotExport,
} from './graphRequests'
import { GraphExplorer } from './GraphExplorer'
import {
  readRecentSnapshotId,
  rememberRecentSnapshotId,
} from './graphPreferences.ts'
import {
  getJobs,
  type JobSummary,
} from '../jobs/api'
import {
  getJobLevelLabel,
  resolveNodeIdentifier,
} from '../../components/graph/model'
import type { GraphSnapshotExport, JsonValue } from './types'
import './GraphsPage.css'

type GraphQueryKind = 'job' | 'field'

/**
 * 全景视图要读取的快照：显式路由优先，其次是本地记住的最近一次。
 * 首帧就要用到它——否则 idle 初值会在加载中先闪一次「暂无全景快照」。
 *
 * `autoRestore=false` 时本地记忆不参与：GraphWorkbench 接管以后，恢复出来的
 * 快照 id 必须先 replaceState 补进 URL 才能生效，否则同一条 /app/graphs 链接
 * 在不同人、不同设备上打开看到的是不同快照。
 */
function resolveTargetSnapshotId(
  isSnapshotView: boolean,
  snapshotId: string | undefined,
  workspaceId: string,
  autoRestore: boolean,
): string {
  if (!isSnapshotView) return ''
  if (snapshotId) return snapshotId

  return autoRestore ? readRecentSnapshotId(workspaceId) : ''
}

/*
 * 三条失败态一律**带着原始 error 往下传**，不再在 catch 里就地压成一句字符串。
 * 压成字符串的那一刻，`meta.request_id`、`Retry-After` 和 HTTP 状态码全丢了：
 * 页面报错在服务端日志里定位不到，429 之后用户只能盲目狂点，404 停在一堵没有
 * 出口的墙上。分类与呈现统一交给 `shared/errors/apiError.ts` + GraphApiErrorNotice。
 */
type SnapshotExportState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: GraphSnapshotExport }
  | { status: 'error'; error: unknown }

/**
 * `invalid` 与 `error` 是两件事：前者是「你还没填岗位名称」，压根没发过请求，
 * 给它套一个带重试按钮和请求 ID 的服务端错误框只会误导人。
 */
type JobDirectState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; items: JobSummary[] }
  | { status: 'invalid'; message: string }
  | { status: 'error'; error: unknown }

function getScalarText(value: JsonValue | undefined): string | null {
  if (
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    return String(value)
  }

  return null
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

type SnapshotDistributionPanelProps = {
  id: string
  title: string
  distribution: SnapshotDistribution
  unit: string
  colorMode?: 'axis' | 'node'
  onItemClick?: (item: SnapshotDistributionItem) => void
  isItemInteractive?: (item: SnapshotDistributionItem) => boolean
}

function snapshotDistributionColorClass(
  item: SnapshotDistributionItem,
  colorMode: SnapshotDistributionPanelProps['colorMode'],
): string {
  return colorMode === 'node'
    ? `is-kind-${item.key.toLowerCase()}`
    : `is-axis-${item.tokenIndex}`
}

function SnapshotDistributionPanel({
  id,
  title,
  distribution,
  unit,
  colorMode = 'axis',
  onItemClick,
  isItemInteractive,
}: SnapshotDistributionPanelProps) {
  const accessibleDistribution = distribution.items.length > 0
    ? distribution.items
      .map((item) => `${item.label} ${item.count}`)
      .join('，')
    : `当前快照没有${title}数据`

  return (
    <section
      className="graphs-snapshot-distribution"
      aria-labelledby={id}
    >
      <header>
        <h4 id={id}>{title}</h4>
        <span>
          共 <strong>{distribution.total.toLocaleString('zh-CN')}</strong> {unit}，
          {distribution.distinctCount} 类
        </span>
      </header>
      <div
        className="graphs-snapshot-distribution__band"
        role="img"
        aria-label={accessibleDistribution}
      >
        {distribution.items.map((item) => (
          <span
            key={item.key}
            className={`graphs-snapshot-distribution__segment ${snapshotDistributionColorClass(item, colorMode)}`}
            style={{ flexGrow: item.share }}
            aria-hidden="true"
          />
        ))}
      </div>
      {distribution.items.length > 0 ? (
        <ul className="graphs-snapshot-distribution__legend">
          {distribution.items.map((item) => (
            <li key={item.key}>
              <span
                className={`graphs-snapshot-distribution__swatch ${snapshotDistributionColorClass(item, colorMode)}`}
                aria-hidden="true"
              />
              {onItemClick && isItemInteractive?.(item) ? (
                <button
                  type="button"
                  title={item.label}
                  onClick={() => onItemClick(item)}
                >
                  {item.label}
                </button>
              ) : (
                <span title={item.label}>{item.label}</span>
              )}
              <strong>{item.count.toLocaleString('zh-CN')}</strong>
            </li>
          ))}
        </ul>
      ) : (
        <p className="graph-section-empty">当前快照暂无可统计数据。</p>
      )}
    </section>
  )
}

function SnapshotCompositionOverview({
  snapshot,
  onOpenField,
}: {
  snapshot: GraphSnapshotExport
  onOpenField?: ((field: string) => void) | undefined
}) {
  const [isFieldDirectoryOpen, setIsFieldDirectoryOpen] = useState(false)
  const composition = useMemo(
    () => buildSnapshotComposition(snapshot),
    [snapshot],
  )
  const fields = useMemo(() => (
    snapshot.nodes
      .filter((node) => node.labels.includes('Field'))
      .flatMap((node) => {
        const code = getScalarText(node.properties.code)
        if (!code) return []
        return [{
          code,
          label: getScalarText(node.properties.display_name)
            ?? getScalarText(node.properties.name)
            ?? code,
        }]
      })
      .sort((left, right) => left.label.localeCompare(right.label, 'zh-CN'))
  ), [snapshot.nodes])

  return (
    <section
      className="graphs-snapshot-composition"
      aria-labelledby="graphs-snapshot-composition-title"
    >
      <header className="graphs-snapshot-composition__heading">
        <div>
          <h3 id="graphs-snapshot-composition-title">构成概览</h3>
          <p>统计来自完整快照，打开后默认进入星云全景，也可切换逐层展开。</p>
        </div>
        <p className="graphs-snapshot-composition__total">
          <strong>{composition.nodeTypes.total.toLocaleString('zh-CN')}</strong> 个节点
          <span aria-hidden="true"> / </span>
          <strong>{composition.relationTypes.total.toLocaleString('zh-CN')}</strong> 条关系
        </p>
      </header>
      <div className="graphs-snapshot-composition__grid">
        <SnapshotDistributionPanel
          id="graphs-snapshot-node-types"
          title="节点类型"
          distribution={composition.nodeTypes}
          unit="个节点"
          colorMode="node"
          isItemInteractive={(item) => item.key === 'Field'}
          onItemClick={(item) => {
            if (item.key === 'Field') setIsFieldDirectoryOpen(true)
          }}
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-technologies"
          title={`技术栈 Top ${snapshotTechnologyLimit}`}
          distribution={composition.technologies}
          unit="个技能"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-job-levels"
          title="岗位层级"
          distribution={composition.jobLevels}
          unit="个岗位"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-relation-types"
          title="关系类型"
          distribution={composition.relationTypes}
          unit="条关系"
        />
      </div>
      {fields.length > 0 && (
        <details
          className="graphs-field-directory"
          open={isFieldDirectoryOpen}
          onToggle={(event) => setIsFieldDirectoryOpen(event.currentTarget.open)}
        >
          <summary>领域下钻 <span>{fields.length} 个领域</span></summary>
          <ul>
            {fields.map((field) => (
              <li key={field.code}>
                <button
                  type="button"
                  onClick={() => onOpenField?.(field.code)}
                >
                  <strong>{field.label}</strong>
                  <code>{field.code}</code>
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}

export type GraphsPageProps = {
  /**
   * Mirrors the server's knowledge.rebuild guard on POST /graphs/snapshots.
   * Reading and exporting a snapshot only needs catalog.read, so those stay
   * available to every role.
   */
  canRebuild?: boolean | undefined
  workspaceId?: string | undefined
  snapshotId?: string | undefined
  graphField?: string | undefined
  graphJobId?: string | undefined
  /**
   * GraphWorkbench 已经渲染了跨层级的完整面包屑（快照 › 领域 › 岗位 › 技能）。
   * 页内的两条面包屑此时都是重复的第二条导航地标：快照层那条只有「全景」一段，
   * 透镜层那条（GraphExplorer 自带）讲的是同一条路径。这个开关一起关掉它们。
   */
  showBreadcrumb?: boolean | undefined
  /** 见 resolveTargetSnapshotId：外壳接管路由后本地记忆必须先进 URL。 */
  autoRestoreSnapshot?: boolean | undefined
  onOpenOverview?: (() => void) | undefined
  onOpenSnapshot?: ((snapshotId: string) => void) | undefined
  onOpenField?: ((field: string) => void) | undefined
  onOpenJob?: ((jobId: string) => void) | undefined
}

export function GraphsPage({
  canRebuild = true,
  workspaceId = 'current',
  snapshotId,
  graphField,
  graphJobId,
  showBreadcrumb = true,
  autoRestoreSnapshot = true,
  onOpenOverview,
  onOpenSnapshot,
  onOpenField,
  onOpenJob,
}: GraphsPageProps = {}) {
  const isSnapshotView = !graphField && !graphJobId
  const [isCreateSnapshotOpen, setIsCreateSnapshotOpen] = useState(false)
  const [isJobDirectOpen, setIsJobDirectOpen] = useState(false)
  const [isGraphPanelVisible, setIsGraphPanelVisible] = useState(true)
  const [graphPanelWidth, setGraphPanelWidth] = useState(
    graphPanelDefaultWidth,
  )
  const [graphPanelAriaMaxWidth, setGraphPanelAriaMaxWidth] = useState(
    graphPanelDefaultWidth,
  )
  const [isCanvasCollapsed, setIsCanvasCollapsed] = useState(false)
  const [isResizingGraphPanel, setIsResizingGraphPanel] = useState(false)
  const jobDirectInputRef = useRef<HTMLInputElement>(null)
  const graphViewerTitleRef = useRef<HTMLHeadingElement>(null)
  const graphViewerReturnFocusRef = useRef<HTMLElement | null>(null)
  const snapshotOverviewRef = useRef<HTMLElement>(null)
  const graphSplitRef = useRef<HTMLDivElement>(null)
  // 深链或本地记忆命中时首帧就必须是 loading：idle 初值会先渲染一次
  // 「暂无全景快照 + 创建快照」，把正在加载说成没有数据。
  const targetSnapshotId = resolveTargetSnapshotId(
    isSnapshotView,
    snapshotId,
    workspaceId,
    autoRestoreSnapshot,
  )
  const [snapshotExportState, setSnapshotExportState] =
    useState<SnapshotExportState>(() => (
      targetSnapshotId ? { status: 'loading' } : { status: 'idle' }
    ))
  const [snapshotRequest, setSnapshotRequest] = useState(targetSnapshotId)
  // 「重试」必须真的再发一次请求。快照 id 没变，effect 的依赖也就不会变，
  // 所以重试要有一个自己的计数器来重新触发它。
  const [snapshotExportAttempt, setSnapshotExportAttempt] = useState(0)
  const [jobDirectQuery, setJobDirectQuery] = useState('')
  const [jobDirectState, setJobDirectState] = useState<JobDirectState>({
    status: 'idle',
  })
  const exportControllerRef = useRef<AbortController | null>(null)
  const jobDirectControllerRef = useRef<AbortController | null>(null)

  // 换快照/换工作区时在渲染期就切到 loading。放进 effect 会多提交一帧，
  // 而原先为规避级联渲染又把它推到微任务，首帧于是渲染成「暂无全景快照 +
  // 创建快照」——与正在加载的事实相反，还诱导用户误触重建。
  if (snapshotRequest !== targetSnapshotId) {
    setSnapshotRequest(targetSnapshotId)
    setSnapshotExportState(
      targetSnapshotId ? { status: 'loading' } : { status: 'idle' },
    )
    setIsGraphPanelVisible(true)
    setIsCanvasCollapsed(false)
  }

  // 画布是常驻区而非可关闭的浮层：快照读成功即有画布，isCanvasCollapsed
  // 只表达用户显式折叠的意图，折叠后 graphs-split__canvas-toggle 常驻可展开。
  const isCanvasStageAvailable = isSnapshotView
    && snapshotExportState.status === 'success'
  const isCanvasStageOpen = isCanvasStageAvailable && !isCanvasCollapsed

  const collapseGraphCanvas = useCallback(() => {
    setIsCanvasCollapsed(true)
    // 页面栏可能正处于单栏隐藏态，折叠画布时必须把它放回来，否则整页空白。
    setIsGraphPanelVisible(true)
    setIsResizingGraphPanel(false)
    const returnTarget = graphViewerReturnFocusRef.current
    graphViewerReturnFocusRef.current = null
    if (returnTarget?.isConnected) {
      window.setTimeout(() => returnTarget.focus(), 0)
    }
  }, [])

  const expandGraphCanvas = useCallback(() => {
    const splitWidth = graphSplitRef.current?.getBoundingClientRect().width ?? 0
    // 展开后若两栏放不下，先让出页面栏，保证画布拿到可用宽度。
    if (splitWidth > 0 && clampPanelGeometry(splitWidth, graphPanelWidth).collapsed) {
      setIsGraphPanelVisible(false)
    }
    setIsCanvasCollapsed(false)
  }, [graphPanelWidth])

  const toggleGraphCanvasVisibility = useCallback(() => {
    if (isCanvasCollapsed) {
      expandGraphCanvas()
      return
    }
    collapseGraphCanvas()
  }, [collapseGraphCanvas, expandGraphCanvas, isCanvasCollapsed])

  useEffect(() => {
    return () => {
      exportControllerRef.current?.abort()
      jobDirectControllerRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (!targetSnapshotId) return

    const controller = new AbortController()
    exportControllerRef.current?.abort()
    exportControllerRef.current = controller

    void getGraphSnapshotExport(targetSnapshotId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        rememberRecentSnapshotId(workspaceId, data.snapshot_id)
        setSnapshotExportState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSnapshotExportState({ status: 'error', error })
      })

    return () => controller.abort()
  }, [snapshotExportAttempt, targetSnapshotId, workspaceId])

  const retrySnapshotExport = useCallback(() => {
    setSnapshotExportState({ status: 'loading' })
    setSnapshotExportAttempt((attempt) => attempt + 1)
  }, [])

  // 焦点归还与快捷键分成两条互不牵连的 effect：快捷键 effect 若依赖回调
  // 标识，每次拖宽/折叠都会重挂并重跑聚焦，把焦点从 resizer 抢回标题。
  const wasCanvasStageOpenRef = useRef(false)

  useEffect(() => {
    const wasOpen = wasCanvasStageOpenRef.current
    wasCanvasStageOpenRef.current = isCanvasStageOpen
    if (!isCanvasStageOpen || wasOpen) return

    // 快照落地页仍在分栏左侧；在它已挂载后记录返回点，折叠/面包屑均回到同一处。
    // 每次由折叠转为展开都重记一次，换快照后旧节点已卸载，留着会让焦点无处可归。
    graphViewerReturnFocusRef.current = snapshotOverviewRef.current

    const focusTarget = window.setTimeout(() => {
      graphViewerTitleRef.current?.focus()
    }, 0)

    return () => window.clearTimeout(focusTarget)
  }, [isCanvasStageOpen])

  function toggleGraphPanelVisibility() {
    // 画布已折叠时再把页面栏也隐藏，整页就什么都不剩了。
    if (isGraphPanelVisible && isCanvasCollapsed) return
    setIsGraphPanelVisible((visible) => !visible)
  }

  function handleGraphWorkspaceShortcut(event: KeyboardEvent) {
    const target = event.target
    const isEditingText = target instanceof HTMLElement
      && Boolean(target.closest('input, textarea, select, [contenteditable="true"]'))

    if (isEditingText) return

    if (event.key === 'Escape' && !event.defaultPrevented) {
      // 原生 modal 的 cancel 会发生在 keydown 后；焦点仍在对话框内时让它先
      // 独占 Esc，避免关闭岗位直达、创建/切换快照时顺带折叠图谱。
      const activeElement = document.activeElement
      if (
        activeElement instanceof HTMLElement
        && activeElement.closest('dialog[open]')
      ) return
      if (isCanvasCollapsed) return
      event.preventDefault()
      collapseGraphCanvas()
    } else if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'b') {
      event.preventDefault()
      toggleGraphPanelVisibility()
    } else if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'g') {
      event.preventDefault()
      toggleGraphCanvasVisibility()
    }
  }

  const graphShortcutRef = useRef(handleGraphWorkspaceShortcut)

  useEffect(() => {
    graphShortcutRef.current = handleGraphWorkspaceShortcut
  })

  useEffect(() => {
    if (!isCanvasStageAvailable) return

    function dispatchGraphShortcut(event: KeyboardEvent) {
      graphShortcutRef.current(event)
    }

    window.addEventListener('keydown', dispatchGraphShortcut)
    return () => window.removeEventListener('keydown', dispatchGraphShortcut)
  }, [isCanvasStageAvailable])

  function getGraphSplitWidth() {
    return graphSplitRef.current?.getBoundingClientRect().width ?? 0
  }

  function setGraphPanelWidthWithinBounds(nextWidth: number) {
    const geometry = clampPanelGeometry(getGraphSplitWidth(), nextWidth)

    setIsCanvasCollapsed(geometry.collapsed)
    setGraphPanelWidth(geometry.width)
  }

  function adjustGraphPanelWidth(delta: number) {
    setGraphPanelWidthWithinBounds(graphPanelWidth + delta)
  }

  useEffect(() => {
    if (!isCanvasStageAvailable) return

    const split = graphSplitRef.current
    if (!split) return

    function updateGraphPanelAriaMaxWidth() {
      const width = split?.getBoundingClientRect().width ?? 0
      const geometry = clampPanelGeometry(width, graphPanelWidth)

      if (width > 0 && isGraphPanelVisible && !isCanvasCollapsed && geometry.collapsed) {
        setIsCanvasCollapsed(true)
        setGraphPanelWidth(geometry.width)
      }

      setGraphPanelAriaMaxWidth(getGraphPanelAriaMaxWidth(
        width,
        isCanvasCollapsed || geometry.collapsed,
      ))
    }

    updateGraphPanelAriaMaxWidth()
    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(updateGraphPanelAriaMaxWidth)
    resizeObserver?.observe(split)

    return () => resizeObserver?.disconnect()
  }, [graphPanelWidth, isCanvasCollapsed, isCanvasStageAvailable, isGraphPanelVisible])

  useEffect(() => {
    if (!isResizingGraphPanel) return

    function handlePointerMove(event: PointerEvent) {
      const split = graphSplitRef.current
      if (!split) return

      const rect = split.getBoundingClientRect()
      const geometry = clampPanelGeometry(
        rect.width,
        Math.floor(event.clientX - rect.left),
      )

      setIsCanvasCollapsed(geometry.collapsed)
      setGraphPanelWidth(geometry.width)
    }

    function stopResizing() {
      setIsResizingGraphPanel(false)
    }

    window.addEventListener('pointermove', handlePointerMove)
    window.addEventListener('pointerup', stopResizing)
    window.addEventListener('pointercancel', stopResizing)
    return () => {
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', stopResizing)
      window.removeEventListener('pointercancel', stopResizing)
    }
  }, [isResizingGraphPanel])

  /**
   * 领域/岗位下钻只有路由这一条落地方式：工作台始终注入这四个回调，
   * 原先的「本地查询 + 结果弹窗」分支在生产中不可达，已随之删除。
   */
  function handleAdvancedGraphQuery(
    kind: GraphQueryKind,
    identifier: string,
  ) {
    const normalizedIdentifier = identifier.trim()
    if (!normalizedIdentifier) return

    if (kind === 'field') {
      onOpenField?.(normalizedIdentifier)
      return
    }
    onOpenJob?.(normalizedIdentifier)
  }

  function closeJobDirect() {
    jobDirectControllerRef.current?.abort()
    setIsJobDirectOpen(false)
  }

  function openJobDirect() {
    setJobDirectState({ status: 'idle' })
    setIsJobDirectOpen(true)
  }

  function navigateToJob(jobId: string) {
    const normalizedJobId = jobId.trim()
    if (!normalizedJobId) {
      setJobDirectState({ status: 'invalid', message: '请选择岗位' })
      return
    }
    closeJobDirect()
    handleAdvancedGraphQuery('job', normalizedJobId)
  }

  async function handleJobDirectSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await runJobDirectSearch()
  }

  async function runJobDirectSearch() {
    const keyword = jobDirectQuery.trim()
    if (!keyword) {
      setJobDirectState({ status: 'invalid', message: '请输入岗位名称' })
      return
    }

    jobDirectControllerRef.current?.abort()
    const controller = new AbortController()
    jobDirectControllerRef.current = controller
    setJobDirectState({ status: 'loading' })

    try {
      const page = await getJobs({
        page: 1,
        pageSize: 20,
        keyword,
        signal: controller.signal,
      })
      if (!controller.signal.aborted) {
        setJobDirectState({ status: 'success', items: page.items })
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setJobDirectState({ status: 'error', error })
      }
    }
  }

  function downloadSnapshot(snapshot: GraphSnapshotExport) {
    const blob = new Blob([serializeSnapshotExport(snapshot)], {
      type: 'application/json;charset=utf-8',
    })
    const downloadUrl = URL.createObjectURL(blob)
    const anchor = document.createElement('a')

    anchor.href = downloadUrl
    anchor.download = getSnapshotDownloadFileName(snapshot.snapshot_id)
    document.body.append(anchor)
    anchor.click()
    anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1_000)
  }

  return (
    <section className="resource-page graphs-page" aria-labelledby="graphs-heading">
      <div
        ref={graphSplitRef}
        className={`graphs-split graphs-immersive-workspace${isSnapshotView ? ' has-context' : ' is-drilldown'}${isCanvasStageAvailable ? ' is-canvas-open' : ''}${!isGraphPanelVisible ? ' is-panel-hidden' : ''}${isCanvasCollapsed ? ' is-canvas-collapsed' : ''}${isResizingGraphPanel ? ' is-resizing' : ''}`}
        style={{ '--graphs-panel-width': `${graphPanelWidth}px` } as CSSProperties}
        aria-label="能力图谱工作区"
        role="region"
      >
        {isSnapshotView && (
          <div className="graphs-context-bar">
              {showBreadcrumb && (
                <nav className="graphs-breadcrumb" aria-label="图谱下钻路径">
                  <button type="button" aria-current="page" onClick={onOpenOverview}>
                    全景
                  </button>
                </nav>
              )}

              {/* 读取中同样保留整条上下文：动作按钮随快照一起消失会让加载期
                  看起来像「什么都没有」，正是首帧假空态引出的第二个缺口。 */}
              {(snapshotExportState.status === 'success'
                || snapshotExportState.status === 'loading') && (
                <div
                  className="graphs-snapshot-source"
                  aria-label={snapshotExportState.status === 'success'
                    ? '全景数据来源'
                    : '全景读取状态'}
                >
                  <div className="graphs-snapshot-source__line">
                    <p>
                      {snapshotExportState.status === 'success'
                        ? `快照时间 ${formatDateTime(snapshotExportState.data.created_at)}`
                        : '正在读取全景快照……'}
                    </p>
                    <div className="graphs-snapshot-actions" aria-label="全景操作">
                      <button type="button" onClick={openJobDirect}>
                        <Search size={13} aria-hidden="true" /> 岗位直达
                      </button>
                      {canRebuild && (
                        <button
                          type="button"
                          onClick={() => setIsCreateSnapshotOpen(true)}
                        >
                          创建新快照
                        </button>
                      )}
                      {snapshotExportState.status === 'success' && (
                        <button
                          type="button"
                          onClick={() => downloadSnapshot(snapshotExportState.data)}
                        >
                          <Download size={13} aria-hidden="true" /> 下载快照
                        </button>
                      )}
                    </div>
                  </div>
                  {snapshotExportState.status === 'success' && (
                    <p className="graphs-snapshot-source__stats">
                      <strong>{snapshotExportState.data.nodes.length.toLocaleString('zh-CN')}</strong> 节点
                      <span aria-hidden="true"> · </span>
                      <strong>{snapshotExportState.data.edges.length.toLocaleString('zh-CN')}</strong> 关系
                      <span aria-hidden="true"> · </span>
                      <strong>{snapshotExportState.data.stats.field_count.toLocaleString('zh-CN')}</strong> 个领域
                    </p>
                  )}
                </div>
              )}
          </div>
        )}

        <div
          id="graphs-split-panel"
          className="graphs-split__panel"
          aria-label="能力图谱页面内容"
        >
          <ResourcePageHeader
            icon={Network}
            headingId="graphs-heading"
            eyebrow="Knowledge projection"
            title="能力图谱"
          />

          <div className={`rw-graph-studio rw-graph-studio--${isSnapshotView ? 'snapshots' : 'explore'}`}>
            {/* 工作台外壳已经渲染了唯一的 <main>；这里只是页面栏内的布局容器，
                不再越权声明第二个 main 地标。 */}
            {!isSnapshotView ? (
              <div className="rw-graph-studio__canvas">
                {/* 这里曾经挂过一个 `job:`/`field:` 的 key。它让每次换领域都
                    销毁重建整棵子树：选中、支点、跳数、筛选、视口全部归零，还要
                    重新发三条请求。GraphExplorer 本来就用 effect 响应 props 变化，
                    不需要靠重挂来换数据。 */}
                <GraphExplorer
                  graphField={graphField}
                  graphJobId={graphJobId}
                  showBreadcrumb={showBreadcrumb}
                  onOpenOverview={onOpenOverview}
                  onOpenField={onOpenField}
                  onOpenJob={onOpenJob}
                  onManualQuery={handleAdvancedGraphQuery}
                />
              </div>
            ) : (
              <div className="rw-graph-studio__canvas">
                {snapshotExportState.status === 'loading' && (
                  <ResourceFeedback tone="loading">正在读取全景快照……</ResourceFeedback>
                )}
                {snapshotExportState.status === 'success' && (
                  <section
                    ref={snapshotOverviewRef}
                    className="graphs-snapshot-summary"
                    aria-label="快照全景"
                    tabIndex={-1}
                  >
                    <SnapshotCompositionOverview
                      snapshot={snapshotExportState.data}
                      onOpenField={onOpenField}
                    />
                  </section>
                )}
                {snapshotExportState.status === 'idle' && (
                  <ResourceEmpty
                    title="暂无全景快照"
                    description="创建快照后即可查看全景。"
                    action={(
                      <div className="graphs-dialog-actions">
                        {canRebuild ? (
                          <button
                            type="button"
                            className="is-primary"
                            onClick={() => setIsCreateSnapshotOpen(true)}
                          >
                            创建快照
                          </button>
                        ) : null}
                        <button type="button" onClick={openJobDirect}>
                          <Search size={13} aria-hidden="true" /> 岗位直达
                        </button>
                      </div>
                    )}
                  />
                )}
                {snapshotExportState.status === 'error' && (
                  <GraphApiErrorNotice
                    error={snapshotExportState.error}
                    classifyOptions={{
                      resource: '图谱快照',
                      // 从 localStorage 恢复到一份已被删除的快照是最常见的 404：
                      // 没有出口的话，用户就卡在一个自己没主动选过的地址上。
                      resourceKind: 'snapshot',
                      notFoundActions: [{
                        kind: 'navigate',
                        label: '回到快照目录',
                        href: getWorkspaceHref('graphs'),
                      }],
                    }}
                    onRetry={retrySnapshotExport}
                    extraActions={(
                      <button className="rw-button" type="button" onClick={openJobDirect}>
                        <Search size={15} aria-hidden="true" /> 岗位直达
                      </button>
                    )}
                  />
                )}
              </div>
            )}
          </div>
        </div>

        {isCanvasStageAvailable && isGraphPanelVisible && (
          <button
            type="button"
            className="graphs-split__resizer"
            role="separator"
            aria-label="调整图谱页面栏宽度"
            aria-orientation="vertical"
            aria-valuemin={graphPanelMinWidth}
            aria-valuemax={graphPanelAriaMaxWidth}
            aria-valuenow={graphPanelWidth}
            title="拖动调整页面栏宽度"
            onPointerDown={(event) => {
              event.preventDefault()
              setIsResizingGraphPanel(true)
            }}
            onKeyDown={(event) => {
              if (event.key === 'ArrowLeft') {
                event.preventDefault()
                adjustGraphPanelWidth(-32)
              } else if (event.key === 'ArrowRight') {
                event.preventDefault()
                adjustGraphPanelWidth(32)
              } else if (event.key === 'Home') {
                event.preventDefault()
                setGraphPanelWidthWithinBounds(graphPanelMinWidth)
              } else if (event.key === 'End') {
                event.preventDefault()
                setGraphPanelWidthWithinBounds(
                  getGraphPanelAriaMaxWidth(getGraphSplitWidth(), true),
                )
              }
            }}
          >
            <GripVertical size={14} aria-hidden="true" />
          </button>
        )}

        {isCanvasStageOpen && (
          <section
            id="graphs-split-canvas"
            className="graphs-split__canvas graphs-immersive-canvas"
            aria-labelledby="graphs-split-canvas-title"
          >
            <header className="graphs-split__canvas-bar graphs-immersive-canvas__bar">
              <nav
                className="graphs-split__canvas-identity graphs-immersive-canvas__breadcrumb"
                aria-label="图谱查看路径"
              >
                <button
                  type="button"
                  onClick={collapseGraphCanvas}
                  title="返回能力图谱概览"
                >
                  能力图谱
                </button>
                <span aria-hidden="true">›</span>
                <h2
                  id="graphs-split-canvas-title"
                  ref={graphViewerTitleRef}
                  tabIndex={-1}
                >
                  星云图谱
                </h2>
              </nav>
              <div className="graphs-split__canvas-actions graphs-immersive-canvas__actions">
                <div className="graphs-immersive-canvas__panel-actions">
                  <button
                    type="button"
                    className="graphs-split__icon-button"
                    onClick={toggleGraphPanelVisibility}
                    aria-controls="graphs-split-panel"
                    aria-label={isGraphPanelVisible ? '隐藏图谱页面栏' : '显示图谱页面栏'}
                    title={`${isGraphPanelVisible ? '隐藏' : '显示'}图谱页面栏（Ctrl+Alt+B）`}
                  >
                    {isGraphPanelVisible
                      ? <PanelLeftClose size={15} aria-hidden="true" />
                      : <PanelLeftOpen size={15} aria-hidden="true" />}
                  </button>
                  <button
                    type="button"
                    className="graphs-split__icon-button"
                    onClick={toggleGraphCanvasVisibility}
                    aria-controls="graphs-split-canvas"
                    aria-expanded={isCanvasStageOpen}
                    aria-label={isCanvasStageOpen ? '收起图谱栏' : '展开图谱栏'}
                    title={`${isCanvasStageOpen ? '收起' : '展开'}图谱栏（Ctrl+Alt+G）`}
                  >
                    {isCanvasStageOpen
                      ? <PanelRightClose size={15} aria-hidden="true" />
                      : <PanelRightOpen size={15} aria-hidden="true" />}
                  </button>
                </div>
              </div>
            </header>
            <div className="graphs-split__canvas-body graphs-immersive-canvas__body">
              <GraphCanvas
                key={`${snapshotExportState.data.snapshot_id}:${snapshotExportState.data.created_at}:${snapshotExportState.data.nodes.length}:${snapshotExportState.data.edges.length}`}
                snapshot={snapshotExportState.data}
                allowDisclosureModeSwitch
                allowColorModeSwitch
                immersiveHint="按 Esc 收起图谱栏。"
                onDrillDownNode={(node) => {
                  const identifier = resolveNodeIdentifier(node)
                  if (!identifier) return false
                  if (node.kind === 'Field' && onOpenField) {
                    onOpenField(identifier)
                    return true
                  }
                  if (node.kind === 'Job' && onOpenJob) {
                    onOpenJob(identifier)
                    return true
                  }
                  return false
                }}
              />
            </div>
          </section>
        )}

        {/* 折叠后的常驻展开条：画布是本页的常驻区，收起来必须留一个随时可见
            的回程入口，而不是像旧的「关闭图谱」那样把自己也一并卸掉。 */}
        {isCanvasStageAvailable && isCanvasCollapsed && (
          <button
            type="button"
            className="graphs-split__canvas-toggle"
            onClick={expandGraphCanvas}
            aria-controls="graphs-split-canvas"
            aria-label="显示图谱栏"
            title="显示/隐藏图谱栏（Ctrl+Alt+G）"
          >
            <PanelRightOpen size={15} aria-hidden="true" /> 显示图谱
          </button>
        )}
      </div>

      <GraphsDialog
        open={isJobDirectOpen}
        className="graphs-action-dialog graphs-job-direct-dialog"
        labelledBy="graphs-job-direct-title"
        initialFocusRef={jobDirectInputRef}
        onRequestClose={closeJobDirect}
      >
        <article className="graphs-action-dialog__body">
          <header>
            <div>
              <h2 id="graphs-job-direct-title">岗位直达</h2>
            </div>
            <button type="button" aria-label="关闭岗位直达" onClick={closeJobDirect}>
              <X size={17} aria-hidden="true" />
            </button>
          </header>

          <form className="graphs-job-direct-form" onSubmit={handleJobDirectSearch}>
            <label>
              <span>岗位名称</span>
              <input
                ref={jobDirectInputRef}
                value={jobDirectQuery}
                placeholder="例如 机审策略"
                onChange={(event) => {
                  setJobDirectQuery(event.target.value)
                  if (
                    jobDirectState.status === 'error'
                    || jobDirectState.status === 'invalid'
                  ) {
                    setJobDirectState({ status: 'idle' })
                  }
                }}
              />
            </label>
            <div className="graphs-dialog-actions">
              <button
                type="submit"
                className="is-primary"
                disabled={jobDirectState.status === 'loading'}
              >
                <Search size={14} aria-hidden="true" />
                {jobDirectState.status === 'loading' ? '搜索中…' : '搜索名称'}
              </button>
            </div>
          </form>

          {jobDirectState.status === 'loading' && (
            <ResourceFeedback tone="loading">正在搜索岗位……</ResourceFeedback>
          )}
          {jobDirectState.status === 'invalid' && (
            <ResourceFeedback tone="error" title="岗位直达失败">
              {jobDirectState.message}
            </ResourceFeedback>
          )}
          {jobDirectState.status === 'error' && (
            <GraphApiErrorNotice
              error={jobDirectState.error}
              classifyOptions={{ resource: '岗位搜索' }}
              onRetry={() => void runJobDirectSearch()}
            />
          )}
          {jobDirectState.status === 'success' && jobDirectState.items.length === 0 && (
            <ResourceEmpty
              headingLevel={3}
              title="没有匹配岗位"
              description="调整名称关键词后重试。"
            />
          )}
          {jobDirectState.status === 'success' && jobDirectState.items.length > 0 && (
            <ul className="graphs-job-direct-results" aria-label="岗位搜索结果">
              {jobDirectState.items.map((job) => (
                <li key={job.job_id}>
                  <button type="button" onClick={() => navigateToJob(job.job_id)}>
                    <strong>{job.job_name || '未命名岗位'}</strong>
                    <span>{job.field} · {getJobLevelLabel(job.level)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </article>
      </GraphsDialog>

      <CreateSnapshotDialog
        open={isCreateSnapshotOpen}
        onRequestClose={() => setIsCreateSnapshotOpen(false)}
        onCreated={(data) => {
          setIsCreateSnapshotOpen(false)
          rememberRecentSnapshotId(workspaceId, data.snapshot_id)
          // 新快照通过路由落地，页面据 snapshotId 重新拉取导出。
          onOpenSnapshot?.(data.snapshot_id)
        }}
      />

    </section>
  )
}
