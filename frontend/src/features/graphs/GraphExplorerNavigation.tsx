import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  ResourceEmpty,
  ResourceFeedback,
} from '../../components/workspace/ResourceWorkspace'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphJobPicker } from './GraphJobPicker'
import type { GraphExplorerController } from './useGraphExplorerController'
import { useUiLanguage } from '../../i18n/uiLanguage'

function FieldSelect({ controller }: { controller: GraphExplorerController }) {
  const { text } = useUiLanguage()
  const { actions, base, graph, props } = controller
  if (!graph.resolvedFieldCode) return null

  return (
    <ThemedSelect
      className="graphs-breadcrumb__field-select"
      aria-label={`${text('选择图谱领域，当前为', 'Select graph field, currently ')}${graph.resolvedFieldName}`}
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
  const { text } = useUiLanguage()
  const fieldSelect = <FieldSelect controller={controller} />

  if (!props.showBreadcrumb) {
    return graph.resolvedFieldCode
      ? <div className="graphs-breadcrumb">{fieldSelect}</div>
      : null
  }

  return (
    <nav className="graphs-breadcrumb" aria-label={text('图谱下钻路径', 'Graph drill-down path')}>
      <button type="button" onClick={props.onOpenOverview}>{text('全景', 'Overview')}</button>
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
      {!actions.activeSkill && base.selectedSkillId && (
        <>
          <span aria-hidden="true">›</span>
          <button type="button" aria-current="page" onClick={() => props.onOpenSkill?.(base.selectedSkillId)}>
            {graph.resolvedSkillName}
          </button>
        </>
      )}
    </nav>
  )
}

function SkillSource({ controller }: { controller: GraphExplorerController }) {
  const { text } = useUiLanguage()
  const { actions, graph } = controller

  return (
    <div className="graph-explorer__source-content">
      <div className="graph-explorer__source-heading">
        <span>{text('技能点入口', 'Skill entry points')}</span>
        {graph.snapshot !== null && <small>{graph.skillNodes.length} {text('项', 'items')}</small>}
      </div>
      {graph.loading && (
        <ResourceFeedback tone="loading">{text('正在读取技能节点……', 'Loading skill nodes…')}</ResourceFeedback>
      )}
      {graph.snapshot !== null && graph.skillNodes.length === 0 && (
        <ResourceEmpty
          headingLevel={4}
          title={text('当前岗位没有技能点', 'This job has no skill nodes')}
          description={text('图谱投影暂未返回可下钻的技能节点。', 'The graph projection returned no skill nodes to explore.')}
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
  if (base.graphSource === 'skill') {
    return (
      <ResourceEmpty
        headingLevel={4}
        title="当前技能中心"
        description="可在画布中选择相邻岗位或技能继续下钻。"
      />
    )
  }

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
  const { text } = useUiLanguage()
  const { actions } = controller
  return (
    <details className="graph-explorer__advanced">
      <summary>{text('按领域代码直达', 'Open by field code')}</summary>
      <form onSubmit={actions.handleManualSubmit}>
        <label>
          <span>{text('领域代码', 'Field code')}</span>
          <input
            value={actions.manualIdentifier}
          placeholder={text('例如 artificial_intelligence', 'Example: artificial_intelligence')}
            onChange={(event) => {
              actions.setManualIdentifier(event.target.value)
              actions.setManualError('')
            }}
          />
        </label>
        <button type="submit">{text('打开实时切片', 'Open live slice')}</button>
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
  const { text } = useUiLanguage()
  return (
    <aside className="graph-explorer__sidebar" aria-label={text('图谱下钻导航', 'Graph drill-down navigation')}>
      <section className="graph-explorer__panel" aria-labelledby="graph-source-heading">
        <header className="graph-explorer__panel-heading">
          <div>
            <span>{base.graphSource === 'field'
              ? text('岗位下钻', 'Job drill-down')
              : base.graphSource === 'skill'
                ? text('技能中心', 'Skill hub')
                : text('技能下钻', 'Skill drill-down')}</span>
            <h3 id="graph-source-heading">
              {base.graphSource === 'field'
                ? text('选择岗位', 'Select a job')
                : base.graphSource === 'skill'
                  ? graph.resolvedSkillName
                  : text('选择技能点', 'Select a skill')}
            </h3>
          </div>
          <small>
            {base.graphSource === 'field'
              ? graph.resolvedFieldName
              : base.graphSource === 'skill' ? '' : graph.resolvedJobName}
          </small>
        </header>
        <GraphSource controller={controller} />
        {base.fieldsFailed && (
          <GraphApiErrorNotice
            error={base.fieldsQuery.error}
            classifyOptions={{ resource: text('领域', 'field') }}
            onRetry={() => { void base.fieldsQuery.refetch() }}
          />
        )}
        <ManualFieldQuery controller={controller} />
      </section>
    </aside>
  )
}
