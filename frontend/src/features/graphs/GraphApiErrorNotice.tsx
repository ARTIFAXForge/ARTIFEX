/**
 * 图谱页共用的错误呈现。
 *
 * 三件事以前全丢了，这里一次性补齐：
 * - **出口**：404 不再是一堵没有按钮的墙，出口由调用点注入（分类层不认识路由）
 * - **429 倒计时**：`Retry-After` 已经解析好了，重试按钮必须禁用并倒数，
 *   而不是让用户盲目狂点
 * - **requestId**：把页面上的报错和服务端日志对上，值班同学才查得动
 *
 * 分类本身在 `shared/errors/apiError.ts`，这里只负责渲染。
 */

import { RefreshCw } from 'lucide-react'
import type { ReactNode } from 'react'
import { ResourceFeedback } from '../../components/workspace/ResourceWorkspace.tsx'
import {
  classifyApiError,
  type ApiErrorTone,
  type ClassifyApiErrorOptions,
} from '../../shared/errors/apiError.ts'
import { useRetryCountdown } from './useRetryCountdown.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

/** `rw-feedback` 只有 error / success / notice 三种皮肤，warning 与 info 都落到 notice。 */
function toFeedbackTone(tone: ApiErrorTone): 'error' | 'notice' {
  return tone === 'error' ? 'error' : 'notice'
}

type RetryButtonProps = {
  label: string
  retryAfterSeconds: number | null
  onRetry: () => void
}

/**
 * 429 的冷却期内按钮必须是禁用的并且在倒数：`Retry-After` 早就解析好了，
 * 不用它就等于让用户对着一个必然再失败一次的按钮猛点。
 *
 * 调用点用 `key={retryAfterSeconds}` 挂载它，秒数变化即重新计时。
 */
function RetryButton({ label, retryAfterSeconds, onRetry }: RetryButtonProps) {
  const { text } = useUiLanguage()
  const remaining = useRetryCountdown(retryAfterSeconds)
  const cooling = remaining > 0

  return (
    <button
      className="rw-button"
      type="button"
      disabled={cooling}
      onClick={onRetry}
    >
      <RefreshCw size={15} aria-hidden="true" />
      {cooling ? `${label}${text(`（${remaining} 秒后）`, ` (${remaining}s)`)}` : label}
    </button>
  )
}

export type GraphApiErrorNoticeProps = {
  error: unknown
  /** 传给 `classifyApiError`：资源名、资源语义、404 出口。 */
  classifyOptions?: ClassifyApiErrorOptions
  /** 有它才渲染重试 / 重新加载按钮；没有就只剩说明文字。 */
  onRetry?: () => void
  /**
   * 页面自己的出口，排在分类出口之后。分类层只认识「重试 / 重新加载 / 重新登录 /
   * 跳某个 href」，而「岗位直达」这类是本页独有的旁路，只有调用点知道。
   */
  extraActions?: ReactNode
}

export function GraphApiErrorNotice({
  error,
  classifyOptions = {},
  onRetry,
  extraActions,
}: GraphApiErrorNoticeProps) {
  const { locale, text } = useUiLanguage()
  const classified = classifyApiError(error, { ...classifyOptions, locale })
  const retryLabel = classified.actions.find(
    (action) => action.kind === 'retry' || action.kind === 'reload',
  )?.label

  return (
    <ResourceFeedback
      tone={toFeedbackTone(classified.tone)}
      title={classified.title}
      action={
        <div className="rw-inline-actions">
          {onRetry && retryLabel && (
            <RetryButton
              key={classified.retryAfterSeconds ?? 'ready'}
              label={retryLabel}
              retryAfterSeconds={classified.retryAfterSeconds}
              onRetry={onRetry}
            />
          )}
          {classified.actions
            .filter((action) => action.kind === 'navigate' && action.href)
            .map((action) => (
              <a
                className="rw-button"
                key={`${action.kind}:${action.href ?? ''}`}
                href={action.href}
              >
                {action.label}
              </a>
            ))}
          {extraActions}
        </div>
      }
    >
      <span>{classified.detail}</span>
      {classified.requestId && (
        <small>
          {text('请求 ID', 'Request ID')} <code>{classified.requestId}</code>
          {text('，报障时带上它即可定位服务端日志', '. Include it when reporting the issue so server logs can be located.')}
        </small>
      )}
    </ResourceFeedback>
  )
}
