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
      return '岗位状态已发生变化，本次备注未保存。请刷新后重试。'
    }
    return error.message
  }

  if (error instanceof TypeError) return '岗位服务暂不可用，请稍后重试'
  if (error instanceof Error) return error.message
  return '岗位服务发生未知错误'
}
