import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { ResourceFeedback } from '../../components/workspace/ResourceWorkspace.tsx'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import { getJobEvolutionProfile, type CapabilityProfile } from './api.ts'

type PanelState =
  | { status: 'loading' }
  | { status: 'success'; data: CapabilityProfile }
  | { status: 'absent' }
  | { status: 'error'; message: string }

export type CapabilityProfilePanelProps = {
  jobId: string
}

const requirementLabels: Record<string, string> = {
  required: '必备',
  preferred: '加分',
  optional: '可选',
}

const requirementLabelsEn: Record<string, string> = {
  required: 'Required',
  preferred: 'Preferred',
  optional: 'Optional',
}

const trendLabels: Record<string, string> = {
  rising: '上升',
  stable: '稳定',
  declining: '下降',
  new: '新增',
}

const trendLabelsEn: Record<string, string> = {
  rising: 'Rising',
  stable: 'Stable',
  declining: 'Declining',
  new: 'New',
}

function formatConfidence(value: number): string {
  return `${Math.round(value * 100)}%`
}

/**
 * 「更新岗位能力」之前的 Before：当前已发布的能力画像。
 *
 * 没有它的时候，界面只给得出一份优化结果，用户无从判断到底动了什么——而赛题要求
 * 的正是「明确标注新增、删除、修改的能力项」。画像还带 profile_hash 与发布信息，
 * 是这次优化基于哪一版的凭据。
 */
export function CapabilityProfilePanel({ jobId }: CapabilityProfilePanelProps) {
  const { english, text } = useUiLanguage()
  const [state, setState] = useState<PanelState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false

    getJobEvolutionProfile(jobId, controller.signal).then(
      (data) => {
        if (cancelled) return
        // 从未发布过画像的岗位不是错误，是一个正常的起点。
        setState(data.items.length === 0 && data.version === null
          ? { status: 'absent' }
          : { status: 'success', data })
      },
      (error: unknown) => {
        if (cancelled || controller.signal.aborted) return
        if (error instanceof ApiRequestError && error.status === 404) {
          setState({ status: 'absent' })
          return
        }
        setState({
          status: 'error',
          message: error instanceof Error ? error.message : text('能力画像读取失败', 'Could not load capability profile'),
        })
      },
    )

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [jobId, text])

  if (state.status === 'loading') {
    return (
      <div className="jobs-page__optimization-block">
        <strong>{text('当前已发布能力画像', 'Current published capability profile')}</strong>
        <p className="jobs-profile__note">{text('正在读取…', 'Loading…')}</p>
      </div>
    )
  }

  if (state.status === 'absent') {
    return (
      <div className="jobs-page__optimization-block">
        <strong>{text('当前已发布能力画像', 'Current published capability profile')}</strong>
        <p className="jobs-profile__note">
          {text('这个岗位还没有发布过能力画像。本次优化的结果将成为第一版。', 'This job has no published capability profile yet. The optimization result will become the first version.')}
        </p>
      </div>
    )
  }

  if (state.status === 'error') {
    return (
      <ResourceFeedback tone="error" title={text('能力画像不可用', 'Capability profile unavailable')}>{state.message}</ResourceFeedback>
    )
  }

  const { data } = state

  return (
    <div className="jobs-page__optimization-block">
      <strong>{text(`当前已发布能力画像（${data.items.length} 项）`, `Current published capability profile (${data.items.length} items)`)}</strong>
      <p className="jobs-profile__meta">
        {data.version !== null && <>{text('版本', 'Version')} v{data.version} · </>}
        {data.published_at
          ? text(`发布于 ${new Date(data.published_at).toLocaleString('zh-CN')}`, `Published ${new Date(data.published_at).toLocaleString('en-US')}`)
          : text('发布时间未记录', 'Publish time not recorded')}
        {data.profile_hash && <> · <code>{data.profile_hash.slice(0, 12)}…</code></>}
      </p>
      {data.publish_note && <p className="jobs-profile__note">{data.publish_note}</p>}
      <ul className="jobs-profile__items">
        {data.items.map((item) => (
          <li key={`${item.item_type}:${item.item_id}`}>
            <strong>{item.name}</strong>
            <small>
              {(english ? requirementLabelsEn : requirementLabels)[item.requirement_level] ?? item.requirement_level}
              {' · '}
              {(english ? trendLabelsEn : trendLabels)[item.trend_state] ?? item.trend_state}
              {text(' · 置信度 ', ' · Confidence ')}
              {formatConfidence(item.confidence)}
            </small>
          </li>
        ))}
      </ul>
    </div>
  )
}
