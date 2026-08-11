import { ApiRequestError } from '../../api/client.ts'
import {
  getOccupationField,
  type OccupationField,
} from '../fields/api.ts'
import type { WorkspaceRole } from '../auth/api.ts'
import type { ReviewResourceType } from './api'

export type OccupationFieldDetailLoadState =
  | { status: 'loading'; requestKey: string }
  | { status: 'success'; requestKey: string; data: OccupationField }
  | { status: 'error'; requestKey: string; message: string }

export type OccupationFieldDetailRequest = (
  code: string,
  signal?: AbortSignal,
) => Promise<OccupationField>

export type OccupationFieldDetailStateListener = (
  state: OccupationFieldDetailLoadState,
) => void

export type ReviewMissingDetail = {
  title: string
  description: string
}

export type ReviewDetailTab = 'summary' | 'audit'

export function shouldLoadOccupationFieldDetail(
  resourceType: ReviewResourceType,
): boolean {
  return resourceType === 'occupation_field'
}

export function canViewReviewAudit(
  role: WorkspaceRole | null | undefined,
): boolean {
  return role === 'owner' || role === 'admin'
}

export function shouldLoadReviewAudit(
  role: WorkspaceRole | null | undefined,
  hasSelectedItem: boolean,
  isMineView: boolean,
): boolean {
  return canViewReviewAudit(role) && hasSelectedItem && !isMineView
}

export function getReviewDetailTabForRole(
  tab: ReviewDetailTab,
  role: WorkspaceRole | null | undefined,
): ReviewDetailTab {
  return tab === 'audit' && !canViewReviewAudit(role) ? 'summary' : tab
}

export function getReviewMissingDetail(
  resourceType: ReviewResourceType,
): ReviewMissingDetail | null {
  if (resourceType === 'job_version') {
    return {
      title: '暂无可展示的版本详情',
      description: '当前记录尚未提供对应版本的详情数据。',
    }
  }

  if (resourceType === 'skill') {
    return {
      title: '暂无可展示的技能详情',
      description: '当前记录尚未提供对应技能的详情数据。',
    }
  }

  return null
}

export function getOccupationFieldDetailErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError && error.status === 404) {
    return '没有找到该领域，可能已经被移除或暂不可访问。'
  }

  if (error instanceof ApiRequestError && error.status === 0) {
    return '无法连接领域服务，请检查服务是否已启动。'
  }

  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接领域服务，请检查服务是否已启动。'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载领域详情时发生未知错误。'
}

export function createOccupationFieldDetailLoader(
  request: OccupationFieldDetailRequest = getOccupationField,
) {
  let requestGeneration = 0
  let activeController: AbortController | null = null

  function cancel() {
    requestGeneration += 1
    activeController?.abort()
    activeController = null
  }

  function load(
    requestKey: string,
    code: string,
    onState: OccupationFieldDetailStateListener,
  ): () => void {
    cancel()
    const generation = requestGeneration
    const controller = new AbortController()
    activeController = controller

    onState({ status: 'loading', requestKey })

    void request(code, controller.signal)
      .then((data) => {
        if (
          controller.signal.aborted ||
          generation !== requestGeneration
        ) {
          return
        }

        onState({ status: 'success', requestKey, data })
      })
      .catch((error: unknown) => {
        if (
          controller.signal.aborted ||
          generation !== requestGeneration
        ) {
          return
        }

        onState({
          status: 'error',
          requestKey,
          message: getOccupationFieldDetailErrorMessage(error),
        })
      })

    return () => {
      if (generation === requestGeneration) {
        cancel()
        return
      }

      controller.abort()
    }
  }

  return { cancel, load }
}
