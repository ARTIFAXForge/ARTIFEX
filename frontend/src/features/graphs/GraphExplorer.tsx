import type {
  GraphColorMode,
  GraphViewMode,
} from '../../components/navigation/graphRouteQuery'
import type { GraphExplorerQueryKind } from './graphExplorerLogic'
import type { GraphExplorerView } from './graphAxis'
import { GraphExplorerGraphPanel } from './GraphExplorerGraphPanel'
import {
  GraphExplorerBreadcrumb,
  GraphExplorerSidebar,
} from './GraphExplorerNavigation'
import {
  useGraphExplorerController,
  type GraphExplorerController,
} from './useGraphExplorerController'
import './GraphExplorer.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

export type GraphExplorerProps = {
  graphField?: string | undefined
  graphJobId?: string | undefined
  colorMode?: GraphColorMode | undefined
  viewMode?: GraphViewMode | undefined
  hops?: number | undefined
  searchQuery?: string | undefined
  onColorModeChange?: ((mode: GraphExplorerView) => void) | undefined
  onViewModeChange?: ((mode: GraphViewMode) => void) | undefined
  onHopsChange?: ((hops: number) => void) | undefined
  onSearchQueryChange?: ((query: string) => void) | undefined
  onOpenOverview?: (() => void) | undefined
  onOpenField?: ((field: string) => void) | undefined
  onOpenJob?: ((jobId: string) => void) | undefined
  onManualQuery: (kind: GraphExplorerQueryKind, identifier: string) => void
  /** 外壳接管层级路径时关闭重复的 navigation，但保留领域选择入口。 */
  showBreadcrumb?: boolean | undefined
}

function GraphExplorerHeading({ controller }: { controller: GraphExplorerController }) {
  const { text } = useUiLanguage()
  return (
    <header className="graph-explorer__heading">
      <div>
        <span className="graph-explorer__eyebrow">Live graph slice</span>
        <h2 id="graph-explorer-heading">
          {controller.base.graphSource === 'job' ? text('实时岗位切片', 'Live job slice') : text('实时领域切片', 'Live field slice')}
        </h2>
        <p>{text('沿领域、岗位和技能逐层下钻，图谱轴与呈现方式在每一层保持可切换。', 'Drill from fields to jobs and skills while switching graph axes and presentation at every level.')}</p>
      </div>
      <p className="graph-explorer__live-badge" role="note">
        <span className="graph-explorer__live-dot" aria-hidden="true" />
        {text('实时投影 · 非快照', 'Live projection · not a snapshot')}
        <small>{text('数据直接来自当前图谱投影，随写入实时变化，不可用于版本比对。', 'Data comes directly from the current graph projection, changes with writes, and cannot be used for version comparison.')}</small>
      </p>
    </header>
  )
}

export function GraphExplorer({
  showBreadcrumb = true,
  ...props
}: GraphExplorerProps) {
  const controller = useGraphExplorerController({ ...props, showBreadcrumb })

  return (
    <div className="graph-explorer">
      <GraphExplorerBreadcrumb controller={controller} />
      <GraphExplorerHeading controller={controller} />
      <div className="graph-explorer__layout">
        <GraphExplorerSidebar controller={controller} />
        <div className="graph-explorer__divider" aria-hidden="true" />
        <GraphExplorerGraphPanel controller={controller} />
      </div>
    </div>
  )
}
