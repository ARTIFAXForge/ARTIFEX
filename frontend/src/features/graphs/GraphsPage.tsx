import type {
  GraphColorMode,
  GraphHops,
  GraphViewMode,
} from '../../components/navigation/graphRouteQuery'
import { CreateSnapshotDialog } from './CreateSnapshotDialog'
import { GraphsPageWorkspace } from './GraphsPageWorkspace'
import { JobDirectDialog } from './JobDirectDialog'
import { useGraphsPageController } from './useGraphsPageController'
import './GraphsPage.css'

export type GraphsPageProps = {
  /** Mirrors the server's knowledge.rebuild guard on POST /graphs/snapshots. */
  canRebuild?: boolean | undefined
  workspaceId?: string | undefined
  snapshotId?: string | undefined
  graphField?: string | undefined
  graphJobId?: string | undefined
  graphSkillId?: string | undefined
  graphView?: GraphViewMode | undefined
  graphColor?: GraphColorMode | undefined
  graphHops?: GraphHops | undefined
  graphSearch?: string | undefined
  graphJobSearch?: string | undefined
  graphPivot?: string | undefined
  graphSelection?: string | undefined
  graphKinds?: string[] | undefined
  graphRelations?: string[] | undefined
  graphCategories?: string[] | undefined
  graphLevels?: string[] | undefined
  onGraphViewChange?: ((mode: GraphViewMode) => void) | undefined
  onGraphColorChange?: ((mode: GraphColorMode) => void) | undefined
  onGraphHopsChange?: ((hops: GraphHops) => void) | undefined
  onGraphSearchChange?: ((query: string) => void) | undefined
  onGraphJobSearchChange?: ((query: string) => void) | undefined
  onGraphPivotChange?: ((pivot: string | undefined) => void) | undefined
  onGraphSelectionChange?: ((selection: string | undefined) => void) | undefined
  onGraphFocusChange?: ((focus: {
    pivot?: string | undefined
    selection?: string | undefined
  }) => void) | undefined
  onGraphFiltersChange?: ((filters: {
    kinds?: string[] | undefined
    rels?: string[] | undefined
    cat?: string[] | undefined
    lvl?: string[] | undefined
  }) => void) | undefined
  /** 外壳接管层级路径时关闭页内重复的 navigation。 */
  showBreadcrumb?: boolean | undefined
  /** 外壳接管路由后，本地记忆必须先写入 URL 才能生效。 */
  autoRestoreSnapshot?: boolean | undefined
  onOpenOverview?: (() => void) | undefined
  onOpenSnapshot?: ((snapshotId: string) => void) | undefined
  onOpenField?: ((field: string) => void) | undefined
  onOpenJob?: ((jobId: string) => void) | undefined
  onOpenSkill?: ((skillId: string) => void) | undefined
}

export function GraphsPage({
  canRebuild = true,
  workspaceId = 'current',
  showBreadcrumb = true,
  autoRestoreSnapshot = true,
  ...props
}: GraphsPageProps = {}) {
  const controller = useGraphsPageController({
    ...props,
    autoRestoreSnapshot,
    canRebuild,
    showBreadcrumb,
    workspaceId,
  })

  return (
    <section className="resource-page graphs-page" aria-labelledby="graphs-heading">
      <GraphsPageWorkspace controller={controller} />
      <JobDirectDialog controller={controller.jobDirect} />
      <CreateSnapshotDialog
        open={controller.isCreateSnapshotOpen}
        onRequestClose={() => controller.setIsCreateSnapshotOpen(false)}
        onCreated={controller.handleSnapshotCreated}
      />
    </section>
  )
}
