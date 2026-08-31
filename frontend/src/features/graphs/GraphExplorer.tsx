import type { GraphExplorerQueryKind } from './graphExplorerLogic'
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

export type GraphExplorerProps = {
  graphField?: string | undefined
  graphJobId?: string | undefined
  onOpenOverview?: (() => void) | undefined
  onOpenField?: ((field: string) => void) | undefined
  onOpenJob?: ((jobId: string) => void) | undefined
  onManualQuery: (kind: GraphExplorerQueryKind, identifier: string) => void
  /** 外壳接管层级路径时关闭重复的 navigation，但保留领域选择入口。 */
  showBreadcrumb?: boolean | undefined
}

function GraphExplorerHeading({ controller }: { controller: GraphExplorerController }) {
  return (
    <header className="graph-explorer__heading">
      <div>
        <span className="graph-explorer__eyebrow">Live graph slice</span>
        <h2 id="graph-explorer-heading">
          {controller.base.graphSource === 'job' ? '实时岗位切片' : '实时领域切片'}
        </h2>
        <p>沿领域、岗位和技能逐层下钻，图谱轴与呈现方式在每一层保持可切换。</p>
      </div>
      <p className="graph-explorer__live-badge" role="note">
        <span className="graph-explorer__live-dot" aria-hidden="true" />
        实时投影 · 非快照
        <small>数据直接来自当前图谱投影，随写入实时变化，不可用于版本比对。</small>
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
