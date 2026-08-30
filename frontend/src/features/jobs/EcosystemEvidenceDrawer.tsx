import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { ResourceDrawer, ResourceFeedback } from '../../components/workspace/ResourceWorkspace.tsx'
import { getEcosystemTrendEvidence, type EcosystemTrendEvidence } from './api.ts'

type DrawerState =
  | { status: 'loading' }
  | { status: 'success'; data: EcosystemTrendEvidence }
  | { status: 'error'; message: string }

export type EcosystemEvidenceDrawerProps = {
  evidenceId: string
  topicName: string
  onClose: () => void
}

function describeError(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 404) return '这条证据已经不在库里，可能随采集轮换被清理。'
    return error.message
  }
  if (error instanceof Error) return error.message
  return '证据读取失败'
}

function formatDateTime(value: string | null): string {
  if (!value) return '未记录'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString('zh-CN')
}

/**
 * 生态证据原文抽屉。
 *
 * 热榜主题只带 evidence_id，页面上「某个技术在涨」因此是一句无法核对的断言。
 * 这里把 `GET /ecosystem-trends/evidence/{id}` 的原文、出处、采集时间摊开，
 * 让判断可以回到源头——这是幻觉防控里最便宜也最有效的一环。
 */
export function EcosystemEvidenceDrawer({
  evidenceId,
  topicName,
  onClose,
}: EcosystemEvidenceDrawerProps) {
  const [state, setState] = useState<DrawerState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false

    getEcosystemTrendEvidence(evidenceId, controller.signal).then(
      (data) => {
        if (!cancelled) setState({ status: 'success', data })
      },
      (error: unknown) => {
        if (cancelled || controller.signal.aborted) return
        setState({ status: 'error', message: describeError(error) })
      },
    )

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [evidenceId])

  return (
    <ResourceDrawer eyebrow="技术热点" title={`证据原文 · ${topicName}`} onClose={onClose}>
      {state.status === 'loading' && (
        <ResourceFeedback tone="loading" title="正在读取证据">请稍候</ResourceFeedback>
      )}
      {state.status === 'error' && (
        <ResourceFeedback tone="error" title="证据不可用">{state.message}</ResourceFeedback>
      )}
      {state.status === 'success' && (
        <article className="jobs-evidence">
          <h3>{state.data.title || '（无标题）'}</h3>

          <dl className="jobs-evidence__facts">
            <div><dt>来源类型</dt><dd>{state.data.source_type}</dd></div>
            <div><dt>来源角色</dt><dd>{state.data.source_role}</dd></div>
            <div><dt>发布时间</dt><dd>{formatDateTime(state.data.published_at)}</dd></div>
            <div><dt>采集时间</dt><dd>{formatDateTime(state.data.collected_at)}</dd></div>
            <div><dt>时间窗</dt><dd>{state.data.time_window}</dd></div>
            <div><dt>来源权重</dt><dd>{state.data.source_weight.toFixed(2)}</dd></div>
          </dl>

          {state.data.tags.length > 0 && (
            <p className="jobs-evidence__tags">
              {state.data.tags.map((tag) => <span key={tag}>{tag}</span>)}
            </p>
          )}

          <section>
            <h4>原文</h4>
            <p className="jobs-evidence__raw">{state.data.raw_text || '这条证据没有留存正文。'}</p>
          </section>

          <section>
            <h4>出处</h4>
            {/*
              外链一律 noopener noreferrer：证据来自外部站点，不能让它拿到 window.opener，
              也不该把工作台地址当 referrer 送出去。
            */}
            <a
              className="jobs-evidence__link"
              href={state.data.canonical_url || state.data.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              {state.data.canonical_url || state.data.url}
            </a>
            <p className="jobs-evidence__digest">
              内容摘要 <code>{state.data.content_digest.slice(0, 16)}…</code>
            </p>
          </section>
        </article>
      )}
    </ResourceDrawer>
  )
}
