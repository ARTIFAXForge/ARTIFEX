/**
 * `/app/graphs` 的落地页：图谱快照目录。
 *
 * 三件事和既有页面不同：
 * - 取数走 `src/api/resource.ts`（`useResource` / `useMutation`），去重、缓存、
 *   abort 与退避重试都由查询层负责，页面不再自己写 `useEffect + AbortController`
 * - 错误走 `shared/errors/apiError.ts` 的 `classifyApiError`：404 有出口、
 *   429 会倒计时、requestId 直接印在页面上
 * - 删除是不可逆动作：受 `canRebuild`（对齐服务端的 knowledge.rebuild）门控，
 *   并且必须在行内二次确认
 *
 * 这个组件刻意不认识路由：打开某份快照走 `graphLinks` 生成的 href，客户端路由
 * 由宿主通过 `onOpenSnapshot` 叠加接管；新建快照与「删掉的是哪一份」同样由调用方
 * 注入回调处理。
 */

import { Network, Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { useMutation, useResource } from '../../api/resource.ts'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  rolesWithPermission,
  workspaceRoleLabels,
} from '../auth/permissions.ts'
import {
  deleteGraphSnapshot,
  getCompleteGraphSnapshotExport,
  getGraphSnapshotExport,
  listGraphSnapshots,
} from './api'
import { GraphApiErrorNotice } from './GraphApiErrorNotice.tsx'
import {
  getSnapshotDownloadFileName,
  serializeSnapshotExport,
} from './graphRequests'
import { SnapshotDirectoryRow } from './SnapshotDirectoryRow.tsx'
import type { GraphSnapshotListPage } from './types'
import './SnapshotDirectory.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type SnapshotDirectoryProps = {
  /** 对齐服务端 POST/DELETE /graphs/snapshots 的 knowledge.rebuild 门。 */
  canRebuild?: boolean
  pageSize?: number
  onCreateSnapshot?: (() => void) | undefined
  /**
   * 宿主接管「打开」的左键那一次点击，走客户端路由。行内仍然是一个真链接，
   * 中键 / Cmd+点击 / 右键复制照常——两者是叠加，不是二选一。
   */
  onOpenSnapshot?: ((snapshotId: string) => void) | undefined
  /** 本机「最近查看」过的快照；只是识别提示，不是数据事实。 */
  recentSnapshotIds?: readonly string[] | undefined
  /**
   * 删除成功后通知宿主。宿主据此把这份快照从「最近查看」里抹掉，并在删的正是
   * 地址栏里那一份时把用户送回目录层——否则用户会停在一个指向已删快照的地址上。
   */
  onSnapshotDeleted?: ((snapshotId: string) => void) | undefined
  /** 可注入的“现在”，让相对时间在测试里可复现。 */
  now?: Date | undefined
}

const rebuildRoleNames = rolesWithPermission('knowledge.rebuild')
  .map((role) => workspaceRoleLabels[role])
  .join(' / ')

function triggerSnapshotDownload(fileName: string, content: string): void {
  // 浏览器之外（jsdom、SSR）没有 createObjectURL；导出数据本身已经拿到了，
  // 缺一个下载动作不该炸掉整个页面。
  if (typeof URL.createObjectURL !== 'function') return

  const blob = new Blob([content], { type: 'application/json;charset=utf-8' })
  const downloadUrl = URL.createObjectURL(blob)
  const anchor = document.createElement('a')

  anchor.href = downloadUrl
  anchor.download = fileName
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1_000)
}

function useSnapshotDirectoryActions(
  onSnapshotDeleted: SnapshotDirectoryProps['onSnapshotDeleted'],
  refetch: () => void,
) {
  const [confirmingId, setConfirmingId] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const download = useMutation({
    mutationFn: async (snapshotId: string) => {
      const snapshot = await getCompleteGraphSnapshotExport(
        snapshotId,
        undefined,
        getGraphSnapshotExport,
      )
      triggerSnapshotDownload(
        getSnapshotDownloadFileName(snapshotId),
        serializeSnapshotExport(snapshot),
      )
      return snapshot
    },
  })
  const remove = useMutation({
    mutationFn: (snapshotId: string) => deleteGraphSnapshot(snapshotId),
    onSuccess: (_result, snapshotId) => {
      setConfirmingId(null)
      onSnapshotDeleted?.(snapshotId)
      refetch()
    },
  })

  function runDownload(snapshotId: string) {
    setBusyId(snapshotId)
    download.mutate(snapshotId).catch(() => {})
  }
  function runDelete(snapshotId: string) {
    setBusyId(snapshotId)
    remove.mutate(snapshotId).catch(() => {})
  }

  return {
    busyId,
    confirmingId,
    download,
    remove,
    runDelete,
    runDownload,
    setConfirmingId,
  }
}

export function SnapshotDirectory({
  canRebuild = false,
  pageSize = 20,
  onCreateSnapshot,
  onOpenSnapshot,
  recentSnapshotIds,
  onSnapshotDeleted,
  now,
}: SnapshotDirectoryProps) {
  const { text } = useUiLanguage()
  const [page, setPage] = useState(1)
  // 输入即请求会把每一次敲键都变成一次服务端筛选；这里是提交式筛选，
  // 回车或点「筛选」才生效，同时也让「当前生效的关键词」有一个明确的取值。
  const [labelInput, setLabelInput] = useState('')
  const [labelFilter, setLabelFilter] = useState('')

  const snapshots = useResource(
    ['graphs', 'snapshots', page, pageSize, labelFilter],
    ({ signal }) => listGraphSnapshots(
      {
        page,
        pageSize,
        ...(labelFilter ? { labelContains: labelFilter } : {}),
      },
      signal,
    ),
    { staleTime: 15_000 },
  )

  const actions = useSnapshotDirectoryActions(
    onSnapshotDeleted,
    () => { void snapshots.refetch() },
  )

  const listing = snapshots.data
  const isFirstLoad = listing === undefined && snapshots.error === undefined

  return (
    <section className="resource-page snapshot-directory" aria-labelledby="snapshot-directory-heading">
      <ResourcePageHeader
        icon={Network}
        headingId="snapshot-directory-heading"
        eyebrow={text('能力图谱', 'Capability graph')}
        title={text('图谱快照', 'Graph snapshots')}
        actions={canRebuild && onCreateSnapshot ? (
          <button className="rw-button rw-button--primary" type="button" onClick={onCreateSnapshot}>
            <Plus size={16} aria-hidden="true" />
            {text('新建快照', 'New snapshot')}
          </button>
        ) : undefined}
      />

      <SnapshotDirectoryCommandBar
        labelInput={labelInput}
        onLabelInputChange={setLabelInput}
        onSubmit={() => {
          setPage(1)
          setLabelFilter(labelInput.trim())
        }}
      />

      {isFirstLoad && <ResourceFeedback tone="loading">{text('正在读取快照目录……', 'Loading snapshot directory…')}</ResourceFeedback>}

      <SnapshotDirectoryErrors
        listError={snapshots.error}
        downloadError={actions.download.error}
        deleteError={actions.remove.error}
        onRetry={() => void snapshots.refetch()}
      />

      {listing?.items.length === 0 && (
        <SnapshotDirectoryEmpty
          canRebuild={canRebuild}
          labelFilter={labelFilter}
          onClearFilter={() => {
            setLabelInput('')
            setLabelFilter('')
            setPage(1)
          }}
          onCreateSnapshot={onCreateSnapshot}
        />
      )}

      {listing !== undefined && listing.items.length > 0 && (
        <SnapshotDirectoryList
          listing={listing}
          page={page}
          labelFilter={labelFilter}
          canRebuild={canRebuild}
          onOpenSnapshot={onOpenSnapshot}
          recentSnapshotIds={recentSnapshotIds}
          busyId={actions.busyId}
          downloadPending={actions.download.isPending}
          deletePending={actions.remove.isPending}
          confirmingId={actions.confirmingId}
          onDownload={actions.runDownload}
          onRequestDelete={actions.setConfirmingId}
          onCancelDelete={() => actions.setConfirmingId(null)}
          onConfirmDelete={actions.runDelete}
          onPageChange={setPage}
          now={now}
        />
      )}
    </section>
  )
}

type SnapshotDirectoryCommandBarProps = {
  labelInput: string
  onLabelInputChange: (value: string) => void
  onSubmit: () => void
}

function SnapshotDirectoryCommandBar({
  labelInput,
  onLabelInputChange,
  onSubmit,
}: SnapshotDirectoryCommandBarProps) {
  const { text } = useUiLanguage()
  return (
    <form
      className="rw-commandbar"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      <div className="rw-commandbar__lead">
        <strong>{text('快照目录', 'Snapshot directory')}</strong>
        <span>{text('快照是某一时刻已发布岗位图谱的冻结副本，内容不再随岗位变化', 'Snapshots are frozen copies of the published job graph and do not change with later job updates.')}</span>
      </div>
      <label className="rw-control rw-control--wide" htmlFor="snapshot-label-filter">
        <span>{text('标签关键词', 'Label keyword')}</span>
        <input
          id="snapshot-label-filter"
          type="search"
          value={labelInput}
          placeholder={text('按标签筛选，回车生效', 'Filter by label and press Enter')}
          onChange={(event) => onLabelInputChange(event.target.value)}
        />
      </label>
      <button className="rw-button" type="submit">
        <Search size={15} aria-hidden="true" />
        {text('筛选', 'Filter')}
      </button>
    </form>
  )
}

type SnapshotDirectoryErrorsProps = {
  listError: unknown
  downloadError: unknown
  deleteError: unknown
  onRetry: () => void
}

/**
 * 三条错误各自呈现，不合并成一条：列表挂了和某一次删除挂了是两回事，
 * 合并之后用户分不清「目录还能不能用」。删除与导出用 snapshot 语义，
 * 于是 404 说的是「快照已经不在了」而不是泛泛的「未找到该资源」。
 */
function SnapshotDirectoryErrors({
  listError,
  downloadError,
  deleteError,
  onRetry,
}: SnapshotDirectoryErrorsProps) {
  const { text } = useUiLanguage()
  const snapshotGone = {
    resourceKind: 'snapshot',
    notFoundActions: [{ kind: 'retry', label: text('刷新快照目录', 'Refresh snapshot directory') }],
  } as const

  return (
    <>
      {listError !== undefined && (
        <GraphApiErrorNotice
          error={listError}
          classifyOptions={{ resource: text('快照目录', 'snapshot directory') }}
          onRetry={onRetry}
        />
      )}
      {downloadError !== undefined && (
        <GraphApiErrorNotice
          error={downloadError}
          classifyOptions={{ resource: text('快照导出', 'snapshot export'), ...snapshotGone }}
          onRetry={onRetry}
        />
      )}
      {deleteError !== undefined && (
        <GraphApiErrorNotice
          error={deleteError}
          classifyOptions={{ resource: text('快照', 'snapshot'), ...snapshotGone }}
          onRetry={onRetry}
        />
      )}
    </>
  )
}

type SnapshotDirectoryListProps = {
  listing: GraphSnapshotListPage
  page: number
  labelFilter: string
  canRebuild: boolean
  onOpenSnapshot?: ((snapshotId: string) => void) | undefined
  recentSnapshotIds?: readonly string[] | undefined
  /** 正在被某个动作占用的那一行；配合下面两个 pending 才能定位到具体动作。 */
  busyId: string | null
  downloadPending: boolean
  deletePending: boolean
  confirmingId: string | null
  onDownload: (snapshotId: string) => void
  onRequestDelete: (snapshotId: string) => void
  onCancelDelete: () => void
  onConfirmDelete: (snapshotId: string) => void
  onPageChange: (updater: (current: number) => number) => void
  now?: Date | undefined
}

function SnapshotDirectoryList({
  listing,
  page,
  labelFilter,
  canRebuild,
  onOpenSnapshot,
  recentSnapshotIds,
  busyId,
  downloadPending,
  deletePending,
  confirmingId,
  onDownload,
  onRequestDelete,
  onCancelDelete,
  onConfirmDelete,
  onPageChange,
  now,
}: SnapshotDirectoryListProps) {
  const { text } = useUiLanguage()
  return (
    <div className="rw-collection rw-directory">
      <div className="rw-collection__titlebar">
        <h2>{text('已保存的快照', 'Saved snapshots')}</h2>
        <span className="rw-count">
          {listing.total} {text('份快照', 'snapshots')}
          {labelFilter ? ` ${text('（标签含「', '(label contains "')}${labelFilter}${text('」）', '")')}` : ''}
        </span>
      </div>
      <div className="rw-directory__head" aria-hidden="true">
        <span>{text('快照', 'Snapshot')}</span><span>{text('状态', 'Status')}</span><span>{text('创建于', 'Created')}</span>
        <span>{text('内容', 'Content')}</span><span>{text('操作', 'Actions')}</span>
      </div>
      {listing.items.map((snapshot) => (
        <SnapshotDirectoryRow
          key={snapshot.snapshot_id}
          snapshot={snapshot}
          canRebuild={canRebuild}
          onOpen={onOpenSnapshot}
          isRecent={recentSnapshotIds?.includes(snapshot.snapshot_id) ?? false}
          isDownloading={downloadPending && busyId === snapshot.snapshot_id}
          isDeleting={deletePending && busyId === snapshot.snapshot_id}
          confirmingDelete={confirmingId === snapshot.snapshot_id}
          onDownload={onDownload}
          onRequestDelete={onRequestDelete}
          onCancelDelete={onCancelDelete}
          onConfirmDelete={onConfirmDelete}
          now={now}
        />
      ))}
      <ResourcePagination
        label={text('快照目录分页', 'Snapshot directory pagination')}
        page={page}
        total={listing.total}
        hasNext={listing.has_more}
        onPrevious={() => onPageChange((current) => Math.max(1, current - 1))}
        onNext={() => onPageChange((current) => current + 1)}
      />
    </div>
  )
}

type SnapshotDirectoryEmptyProps = {
  canRebuild: boolean
  labelFilter: string
  onClearFilter: () => void
  onCreateSnapshot?: (() => void) | undefined
}

/**
 * 空态要说清三件事：没有什么、为什么会没有、下一步做什么。
 * 没有权限时第三件事换成「需要哪些角色」—— 给一个点了必然 403 的按钮更糟。
 */
function SnapshotDirectoryEmpty({
  canRebuild,
  labelFilter,
  onClearFilter,
  onCreateSnapshot,
}: SnapshotDirectoryEmptyProps) {
  const { text } = useUiLanguage()
  if (labelFilter) {
    return (
      <ResourceEmpty
        title={text('没有匹配的快照', 'No matching snapshots')}
        description={`${text('没有标签包含「', 'No snapshot label contains "')}${labelFilter}${text('」的快照。换个关键词，或者清除筛选看看全部快照。', '". Try another keyword or clear the filter.')}`}
        action={
          <button className="rw-button" type="button" onClick={onClearFilter}>
            {text('清除筛选', 'Clear filter')}
          </button>
        }
      />
    )
  }

  return (
    <ResourceEmpty
      title={text('尚无图谱快照', 'No graph snapshots yet')}
      description={
        canRebuild
          ? text('快照是某一时刻已发布岗位图谱的冻结副本。新建一份，之后就能回看、对比与分享这一时刻的图谱。', 'Snapshots preserve a published job graph at a point in time for later review, comparison, and sharing.')
          : text(
              `快照是某一时刻已发布岗位图谱的冻结副本。新建快照需要 ${rebuildRoleNames} 角色，可以请具备权限的成员创建。`,
              `Snapshots are frozen copies of the published job graph. Creating one requires the ${rebuildRoleNames} role; ask an authorized member to create it.`,
            )
      }
      action={canRebuild && onCreateSnapshot ? (
        <button className="rw-button rw-button--primary" type="button" onClick={onCreateSnapshot}>
          <Plus size={16} aria-hidden="true" />
          {text('新建快照', 'New snapshot')}
        </button>
      ) : undefined}
    />
  )
}
