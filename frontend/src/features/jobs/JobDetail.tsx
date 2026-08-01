import { useEffect, useRef, useState } from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import { getReviewStatusMeta } from '../reviews/reviewPresentation'
import { getJob, type JobDetail as JobDetailData } from './api'
import {
  formatJobPercentage,
  formatJobTimestamp,
  getJobFieldLabel,
  getJobLevelLabel,
} from './jobPresentation'

type JobDetailProps = {
  jobId: string
  onClose: () => void
}

type JobDetailState =
  | { status: 'loading'; jobId: string }
  | { status: 'success'; jobId: string; data: JobDetailData }
  | { status: 'error'; jobId: string; message: string }

function getJobDetailErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError && error.status === 404) {
    return '没有找到该岗位，它可能已被移除或岗位标识已经失效'
  }

  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
  }

  if (error instanceof TypeError) {
    return '无法连接岗位服务，请确认共享服务或后端已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载岗位详情时发生未知错误'
}

export function JobDetail({ jobId, onClose }: JobDetailProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<JobDetailState>({
    status: 'loading',
    jobId,
  })

  useEffect(() => {
    const dialog = dialogRef.current

    if (dialog && !dialog.open) {
      dialog.showModal()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()

    void getJob(jobId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ status: 'success', jobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            jobId,
            message: getJobDetailErrorMessage(error),
          })
        }
      })

    return () => controller.abort()
  }, [jobId, requestVersion])

  const visibleState: JobDetailState =
    state.jobId === jobId
      ? state
      : { status: 'loading', jobId }
  const statusMeta =
    visibleState.status === 'success'
      ? getReviewStatusMeta(
          visibleState.data.review_status ?? visibleState.data.status,
        )
      : null

  return (
    <dialog
      ref={dialogRef}
      className="job-detail"
      aria-labelledby="job-detail-heading"
      onClose={onClose}
    >
      <article className="job-detail__panel">
        <header className="job-detail__header">
          <div>
            <p>岗位详情</p>
            <h2 id="job-detail-heading">
              {visibleState.status === 'success'
                ? visibleState.data.job_name
                : '岗位信息'}
            </h2>
          </div>
          <button
            type="button"
            onClick={() => dialogRef.current?.close()}
          >
            关闭
          </button>
        </header>

        <div className="job-detail__identity">
          <span>岗位 ID</span>
          <code>{jobId}</code>
        </div>

        {visibleState.status === 'loading' && (
          <p className="job-detail__loading" role="status">
            正在加载岗位详情……
          </p>
        )}

        {visibleState.status === 'error' && (
          <div className="job-detail__error">
            <p role="alert">无法加载岗位详情：{visibleState.message}</p>
            <button
              type="button"
              onClick={() => {
                setState({ status: 'loading', jobId })
                setRequestVersion((version) => version + 1)
              }}
            >
              重新加载
            </button>
          </div>
        )}

        {visibleState.status === 'success' && statusMeta && (
          <div className="job-detail__content">
            <section aria-labelledby="job-detail-overview-heading">
              <div className="job-detail__section-heading">
                <h3 id="job-detail-overview-heading">基本信息</h3>
                <span
                  className={`job-status job-status--${statusMeta.tone}`}
                >
                  {statusMeta.label}
                </span>
              </div>
              <dl className="job-detail__overview">
                <div>
                  <dt>规范名称</dt>
                  <dd>{visibleState.data.normalized_name}</dd>
                </div>
                <div>
                  <dt>领域</dt>
                  <dd>{getJobFieldLabel(visibleState.data.field)}</dd>
                </div>
                <div>
                  <dt>级别</dt>
                  <dd>{getJobLevelLabel(visibleState.data.level)}</dd>
                </div>
                <div>
                  <dt>版本</dt>
                  <dd>v{visibleState.data.version}</dd>
                </div>
                <div>
                  <dt>置信度</dt>
                  <dd>{formatJobPercentage(visibleState.data.confidence)}</dd>
                </div>
                <div>
                  <dt>更新时间</dt>
                  <dd>{formatJobTimestamp(visibleState.data.updated_at)}</dd>
                </div>
              </dl>
              <div className="job-detail__version-id">
                <span>版本 ID</span>
                <code>{visibleState.data.job_version_id}</code>
              </div>
            </section>

            <section aria-labelledby="job-detail-definition-heading">
              <h3 id="job-detail-definition-heading">岗位定义</h3>
              <p className="job-detail__definition">
                {visibleState.data.definition || '暂无岗位定义'}
              </p>
              {visibleState.data.change_reason && (
                <p className="job-detail__change-reason">
                  <strong>版本说明：</strong>
                  {visibleState.data.change_reason}
                </p>
              )}
            </section>

            <section aria-labelledby="job-detail-responsibilities-heading">
              <h3 id="job-detail-responsibilities-heading">核心职责</h3>
              {visibleState.data.core_responsibilities.length === 0 ? (
                <p className="job-detail__empty">暂无核心职责</p>
              ) : (
                <ol className="job-detail__ordered-list">
                  {visibleState.data.core_responsibilities.map(
                    (responsibility, index) => (
                      <li key={`${index}-${responsibility}`}>
                        {responsibility}
                      </li>
                    ),
                  )}
                </ol>
              )}
            </section>

            <section aria-labelledby="job-detail-scenarios-heading">
              <h3 id="job-detail-scenarios-heading">应用场景</h3>
              {visibleState.data.application_scenarios.length === 0 ? (
                <p className="job-detail__empty">暂无应用场景</p>
              ) : (
                <ul className="job-detail__tag-list">
                  {visibleState.data.application_scenarios.map(
                    (scenario, index) => (
                      <li key={`${index}-${scenario}`}>{scenario}</li>
                    ),
                  )}
                </ul>
              )}
            </section>

            <section aria-labelledby="job-detail-required-skills-heading">
              <h3 id="job-detail-required-skills-heading">必需技能</h3>
              <JobSkillList skills={visibleState.data.required_skills} />
            </section>

            <section aria-labelledby="job-detail-preferred-skills-heading">
              <h3 id="job-detail-preferred-skills-heading">优先技能</h3>
              <JobSkillList skills={visibleState.data.preferred_skills} />
            </section>

            <footer className="job-detail__footer">
              <span>当前页面为只读视图，不会修改岗位或审核状态。</span>
              {visibleState.data.created_at && (
                <small>
                  创建时间：{formatJobTimestamp(visibleState.data.created_at)}
                </small>
              )}
            </footer>
          </div>
        )}
      </article>
    </dialog>
  )
}

function JobSkillList({
  skills,
}: {
  skills: JobDetailData['required_skills']
}) {
  if (skills.length === 0) {
    return <p className="job-detail__empty">暂无技能条目</p>
  }

  return (
    <ul className="job-detail__skill-list">
      {skills.map((skill) => (
        <li key={skill.skill_id}>
          <div>
            <strong>{skill.skill_name}</strong>
            <code>{skill.skill_id}</code>
          </div>
          <dl>
            <div>
              <dt>权重</dt>
              <dd>{formatJobPercentage(skill.weight)}</dd>
            </div>
            <div>
              <dt>置信度</dt>
              <dd>{formatJobPercentage(skill.confidence)}</dd>
            </div>
            <div>
              <dt>证据</dt>
              <dd>{skill.evidence_ids.length} 条</dd>
            </div>
          </dl>
        </li>
      ))}
    </ul>
  )
}
