import { Search, X } from 'lucide-react'

import {
  ResourceEmpty,
  ResourceFeedback,
} from '../../components/workspace/ResourceWorkspace'
import { getJobLevelLabel } from '../../components/graph/model'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphsDialog } from './GraphsDialog'
import type { JobDirectController } from './useJobDirect'
import { useUiLanguage } from '../../i18n/uiLanguage'
import { graphJobLevelLabel } from './graphI18n'

function JobDirectResult({ controller }: { controller: JobDirectController }) {
  const { english, text } = useUiLanguage()
  const { state } = controller
  if (state.status === 'loading') {
    return <ResourceFeedback tone="loading">{text('正在搜索岗位……', 'Searching jobs…')}</ResourceFeedback>
  }
  if (state.status === 'invalid') {
    return (
      <ResourceFeedback tone="error" title={text('岗位直达失败', 'Direct job search failed')}>
        {state.message}
      </ResourceFeedback>
    )
  }
  if (state.status === 'error') {
    return (
      <GraphApiErrorNotice
        error={state.error}
        classifyOptions={{ resource: text('岗位搜索', 'job search') }}
        onRetry={() => { void controller.runSearch() }}
      />
    )
  }
  if (state.status !== 'success') return null
  if (state.items.length === 0) {
    return (
      <ResourceEmpty
        headingLevel={3}
        title={text('没有匹配岗位', 'No matching jobs')}
        description={text('调整名称关键词后重试。', 'Try another name keyword.')}
      />
    )
  }
  return (
    <ul className="graphs-job-direct-results" aria-label={text('岗位搜索结果', 'Job search results')}>
      {state.items.map((job) => (
        <li key={job.job_id}>
          <button type="button" onClick={() => controller.navigateToJob(job.job_id)}>
            <strong>{job.job_name || text('未命名岗位', 'Untitled job')}</strong>
            <span>{job.field} · {graphJobLevelLabel(job.level, getJobLevelLabel(job.level), english)}</span>
          </button>
        </li>
      ))}
    </ul>
  )
}

export function JobDirectDialog({ controller }: { controller: JobDirectController }) {
  const { text } = useUiLanguage()
  const { close, inputRef, isOpen, query, state, submit } = controller
  return (
    <GraphsDialog
      open={isOpen}
      className="graphs-action-dialog graphs-job-direct-dialog"
      labelledBy="graphs-job-direct-title"
      initialFocusRef={inputRef}
      onRequestClose={close}
    >
      <article className="graphs-action-dialog__body">
        <header>
          <div><h2 id="graphs-job-direct-title">{text('岗位直达', 'Go to job')}</h2></div>
          <button type="button" aria-label={text('关闭岗位直达', 'Close direct job search')} onClick={close}>
            <X size={17} aria-hidden="true" />
          </button>
        </header>
        <form className="graphs-job-direct-form" onSubmit={submit}>
          <label>
            <span>{text('岗位名称', 'Job name')}</span>
            <input
              ref={inputRef}
              value={query}
              placeholder={text('例如 机审策略', 'For example, Risk Strategy')}
              onChange={(event) => controller.changeQuery(event.target.value)}
            />
          </label>
          <div className="graphs-dialog-actions">
            <button
              type="submit"
              className="is-primary"
              disabled={state.status === 'loading'}
            >
              <Search size={14} aria-hidden="true" />
              {state.status === 'loading' ? text('搜索中…', 'Searching…') : text('搜索名称', 'Search')}
            </button>
          </div>
        </form>
        <JobDirectResult controller={controller} />
      </article>
    </GraphsDialog>
  )
}
