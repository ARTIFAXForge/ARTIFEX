import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from 'react'
import { Layers } from 'lucide-react'

import type { WorkspaceRoute } from '../../components/navigation/workspaceLocation.ts'
import { CreateSnapshotDialog } from './CreateSnapshotDialog.tsx'
import { GraphFreshnessBadge } from './GraphFreshnessBadge.tsx'
import { GraphsPage } from './GraphsPage'
import { SnapshotDirectory } from './SnapshotDirectory.tsx'
import { readRecentSnapshotId } from './graphPreferences.ts'
import { useGraphPreferences } from './useGraphPreferences.ts'
import { useGraphRoute, type GraphNavigate } from './useGraphRoute.ts'
import './GraphWorkbench.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

export type GraphWorkbenchProps = {
  canRebuild?: boolean
  workspaceId: string
  route: WorkspaceRoute
  onNavigate: GraphNavigate
}

const levelLabels = {
  directory: '快照目录',
  snapshot: '快照全景',
  field: '领域透镜',
  job: '岗位透镜',
  skill: '技能透镜',
} as const
const levelLabelsEn: Record<keyof typeof levelLabels, string> = {
  directory: 'Snapshot directory',
  snapshot: 'Snapshot overview',
  field: 'Field lens',
  job: 'Job lens',
  skill: 'Skill lens',
}

type GraphRouteState = ReturnType<typeof useGraphRoute>

type GraphTrailStep = {
  key: keyof typeof levelLabels
  label: string
  onSelect: () => void
}

function buildGraphTrail(graphRoute: GraphRouteState, english = false): GraphTrailStep[] {
  const labels = english ? levelLabelsEn : levelLabels
  return [
    {
      key: 'directory',
      label: labels.directory,
      onSelect: graphRoute.openDirectory,
    },
    ...(graphRoute.snapshotId
      ? [{
        key: 'snapshot' as const,
        label: `${english ? 'Snapshot' : '快照'} ${graphRoute.snapshotId}`,
        onSelect: () => graphRoute.openSnapshot(graphRoute.snapshotId),
      }]
      : []),
    ...(graphRoute.field
      ? [{
        key: 'field' as const,
        label: `${english ? 'Field' : '领域'} ${graphRoute.field}`,
        onSelect: () => graphRoute.openField(graphRoute.field),
      }]
      : []),
    ...(graphRoute.jobId
      ? [{
        key: 'job' as const,
        label: `${english ? 'Job' : '岗位'} ${graphRoute.jobId}`,
        onSelect: () => graphRoute.openJob(graphRoute.jobId),
      }]
      : []),
    ...(graphRoute.skillId
      ? [{
        key: 'skill' as const,
        label: `${english ? 'Skill' : '技能'} ${graphRoute.skillId}`,
        onSelect: () => graphRoute.openSkill(graphRoute.skillId),
      }]
      : []),
  ]
}

function GraphWorkbenchTopBar({ graphRoute }: { graphRoute: GraphRouteState }) {
  const { english, text } = useUiLanguage()
  const trail = buildGraphTrail(graphRoute, english)
  return (
    <header className="graph-workbench__topbar">
      <nav aria-label={text('图谱层级路径', 'Graph hierarchy')} className="graph-workbench__breadcrumb">
        <ol>
          {trail.map((step, index) => (
            <li key={step.key}>
              <button
                type="button"
                onClick={step.onSelect}
                aria-current={index === trail.length - 1 ? 'page' : undefined}
              >
                {step.label}
              </button>
            </li>
          ))}
        </ol>
      </nav>

      <p
        className={`graph-workbench__source${graphRoute.isLive ? ' is-live' : ''}`}
        data-testid="graph-workbench-source"
      >
        <Layers size={13} aria-hidden="true" />
        {graphRoute.isLive
          ? text('实时数据，非快照', 'Live data, not a snapshot')
          : graphRoute.snapshotId
            ? text(`快照数据 ${graphRoute.snapshotId}`, `Snapshot ${graphRoute.snapshotId}`)
            : text('尚未选择快照', 'No snapshot selected')}
      </p>

      <div className="graph-workbench__freshness">
        <GraphFreshnessBadge />
      </div>
    </header>
  )
}

/**
 * 图谱工作台的三区常驻外壳。
 *
 * 它取代的是「双分支 + 双层 key」：`WorkbenchRoute` 用 `workspaceId:snapshot|field|job`
 * 拼过一次 key，`GraphsPage` 又给 GraphExplorer 拼过第二次，结果是点一次面包屑
 * 就销毁重建整棵子树——画布的选中、支点、跳数、筛选、视口全部归零并重发三条
 * 请求。这里只保留 workspaceId 一层租户隔离，钻取一律只换数据不换壳。
 *
 * 布局是 CSS Grid：第一行 GraphTopBar 跨全宽，第二行 ContextRail | GraphStage |
 * Inspector。窄屏塌陷规则复用 GraphWorkbench.css 里的断点，不在 JS 里判断宽度。
 */
export function GraphWorkbench({
  canRebuild = true,
  workspaceId,
  route,
  onNavigate,
}: GraphWorkbenchProps) {
  const graphRoute = useGraphRoute(route, onNavigate)
  const {
    preferences,
    rememberSnapshot,
    forgetSnapshot,
  } = useGraphPreferences(workspaceId)
  const restoredWorkspaceRef = useRef('')
  const [isCreateSnapshotOpen, setIsCreateSnapshotOpen] = useState(false)

  /**
   * 本地记住的快照必须先补进 URL 才算数。否则同一条 /app/graphs 链接在不同人、
   * 不同设备打开看到的是不同快照，而事实源藏在 localStorage 里没人看得见。
   *
   * 每个工作区只补一次：补完之后用户仍然可以点面包屑的「快照目录」退回来，
   * 不会被自己的历史记录一路弹回快照层级。
   */
  useEffect(() => {
    if (restoredWorkspaceRef.current === workspaceId) return
    restoredWorkspaceRef.current = workspaceId
    if (graphRoute.level !== 'directory') return

    const recentSnapshotId = readRecentSnapshotId(workspaceId)
    if (!recentSnapshotId) return

    onNavigate(
      { section: 'graphs', snapshotId: recentSnapshotId },
      { replace: true },
    )
  }, [graphRoute.level, onNavigate, workspaceId])

  useEffect(() => {
    if (graphRoute.snapshotId) rememberSnapshot(graphRoute.snapshotId)
  }, [graphRoute.snapshotId, rememberSnapshot])

  const openField = useCallback(
    (field: string) => graphRoute.openField(field),
    [graphRoute],
  )
  const openJob = useCallback(
    (jobId: string) => graphRoute.openJob(jobId),
    [graphRoute],
  )

  /**
   * 删掉一份快照之后还有两件事必须做，否则用户会被送回一个已经不存在的东西上：
   *
   * 1. 从「最近查看」和它的旧键里抹掉。留着的话，下一次冷启动的自动恢复会直接
   *    把用户扔进一个 404 的快照层级，而他完全不知道自己什么时候选过它。
   * 2. 如果删的正是地址栏里那一份，退回目录层。停在一个指向已删快照的地址上，
   *    刷新一次就是一堵墙。
   *
   * 列表刷新由 SnapshotDirectory 自己在删除成功后 refetch。
   */
  const handleSnapshotDeleted = useCallback((snapshotId: string) => {
    forgetSnapshot(snapshotId)
    if (snapshotId === graphRoute.snapshotId) graphRoute.openDirectory()
  }, [forgetSnapshot, graphRoute])

  return (
    <div className={`graph-workbench is-level-${graphRoute.level}`}>
      <GraphWorkbenchTopBar graphRoute={graphRoute} />

      <div className="graph-workbench__stage">
        {graphRoute.level === 'directory' ? (
          /*
            目录层是这条 IA 的第一层，之前它落到 GraphsPage 的「暂无全景快照」空态
            ——一个只会说「没有」的页面，既列不出已有快照，也没有删除与导出。
          */
          <SnapshotDirectory
            canRebuild={canRebuild}
            recentSnapshotIds={preferences.recentSnapshots}
            onOpenSnapshot={graphRoute.openSnapshot}
            onCreateSnapshot={() => setIsCreateSnapshotOpen(true)}
            onSnapshotDeleted={handleSnapshotDeleted}
          />
        ) : (
          /*
            常驻舞台：这里**不能**出现任何随路由变化的 key。GraphsPage 与它内部的
            GraphExplorer 都用 effect 响应 props，换领域只是换一次数据。
          */
          <GraphsPage
            canRebuild={canRebuild}
            workspaceId={workspaceId}
            snapshotId={graphRoute.snapshotId || undefined}
            graphField={graphRoute.field || undefined}
            graphJobId={graphRoute.jobId || undefined}
            graphSkillId={graphRoute.skillId || undefined}
            graphView={graphRoute.query.view}
            graphColor={graphRoute.query.color}
            graphHops={graphRoute.query.hops}
            graphSearch={graphRoute.query.q}
            graphJobSearch={graphRoute.query.jobq}
            graphPivot={graphRoute.query.pivot}
            graphSelection={graphRoute.query.sel}
            graphKinds={graphRoute.query.kinds}
            graphRelations={graphRoute.query.rels}
            graphCategories={graphRoute.query.cat}
            graphLevels={graphRoute.query.lvl}
            onGraphViewChange={(view) => graphRoute.patchQuery({ view })}
            onGraphColorChange={(color) => graphRoute.patchQuery({ color })}
            onGraphHopsChange={(hops) => graphRoute.patchQuery({ hops })}
            onGraphSearchChange={(query) => graphRoute.patchQuery({ q: query })}
            onGraphJobSearchChange={(query) => graphRoute.patchQuery({ jobq: query })}
            onGraphPivotChange={graphRoute.setPivot}
            onGraphSelectionChange={graphRoute.setSelection}
            onGraphFocusChange={graphRoute.setFocus}
            onGraphFiltersChange={(filters) => graphRoute.patchQuery(filters)}
            showBreadcrumb={false}
            autoRestoreSnapshot={false}
            onOpenOverview={graphRoute.openDirectory}
            onOpenSnapshot={graphRoute.openSnapshot}
            onOpenField={openField}
            onOpenJob={openJob}
            onOpenSkill={graphRoute.openSkill}
          />
        )}
      </div>

      {/* 目录层的「新建快照」复用快照层那一套流程，包括「先重建」的二次确认。 */}
      <CreateSnapshotDialog
        open={isCreateSnapshotOpen}
        onRequestClose={() => setIsCreateSnapshotOpen(false)}
        onCreated={(data) => {
          setIsCreateSnapshotOpen(false)
          rememberSnapshot(data.snapshot_id)
          graphRoute.openSnapshot(data.snapshot_id)
        }}
      />


    </div>
  )
}
