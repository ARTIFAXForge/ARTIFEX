import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { ResourceDrawer, ResourceFeedback } from '../../components/workspace/ResourceWorkspace.tsx'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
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

function describeError(error: unknown, english: boolean): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 404) return english
      ? 'This evidence is no longer in the repository and may have been removed during source rotation.'
      : '这条证据已经不在库里，可能随采集轮换被清理。'
    return error.message
  }
  if (error instanceof Error) return error.message
  return english ? 'Could not load evidence' : '证据读取失败'
}

function formatDateTime(value: string | null, english: boolean): string {
  if (!value) return english ? 'Not recorded' : '未记录'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(english ? 'en-US' : 'zh-CN')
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
  const { english, text } = useUiLanguage()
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
        setState({ status: 'error', message: describeError(error, english) })
      },
    )

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [english, evidenceId])

  return (
    <ResourceDrawer eyebrow={text('技术热点', 'Technology trends')} title={text(`证据原文 · ${topicName}`, `Source evidence · ${topicName}`)} onClose={onClose}>
      {state.status === 'loading' && (
        <ResourceFeedback tone="loading" title={text('正在读取证据', 'Loading evidence')}>{text('请稍候', 'Please wait')}</ResourceFeedback>
      )}
      {state.status === 'error' && (
        <ResourceFeedback tone="error" title={text('证据不可用', 'Evidence unavailable')}>{state.message}</ResourceFeedback>
      )}
      {state.status === 'success' && (
        <article className="jobs-evidence">
          <h3>{state.data.title || text('（无标题）', '(Untitled)')}</h3>

          <dl className="jobs-evidence__facts">
            <div><dt>{text('来源类型', 'Source type')}</dt><dd>{state.data.source_type}</dd></div>
            <div><dt>{text('来源角色', 'Source role')}</dt><dd>{state.data.source_role}</dd></div>
            <div><dt>{text('发布时间', 'Published')}</dt><dd>{formatDateTime(state.data.published_at, english)}</dd></div>
            <div><dt>{text('采集时间', 'Collected')}</dt><dd>{formatDateTime(state.data.collected_at, english)}</dd></div>
            <div><dt>{text('时间窗', 'Time window')}</dt><dd>{state.data.time_window}</dd></div>
            <div><dt>{text('来源权重', 'Source weight')}</dt><dd>{state.data.source_weight.toFixed(2)}</dd></div>
          </dl>

          {state.data.tags.length > 0 && (
            <p className="jobs-evidence__tags">
              {state.data.tags.map((tag) => <span key={tag}>{tag}</span>)}
            </p>
          )}

          <section>
            <h4>{text('原文', 'Source text')}</h4>
            <p className="jobs-evidence__raw">{state.data.raw_text || text('这条证据没有留存正文。', 'No source text was retained for this evidence.')}</p>
          </section>

          <section>
            <h4>{text('出处', 'Source')}</h4>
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
              {text('内容摘要', 'Content digest')} <code>{state.data.content_digest.slice(0, 16)}…</code>
            </p>
          </section>
        </article>
      )}
    </ResourceDrawer>
  )
}
