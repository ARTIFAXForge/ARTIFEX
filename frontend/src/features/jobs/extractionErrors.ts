import { ApiRequestError } from '../../api/client.ts'

export type ExtractionMutationErrorKind = 'refresh' | 'retry' | 'other'

export function getExtractionErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 428 || error.code === 'EXTRACTION_REVISION_REQUIRED') {
      return '当前版本号缺失或已过期，请先刷新最新抽取版本后再提交。'
    }

    if (
      error.status === 409 &&
      error.code === 'EXTRACTION_IDEMPOTENCY_CONFLICT'
    ) {
      return '本次提交的幂等键与已有请求冲突，请刷新后重新提交。'
    }

    if (error.status === 409 || error.code === 'EXTRACTION_REVISION_CONFLICT') {
      return '抽取版本已被其他操作更新，本次没有覆盖服务端内容。请刷新后重试。'
    }

    if (error.code === 'EXTRACTION_VALIDATION_FAILED') {
      return `抽取内容未通过服务端校验：${error.message}`
    }

    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) return '无法连接抽取服务，请确认真实后端已启动'
  if (error instanceof Error) return error.message
  return '抽取版本服务发生未知错误'
}

export function getExtractionMutationErrorKind(
  error: unknown,
): ExtractionMutationErrorKind {
  if (!(error instanceof ApiRequestError)) return 'other'
  if (error.status === 428 || error.code === 'EXTRACTION_REVISION_REQUIRED') {
    return 'refresh'
  }
  if (error.status === 409) return 'retry'
  return 'other'
}
