/*
 * 简历页面预览 + 坐标标注。
 *
 * 后端按 segment 给出归一化到 0–1 的框（左上原点），这里直接用百分比定位叠加，
 * 因此缩放、响应式和高 DPI 都不需要额外测量：容器多宽，框就跟着多宽。
 *
 * 底图必须 fetch 成 blob 再用 object URL —— 图片端点受工作区隔离保护，需要
 * X-Workspace-ID 头，而 `<img src>` 带不上自定义头。
 */

import { useEffect, useMemo, useRef, useState } from 'react'

import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import { fetchResumePageImage } from './api.ts'
import type { ReviewEvidenceRegion, ReviewLayoutSource, ReviewPage } from './types.ts'

const layoutSourceNotes: Record<ReviewLayoutSource, string> = {
  digital_pdf: '坐标取自 PDF 内嵌文本层，位置精确。',
  ocr: '坐标由 OCR 识别推断，位置可能有偏差，请以原文为准。',
}

const layoutSourceNotesEn: Record<ReviewLayoutSource, string> = {
  digital_pdf: 'Coordinates come from the embedded PDF text layer and are precise.',
  ocr: 'Coordinates were inferred by OCR and may be offset; verify against the source.',
}

function linkedItemIds(region: ReviewEvidenceRegion): string[] {
  return region.item_ids.length ? region.item_ids : region.skill_ids
}

type Props = {
  resumeId: string
  pages: ReviewPage[]
  regions: ReviewEvidenceRegion[]
  layoutSource: ReviewLayoutSource | null
  /** 当前选中的校对项；其对应的框会高亮并自动滚入视野。 */
  activeItemId: string | null
  onSelectItem: (itemId: string) => void
}

export function ResumePageViewer({
  resumeId,
  pages,
  regions,
  layoutSource,
  activeItemId,
  onSelectItem,
}: Props) {
  const { english, text } = useUiLanguage()
  /**
   * 当前页是推导出来的，不是一个会和选中技能打架的独立状态。
   *
   * 规则：选中技能时跳到它证据所在的页；用户手动翻页后以手动为准，直到选中的
   * 技能变了为止——所以手动翻页要连同「当时选的是哪个技能」一起记下来。
   */
  const [manualPage, setManualPage] = useState<{
    pageNo: number
    forSkillId: string | null
  } | null>(null)

  const activeRegion = useMemo(
    () =>
      activeItemId === null
        ? undefined
        : regions.find((region) => linkedItemIds(region).includes(activeItemId)),
    [regions, activeItemId],
  )

  const pageNo =
    manualPage !== null && manualPage.forSkillId === activeItemId
      ? manualPage.pageNo
      : (activeRegion?.page_no ?? pages[0]?.page_no ?? 1)

  const setPageNo = (next: number) =>
    setManualPage({ pageNo: next, forSkillId: activeItemId })

  const page = useMemo(
    () => pages.find((item) => item.page_no === pageNo) ?? pages[0] ?? null,
    [pages, pageNo],
  )
  const pageRegions = useMemo(
    () => regions.filter((region) => region.page_no === page?.page_no),
    [regions, page],
  )
  const { imageUrl, imageError, loading } = usePageImage(
    resumeId,
    page?.image_available ? (page.page_no ?? null) : null,
  )
  const boxRefs = useRef(new Map<string, HTMLButtonElement>())

  // 跳页由上面的推导负责；这里只在框已经渲染出来之后把它滚进视野。
  useEffect(() => {
    if (activeRegion === undefined) return
    if (activeRegion.page_no !== page?.page_no) return
    const box = boxRefs.current.get(activeRegion.segment_id)
    // 与 ReviewView 一致：scrollIntoView 不是所有环境都实现，先探测再调用。
    if (box && typeof box.scrollIntoView === 'function') {
      box.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    }
  }, [activeRegion, page])

  if (page === null) return null

  return (
    <div className="rpx-pageview">
      <div className="rpx-pageview__toolbar">
        {pages.length > 1 ? (
          <div className="rpx-pageview__pager">
            <button
              type="button"
              className="rpx-ghost-button"
              disabled={page.page_no <= pages[0].page_no}
              onClick={() => setPageNo(page.page_no - 1)}
            >
              {text('上一页', 'Previous')}
            </button>
            <span className="rpx-mono">
              {text(`第 ${page.page_no} / ${pages.length} 页`, `Page ${page.page_no} of ${pages.length}`)}
            </span>
            <button
              type="button"
              className="rpx-ghost-button"
              disabled={page.page_no >= pages[pages.length - 1].page_no}
              onClick={() => setPageNo(page.page_no + 1)}
            >
              {text('下一页', 'Next')}
            </button>
          </div>
        ) : (
          <span className="rpx-mono">{text('共 1 页', '1 page')}</span>
        )}
        <span className="rpx-pageview__count rpx-mono">
          {text(`${pageRegions.length} 处标注`, `${pageRegions.length} annotations`)}
        </span>
      </div>

      {layoutSource !== null && (
        <p className="rpx-review__skills-note">
          {(english ? layoutSourceNotesEn : layoutSourceNotes)[layoutSource]}
        </p>
      )}

      <div
        className="rpx-pageview__stage"
        style={{ aspectRatio: `${page.width} / ${page.height}` }}
      >
        {imageUrl !== null ? (
          <img
            className="rpx-pageview__image"
            src={imageUrl}
            alt={text(`简历第 ${page.page_no} 页`, `Resume page ${page.page_no}`)}
          />
        ) : (
          <div className="rpx-pageview__blank">
            {loading
              ? text('正在加载页面预览…', 'Loading page preview…')
              : imageError
                ? text('页面预览加载失败，仅显示标注位置。', 'Page preview failed to load; annotation positions remain visible.')
                : text('该页没有渲染出预览图，仅显示标注位置。', 'No preview was rendered for this page; annotation positions remain visible.')}
          </div>
        )}

        {pageRegions.map((region) => {
          const itemIds = linkedItemIds(region)
          const active =
            activeItemId !== null && itemIds.includes(activeItemId)
          const selectable = itemIds.length > 0
          const className = [
            'rpx-pageview__box',
            `is-${region.state}`,
            active ? 'is-active' : '',
            selectable ? '' : 'is-inert',
          ]
            .filter(Boolean)
            .join(' ')
          return (
            <button
              key={region.segment_id}
              ref={(element) => {
                if (element) boxRefs.current.set(region.segment_id, element)
                else boxRefs.current.delete(region.segment_id)
              }}
              type="button"
              className={className}
              // 没有校对项引用这块原文时它只是位置提示，不该抢焦点。
              tabIndex={selectable ? 0 : -1}
              aria-hidden={selectable ? undefined : true}
              aria-pressed={selectable ? active : undefined}
              aria-label={
                selectable
                  ? text(
                    `第 ${region.page_no} 页的证据区域，关联 ${itemIds.length} 项`,
                    `Evidence region on page ${region.page_no}, linked to ${itemIds.length} items`,
                  )
                  : undefined
              }
              disabled={!selectable}
              onClick={() => {
                const first = itemIds[0]
                if (first) onSelectItem(first)
              }}
              style={{
                left: `${region.rect.left * 100}%`,
                top: `${region.rect.top * 100}%`,
                width: `${region.rect.width * 100}%`,
                height: `${region.rect.height * 100}%`,
              }}
            />
          )
        })}
      </div>
    </div>
  )
}

/**
 * 取一页底图并转成 object URL，换页/卸载时释放，避免内存泄漏。
 *
 * 结果连同它属于哪一页一起存：加载中、无底图、加载失败三种状态都由「已存结果
 * 是否就是当前页」推导出来，effect 里不需要同步 setState 去互相清理。
 */
function usePageImage(resumeId: string, pageNo: number | null) {
  const [loaded, setLoaded] = useState<{
    pageNo: number
    url: string | null
    error: boolean
  } | null>(null)

  useEffect(() => {
    // 该页没有渲染出底图：不发请求，也就没有什么要清理的。
    if (pageNo === null) return
    const controller = new AbortController()
    let objectUrl: string | null = null
    void fetchResumePageImage(resumeId, pageNo, controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setLoaded({ pageNo, url: objectUrl, error: false })
      })
      .catch(() => {
        if (controller.signal.aborted) return
        setLoaded({ pageNo, url: null, error: true })
      })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [resumeId, pageNo])

  // 换页后旧结果立刻失效，不会把上一页的图错画到这一页上。
  const current = loaded !== null && loaded.pageNo === pageNo ? loaded : null
  return {
    imageUrl: current?.url ?? null,
    imageError: current?.error ?? false,
    loading: pageNo !== null && current === null,
  }
}
