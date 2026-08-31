import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  ResourceEmpty,
  ResourceFeedback,
} from '../../components/workspace/ResourceWorkspace'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphJobPicker } from './GraphJobPicker'
import type { GraphExplorerController } from './useGraphExplorerController'

function FieldSelect({ controller }: { controller: GraphExplorerController }) {
  const { actions, base, graph, props } = controller
  if (!graph.resolvedFieldCode) return null

  return (
    <ThemedSelect
      className="graphs-breadcrumb__field-select"
      aria-label={`选择图谱领域，当前为${graph.resolvedFieldName}`}
      title={graph.resolvedFieldCode}
      aria-current={
        props.showBreadcrumb && !base.selectedJobId && !actions.activeSkill ? 'page' : undefined
      }
      value={graph.resolvedFieldCode}
      disabled={base.fieldsQuery.status !== 'success' || base.fields.length === 0}
      onChange={(event) => actions.handleFieldChange(event.target.value)}
    >
      {!base.fields.some((field) => field.code === graph.resolvedFieldCode) && (
        <option value={graph.resolvedFieldCode}>{graph.resolvedFieldName}</option>
      )}
      {base.fields.map((field) => (
        <option key={field.code} value={field.code}>
          {field.display_name}
        </option>
      ))}
    </ThemedSelect>
  )
}

export function GraphExplorerBreadcrumb({
  controller,
}: { controller: GraphExplorerController }) {
  const { actions, base, graph, props } = controller
  const fieldSelect = <FieldSelect controller={controller} />

  if (!props.showBreadcrumb) {
    return graph.resolvedFieldCode
      ? <div className="graphs-breadcrumb">{fieldSelect}</div>
      : null
  }

  return (
    <nav className="graphs-breadcrumb" aria-label="图谱下钻路径">
      <button type="button" onClick={props.onOpenOverview}>全景</button>
      {graph.resolvedFieldCode && (
        <>
          <span aria-hidden="true">›</span>
          {fieldSelect}
        </>
      )}
      {base.selectedJobId && (
        <>
          <span aria-hidden="true">›</span>
          <button
            type="button"
            title={base.selectedJobId}
            aria-current={!actions.activeSkill ? 'page' : undefined}
            onClick={() => {
              actions.clearActiveSkill()
              props.onOpenJob?.(base.selectedJobId)
            }}
          >
            {graph.resolvedJobName}
          </button>
        </>
      )}
      {actions.activeSkill && (
        <>
          <span aria-hidden="true">›</span>
          <button type="button" aria-current="page" onClick={actions.clearActiveSkill}>
            {actions.activeSkill.label}
          </button>
        </>
      )}
    </nav>
  )
}

function SkillSource({ controller }: { controller: GraphExplorerController }) {
  const { actions, graph } = controller

  return (
    <div className="graph-explorer__source-content">
      <div className="graph-explorer__source-heading">
        <span>技能点入口</span>
        {graph.snapshot !== null && <small>{graph.skillNodes.length} 项</small>}
      </div>
      {graph.loading && (
        <ResourceFeedback tone="loading">正在读取技能节点……</ResourceFeedback>
      )}
      {graph.snapshot !== null && graph.skillNodes.length === 0 && (
        <ResourceEmpty
          headingLevel={4}
          title="当前岗位没有技能点"
          description="图谱投影暂未返回可下钻的技能节点。"
        />
      )}
      {graph.skillNodes.length > 0 && (
        <ul className="graph-explorer__drilldown-list graph-explorer__skill-list">
          {graph.skillNodes.map((skill) => (
            <li key={skill.id}>
              <button
                type="button"
                className={actions.activeSkill?.id === skill.id ? 'is-selected' : undefined}
                aria-pressed={actions.activeSkill?.id === skill.id}
                onClick={() => actions.handleSkillSelect(skill)}
              >
                <strong>{skill.label}</strong>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function GraphSource({ controller }: { controller: GraphExplorerController }) {
  const { actions, base, jobs } = controller
  if (base.graphSource === 'job') return <SkillSource controller={controller} />

  return (
    <GraphJobPicker
      query={jobs.jobListQuery}
      onQueryChange={jobs.setJobListQuery}
      appliedQuery={jobs.appliedQuery}
      page={jobs.page}
      isLoading={jobs.loading}
      hasFailed={jobs.failed}
      error={jobs.jobsQuery.error}
      onRetry={() => { void jobs.jobsQuery.refetch() }}
      selectedJobId={base.selectedJobId}
      onSelectJob={actions.handleJobSelect}
      onChangePage={jobs.setJobPage}
    />
  )
}

function ManualFieldQuery({ controller }: { controller: GraphExplorerController }) {
  const { actions } = controller
  return (
    <details className="graph-explorer__advanced">
      <summary>按领域代码直达</summary>
      <form onSubmit={actions.handleManualSubmit}>
        <label>
          <span>领域代码</span>
          <input
            value={actions.manualIdentifier}
            placeholder="例如 artificial_intelligence"
            onChange={(event) => {
              actions.setManualIdentifier(event.target.value)
              actions.setManualError('')
            }}
          />
        </label>
        <button type="submit">打开实时切片</button>
      </form>
      {actions.manualError && (
        <p className="graph-explorer__form-error" role="alert">{actions.manualError}</p>
      )}
    </details>
  )
}

export function GraphExplorerSidebar({
  controller,
}: { controller: GraphExplorerController }) {
  const { base, graph } = controller
  return (
    <aside className="graph-explorer__sidebar" aria-label="图谱下钻导航">
      <section className="graph-explorer__panel" aria-labelledby="graph-source-heading">
        <header className="graph-explorer__panel-heading">
          <div>
            <span>{base.graphSource === 'field' ? '岗位下钻' : '技能下钻'}</span>
            <h3 id="graph-source-heading">
              {base.graphSource === 'field' ? '选择岗位' : '选择技能点'}
            </h3>
          </div>
          <small>
            {base.graphSource === 'field' ? graph.resolvedFieldName : graph.resolvedJobName}
          </small>
        </header>
        <GraphSource controller={controller} />
        {base.fieldsFailed && (
          <GraphApiErrorNotice
            error={base.fieldsQuery.error}
            classifyOptions={{ resource: '领域' }}
            onRetry={() => { void base.fieldsQuery.refetch() }}
          />
        )}
        <ManualFieldQuery controller={controller} />
      </section>
    </aside>
  )
}
