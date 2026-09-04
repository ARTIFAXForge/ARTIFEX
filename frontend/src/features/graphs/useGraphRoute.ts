import { useMemo } from 'react'

import {
  withGraphViewQuery,
  type GraphViewQuery,
} from '../../components/navigation/graphRouteQuery.ts'
import type { WorkspaceRoute } from '../../components/navigation/workspaceLocation.ts'

/**
 * 图谱工作台的 URL 态。
 *
 * 只做两件事：把 WorkspaceRoute 翻译成「层级 + 切片 + 视图参数」，以及把每一种
 * 交互翻译成一次带历史策略的路由提交。
 *
 * 历史策略是这里唯一的判断：
 * - **换切片 / 换透镜 / 换 pivot / 换 sel → pushState**。它们是「我去了另一个
 *   地方」，用户按后退键期待回到上一个地方。
 * - **调筛选 / 换视图 / 换着色 / 改关键词 → replaceState**。它们是「我把同一个
 *   地方看得更清楚」，每敲一个字符压一条历史会让后退键彻底失效。
 */
export type GraphLevel = 'directory' | 'snapshot' | 'field' | 'job' | 'skill'

export type GraphNavigate = (
  route: WorkspaceRoute,
  options?: { replace?: boolean },
) => void

export type GraphRouteState = {
  level: GraphLevel
  /** 实时切片读的是当前业务图谱，不是快照。界面必须显式标注。 */
  isLive: boolean
  snapshotId: string
  field: string
  jobId: string
  skillId: string
  /**
   * 同一份数据的稳定标识。会话态（展开的节点等）按它分桶，换快照或换透镜时
   * 自然换桶，不会把上一个切片的展开状态泼到下一个上面。
   */
  sliceKey: string
  query: GraphViewQuery
  openDirectory: () => void
  openSnapshot: (snapshotId: string) => void
  openField: (field: string) => void
  openJob: (jobId: string) => void
  openSkill: (skillId: string) => void
  setPivot: (pivot: string | undefined) => void
  setSelection: (selection: string | undefined) => void
  setFocus: (focus: { pivot?: string | undefined; selection?: string | undefined }) => void
  patchQuery: (patch: GraphViewQuery) => void
}

export function getGraphLevel(route: WorkspaceRoute): GraphLevel {
  if (route.graphSkillId) return 'skill'
  if (route.graphJobId) return 'job'
  if (route.graphField) return 'field'
  if (route.snapshotId) return 'snapshot'
  return 'directory'
}

export function getGraphSliceKey(route: WorkspaceRoute): string {
  const slice = route.snapshotId ? `s:${route.snapshotId}` : 'live'
  const level = getGraphLevel(route)
  const lens = route.graphSkillId || route.graphJobId || route.graphField || ''
  return lens ? `${slice}|${level}:${lens}` : slice
}

export function useGraphRoute(
  route: WorkspaceRoute,
  navigate: GraphNavigate,
): GraphRouteState {
  return useMemo(() => {
    const query = route.graphQuery ?? {}
    const snapshotId = route.snapshotId ?? ''
    const base: WorkspaceRoute = { section: 'graphs' }

    /**
     * 换透镜时把 pivot / sel 留在原地是个陷阱：它们是上一个切片里的业务 ID，
     * 在新切片里多半不存在，表现是「打开了但什么都没选中」且没有任何报错。
     * 只有 view / color / 筛选这类与切片无关的偏好才跟着走。
     */
    const carriedQuery = withGraphViewQuery(query, {
      pivot: undefined,
      sel: undefined,
    })
    const withCarried = (next: WorkspaceRoute): WorkspaceRoute => (
      Object.keys(carriedQuery).length > 0
        ? { ...next, graphQuery: carriedQuery }
        : next
    )

    function openLens(
      lens: Partial<WorkspaceRoute>,
      queryPatch: GraphViewQuery = {},
    ) {
      const nextQuery = withGraphViewQuery(carriedQuery, queryPatch)
      const nextRoute: WorkspaceRoute = {
        ...base,
        ...(snapshotId ? { snapshotId } : { graphLive: true }),
        ...lens,
      }
      navigate(
        Object.keys(nextQuery).length > 0
          ? { ...nextRoute, graphQuery: nextQuery }
          : nextRoute,
      )
    }

    function replaceQuery(patch: GraphViewQuery, replace: boolean) {
      const nextQuery = withGraphViewQuery(query, patch)
      navigate(
        {
          ...route,
          graphQuery: Object.keys(nextQuery).length > 0 ? nextQuery : undefined,
        },
        { replace },
      )
    }

    return {
      level: getGraphLevel(route),
      isLive: Boolean(route.graphLive) || (!snapshotId && getGraphLevel(route) !== 'directory'),
      snapshotId,
      field: route.graphField ?? '',
      jobId: route.graphJobId ?? '',
      skillId: route.graphSkillId ?? '',
      sliceKey: getGraphSliceKey(route),
      query,
      openDirectory: () => navigate(base),
      openSnapshot: (nextSnapshotId: string) =>
        navigate(withCarried({ ...base, snapshotId: nextSnapshotId })),
      // 领域变了，岗位关键词也属于旧切片；和换领域一起提交，避免旧闭包把它带回。
      openField: (field: string) => openLens(
        { graphField: field },
        { jobq: undefined },
      ),
      openJob: (jobId: string) => openLens({ graphJobId: jobId }),
      openSkill: (skillId: string) => openLens({ graphSkillId: skillId }),
      // pivot / sel 是「我去看别的东西了」，压历史；后退键要能退回上一个焦点。
      setPivot: (pivot: string | undefined) => replaceQuery(
        pivot ? { pivot, q: undefined } : { pivot },
        false,
      ),
      setSelection: (sel: string | undefined) => replaceQuery({ sel }, false),
      // 聚焦与清空搜索必须是一笔路由更新；拆成两次会让后一次用旧 query 覆盖焦点。
      setFocus: ({ pivot, selection }) => replaceQuery(
        pivot
          ? { pivot, sel: selection, q: undefined }
          : { pivot, sel: selection },
        false,
      ),
      patchQuery: (patch: GraphViewQuery) => replaceQuery(patch, true),
    }
  }, [navigate, route])
}
