/**
 * 快照目录的一行。
 *
 * 一行要同时回答四个问题：这是哪份快照（标签 + 可复制的 ID）、它现在能不能用
 * （状态）、它有多旧（相对时间，绝对时间挂在 title 上）、它里面有多少东西
 * （六个计数）。删除是不可逆动作，因此受 `canRebuild` 门控并且必须二次确认。
 */

import { Check, Copy, Download, Trash2 } from 'lucide-react'
import { useState, type MouseEvent } from 'react'
import { getGraphSnapshotHref } from './graphLinks.ts'
import {
  formatAbsoluteTime,
  formatCount,
  formatRelativeTime,
  formatSnapshotLabel,
  getSnapshotCountEntries,
  snapshotStatusLabels,
  snapshotStatusPillModifiers,
} from './graphFormatting.ts'
import type { GraphSnapshotSummary } from './types'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

type DeleteConfirmationProps = {
  title: string
  isDeleting: boolean
  onCancel: () => void
  onConfirm: () => void
}

/**
 * 二次确认就地展开，而不是弹一个 confirm()：删除按钮的位置不变，用户看得见
 * 自己要删的是哪一行，也不需要读一句脱离上下文的系统弹窗。
 */
function DeleteConfirmation({
  title,
  isDeleting,
  onCancel,
  onConfirm,
}: DeleteConfirmationProps) {
  const { text } = useUiLanguage()
  return (
    <>
      <span className="snapshot-directory__confirm">{text('删除后不可恢复', 'Deletion cannot be undone')}</span>
      <button
        className="rw-button rw-button--danger"
        type="button"
        disabled={isDeleting}
        aria-label={`${text('确认删除快照', 'Confirm deletion of snapshot')} 「${title}」`}
        onClick={onConfirm}
      >
        {isDeleting ? text('删除中…', 'Deleting…') : text('确认删除', 'Confirm delete')}
      </button>
      <button className="rw-button rw-button--quiet" type="button" onClick={onCancel}>
        {text('取消', 'Cancel')}
      </button>
    </>
  )
}

/**
 * 「打开」永远是一个真链接：href 由 `graphLinks` 生成，中键、右键复制、
 * Cmd/Ctrl 点开新标签全部照常。宿主给了 `onOpen` 才额外接管左键那一次点击，
 * 走客户端路由而不是整页重载——两者是叠加关系，不是二选一。
 */
function shouldHandOffToHost(event: MouseEvent<HTMLAnchorElement>): boolean {
  return (
    event.button === 0 &&
    !event.metaKey &&
    !event.ctrlKey &&
    !event.shiftKey &&
    !event.altKey
  )
}

export type SnapshotDirectoryRowProps = {
  snapshot: GraphSnapshotSummary
  canRebuild: boolean
  /** 宿主接管「打开」时的客户端路由回调；不给就退回浏览器自己的跳转。 */
  onOpen?: ((snapshotId: string) => void) | undefined
  /** 这一份是本机「最近查看」过的；只是排序与识别提示，不是数据事实。 */
  isRecent?: boolean
  isDownloading: boolean
  isDeleting: boolean
  confirmingDelete: boolean
  onDownload: (snapshotId: string) => void
  onRequestDelete: (snapshotId: string) => void
  onCancelDelete: () => void
  onConfirmDelete: (snapshotId: string) => void
  /** 可注入的“现在”，让相对时间在测试里可复现。 */
  now?: Date | undefined
}

type SnapshotDirectoryActionsProps = Pick<
  SnapshotDirectoryRowProps,
  | 'canRebuild'
  | 'onOpen'
  | 'isDownloading'
  | 'isDeleting'
  | 'confirmingDelete'
  | 'onDownload'
  | 'onRequestDelete'
  | 'onCancelDelete'
  | 'onConfirmDelete'
> & {
  snapshotId: string
  title: string
  isReady: boolean
  isBuilding: boolean
}

function SnapshotDirectoryActions({
  snapshotId,
  title,
  isReady,
  isBuilding,
  canRebuild,
  onOpen,
  isDownloading,
  isDeleting,
  confirmingDelete,
  onDownload,
  onRequestDelete,
  onCancelDelete,
  onConfirmDelete,
}: SnapshotDirectoryActionsProps) {
  const { text } = useUiLanguage()
  if (confirmingDelete) {
    return (
      <DeleteConfirmation
        title={title}
        isDeleting={isDeleting}
        onCancel={onCancelDelete}
        onConfirm={() => onConfirmDelete(snapshotId)}
      />
    )
  }

  return (
    <>
      {isReady ? (
        <a
          className="rw-button"
          href={getGraphSnapshotHref(snapshotId)}
          aria-label={`${text('打开快照', 'Open snapshot')} 「${title}」`}
          onClick={(event) => {
            if (onOpen === undefined || !shouldHandOffToHost(event)) return
            event.preventDefault()
            onOpen(snapshotId)
          }}
        >
          {text('打开', 'Open')}
        </a>
      ) : (
        <button
          className="rw-button"
          type="button"
          disabled
          title={isBuilding ? text('快照还在构建中', 'Snapshot is still building') : text('快照构建失败，没有可看的图', 'Snapshot build failed; no graph is available')}
        >
          {text('打开', 'Open')}
        </button>
      )}
      <button
        className="rw-button rw-button--quiet"
        type="button"
        disabled={!isReady || isDownloading}
        aria-label={`${text('下载快照', 'Download snapshot')} 「${title}」`}
        title={isReady ? undefined : text('只有构建完成的快照才有可导出的图数据', 'Only completed snapshots can be exported')}
        onClick={() => onDownload(snapshotId)}
      >
        <Download size={15} aria-hidden="true" />
        {isDownloading ? text('下载中…', 'Downloading…') : text('下载', 'Download')}
      </button>
      {canRebuild && (
        <button
          className="rw-button rw-button--quiet"
          type="button"
          disabled={isBuilding}
          aria-label={`${text('删除快照', 'Delete snapshot')} 「${title}」`}
          title={isBuilding ? text('构建中的快照不能删除', 'A snapshot being built cannot be deleted') : undefined}
          onClick={() => onRequestDelete(snapshotId)}
        >
          <Trash2 size={15} aria-hidden="true" />
          {text('删除', 'Delete')}
        </button>
      )}
    </>
  )
}

export function SnapshotDirectoryRow({
  snapshot,
  canRebuild,
  onOpen,
  isRecent = false,
  isDownloading,
  isDeleting,
  confirmingDelete,
  onDownload,
  onRequestDelete,
  onCancelDelete,
  onConfirmDelete,
  now,
}: SnapshotDirectoryRowProps) {
  const { english, locale, text } = useUiLanguage()
  const [copied, setCopied] = useState(false)
  const snapshotId = snapshot.snapshot_id
  const isReady = snapshot.status === 'ready'
  const isBuilding = snapshot.status === 'building'
  const title = formatSnapshotLabel(snapshot.label, locale)

  async function copySnapshotId() {
    try {
      await navigator.clipboard?.writeText(snapshotId)
      setCopied(true)
    } catch {
      // 剪贴板可能被浏览器策略拒绝。ID 本身就明晃晃地印在按钮上，
      // 用户仍然可以手动选中复制，所以这里不弹错误打断他。
      setCopied(false)
    }
  }

  return (
    <article className="rw-source-row snapshot-directory__row">
      <div className="rw-source-row__identity">
        <strong>{title}</strong>
        {/* 只是本机的浏览痕迹，不是数据事实——所以做成弱提示而不是状态药丸。 */}
        {isRecent && (
          <span className="snapshot-directory__recent">{text('最近查看', 'Recently viewed')}</span>
        )}
        <button
          className="rw-button rw-button--quiet snapshot-directory__id"
          type="button"
          aria-label={`${text('复制快照 ID', 'Copy snapshot ID')} ${snapshotId}`}
          onClick={() => void copySnapshotId()}
        >
          <code>{snapshotId}</code>
          {copied
            ? <Check size={13} aria-hidden="true" />
            : <Copy size={13} aria-hidden="true" />}
        </button>
        <span aria-live="polite" className="snapshot-directory__copied">
          {copied ? text('已复制快照 ID', 'Snapshot ID copied') : ''}
        </span>
      </div>

      <span className={`rw-pill ${snapshotStatusPillModifiers[snapshot.status]}`}>
        {english ? ({ building: 'Building', ready: 'Ready', failed: 'Failed' } as const)[snapshot.status] : snapshotStatusLabels[snapshot.status]}
      </span>

      <div className="snapshot-directory__time">
        <time dateTime={snapshot.created_at} title={formatAbsoluteTime(snapshot.created_at, locale)}>
          {formatRelativeTime(snapshot.created_at, now, locale)}
        </time>
        {snapshot.created_by && <small>{snapshot.created_by}</small>}
      </div>

      <dl className="snapshot-directory__counts">
        {getSnapshotCountEntries(snapshot, locale).map((entry) => (
          <div key={entry.key}>
            <dt>{entry.label}</dt>
            <dd>{formatCount(entry.value, locale)}</dd>
          </div>
        ))}
      </dl>

      <div className="rw-inline-actions snapshot-directory__actions">
        <SnapshotDirectoryActions
          snapshotId={snapshotId}
          title={title}
          isReady={isReady}
          isBuilding={isBuilding}
          canRebuild={canRebuild}
          onOpen={onOpen}
          isDownloading={isDownloading}
          isDeleting={isDeleting}
          confirmingDelete={confirmingDelete}
          onDownload={onDownload}
          onRequestDelete={onRequestDelete}
          onCancelDelete={onCancelDelete}
          onConfirmDelete={onConfirmDelete}
        />
      </div>
    </article>
  )
}
