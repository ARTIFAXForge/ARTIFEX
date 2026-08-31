import { Search, X } from 'lucide-react'

import {
  ResourceEmpty,
  ResourceFeedback,
} from '../../components/workspace/ResourceWorkspace'
import { getJobLevelLabel } from '../../components/graph/model'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphsDialog } from './GraphsDialog'
import type { JobDirectController } from './useJobDirect'

function JobDirectResult({ controller }: { controller: JobDirectController }) {
  const { state } = controller
  if (state.status === 'loading') {
    return <ResourceFeedback tone="loading">正在搜索岗位……</ResourceFeedback>
  }
  if (state.status === 'invalid') {
    return (
      <ResourceFeedback tone="error" title="岗位直达失败">
        {state.message}
      </ResourceFeedback>
    )
  }
  if (state.status === 'error') {
    return (
      <GraphApiErrorNotice
        error={state.error}
        classifyOptions={{ resource: '岗位搜索' }}
        onRetry={() => { void controller.runSearch() }}
      />
    )
  }
  if (state.status !== 'success') return null
  if (state.items.length === 0) {
    return (
      <ResourceEmpty
        headingLevel={3}
        title="没有匹配岗位"
        description="调整名称关键词后重试。"
      />
    )
  }
  return (
    <ul className="graphs-job-direct-results" aria-label="岗位搜索结果">
      {state.items.map((job) => (
        <li key={job.job_id}>
          <button type="button" onClick={() => controller.navigateToJob(job.job_id)}>
            <strong>{job.job_name || '未命名岗位'}</strong>
            <span>{job.field} · {getJobLevelLabel(job.level)}</span>
          </button>
        </li>
      ))}
    </ul>
  )
}

export function JobDirectDialog({ controller }: { controller: JobDirectController }) {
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
          <div><h2 id="graphs-job-direct-title">岗位直达</h2></div>
          <button type="button" aria-label="关闭岗位直达" onClick={close}>
            <X size={17} aria-hidden="true" />
          </button>
        </header>
        <form className="graphs-job-direct-form" onSubmit={submit}>
          <label>
            <span>岗位名称</span>
            <input
              ref={inputRef}
              value={query}
              placeholder="例如 机审策略"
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
              {state.status === 'loading' ? '搜索中…' : '搜索名称'}
            </button>
          </div>
        </form>
        <JobDirectResult controller={controller} />
      </article>
    </GraphsDialog>
  )
}
