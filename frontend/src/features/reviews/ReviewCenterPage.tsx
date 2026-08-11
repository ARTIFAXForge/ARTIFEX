import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type MouseEvent,
} from 'react'
import {
  ArrowLeft,
  Check,
  ChevronRight,
  CircleCheck,
  FileCheck2,
  Filter,
  GitBranch,
  Layers3,
  LoaderCircle,
  LockKeyhole,
  RefreshCw,
  Search,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import { ResourcePagination } from '../../components/workspace/ResourceWorkspace'
import { useAuth } from '../auth/authContext'
import {
  getAuditLogs,
  type AuditJsonObject,
  type AuditLogPage,
} from '../audit/api'
import { getOccupationFieldStatusMeta } from '../fields/fieldStatus'
import {
  getReviewItems,
  transitionReviewItem,
  type ReviewAction,
  type ReviewItem,
  type ReviewItemPage,
  type ReviewResourceType,
  type ReviewStatus,
} from './api'
import {
  getReviewActionLabel,
  getReviewResourceTypeMeta,
  getReviewStatusMeta,
  reviewResourceTypeOrder,
  reviewStatusOrder,
} from './reviewPresentation'
import {
  canViewReviewAudit,
  createOccupationFieldDetailLoader,
  getReviewDetailTabForRole,
  getReviewMissingDetail,
  shouldLoadOccupationFieldDetail,
  shouldLoadReviewAudit,
  type OccupationFieldDetailLoadState,
} from './reviewDetail'
import {
  buildReviewCenterSearch,
  readReviewCenterLocation,
  type ReviewCenterDetailTab,
  type ReviewCenterLocation,
  type ReviewCenterView,
} from './reviewRequests'
import {
  applyReviewTransitionResult,
  applyReviewTransitionToPage,
  buildReviewTransitionInput,
  getAvailableReviewActions,
  reviewActionRequiresNote,
} from './reviewActions'
import './ReviewCenterPage.css'

type ReviewCenterState =
  | { status: 'loading' }
  | { status: 'success'; requestKey: string; data: ReviewItemPage }
  | { status: 'error'; message: string }

type ReviewAuditState =
  | { status: 'idle' }
  | { status: 'success'; requestKey: string; data: AuditLogPage }
  | { status: 'error'; requestKey: string; message: string }

type VisibleReviewAuditState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: AuditLogPage }
  | { status: 'error'; message: string }

type ReviewOccupationFieldState =
  | { status: 'idle' }
  | OccupationFieldDetailLoadState

type ReviewFilterSection = 'status' | 'resource'

type PendingReviewTransition = {
  action: ReviewAction
  item: ReviewItem
}

type ReviewTransitionFeedback = {
  message: string
  tone: 'error' | 'success'
}

type ReviewTransitionFailure = {
  field: 'form' | 'note'
  message: string
  shouldRefresh: boolean
}

const reviewActionConfirmationCopy: Record<
  ReviewAction,
  { description: string; tone: 'danger' | 'primary' | 'secondary' }
> = {
  submit: {
    description: '提交后，资源将进入待审核状态。',
    tone: 'primary',
  },
  approve: {
    description: '通过后，资源将进入待发布状态。',
    tone: 'primary',
  },
  reject: {
    description: '驳回后，资源需要根据说明修改并重新提交。',
    tone: 'danger',
  },
  withdraw: {
    description: '撤回后，资源将回到草稿状态。',
    tone: 'secondary',
  },
  publish: {
    description: '发布后，资源将成为当前可用版本。',
    tone: 'primary',
  },
  archive: {
    description: '归档后，资源将不再作为当前可用版本。',
    tone: 'danger',
  },
}

function getReviewTransitionFailure(error: unknown): ReviewTransitionFailure {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) {
      return {
        field: 'form',
        message: '当前角色没有执行此操作的权限，可能是工作区权限已经变化。',
        shouldRefresh: false,
      }
    }
    if (error.status === 404) {
      return {
        field: 'form',
        message: '该审核资源已不存在，队列正在刷新。',
        shouldRefresh: true,
      }
    }
    if (error.status === 400 && error.code === 'REVIEW_NOTE_REQUIRED') {
      return {
        field: 'note',
        message: '此操作必须填写说明。',
        shouldRefresh: false,
      }
    }
    if (error.status === 409) {
      return {
        field: 'form',
        message: '资源状态已经变化，本次操作未执行，队列正在刷新。',
        shouldRefresh: true,
      }
    }
    if (error.status === 0) {
      return {
        field: 'form',
        message: '无法连接审核服务，请检查网络后重试。',
        shouldRefresh: false,
      }
    }
    if (error.status >= 500) {
      return {
        field: 'form',
        message: '审核服务暂时不可用，请稍后重试。',
        shouldRefresh: false,
      }
    }
    return {
      field: 'form',
      message: error.message,
      shouldRefresh: false,
    }
  }

  return {
    field: 'form',
    message: error instanceof Error ? error.message : '操作失败，请稍后重试。',
    shouldRefresh: false,
  }
}

const queueViewTabs: ReadonlyArray<{
  value: ReviewCenterView
  label: string
}> = [
  { value: 'all', label: '全部' },
  { value: 'reviewing', label: '正在审查' },
  { value: 'mine', label: '由我创建' },
]

const queueViewLabels: Record<ReviewCenterView, string> = {
  all: '全部审核',
  reviewing: '正在审查',
  mine: '由我创建',
}

function getReviewItemKey(
  item: Pick<ReviewItem, 'resource_type' | 'resource_id'>,
): string {
  return `${item.resource_type}:${item.resource_id}`
}

function getReviewQueueRequestKey(
  page: number,
  resourceType: ReviewResourceType | '',
  status: ReviewStatus | '',
): string {
  return `${page}:${resourceType || 'all'}:${status || 'all'}`
}

function writeReviewCenterLocation(
  location: ReviewCenterLocation,
  mode: 'push' | 'replace' = 'push',
) {
  const search = buildReviewCenterSearch(window.location.search, location)
  const nextHref = `${window.location.pathname}${search}${window.location.hash}`
  const currentHref = `${window.location.pathname}${window.location.search}${window.location.hash}`

  if (nextHref === currentHref) {
    return
  }

  if (mode === 'replace') {
    window.history.replaceState(window.history.state, '', nextHref)
  } else {
    window.history.pushState(window.history.state, '', nextHref)
  }
}

function getReviewListErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接审核服务，请确认共享服务或后端已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载审核队列时发生未知错误'
}

function getAuditListErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接审计服务，请确认共享服务或后端已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载审计变更时发生未知错误'
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
}

function formatQueueDate(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

function AuditSnapshot({
  label,
  data,
  tone,
}: {
  label: string
  data: AuditJsonObject | null
  tone: 'before' | 'after'
}) {
  return (
    <section className={`review-audit-snapshot review-audit-snapshot--${tone}`}>
      <h4>{label}</h4>
      {data === null ? (
        <p>为空</p>
      ) : (
        <pre>{JSON.stringify(data, null, 2)}</pre>
      )}
    </section>
  )
}

function ReviewOccupationFieldSummary({
  state,
  onRetry,
}: {
  state: ReviewOccupationFieldState
  onRetry: () => void
}) {
  if (state.status === 'idle' || state.status === 'loading') {
    return (
      <section className="review-detail__section" aria-labelledby="review-field-detail-heading">
        <h3 id="review-field-detail-heading">领域详情</h3>
        <p className="review-detail__loading" role="status">
          正在加载领域详情……
        </p>
      </section>
    )
  }

  if (state.status === 'error') {
    return (
      <section className="review-detail__section" aria-labelledby="review-field-detail-heading">
        <h3 id="review-field-detail-heading">领域详情</h3>
        <div className="review-detail__inline-error" role="alert">
          <strong>无法加载领域详情</strong>
          <p>{state.message}</p>
          <button type="button" onClick={onRetry}>
            重新加载
          </button>
        </div>
      </section>
    )
  }

  const statusMeta = getOccupationFieldStatusMeta(state.data.status)

  return (
    <section className="review-detail__section" aria-labelledby="review-field-detail-heading">
      <h3 id="review-field-detail-heading">领域详情</h3>
      <dl className="review-field-detail__metadata">
        <div>
          <dt>显示名称</dt>
          <dd>{state.data.display_name}</dd>
        </div>
        <div>
          <dt>代码</dt>
          <dd>
            <code>{state.data.code}</code>
          </dd>
        </div>
        <div>
          <dt>状态</dt>
          <dd>
            <span
              className={`review-status review-status--${statusMeta.tone}`}
            >
              {statusMeta.label}
            </span>
          </dd>
        </div>
      </dl>
      <div className="review-field-detail__description">
        <h4>领域说明</h4>
        <p>{state.data.description ?? '尚未补充领域说明'}</p>
      </div>
    </section>
  )
}

function ReviewQueueSkeleton() {
  return (
    <div className="review-queue__skeleton" aria-hidden="true">
      {Array.from({ length: 5 }, (_, index) => (
        <div key={index}>
          <span />
          <span />
          <span />
        </div>
      ))}
    </div>
  )
}

export function ReviewCenterPage() {
  const { currentWorkspace, contextVersion } = useAuth()
  const canViewAudit = canViewReviewAudit(currentWorkspace?.role)
  const [initialLocation] = useState(() =>
    readReviewCenterLocation(window.location.search),
  )
  const initialSelectedKey =
    initialLocation.selectedResourceType && initialLocation.selectedResourceId
      ? `${initialLocation.selectedResourceType}:${initialLocation.selectedResourceId}`
      : null
  const [queueView, setQueueView] = useState<ReviewCenterView>('all')
  const [resourceTypeFilter, setResourceTypeFilter] = useState<
    ReviewResourceType | ''
  >('')
  const [statusFilter, setStatusFilter] = useState<ReviewStatus | ''>('')
  const [searchValue, setSearchValue] = useState('')
  const [isFilterMenuOpen, setIsFilterMenuOpen] = useState(false)
  const [activeFilterSection, setActiveFilterSection] =
    useState<ReviewFilterSection | null>(null)
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [auditRequestVersion, setAuditRequestVersion] = useState(0)
  const [selectedKey, setSelectedKey] = useState<string | null>(
    initialSelectedKey,
  )
  const [activeDetailTab, setActiveDetailTab] =
    useState<ReviewCenterDetailTab>(initialLocation.detailTab)
  const [isDetailOpen, setIsDetailOpen] = useState(
    Boolean(initialSelectedKey),
  )
  const [state, setState] = useState<ReviewCenterState>({
    status: 'loading',
  })
  const [occupationFieldRequestVersion, setOccupationFieldRequestVersion] =
    useState(0)
  const [occupationFieldState, setOccupationFieldState] =
    useState<ReviewOccupationFieldState>({ status: 'idle' })
  const [auditState, setAuditState] = useState<ReviewAuditState>({
    status: 'idle',
  })
  const [selectedItemOverride, setSelectedItemOverride] =
    useState<ReviewItem | null>(null)
  const [pendingTransition, setPendingTransition] =
    useState<PendingReviewTransition | null>(null)
  const [transitionNote, setTransitionNote] = useState('')
  const [transitionFieldError, setTransitionFieldError] = useState<string | null>(
    null,
  )
  const [transitionFormError, setTransitionFormError] = useState<string | null>(
    null,
  )
  const [transitionFeedback, setTransitionFeedback] =
    useState<ReviewTransitionFeedback | null>(null)
  const [isTransitionSubmitting, setIsTransitionSubmitting] = useState(false)
  const selectedTriggerRef = useRef<HTMLButtonElement | null>(null)
  const detailHeadingRef = useRef<HTMLHeadingElement | null>(null)
  const detailScrollRef = useRef<HTMLDivElement | null>(null)
  const summaryTabRef = useRef<HTMLButtonElement | null>(null)
  const auditTabRef = useRef<HTMLButtonElement | null>(null)
  const filterButtonRef = useRef<HTMLButtonElement | null>(null)
  const filterMenuRef = useRef<HTMLDivElement | null>(null)
  const filterSubmenuCloseTimerRef = useRef<number | null>(null)
  const transitionDialogRef = useRef<HTMLDialogElement | null>(null)
  const transitionNoteRef = useRef<HTMLTextAreaElement | null>(null)
  const transitionConfirmRef = useRef<HTMLButtonElement | null>(null)
  const transitionFeedbackRef = useRef<HTMLDivElement | null>(null)
  const transitionTriggerRef = useRef<HTMLButtonElement | null>(null)
  const transitionControllerRef = useRef<AbortController | null>(null)
  const reviewPageCacheRef = useRef(new Map<string, ReviewItemPage>())
  const occupationFieldLoaderRef = useRef(createOccupationFieldDetailLoader())
  const queueViewRefs = useRef<
    Record<ReviewCenterView, HTMLButtonElement | null>
  >({
    all: null,
    reviewing: null,
    mine: null,
  })
  const shouldRestoreFocusRef = useRef(false)
  const effectiveQueueStatus =
    queueView === 'reviewing' ? 'needs_review' : statusFilter
  const queueRequestKey = getReviewQueueRequestKey(
    page,
    resourceTypeFilter,
    effectiveQueueStatus,
  )

  useEffect(() => {
    if (!new URLSearchParams(window.location.search).has('review_view')) {
      return
    }

    writeReviewCenterLocation(initialLocation, 'replace')
  }, [initialLocation])

  useEffect(() => {
    function handleHistoryNavigation() {
      const location = readReviewCenterLocation(window.location.search)
      const nextSelectedKey =
        location.selectedResourceType && location.selectedResourceId
          ? `${location.selectedResourceType}:${location.selectedResourceId}`
          : null

      setSelectedKey(nextSelectedKey)
      setSelectedItemOverride(null)
      setTransitionFeedback(null)
      setActiveDetailTab(location.detailTab)
      setIsDetailOpen(Boolean(nextSelectedKey))
      setIsFilterMenuOpen(false)
      setActiveFilterSection(null)
      if (filterSubmenuCloseTimerRef.current !== null) {
        window.clearTimeout(filterSubmenuCloseTimerRef.current)
        filterSubmenuCloseTimerRef.current = null
      }
      setAuditState({ status: 'idle' })
    }

    window.addEventListener('popstate', handleHistoryNavigation)
    return () => window.removeEventListener('popstate', handleHistoryNavigation)
  }, [])

  useEffect(() => {
    if (!isFilterMenuOpen) {
      return
    }

    function handlePointerDown(event: PointerEvent) {
      const target = event.target as Node

      if (
        !filterMenuRef.current?.contains(target) &&
        !filterButtonRef.current?.contains(target)
      ) {
        setIsFilterMenuOpen(false)
        setActiveFilterSection(null)
        if (filterSubmenuCloseTimerRef.current !== null) {
          window.clearTimeout(filterSubmenuCloseTimerRef.current)
          filterSubmenuCloseTimerRef.current = null
        }
      }
    }

    function handleKeyDown(event: globalThis.KeyboardEvent) {
      if (event.key !== 'Escape') {
        return
      }

      event.preventDefault()
      setIsFilterMenuOpen(false)
      setActiveFilterSection(null)
      if (filterSubmenuCloseTimerRef.current !== null) {
        window.clearTimeout(filterSubmenuCloseTimerRef.current)
        filterSubmenuCloseTimerRef.current = null
      }
      window.requestAnimationFrame(() => filterButtonRef.current?.focus())
    }

    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isFilterMenuOpen])

  useEffect(
    () => () => {
      if (filterSubmenuCloseTimerRef.current !== null) {
        window.clearTimeout(filterSubmenuCloseTimerRef.current)
      }
    },
    [],
  )

  useEffect(() => {
    if (!pendingTransition) return

    const dialog = transitionDialogRef.current
    if (dialog && !dialog.open) {
      dialog.showModal()
    }
    const frame = window.requestAnimationFrame(() => {
      if (reviewActionRequiresNote(pendingTransition.action)) {
        transitionNoteRef.current?.focus()
      } else {
        transitionConfirmRef.current?.focus()
      }
    })

    return () => window.cancelAnimationFrame(frame)
  }, [pendingTransition])

  useEffect(
    () => () => {
      transitionControllerRef.current?.abort()
    },
    [],
  )

  useEffect(() => {
    if (queueView === 'mine') {
      return
    }

    const controller = new AbortController()
    const cachedData = reviewPageCacheRef.current.get(queueRequestKey)

    if (cachedData) {
      setState({
        status: 'success',
        requestKey: queueRequestKey,
        data: cachedData,
      })
    }

    async function loadReviewItems() {
      try {
        const data = await getReviewItems({
          page,
          resourceType: resourceTypeFilter || undefined,
          status: effectiveQueueStatus || undefined,
          signal: controller.signal,
        })

        if (!controller.signal.aborted) {
          reviewPageCacheRef.current.set(queueRequestKey, data)
          setState({ status: 'success', requestKey: queueRequestKey, data })
        }
      } catch (error: unknown) {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: getReviewListErrorMessage(error),
          })
        }
      }
    }

    void loadReviewItems()

    return () => controller.abort()
  }, [
    effectiveQueueStatus,
    page,
    queueRequestKey,
    queueView,
    requestVersion,
    resourceTypeFilter,
  ])

  const visibleItems = useMemo(() => {
    if (queueView === 'mine' || state.status !== 'success') {
      return []
    }

    const normalizedSearch = searchValue.trim().toLocaleLowerCase('zh-CN')
    const locallyValidItems = state.data.items.filter(
      (item) =>
        (!resourceTypeFilter || item.resource_type === resourceTypeFilter) &&
        (!effectiveQueueStatus || item.status === effectiveQueueStatus),
    )

    if (!normalizedSearch) {
      return locallyValidItems
    }

    return locallyValidItems.filter((item) =>
      `${item.title} ${item.resource_id}`
        .toLocaleLowerCase('zh-CN')
        .includes(normalizedSearch),
    )
  }, [effectiveQueueStatus, queueView, resourceTypeFilter, searchValue, state])

  const selectedItem = useMemo(() => {
    if (selectedKey) {
      return (
        visibleItems.find((item) => getReviewItemKey(item) === selectedKey) ??
        (selectedItemOverride &&
        getReviewItemKey(selectedItemOverride) === selectedKey
          ? selectedItemOverride
          : null) ??
        null
      )
    }

    return visibleItems[0] ?? null
  }, [selectedItemOverride, selectedKey, visibleItems])

  const visibleSelectedKey = selectedItem
    ? getReviewItemKey(selectedItem)
    : null

  useEffect(() => {
    if (
      !selectedItem ||
      !shouldLoadOccupationFieldDetail(selectedItem.resource_type)
    ) {
      occupationFieldLoaderRef.current.cancel()
      return
    }

    const requestKey = getReviewItemKey(selectedItem)

    return occupationFieldLoaderRef.current.load(
      requestKey,
      selectedItem.resource_id,
      setOccupationFieldState,
    )
  }, [occupationFieldRequestVersion, selectedItem])

  useEffect(() => {
    if (
      !shouldLoadReviewAudit(
        currentWorkspace?.role,
        Boolean(selectedItem),
        queueView === 'mine',
      ) ||
      !selectedItem
    ) {
      return
    }

    const controller = new AbortController()
    const requestKey = `${getReviewItemKey(selectedItem)}:${auditRequestVersion}:${contextVersion}`

    void getAuditLogs({
      page: 1,
      pageSize: 20,
      resourceType: selectedItem.resource_type,
      resourceId: selectedItem.resource_id,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setAuditState({ status: 'success', requestKey, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setAuditState({
            status: 'error',
            requestKey,
            message: getAuditListErrorMessage(error),
          })
        }
      })

    return () => controller.abort()
  }, [
    auditRequestVersion,
    contextVersion,
    currentWorkspace?.role,
    queueView,
    selectedItem,
  ])

  useEffect(() => {
    if (canViewAudit || activeDetailTab !== 'audit') {
      return
    }

    writeReviewCenterLocation(
      {
        selectedResourceType:
          selectedItem?.resource_type ?? initialLocation.selectedResourceType,
        selectedResourceId:
          selectedItem?.resource_id ?? initialLocation.selectedResourceId,
        detailTab: 'summary',
      },
      'replace',
    )

    const timer = window.setTimeout(() => {
      setActiveDetailTab('summary')
    }, 0)

    return () => window.clearTimeout(timer)
  }, [
    activeDetailTab,
    canViewAudit,
    initialLocation,
    selectedItem,
  ])

  useEffect(() => {
    detailScrollRef.current?.scrollTo({ top: 0, behavior: 'auto' })
  }, [activeDetailTab, queueView, visibleSelectedKey])

  useEffect(() => {
    if (
      isDetailOpen &&
      (selectedItem || queueView === 'mine') &&
      window.matchMedia('(max-width: 1119px)').matches
    ) {
      detailHeadingRef.current?.focus()
    }
  }, [isDetailOpen, queueView, selectedItem])

  useEffect(() => {
    if (!isDetailOpen && shouldRestoreFocusRef.current) {
      const returnTarget =
        selectedTriggerRef.current ?? queueViewRefs.current[queueView]
      returnTarget?.focus()
      shouldRestoreFocusRef.current = false
    }
  }, [isDetailOpen, queueView])

  function getCurrentLocation(
    overrides: Partial<ReviewCenterLocation> = {},
  ): ReviewCenterLocation {
    const selectedResourceType = selectedItem?.resource_type
    const selectedResourceId = selectedItem?.resource_id

    return {
      selectedResourceType,
      selectedResourceId,
      detailTab: activeDetailTab,
      ...overrides,
    }
  }

  function reloadReviewItems() {
    if (queueView === 'mine') {
      return
    }

    setState({ status: 'loading' })

    if (page === 1) {
      setRequestVersion((version) => version + 1)
    } else {
      setPage(1)
    }
  }

  function cancelFilterSubmenuClose() {
    if (filterSubmenuCloseTimerRef.current === null) {
      return
    }

    window.clearTimeout(filterSubmenuCloseTimerRef.current)
    filterSubmenuCloseTimerRef.current = null
  }

  function showFilterSection(section: ReviewFilterSection) {
    cancelFilterSubmenuClose()
    setActiveFilterSection(section)
  }

  function scheduleFilterSubmenuClose() {
    cancelFilterSubmenuClose()
    filterSubmenuCloseTimerRef.current = window.setTimeout(() => {
      setActiveFilterSection(null)
      filterSubmenuCloseTimerRef.current = null
    }, 110)
  }

  function closeFilterMenu() {
    cancelFilterSubmenuClose()
    setActiveFilterSection(null)
    setIsFilterMenuOpen(false)
  }

  function updateQueueView(nextView: ReviewCenterView) {
    closeFilterMenu()

    if (nextView === queueView) {
      if (
        nextView === 'mine' &&
        window.matchMedia('(max-width: 1119px)').matches
      ) {
        setIsDetailOpen(true)
      }
      return
    }

    const nextStatusFilter = nextView === 'reviewing' ? 'needs_review' : ''
    const nextRequestKey = getReviewQueueRequestKey(
      1,
      resourceTypeFilter,
      nextStatusFilter,
    )
    const cachedData = reviewPageCacheRef.current.get(nextRequestKey)

    setQueueView(nextView)
    setStatusFilter(nextStatusFilter)
    setSearchValue('')
    setPage(1)
    setSelectedKey(null)
    setSelectedItemOverride(null)
    setTransitionFeedback(null)
    setActiveDetailTab('summary')
    setAuditState({ status: 'idle' })

    const shouldOpenMineDetail =
      nextView === 'mine' &&
      window.matchMedia('(max-width: 1119px)').matches
    setIsDetailOpen(shouldOpenMineDetail)

    if (nextView !== 'mine' && cachedData) {
      setState({
        status: 'success',
        requestKey: nextRequestKey,
        data: cachedData,
      })
    }
  }

  function updateResourceTypeFilter(value: ReviewResourceType | '') {
    closeFilterMenu()

    if (value === resourceTypeFilter || queueView === 'mine') {
      return
    }

    setState({ status: 'loading' })
    setPage(1)
    setResourceTypeFilter(value)
    setSelectedKey(null)
    setSelectedItemOverride(null)
    setTransitionFeedback(null)
    setActiveDetailTab('summary')
    setIsDetailOpen(false)
    writeReviewCenterLocation(
      getCurrentLocation({
        selectedResourceType: undefined,
        selectedResourceId: undefined,
        detailTab: 'summary',
      }),
      'replace',
    )
  }

  function updateStatusFilter(value: ReviewStatus | '') {
    closeFilterMenu()

    if (queueView === 'mine') {
      return
    }

    if (queueView === 'reviewing') {
      if (value === 'needs_review') {
        return
      }

      setQueueView('all')
      setState({ status: 'loading' })
      setPage(1)
      setStatusFilter(value)
      setSelectedKey(null)
      setSelectedItemOverride(null)
      setTransitionFeedback(null)
      setActiveDetailTab('summary')
      setIsDetailOpen(false)
      writeReviewCenterLocation(
        {
          detailTab: 'summary',
        },
        'replace',
      )
      return
    }

    if (value === statusFilter) {
      return
    }

    setState({ status: 'loading' })
    setPage(1)
    setStatusFilter(value)
    setSelectedKey(null)
    setSelectedItemOverride(null)
    setTransitionFeedback(null)
    setActiveDetailTab('summary')
    setIsDetailOpen(false)
    writeReviewCenterLocation(
      getCurrentLocation({
        selectedResourceType: undefined,
        selectedResourceId: undefined,
        detailTab: 'summary',
      }),
      'replace',
    )
  }

  function updateSearchValue(value: string) {
    setSearchValue(value)
    setSelectedKey(null)
    setSelectedItemOverride(null)
    setTransitionFeedback(null)
    setActiveDetailTab('summary')
    setIsDetailOpen(false)
    writeReviewCenterLocation(
      getCurrentLocation({
        selectedResourceType: undefined,
        selectedResourceId: undefined,
        detailTab: 'summary',
      }),
      'replace',
    )
  }

  function selectReviewItem(
    item: ReviewItem,
    event: MouseEvent<HTMLButtonElement>,
  ) {
    selectedTriggerRef.current = event.currentTarget
    setSelectedKey(getReviewItemKey(item))
    setSelectedItemOverride(null)
    setTransitionFeedback(null)
    setActiveDetailTab('summary')
    setIsDetailOpen(true)
    writeReviewCenterLocation({
      selectedResourceType: item.resource_type,
      selectedResourceId: item.resource_id,
      detailTab: 'summary',
    })
  }

  function closeMobileDetail() {
    shouldRestoreFocusRef.current = true
    setIsDetailOpen(false)
    writeReviewCenterLocation(
      {
        detailTab: 'summary',
      },
      'replace',
    )
  }

  function updateDetailTab(nextTab: ReviewCenterDetailTab) {
    if (
      !selectedItem ||
      nextTab === activeDetailTab ||
      (nextTab === 'audit' && !canViewAudit)
    ) {
      return
    }

    setActiveDetailTab(nextTab)
    writeReviewCenterLocation({
      selectedResourceType: selectedItem.resource_type,
      selectedResourceId: selectedItem.resource_id,
      detailTab: nextTab,
    })
  }

  function retryOccupationFieldDetail() {
    if (
      !selectedItem ||
      !shouldLoadOccupationFieldDetail(selectedItem.resource_type)
    ) {
      return
    }

    setOccupationFieldState({
      status: 'loading',
      requestKey: getReviewItemKey(selectedItem),
    })
    setOccupationFieldRequestVersion((version) => version + 1)
  }

  function openReviewTransition(
    item: ReviewItem,
    action: ReviewAction,
    trigger: HTMLButtonElement,
  ) {
    if (
      isTransitionSubmitting ||
      !getAvailableReviewActions(item, currentWorkspace?.role).includes(action)
    ) {
      return
    }

    transitionTriggerRef.current = trigger
    setTransitionNote('')
    setTransitionFieldError(null)
    setTransitionFormError(null)
    setTransitionFeedback(null)
    setPendingTransition({ action, item })
  }

  function closeReviewTransition(options: {
    force?: boolean
    restoreFocus?: boolean
  } = {}) {
    if (isTransitionSubmitting && !options.force) return

    if (transitionDialogRef.current?.open) {
      transitionDialogRef.current.close()
    }
    setPendingTransition(null)
    setTransitionNote('')
    setTransitionFieldError(null)
    setTransitionFormError(null)

    if (options.restoreFocus !== false) {
      window.requestAnimationFrame(() => transitionTriggerRef.current?.focus())
    }
  }

  function refreshReviewQueueAfterTransition() {
    reviewPageCacheRef.current.clear()
    setRequestVersion((version) => version + 1)
  }

  async function handleReviewTransitionSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    if (!pendingTransition || isTransitionSubmitting) return

    const validation = buildReviewTransitionInput(
      pendingTransition.item,
      currentWorkspace?.role,
      pendingTransition.action,
      transitionNote,
    )
    if (!validation.ok) {
      if (validation.field === 'note') {
        setTransitionFieldError(validation.message)
        transitionNoteRef.current?.focus()
      } else {
        setTransitionFormError(validation.message)
      }
      return
    }

    setTransitionFieldError(null)
    setTransitionFormError(null)
    setIsTransitionSubmitting(true)
    transitionControllerRef.current?.abort()
    const controller = new AbortController()
    transitionControllerRef.current = controller

    try {
      const result = await transitionReviewItem(
        pendingTransition.item.resource_type,
        pendingTransition.item.resource_id,
        validation.input,
        controller.signal,
      )
      if (controller.signal.aborted) return

      const updatedItem = applyReviewTransitionResult(
        pendingTransition.item,
        result,
      )
      setSelectedItemOverride(updatedItem)
      setSelectedKey(getReviewItemKey(updatedItem))
      setState((currentState) =>
        currentState.status === 'success'
          ? {
              ...currentState,
              data: applyReviewTransitionToPage(currentState.data, result),
            }
          : currentState,
      )
      refreshReviewQueueAfterTransition()
      setAuditRequestVersion((version) => version + 1)
      setTransitionFeedback({
        tone: 'success',
        message: `${getReviewActionLabel(result.action)}已完成，当前状态为${getReviewStatusMeta(result.status).label}。`,
      })
      closeReviewTransition({ force: true, restoreFocus: false })
      window.requestAnimationFrame(() => transitionFeedbackRef.current?.focus())
    } catch (error: unknown) {
      if (controller.signal.aborted) return

      const failure = getReviewTransitionFailure(error)
      if (failure.field === 'note') {
        setTransitionFieldError(failure.message)
        window.requestAnimationFrame(() => transitionNoteRef.current?.focus())
        return
      }
      if (failure.shouldRefresh) {
        setSelectedItemOverride(null)
        setTransitionFeedback({ tone: 'error', message: failure.message })
        refreshReviewQueueAfterTransition()
        setAuditRequestVersion((version) => version + 1)
        closeReviewTransition({ force: true, restoreFocus: false })
        window.requestAnimationFrame(() => transitionFeedbackRef.current?.focus())
        return
      }
      setTransitionFormError(failure.message)
    } finally {
      if (transitionControllerRef.current === controller) {
        transitionControllerRef.current = null
        setIsTransitionSubmitting(false)
      }
    }
  }

  function handleQueueViewKeyDown(
    event: KeyboardEvent<HTMLButtonElement>,
    currentView: ReviewCenterView,
  ) {
    const currentIndex = queueViewTabs.findIndex(
      (tab) => tab.value === currentView,
    )
    let nextIndex: number | null = null

    if (event.key === 'ArrowLeft') {
      nextIndex = (currentIndex - 1 + queueViewTabs.length) % queueViewTabs.length
    } else if (event.key === 'ArrowRight') {
      nextIndex = (currentIndex + 1) % queueViewTabs.length
    } else if (event.key === 'Home') {
      nextIndex = 0
    } else if (event.key === 'End') {
      nextIndex = queueViewTabs.length - 1
    }

    if (nextIndex === null) {
      return
    }

    event.preventDefault()
    const nextView = queueViewTabs[nextIndex].value
    updateQueueView(nextView)
    window.requestAnimationFrame(() => queueViewRefs.current[nextView]?.focus())
  }

  function handleDetailTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const availableTabs: ReviewCenterDetailTab[] = canViewAudit
      ? ['summary', 'audit']
      : ['summary']
    const currentIndex = availableTabs.indexOf(activeToolbarTab)
    let nextIndex: number | null = null

    if (event.key === 'ArrowLeft') {
      nextIndex = Math.max(0, currentIndex - 1)
    } else if (event.key === 'ArrowRight') {
      nextIndex = Math.min(availableTabs.length - 1, currentIndex + 1)
    } else if (event.key === 'Home') {
      nextIndex = 0
    } else if (event.key === 'End') {
      nextIndex = availableTabs.length - 1
    }

    if (nextIndex === null || nextIndex === currentIndex) {
      return
    }

    event.preventDefault()
    const nextTab = availableTabs[nextIndex]
    updateDetailTab(nextTab)
    const nextTabRef = nextTab === 'summary' ? summaryTabRef : auditTabRef
    nextTabRef.current?.focus()
  }

  function changePage(direction: 'previous' | 'next') {
    setState({ status: 'loading' })
    setIsDetailOpen(false)
    setSelectedKey(null)
    setSelectedItemOverride(null)
    setTransitionFeedback(null)
    setActiveDetailTab('summary')
    setPage((currentPage) =>
      direction === 'previous' ? Math.max(1, currentPage - 1) : currentPage + 1,
    )
    writeReviewCenterLocation(
      {
        detailTab: 'summary',
      },
      'replace',
    )
  }

  const selectedResourceTypeMeta = selectedItem
    ? getReviewResourceTypeMeta(selectedItem.resource_type)
    : null
  const selectedStatusMeta = selectedItem
    ? getReviewStatusMeta(selectedItem.status)
    : null
  const availableReviewActions = selectedItem
    ? getAvailableReviewActions(selectedItem, currentWorkspace?.role)
    : []
  const hasRoleRestrictedActions = Boolean(
    selectedItem &&
      selectedItem.allowed_actions.length > 0 &&
      availableReviewActions.length === 0,
  )
  const pendingActionLabel = pendingTransition
    ? getReviewActionLabel(pendingTransition.action)
    : ''
  const pendingActionCopy = pendingTransition
    ? reviewActionConfirmationCopy[pendingTransition.action]
    : null
  const pendingActionRequiresNote = pendingTransition
    ? reviewActionRequiresNote(pendingTransition.action)
    : false
  const currentOccupationFieldRequestKey =
    selectedItem?.resource_type === 'occupation_field'
      ? getReviewItemKey(selectedItem)
      : null
  const visibleOccupationFieldState: ReviewOccupationFieldState =
    currentOccupationFieldRequestKey &&
    occupationFieldState.status !== 'idle' &&
    occupationFieldState.requestKey === currentOccupationFieldRequestKey
      ? occupationFieldState
      : currentOccupationFieldRequestKey
        ? { status: 'loading', requestKey: currentOccupationFieldRequestKey }
        : { status: 'idle' }
  const missingDetail = selectedItem
    ? getReviewMissingDetail(selectedItem.resource_type)
    : null
  const currentAuditRequestKey = canViewAudit && selectedItem
    ? `${getReviewItemKey(selectedItem)}:${auditRequestVersion}:${contextVersion}`
    : null
  const visibleAuditState: VisibleReviewAuditState = currentAuditRequestKey
    ? auditState.status !== 'idle' &&
      auditState.requestKey === currentAuditRequestKey
      ? auditState.status === 'success'
        ? { status: 'success', data: auditState.data }
        : { status: 'error', message: auditState.message }
      : { status: 'loading' }
    : { status: 'idle' }
  const isCurrentQueueResult =
    state.status === 'success' && state.requestKey === queueRequestKey
  const queueContext =
    queueView === 'mine'
      ? '接口未提供个人归属'
      : isCurrentQueueResult
        ? `${state.data.total} 条记录`
        : state.status === 'loading'
          ? '正在读取'
          : state.status === 'success'
            ? '正在更新'
            : '暂时不可用'
  const isMineView = queueView === 'mine'
  const visibleStatusFilter =
    queueView === 'reviewing' ? 'needs_review' : statusFilter
  const activeFilterCount =
    Number(Boolean(resourceTypeFilter)) +
    Number(queueView === 'all' && Boolean(statusFilter))
  const activeToolbarTab: ReviewCenterDetailTab = isMineView
    ? 'summary'
    : getReviewDetailTabForRole(activeDetailTab, currentWorkspace?.role)

  return (
    <section
      className={`resource-page review-center-page${
        isDetailOpen ? ' is-detail-open' : ''
      }`}
      aria-labelledby="review-center-heading"
    >
      <aside className="review-queue" aria-label="审核队列">
        <header className="review-queue__toolbar">
          <h1 id="review-center-heading" className="sr-only">
            审核中心
          </h1>
          <nav
            className="review-queue__views"
            role="tablist"
            aria-label="审核队列视图"
          >
            {queueViewTabs.map((tab) => (
              <button
                key={tab.value}
                ref={(node) => {
                  queueViewRefs.current[tab.value] = node
                }}
                id={`review-view-${tab.value}`}
                type="button"
                role="tab"
                aria-selected={queueView === tab.value}
                aria-controls="review-queue-panel"
                tabIndex={queueView === tab.value ? 0 : -1}
                className={queueView === tab.value ? 'is-active' : ''}
                onClick={() => updateQueueView(tab.value)}
                onKeyDown={(event) => handleQueueViewKeyDown(event, tab.value)}
              >
                {tab.label}
              </button>
            ))}
          </nav>
          <button
            className="review-icon-button"
            type="button"
            disabled={isMineView}
            onClick={reloadReviewItems}
            aria-label="刷新审核队列"
            title={isMineView ? '当前接口未提供个人审核列表' : '刷新审核队列'}
          >
            <RefreshCw size={16} aria-hidden="true" />
          </button>
        </header>

        <div className="review-queue__filters">
          <label className="review-queue__search">
            <span className="sr-only">筛选当前页的标题或编号</span>
            <Search size={15} aria-hidden="true" />
            <input
              type="search"
              value={searchValue}
              disabled={isMineView}
              placeholder={isMineView ? '当前接口未提供个人审核列表' : '搜索审核记录'}
              onChange={(event) => updateSearchValue(event.target.value)}
            />
          </label>
          <div className="review-filter">
            <button
              ref={filterButtonRef}
              className={`review-icon-button review-filter__trigger${
                isFilterMenuOpen ? ' is-open' : ''
              }${activeFilterCount > 0 ? ' is-filtered' : ''}`}
              type="button"
              disabled={isMineView}
              aria-label={
                activeFilterCount > 0
                  ? `筛选审核队列，已应用 ${activeFilterCount} 项筛选`
                  : '筛选审核队列'
              }
              aria-haspopup="menu"
              aria-expanded={isFilterMenuOpen}
              aria-controls="review-filter-menu"
              title={isMineView ? '当前接口未提供个人审核列表' : '筛选审核队列'}
              onClick={() => {
                cancelFilterSubmenuClose()
                setActiveFilterSection(null)
                setIsFilterMenuOpen((isOpen) => !isOpen)
              }}
            >
              <Filter size={16} aria-hidden="true" />
            </button>

            {isFilterMenuOpen && (
              <div
                ref={filterMenuRef}
                id="review-filter-menu"
                className="review-filter__popover"
                role="group"
                aria-label="审核队列筛选"
              >
                <div className="review-filter__menu" role="menu">
                  <button
                    type="button"
                    role="menuitem"
                    aria-haspopup="menu"
                    aria-expanded={activeFilterSection === 'status'}
                    aria-controls={
                      activeFilterSection === 'status'
                        ? 'review-filter-status-menu'
                        : undefined
                    }
                    className={
                      activeFilterSection === 'status' ? 'is-active' : ''
                    }
                    onMouseEnter={() => showFilterSection('status')}
                    onMouseLeave={scheduleFilterSubmenuClose}
                    onFocus={() => showFilterSection('status')}
                    onClick={() => showFilterSection('status')}
                  >
                    <CircleCheck size={15} aria-hidden="true" />
                    <span>状态</span>
                    <ChevronRight size={14} aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    aria-haspopup="menu"
                    aria-expanded={activeFilterSection === 'resource'}
                    aria-controls={
                      activeFilterSection === 'resource'
                        ? 'review-filter-resource-menu'
                        : undefined
                    }
                    className={
                      activeFilterSection === 'resource' ? 'is-active' : ''
                    }
                    onMouseEnter={() => showFilterSection('resource')}
                    onMouseLeave={scheduleFilterSubmenuClose}
                    onFocus={() => showFilterSection('resource')}
                    onClick={() => showFilterSection('resource')}
                  >
                    <Layers3 size={15} aria-hidden="true" />
                    <span>对象类型</span>
                    <ChevronRight size={14} aria-hidden="true" />
                  </button>
                </div>

                {activeFilterSection !== null && (
                  <div
                    id={
                      activeFilterSection === 'status'
                        ? 'review-filter-status-menu'
                        : 'review-filter-resource-menu'
                    }
                    className="review-filter__menu review-filter__submenu"
                    role="menu"
                    aria-label={
                      activeFilterSection === 'status' ? '状态' : '对象类型'
                    }
                    onMouseEnter={cancelFilterSubmenuClose}
                    onMouseLeave={scheduleFilterSubmenuClose}
                  >
                    {activeFilterSection === 'status' ? (
                      <>
                        <button
                          type="button"
                          role="menuitemradio"
                          aria-checked={visibleStatusFilter === ''}
                          className={
                            visibleStatusFilter === '' ? 'is-selected' : ''
                          }
                          onClick={() => updateStatusFilter('')}
                        >
                          <span>全部状态</span>
                          {visibleStatusFilter === '' && (
                            <Check size={15} aria-hidden="true" />
                          )}
                        </button>
                        {reviewStatusOrder.map((status) => {
                          const isSelected = visibleStatusFilter === status

                          return (
                            <button
                              key={status}
                              type="button"
                              role="menuitemradio"
                              aria-checked={isSelected}
                              className={isSelected ? 'is-selected' : ''}
                              onClick={() => updateStatusFilter(status)}
                            >
                              <span>{getReviewStatusMeta(status).label}</span>
                              {isSelected && (
                                <Check size={15} aria-hidden="true" />
                              )}
                            </button>
                          )
                        })}
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          role="menuitemradio"
                          aria-checked={resourceTypeFilter === ''}
                          className={
                            resourceTypeFilter === '' ? 'is-selected' : ''
                          }
                          onClick={() => updateResourceTypeFilter('')}
                        >
                          <span>全部对象</span>
                          {resourceTypeFilter === '' && (
                            <Check size={15} aria-hidden="true" />
                          )}
                        </button>
                        {reviewResourceTypeOrder.map((resourceType) => {
                          const isSelected = resourceTypeFilter === resourceType

                          return (
                            <button
                              key={resourceType}
                              type="button"
                              role="menuitemradio"
                              aria-checked={isSelected}
                              className={isSelected ? 'is-selected' : ''}
                              onClick={() =>
                                updateResourceTypeFilter(resourceType)
                              }
                            >
                              <span>
                                {getReviewResourceTypeMeta(resourceType).label}
                              </span>
                              {isSelected && (
                                <Check size={15} aria-hidden="true" />
                              )}
                            </button>
                          )
                        })}
                      </>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="review-queue__context" aria-live="polite">
          <strong>{queueViewLabels[queueView]}</strong>
          <span>{queueContext}</span>
        </div>

        <div
          id="review-queue-panel"
          className={`review-queue__list${isMineView ? ' is-static' : ''}`}
          role="tabpanel"
          aria-labelledby={`review-view-${queueView}`}
          aria-live="polite"
        >
          {isMineView && (
            <div className="review-queue__message">
              <LockKeyhole size={22} aria-hidden="true" />
              <strong>尚不能确认记录归属</strong>
              <p>当前审核数据没有创建者字段，页面不会使用审计操作者推测归属。</p>
            </div>
          )}

          {!isMineView && state.status === 'loading' && (
            <>
              <span className="sr-only" role="status">
                正在读取审核队列
              </span>
              <ReviewQueueSkeleton />
            </>
          )}

          {!isMineView && state.status === 'error' && (
            <div className="review-queue__message" role="alert">
              <strong>审核队列不可用</strong>
              <p>{state.message}</p>
              <button type="button" onClick={reloadReviewItems}>
                重新加载
              </button>
            </div>
          )}

          {!isMineView && isCurrentQueueResult && visibleItems.length === 0 && (
            <div className="review-queue__message">
              <FileCheck2 size={22} aria-hidden="true" />
              <strong>当前视图没有审核资源</strong>
              <p>
                {searchValue.trim()
                  ? '清除当前页筛选，或切换其他治理条件。'
                  : '切换资源类型或审核状态，查看其他治理阶段。'}
              </p>
            </div>
          )}

          {!isMineView &&
            state.status === 'success' &&
            visibleItems.map((item) => {
              const itemKey = getReviewItemKey(item)
              const resourceTypeMeta = getReviewResourceTypeMeta(
                item.resource_type,
              )
              const statusMeta = getReviewStatusMeta(item.status)
              const isSelected = itemKey === visibleSelectedKey

              return (
                <button
                  key={itemKey}
                  className={`review-queue-item${
                    isSelected ? ' is-selected' : ''
                  }`}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={(event) => selectReviewItem(item, event)}
                >
                  <span className="review-queue-item__primary">
                    <GitBranch size={15} aria-hidden="true" />
                    <strong>{item.title}</strong>
                    <time dateTime={item.created_at}>
                      {formatQueueDate(item.created_at)}
                    </time>
                  </span>
                  <span className="review-queue-item__secondary">
                    <span className="review-queue-item__identity">
                      <span>{resourceTypeMeta.shortLabel}</span>
                      <code title={item.resource_id}>{item.resource_id}</code>
                    </span>
                    <span
                      className={`review-status review-status--${statusMeta.tone}`}
                    >
                      {statusMeta.label}
                    </span>
                  </span>
                </button>
              )
            })}
        </div>

        {!isMineView && isCurrentQueueResult && state.data.total > 0 && (
          <div className="review-queue__pagination">
            <ResourcePagination
              page={state.data.page}
              total={state.data.total}
              hasNext={state.data.has_next}
              label="审核队列分页"
              onPrevious={() => changePage('previous')}
              onNext={() => changePage('next')}
            />
          </div>
        )}
      </aside>

      <article className="review-detail" aria-label="审核详情">
        <header className="review-detail__toolbar">
          <button
            className="review-detail__back"
            type="button"
            onClick={closeMobileDetail}
          >
            <ArrowLeft size={17} aria-hidden="true" />
            返回队列
          </button>
          <div
            className="review-detail__tabs"
            role="tablist"
            aria-label="审核详情视图"
          >
            <button
              ref={summaryTabRef}
              id="review-summary-tab"
              type="button"
              role="tab"
              aria-selected={activeToolbarTab === 'summary'}
              aria-controls={
                isMineView
                  ? 'review-mine-summary-panel'
                  : selectedItem
                    ? 'review-summary-panel'
                    : undefined
              }
              tabIndex={activeToolbarTab === 'summary' ? 0 : -1}
              disabled={!selectedItem && !isMineView}
              className={activeToolbarTab === 'summary' ? 'is-active' : ''}
              onClick={() => updateDetailTab('summary')}
              onKeyDown={handleDetailTabKeyDown}
            >
              摘要
            </button>
            {canViewAudit && (
              <button
                ref={auditTabRef}
                id="review-audit-tab"
                type="button"
                role="tab"
                aria-selected={activeToolbarTab === 'audit'}
                aria-controls={selectedItem ? 'review-audit-panel' : undefined}
                tabIndex={activeToolbarTab === 'audit' ? 0 : -1}
                disabled={!selectedItem}
                className={activeToolbarTab === 'audit' ? 'is-active' : ''}
                onClick={() => updateDetailTab('audit')}
                onKeyDown={handleDetailTabKeyDown}
              >
                审计变更
              </button>
            )}
          </div>
        </header>

        <div className="review-transition-feedback-slot" aria-live="polite">
          {transitionFeedback && (
            <div
              ref={transitionFeedbackRef}
              className={`review-transition-feedback review-transition-feedback--${transitionFeedback.tone}`}
              role={transitionFeedback.tone === 'error' ? 'alert' : 'status'}
              tabIndex={-1}
            >
              <span>{transitionFeedback.message}</span>
              <button
                type="button"
                onClick={() => {
                  setTransitionFeedback(null)
                  detailHeadingRef.current?.focus()
                }}
              >
                关闭
              </button>
            </div>
          )}
        </div>

        {isMineView ? (
          <div ref={detailScrollRef} className="review-detail__scroll">
            <header className="review-detail__hero review-detail__hero--mine">
              <h2 ref={detailHeadingRef} tabIndex={-1}>
                由我创建
              </h2>
              <p className="review-detail__lead">
                暂无可展示的个人审核记录。
              </p>
            </header>

            <div
              id="review-mine-summary-panel"
              className="review-detail__content"
              role="tabpanel"
              aria-labelledby="review-summary-tab"
            />
          </div>
        ) : selectedItem && selectedResourceTypeMeta && selectedStatusMeta ? (
          <div ref={detailScrollRef} className="review-detail__scroll">
            <header className="review-detail__hero">
              <div className="review-detail__kicker">
                <span>{selectedResourceTypeMeta.label}</span>
                <span
                  className={`review-status review-status--${selectedStatusMeta.tone}`}
                >
                  {selectedStatusMeta.label}
                </span>
              </div>
              <h2
                ref={detailHeadingRef}
                id="review-detail-heading"
                tabIndex={-1}
              >
                {selectedItem.title}
              </h2>
              <dl className="review-detail__metadata">
                <div>
                  <dt>资源 ID</dt>
                  <dd>
                    <code>{selectedItem.resource_id}</code>
                  </dd>
                </div>
                <div>
                  <dt>创建时间</dt>
                  <dd>
                    <time dateTime={selectedItem.created_at}>
                      {formatDateTime(selectedItem.created_at)}
                    </time>
                  </dd>
                </div>
              </dl>
              {availableReviewActions.length > 0 && (
                <section
                  className="review-detail__actions"
                  aria-label="可用审核操作"
                >
                  <span>下一步操作</span>
                  <div>
                    {availableReviewActions.map((action) => {
                      const actionCopy = reviewActionConfirmationCopy[action]
                      return (
                        <button
                          key={action}
                          className={`review-transition-trigger review-transition-trigger--${actionCopy.tone}`}
                          type="button"
                          disabled={isTransitionSubmitting}
                          onClick={(event) =>
                            openReviewTransition(
                              selectedItem,
                              action,
                              event.currentTarget,
                            )
                          }
                        >
                          {getReviewActionLabel(action)}
                        </button>
                      )
                    })}
                  </div>
                </section>
              )}
              {hasRoleRestrictedActions && (
                <p className="review-detail__actions-restricted">
                  当前角色可以查看此记录，但不能执行当前状态下的审核操作。
                </p>
              )}
            </header>

            {activeToolbarTab === 'summary' && (
              <div
                id="review-summary-panel"
                className="review-detail__content"
                role="tabpanel"
                aria-labelledby="review-summary-tab"
              >
                {selectedItem.resource_type === 'occupation_field' ? (
                  <ReviewOccupationFieldSummary
                    state={visibleOccupationFieldState}
                    onRetry={retryOccupationFieldDetail}
                  />
                ) : missingDetail ? (
                  <section
                    className="review-detail__section review-detail__missing-state"
                    aria-labelledby="review-missing-detail-heading"
                  >
                    <h3 id="review-missing-detail-heading">
                      {missingDetail.title}
                    </h3>
                    <p>{missingDetail.description}</p>
                  </section>
                ) : null}
              </div>
            )}

            {activeToolbarTab === 'audit' && canViewAudit && (
              <div
                id="review-audit-panel"
                className="review-detail__content review-detail__content--audit"
                role="tabpanel"
                aria-labelledby="review-audit-tab"
              >
                <div className="review-audit-heading">
                  <h3>审计变更</h3>
                  <p>按时间查看该资源的真实变更。</p>
                </div>

                {visibleAuditState.status === 'loading' && (
                  <div className="review-audit-loading" role="status">
                    正在读取审计变更
                  </div>
                )}

                {visibleAuditState.status === 'error' && (
                  <div className="review-audit-error" role="alert">
                    <strong>审计记录不可用</strong>
                    <p>{visibleAuditState.message}</p>
                    <button
                      type="button"
                      onClick={() =>
                        setAuditRequestVersion((version) => version + 1)
                      }
                    >
                      重新加载
                    </button>
                  </div>
                )}

                {visibleAuditState.status === 'success' &&
                  visibleAuditState.data.items.length === 0 && (
                    <div className="review-audit-empty">
                      <strong>暂无审计变更</strong>
                      <p>当前资源还没有可读取的审计事件。</p>
                    </div>
                  )}

                {visibleAuditState.status === 'success' &&
                  visibleAuditState.data.items.length > 0 && (
                    <div className="review-audit-list">
                      {visibleAuditState.data.items.map((auditItem, index) => (
                        <details
                          key={auditItem.audit_id}
                          className="review-audit-event"
                          open={index === 0}
                        >
                          <summary>
                            <span>
                              <strong>{auditItem.action}</strong>
                              {auditItem.actor_id && (
                                <small className="review-audit-event__actor">
                                  {auditItem.actor_id}
                                </small>
                              )}
                              <time dateTime={auditItem.created_at}>
                                {formatDateTime(auditItem.created_at)}
                              </time>
                            </span>
                            <ChevronRight
                              className="review-audit-event__chevron"
                              size={16}
                              aria-hidden="true"
                            />
                          </summary>
                          <div className="review-audit-event__body">
                            <dl className="review-audit-event__actor-detail">
                              <div>
                                <dt>操作者</dt>
                                <dd>
                                  {auditItem.actor_id ?? '未记录身份'}
                                  {auditItem.actor_type && (
                                    <small>{auditItem.actor_type}</small>
                                  )}
                                </dd>
                              </div>
                            </dl>
                            <div className="review-audit-diff">
                              <AuditSnapshot
                                label="变更前"
                                data={auditItem.before_data}
                                tone="before"
                              />
                              <AuditSnapshot
                                label="变更后"
                                data={auditItem.after_data}
                                tone="after"
                              />
                            </div>
                            <details className="review-audit-technical">
                              <summary>技术信息</summary>
                              <dl>
                                <div>
                                  <dt>请求编号</dt>
                                  <dd>
                                    <code>{auditItem.request_id ?? '为空'}</code>
                                  </dd>
                                </div>
                                <div>
                                  <dt>审计编号</dt>
                                  <dd>
                                    <code>{auditItem.audit_id}</code>
                                  </dd>
                                </div>
                              </dl>
                            </details>
                          </div>
                        </details>
                      ))}
                    </div>
                  )}
              </div>
            )}
          </div>
        ) : (
          <div className="review-detail__empty">
            <FileCheck2 size={28} aria-hidden="true" />
            <strong>
              {state.status === 'loading'
                ? '正在读取审核详情'
                : selectedKey
                  ? '没有找到指定审核记录'
                  : '选择一条审核记录'}
            </strong>
            <p>
              {selectedKey
                ? '该记录不在当前页或当前筛选结果中，请返回队列重新选择。'
                : '从队列中选择资源，在这里核对摘要和审计变更。'}
            </p>
          </div>
        )}
      </article>

      <dialog
        ref={transitionDialogRef}
        className="review-transition-dialog"
        aria-labelledby="review-transition-dialog-heading"
        aria-describedby="review-transition-dialog-description"
        onCancel={(event) => {
          event.preventDefault()
          closeReviewTransition()
        }}
      >
        {pendingTransition && pendingActionCopy && (
          <form
            className="review-transition-dialog__form"
            onSubmit={handleReviewTransitionSubmit}
            aria-busy={isTransitionSubmitting || undefined}
            noValidate
          >
            <header>
              <p>审核状态变更</p>
              <h2 id="review-transition-dialog-heading">
                确认{pendingActionLabel}
              </h2>
            </header>

            <div className="review-transition-dialog__body">
              <p id="review-transition-dialog-description">
                {pendingActionCopy.description}
              </p>
              <dl>
                <div>
                  <dt>资源</dt>
                  <dd>{pendingTransition.item.title}</dd>
                </div>
                <div>
                  <dt>当前状态</dt>
                  <dd>{getReviewStatusMeta(pendingTransition.item.status).label}</dd>
                </div>
              </dl>

              {pendingActionRequiresNote && (
                <label className="review-transition-dialog__note">
                  <span>
                    {pendingTransition.action === 'reject'
                      ? '驳回说明'
                      : '归档说明'}
                    <small>必填</small>
                  </span>
                  <textarea
                    ref={transitionNoteRef}
                    value={transitionNote}
                    rows={4}
                    required
                    placeholder={
                      pendingTransition.action === 'reject'
                        ? '说明需要补充或修正的内容'
                        : '说明本次归档原因'
                    }
                    aria-invalid={transitionFieldError ? true : undefined}
                    aria-describedby={
                      transitionFieldError
                        ? 'review-transition-note-error'
                        : undefined
                    }
                    disabled={isTransitionSubmitting}
                    onChange={(event) => {
                      setTransitionNote(event.target.value)
                      if (transitionFieldError) setTransitionFieldError(null)
                    }}
                  />
                  {transitionFieldError && (
                    <small id="review-transition-note-error" role="alert">
                      {transitionFieldError}
                    </small>
                  )}
                </label>
              )}

              {transitionFormError && (
                <p className="review-transition-dialog__error" role="alert">
                  {transitionFormError}
                </p>
              )}
            </div>

            <footer>
              <button
                type="button"
                disabled={isTransitionSubmitting}
                onClick={() => closeReviewTransition()}
              >
                取消
              </button>
              <button
                ref={transitionConfirmRef}
                className={`review-transition-dialog__confirm review-transition-dialog__confirm--${pendingActionCopy.tone}`}
                type="submit"
                disabled={isTransitionSubmitting}
              >
                {isTransitionSubmitting && (
                  <LoaderCircle className="review-transition-spinner" aria-hidden="true" />
                )}
                {isTransitionSubmitting ? '正在提交' : `确认${pendingActionLabel}`}
              </button>
            </footer>
          </form>
        )}
      </dialog>
    </section>
  )
}
