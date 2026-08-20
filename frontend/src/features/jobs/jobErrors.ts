import { ApiRequestError } from '../../api/client.ts'

export function isJobConflict(error: unknown): boolean {
  return (
    error instanceof ApiRequestError &&
    (error.status === 409 || error.code === 'JOB_CONFLICT')
  )
}

export function getJobErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'JOB_CONFLICT') {
      return '岗位状态已发生变化，本次备注没有覆盖服务端内容。请刷新后重试。'
    }
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) return '无法连接岗位服务，请确认后端服务已启动'
  if (error instanceof Error) return error.message
  return '岗位服务发生未知错误'
}
