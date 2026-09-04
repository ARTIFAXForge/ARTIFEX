import { act, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { useGraphRoute } from './useGraphRoute'

describe('useGraphRoute 原子路由更新', () => {
  it('聚焦节点时在同一次提交里写入焦点并清掉搜索词', () => {
    const navigate = vi.fn()
    const { result } = renderHook(() => useGraphRoute({
      section: 'graphs',
      graphLive: true,
      graphField: 'ai',
      graphQuery: {
        view: 'table',
        q: 'Python',
        pivot: 'job_old',
        sel: 'skill_old',
      },
    }, navigate))

    act(() => result.current.setFocus({
      pivot: 'job_new',
      selection: 'skill_new',
    }))

    expect(navigate).toHaveBeenCalledTimes(1)
    expect(navigate).toHaveBeenCalledWith({
      section: 'graphs',
      graphLive: true,
      graphField: 'ai',
      graphQuery: {
        view: 'table',
        pivot: 'job_new',
        sel: 'skill_new',
      },
    }, { replace: false })
  })

  it('切换领域时在同一次提交里丢掉旧岗位关键词', () => {
    const navigate = vi.fn()
    const { result } = renderHook(() => useGraphRoute({
      section: 'graphs',
      graphLive: true,
      graphField: 'ai',
      graphQuery: {
        view: 'table',
        jobq: '旧领域岗位',
        pivot: 'job_old',
        sel: 'skill_old',
      },
    }, navigate))

    act(() => result.current.openField('robotics'))

    expect(navigate).toHaveBeenCalledTimes(1)
    expect(navigate).toHaveBeenCalledWith({
      section: 'graphs',
      graphLive: true,
      graphField: 'robotics',
      graphQuery: { view: 'table' },
    })
  })
})
