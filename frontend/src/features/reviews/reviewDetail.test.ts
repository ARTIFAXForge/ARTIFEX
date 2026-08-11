import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { ApiRequestError } from '../../api/client.ts'
import type { OccupationField } from '../fields/api.ts'
import {
  canViewReviewAudit,
  createOccupationFieldDetailLoader,
  getReviewDetailTabForRole,
  getReviewMissingDetail,
  shouldLoadOccupationFieldDetail,
  shouldLoadReviewAudit,
} from './reviewDetail.ts'

function field(code: string, description: string | null = '领域说明'):
  OccupationField {
  return {
    code,
    display_name: `${code} 显示名称`,
    description,
    status: 'published',
  }
}

function nextTick(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0))
}

describe('review detail data boundaries', () => {
  it('loads the real occupation field detail through the existing detail request', async () => {
    const requestedCodes: string[] = []
    const states: Array<{ status: string; requestKey?: string; data?: OccupationField }> = []
    const loader = createOccupationFieldDetailLoader(async (code) => {
      requestedCodes.push(code)
      return field(code, null)
    })

    loader.load('occupation_field:artificial_intelligence', 'artificial_intelligence', (state) => {
      states.push(state)
    })
    await nextTick()

    assert.deepEqual(requestedCodes, ['artificial_intelligence'])
    assert.equal(states[0]?.status, 'loading')
    assert.equal(states[1]?.status, 'success')
    assert.equal(states[1]?.data?.display_name, 'artificial_intelligence 显示名称')
    assert.equal(states[1]?.data?.description, null)
  })

  it('covers loading, 404, network failure, and retry states', async () => {
    const failureStates: Array<{ status: string; message?: string }> = []
    const notFoundLoader = createOccupationFieldDetailLoader(async () => {
      throw new ApiRequestError(404, 'OCCUPATION_FIELD_NOT_FOUND', '领域不存在')
    })

    notFoundLoader.load('occupation_field:missing', 'missing', (state) => {
      failureStates.push(state)
    })
    await nextTick()

    assert.equal(failureStates[0]?.status, 'loading')
    assert.match(failureStates[1]?.message ?? '', /没有找到该领域/)

    const networkLoader = createOccupationFieldDetailLoader(async () => {
      throw new ApiRequestError(0, 'NETWORK_ERROR', '无法连接服务，请检查网络后重试')
    })
    networkLoader.load('occupation_field:network', 'network', (state) => {
      failureStates.push(state)
    })
    await nextTick()
    assert.match(failureStates.at(-1)?.message ?? '', /无法连接领域服务/)

    let attempts = 0
    const retryStates: Array<{ status: string; data?: OccupationField }> = []
    const retryLoader = createOccupationFieldDetailLoader(async (code) => {
      attempts += 1
      if (attempts === 1) {
        throw new Error('temporary failure')
      }
      return field(code)
    })

    retryLoader.load('occupation_field:retry', 'retry', (state) => {
      retryStates.push(state)
    })
    await nextTick()
    retryLoader.load('occupation_field:retry', 'retry', (state) => {
      retryStates.push(state)
    })
    await nextTick()

    assert.equal(attempts, 2)
    assert.equal(retryStates.at(-1)?.status, 'success')
    assert.equal(retryStates.at(-1)?.data?.code, 'retry')
  })

  it('ignores an old response after a fast switch to another occupation field', async () => {
    const pending = new Map<string, (data: OccupationField) => void>()
    const signals = new Map<string, AbortSignal | undefined>()
    const states: Array<{ status: string; requestKey?: string; data?: OccupationField }> = []
    const loader = createOccupationFieldDetailLoader((code, signal) => {
      signals.set(code, signal)
      return new Promise<OccupationField>((resolve) => {
        pending.set(code, resolve)
      })
    })

    loader.load('occupation_field:old', 'old', (state) => states.push(state))
    loader.load('occupation_field:new', 'new', (state) => states.push(state))
    pending.get('old')?.(field('old'))
    await nextTick()
    pending.get('new')?.(field('new'))
    await nextTick()

    assert.equal(signals.get('old')?.aborted, true)
    assert.deepEqual(
      states.filter((state) => state.status === 'success'),
      [{ status: 'success', requestKey: 'occupation_field:new', data: field('new') }],
    )
  })

  it('does not create a detail request for job versions or skills', () => {
    assert.equal(shouldLoadOccupationFieldDetail('job_version'), false)
    assert.equal(shouldLoadOccupationFieldDetail('skill'), false)
    assert.deepEqual(getReviewMissingDetail('job_version'), {
      title: '暂无可展示的版本详情',
      description: '当前记录尚未提供对应版本的详情数据。',
    })
    assert.deepEqual(getReviewMissingDetail('skill'), {
      title: '暂无可展示的技能详情',
      description: '当前记录尚未提供对应技能的详情数据。',
    })
  })
})

describe('review audit visibility', () => {
  it('shows audit only to owner and admin', () => {
    assert.equal(canViewReviewAudit('owner'), true)
    assert.equal(canViewReviewAudit('admin'), true)

    for (const role of ['data_manager', 'reviewer', 'analyst', 'viewer'] as const) {
      assert.equal(canViewReviewAudit(role), false, role)
    }

    assert.equal(shouldLoadReviewAudit('owner', true, false), true)
    assert.equal(shouldLoadReviewAudit('admin', true, false), true)
    assert.equal(shouldLoadReviewAudit('reviewer', true, false), false)
    assert.equal(shouldLoadReviewAudit('viewer', true, false), false)
    assert.equal(shouldLoadReviewAudit('owner', false, false), false)
    assert.equal(shouldLoadReviewAudit('owner', true, true), false)
  })

  it('returns to summary when a workspace switch removes audit permission', () => {
    assert.equal(getReviewDetailTabForRole('audit', 'owner'), 'audit')
    assert.equal(getReviewDetailTabForRole('audit', 'admin'), 'audit')
    assert.equal(getReviewDetailTabForRole('audit', 'reviewer'), 'summary')
    assert.equal(getReviewDetailTabForRole('summary', 'viewer'), 'summary')
  })
})
