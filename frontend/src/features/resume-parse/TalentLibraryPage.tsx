import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { ResourcePagination } from '../../components/workspace/ResourceWorkspace.tsx'
import { getTalentProfile, getTalents, reparseResume } from './api.ts'
import {
  formatConfidence,
  formatDateMD,
  formatDateTimeMinute,
  formatSnapshotNotice,
  unknownValueText,
} from './format.ts'
import type { TalentPage, TalentProfile, TalentRow } from './types.ts'
import './resumeParseShared.css'
import './TalentLibraryPage.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type TalentLibraryPageProps = {
  onOpenProfile: (talentId: string) => void
  onOpenReport: (reportId: string) => void
  /** 回到上传导入新简历。 */
  onOpenParse: () => void
}

/** 搜索输入 220ms 防抖（与队列页约定一致）。 */
const searchDebounceMs = 220
const loadErrorFallback = '人才库加载失败，请稍后重试。'
const drawerErrorFallback = '候选人快览加载失败，请稍后重试。'
const actionErrorFallback = '操作失败，请稍后重试。'

const tableHeaders = [
  '候选人',
  '意向岗位',
  '核心技能',
  '解析置信度',
  '最近匹配',
  '导入时间',
  '操作',
] as const

type MenuKey = 'job' | 'time' | 'score'

function toErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message) return error.message
  return fallback
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    (error as { name?: unknown }).name === 'AbortError'
  )
}

/**
 * 岗位筛选菜单不能只看当前 20 行：岗位值来自人才记录本身，因此在不带岗位
 * 条件的同一查询口径下消费完分页，确保跨页岗位也能被选择。
 */
async function loadAllTalentRows(
  keyword: string,
  skill: string | null,
  signal: AbortSignal,
): Promise<TalentRow[]> {
  const rows: TalentRow[] = []
  let page = 1

  while (page <= 1_000) {
    const result = await getTalents({
      keyword: keyword || undefined,
      skill: skill ?? undefined,
      page,
      pageSize: 100,
      signal,
    })
    rows.push(...result.items)
    if (!result.has_next || result.items.length === 0) break
    page += 1
  }

  return rows
}

/** 「3 年经验」→「3 年」（抽屉副行的紧凑写法，对齐设计稿）。 */
function shortYears(label: string): string {
  return label.replace(/经验$/, '').trim()
}

/** CSV 单元格转义。 */
function csvCell(value: string): string {
  return `"${value.replace(/"/g, '""')}"`
}

/** Blob 下载（导出筛选结果 CSV）。 */
function downloadBlob(fileName: string, blob: Blob): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = fileName
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

/**
 * 行的置信度文本：人工确认过 = 「88.1%*人工确认」。
 * 解析没算出置信度时 formatConfidence 返回占位符，不会渲染出「0.0%」。
 */
function confidenceText(row: TalentRow, english = false): string {
  const percent = formatConfidence(row.confidence)
  return row.manual_confirmed ? `${percent}*${english ? 'manually confirmed' : '人工确认'}` : percent
}

/**
 * UI-W6 人才库：技能/岗位筛选 + 候选人表格 + 右侧快览抽屉
 * （当前解析版本 · 最近诊断 · 导入新简历）。
 */
export function TalentLibraryPage({
  onOpenProfile,
  onOpenReport,
  onOpenParse,
}: TalentLibraryPageProps) {
  const { english, text } = useUiLanguage()
  const localizedHeaders = english
    ? ['Candidate', 'Target job', 'Core skills', 'Parse confidence', 'Latest match', 'Imported', 'Actions']
    : tableHeaders
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [skillFilter, setSkillFilter] = useState<string | null>(null)
  const [jobFilter, setJobFilter] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [openMenu, setOpenMenu] = useState<MenuKey | null>(null)
  const [data, setData] = useState<TalentPage | null>(null)
  const [availableJobOptions, setAvailableJobOptions] = useState<string[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [drawerProfile, setDrawerProfile] = useState<TalentProfile | null>(null)
  const [drawerError, setDrawerError] = useState('')
  const [reparseBusy, setReparseBusy] = useState(false)

  // 搜索防抖：停止输入 220ms 后生效。
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setKeyword(keywordInput)
      setPage(1)
    }, searchDebounceMs)
    return () => window.clearTimeout(timer)
  }, [keywordInput])

  // 主加载：关键词 / 技能 / 岗位筛选变化即拉取。
  useEffect(() => {
    const controller = new AbortController()
    getTalents({
      keyword,
      skill: skillFilter ?? undefined,
      job: jobFilter ?? undefined,
      page,
      signal: controller.signal,
    })
      .then((next) => {
        // 成功后再清错误：失败提示保留到下一次成功加载。
        setLoadError('')
        setData(next)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || isAbortError(error)) return
        setLoadError(toErrorMessage(error, loadErrorFallback))
      })
    return () => controller.abort()
  }, [keyword, skillFilter, jobFilter, page, reloadToken])

  // 岗位下拉独立于当前表格页加载，避免跨页岗位静默丢失。岗位筛选本身不参与
  // 这次分面查询，否则选中某岗位后菜单会只剩当前岗位。
  useEffect(() => {
    if (!data) return

    // 首页已经是完整结果集时无需再发一笔同口径请求；这也让空岗位值不会被
    // 另一份延迟响应误认为存在岗位选项。
    if (data.page === 1 && !data.has_next && !jobFilter) return

    const controller = new AbortController()
    loadAllTalentRows(keyword, skillFilter, controller.signal)
      .then((allRows) => {
        if (controller.signal.aborted) return
        setAvailableJobOptions([
          ...new Set(
            allRows.flatMap((row) => {
              const job = row.target_job?.trim()
              return job ? [job] : []
            }),
          ),
        ])
      })
      .catch((error: unknown) => {
        // 主表已有独立错误态；分面失败时保留当前页岗位，避免把可用菜单清空。
        if (controller.signal.aborted || isAbortError(error)) return
      })
    return () => controller.abort()
  }, [data, keyword, skillFilter, jobFilter, reloadToken])

  // 快览抽屉：行选中后加载画像（版本历史 + 最近诊断）。
  // drawerProfile/drawerError 的清空由 selectRow 触发方完成，effect 只做取数。
  useEffect(() => {
    if (!selectedId) return
    const controller = new AbortController()
    getTalentProfile(selectedId, controller.signal)
      .then((profile) => {
        setDrawerProfile(profile)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || isAbortError(error)) return
        setDrawerError(toErrorMessage(error, drawerErrorFallback))
      })
    return () => controller.abort()
  }, [selectedId])

  /** 行选中/关闭统一入口：切换时清掉上一位候选人的抽屉数据。 */
  const selectRow = (id: string | null) => {
    setSelectedId(id)
    setDrawerProfile(null)
    setDrawerError('')
  }

  const rows = data?.items ?? []
  const selectedRow = rows.find((row) => row.id === selectedId) ?? null
  const currentPageJobOptions = [
    ...new Set(
      rows.flatMap((row) => {
        const job = row.target_job?.trim()
        return job ? [job] : []
      }),
    ),
  ]
  const jobOptions = !jobFilter && data?.page === 1 && !data.has_next
    ? currentPageJobOptions
    : availableJobOptions ?? currentPageJobOptions

  const [exporting, setExporting] = useState(false)

  const handleExportCsv = async () => {
    if (exporting) return
    setActionError('')
    setExporting(true)
    try {
      let pageNo = 1
      let exportRows: TalentRow[]
      let next: TalentPage | null = null
      if (data && data.page === 1 && !data.has_next && data.total <= rows.length) {
        exportRows = [...rows]
      } else {
        next = await getTalents({
          keyword,
          skill: skillFilter ?? undefined,
          job: jobFilter ?? undefined,
          page: pageNo,
          pageSize: 100,
        })
        exportRows = [...next.items]
      }
      while (next?.has_next && pageNo < 1_000) {
        pageNo += 1
        next = await getTalents({
          keyword,
          skill: skillFilter ?? undefined,
          job: jobFilter ?? undefined,
          page: pageNo,
          pageSize: 100,
        })
        exportRows.push(...next.items)
      }

      const lines = [
        tableHeaders.slice(0, 6).map(csvCell).join(','),
        ...exportRows.map((row) =>
        [
          row.name,
          row.target_job ?? '',
          row.top_skills.join(' / '),
          confidenceText(row),
          row.last_score === null ? unknownValueText : String(row.last_score),
          formatDateMD(row.imported_at),
        ]
          .map(csvCell)
          .join(','),
        ),
      ]
      downloadBlob(
        '人才库_筛选结果.csv',
        // \uFEFF：UTF-8 BOM，Excel 打开中文不乱码。
        new Blob(['\uFEFF' + lines.join('\r\n')], {
          type: 'text/csv;charset=utf-8',
        }),
      )
    } catch (error) {
      if (!isAbortError(error)) setActionError(toErrorMessage(error, actionErrorFallback))
    } finally {
      setExporting(false)
    }
  }

  // 「报告」链接：先取画像拿 latest_report.report_id 再打开报告。
  const handleOpenRowReport = async (row: TalentRow) => {
    setActionError('')
    try {
      const profile = await getTalentProfile(row.id)
      if (profile.latest_report) {
        onOpenReport(profile.latest_report.report_id)
      }
    } catch (error) {
      setActionError(toErrorMessage(error, actionErrorFallback))
    }
  }

  const handleReparse = async (talentId: string) => {
    setActionError('')
    setReparseBusy(true)
    try {
      await reparseResume(talentId)
      const profile = await getTalentProfile(talentId)
      setDrawerProfile(profile)
      setReloadToken((token) => token + 1)
    } catch (error) {
      setActionError(toErrorMessage(error, '重新解析提交失败，请稍后重试。'))
    } finally {
      setReparseBusy(false)
    }
  }

  const currentVersion =
    drawerProfile?.versions.find((version) => version.current) ??
    drawerProfile?.versions[0] ??
    null
  const pastVersions =
    drawerProfile?.versions.filter((version) => !version.current) ?? []
  const drawerMeta = drawerProfile
    ? [
        drawerProfile.degree,
        shortYears(drawerProfile.years_label),
        drawerProfile.city,
      ].filter((value): value is string => Boolean(value))
    : []

  return (
    <div className="rpx rpx-talent">
      <header className="rpx-talent__head">
        <h1 className="rpx-talent__title">{text('人才库', 'Talent library')}</h1>
        <span className="rpx-talent__count rpx-mono">
          {text(`共 ${data?.total ?? 0} 人 · 画像可用`, `${data?.total ?? 0} people · profiles available`)}
        </span>
        <input
          type="search"
          className="rpx-talent__search"
          placeholder={text('搜索姓名 / 技能 / 意向岗位…', 'Search name / skill / target job…')}
          aria-label={text('搜索人才库', 'Search talent library')}
          value={keywordInput}
          onChange={(event) => setKeywordInput(event.target.value)}
        />
        <button type="button" className="rpx-talent__export" onClick={() => void handleExportCsv()} disabled={exporting}>
          {exporting
            ? text('导出中…', 'Exporting…')
            : text('导出筛选结果', 'Export filtered results')}
        </button>
      </header>

      <div className="rpx-talent__filters">
        {jobFilter ? (
          <button
            type="button"
            className="rpx-talent__chip rpx-talent__chip--active"
            onClick={() => {
              setJobFilter(null)
              setPage(1)
            }}
          >
            {`${text('岗位', 'Job')}: ${jobFilter} ✕`}
          </button>
        ) : (
          <span className="rpx-talent__chip-wrap">
            <button
              type="button"
              className="rpx-talent__chip"
              aria-expanded={openMenu === 'job'}
              onClick={() =>
                setOpenMenu((menu) => (menu === 'job' ? null : 'job'))
              }
            >
              {text('意向岗位', 'Target job')} ▾
            </button>
            {openMenu === 'job' && (
              <span className="rpx-talent__menu" role="menu">
                {jobOptions.length === 0 ? (
                  <span className="rpx-talent__menu-empty">{text('暂无岗位', 'No jobs')}</span>
                ) : (
                  jobOptions.map((job) => (
                    <button
                      key={job}
                      type="button"
                      role="menuitem"
                      className="rpx-talent__menu-item"
                      onClick={() => {
                        setJobFilter(job)
                        setPage(1)
                        setOpenMenu(null)
                      }}
                    >
                      {job}
                    </button>
                  ))
                )}
              </span>
            )}
          </span>
        )}

        {(['time', 'score'] as const).map((menuKey) => (
          <span key={menuKey} className="rpx-talent__chip-wrap">
            <button
              type="button"
              className="rpx-talent__chip"
              aria-expanded={openMenu === menuKey}
              onClick={() =>
                setOpenMenu((menu) => (menu === menuKey ? null : menuKey))
              }
            >
              {menuKey === 'time' ? `${text('导入时间', 'Import time')} ▾` : `${text('匹配分区间', 'Match score range')} ▾`}
            </button>
            {openMenu === menuKey && (
              <span className="rpx-talent__menu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  className="rpx-talent__menu-item"
                  onClick={() => setOpenMenu(null)}
                >
                  {text('全部', 'All')}
                </button>
              </span>
            )}
          </span>
        ))}

        {skillFilter && (
          <button
            type="button"
            className="rpx-talent__chip rpx-talent__chip--active"
            onClick={() => {
              setSkillFilter(null)
              setPage(1)
            }}
          >
            {`${text('技能', 'Skill')}: ${skillFilter} ✕`}
          </button>
        )}
      </div>

      {actionError && (
        <p className="rpx-talent__action-error" role="alert">
          {actionError}
        </p>
      )}
      {data?.snapshot_truncated && (
        <p className="rpx-talent__scope-note" role="status">
          {formatSnapshotNotice(data.snapshot_limit, '候选人列表与总数')}
        </p>
      )}
      {data?.match_snapshot_truncated && !data.snapshot_truncated && (
        <p className="rpx-talent__scope-note" role="status">
          {formatSnapshotNotice(
            data.match_snapshot_limit,
            '最近诊断分与目标岗位',
          )}
        </p>
      )}

      {data === null && !loadError ? (
        <p className="rpx-loading">{text('人才库加载中…', 'Loading talent library…')}</p>
      ) : loadError ? (
        <p className="rpx-error">
          {loadError}{' '}
          <button
            type="button"
            className="rpx-link"
            onClick={() => setReloadToken((token) => token + 1)}
          >
            {text('重试', 'Retry')}
          </button>
        </p>
      ) : (
        <div className="rpx-talent__table" role="grid" aria-label={text('人才库列表', 'Talent library list')}>
          <div className="rpx-talent__table-head" role="row">
            {localizedHeaders.map((header) => (
              <span key={header} role="columnheader">
                {header}
              </span>
            ))}
          </div>
          {rows.length === 0 ? (
            <p className="rpx-talent__empty rpx-mono">{text('暂无符合筛选条件的候选人', 'No candidates match the filters')}</p>
          ) : (
            rows.map((row) => {
              const selected = row.id === selectedId
              const moreCount = row.skill_total - row.top_skills.length
              return (
                <div
                  key={row.id}
                  role="row"
                  aria-selected={selected}
                  tabIndex={0}
                  className={`rpx-talent__row${selected ? ' is-selected' : ''}`}
                  onClick={() => {
                    setOpenMenu(null)
                    selectRow(row.id)
                  }}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault()
                      selectRow(row.id)
                    }
                  }}
                >
                  <span role="gridcell" className="rpx-talent__cell-name">
                    {row.name}
                  </span>
                  <span role="gridcell" className="rpx-talent__cell-job">
                    {row.target_job ?? '—'}
                  </span>
                  <span role="gridcell" className="rpx-talent__cell-skills">
                    {row.top_skills.slice(0, 3).map((skill) => (
                      <button
                        key={skill}
                        type="button"
                        className="rpx-talent__skill-chip"
                        onClick={(event) => {
                          event.stopPropagation()
                          setSkillFilter(skill)
                          setPage(1)
                        }}
                      >
                        {skill}
                      </button>
                    ))}
                    {moreCount > 0 && (
                      <span className="rpx-talent__skill-more rpx-mono">
                        {`+${moreCount}`}
                      </span>
                    )}
                  </span>
                  <span
                    role="gridcell"
                    className={`rpx-talent__cell-confidence rpx-mono${
                      row.manual_confirmed ? ' is-manual' : ''
                    }`}
                  >
                    {confidenceText(row, english)}
                  </span>
                  <span
                    role="gridcell"
                    className={`rpx-talent__cell-score rpx-mono${
                      row.last_score === null ? ' is-empty' : ''
                    }`}
                  >
                    {row.last_score === null ? '—' : row.last_score}
                  </span>
                  <span role="gridcell" className="rpx-talent__cell-date rpx-mono">
                    {formatDateMD(row.imported_at)}
                  </span>
                  <span role="gridcell" className="rpx-talent__cell-ops">
                    {selected ? (
                      <span className="rpx-talent__op-open">{text('快览打开', 'Preview open')} ›</span>
                    ) : (
                      <>
                        <button
                          type="button"
                          className="rpx-link rpx-talent__op-link"
                          onClick={(event) => {
                            event.stopPropagation()
                            onOpenProfile(row.id)
                          }}
                        >
                          {text('画像', 'Profile')}
                        </button>
                        {row.last_score !== null && (
                          <>
                            <span
                              className="rpx-talent__op-sep"
                              aria-hidden="true"
                            >
                              ·
                            </span>
                            <button
                              type="button"
                              className="rpx-link rpx-talent__op-link"
                              onClick={(event) => {
                                event.stopPropagation()
                                void handleOpenRowReport(row)
                              }}
                            >
                              {text('报告', 'Report')}
                            </button>
                          </>
                        )}
                      </>
                    )}
                  </span>
                </div>
              )
            })
          )}
        </div>
      )}

      {data && (data.page > 1 || data.has_next) && (
        <ResourcePagination
          label="人才库分页"
          page={data.page}
          total={data.total}
          hasNext={data.has_next}
          onPrevious={() => setPage((current) => Math.max(1, current - 1))}
          onNext={() => setPage((current) => current + 1)}
        />
      )}

      {selectedRow && (
        <aside className="rpx-talent__drawer" aria-label={text('候选人快览', 'Candidate preview')}>
          <header className="rpx-talent__drawer-head">
            <h2 className="rpx-talent__drawer-title">{text('候选人快览', 'Candidate preview')}</h2>
            <button
              type="button"
              className="rpx-talent__drawer-close"
              aria-label={text('关闭快览', 'Close preview')}
              onClick={() => selectRow(null)}
            >
              ✕
            </button>
          </header>

          <div className="rpx-talent__drawer-person">
            <span className="rpx-talent__drawer-avatar" aria-hidden="true">
              {selectedRow.name.charAt(0)}
            </span>
            <span className="rpx-talent__drawer-ident">
              <span className="rpx-talent__drawer-name">{selectedRow.name}</span>
              {drawerMeta.length > 0 && (
                <span className="rpx-talent__drawer-sub">
                  {drawerMeta.join(' · ')}
                </span>
              )}
            </span>
          </div>

          {drawerError ? (
            <p className="rpx-talent__drawer-error" role="alert">
              {drawerError}
            </p>
          ) : drawerProfile === null ? (
            <p className="rpx-talent__drawer-loading rpx-mono">{text('快览加载中…', 'Loading preview…')}</p>
          ) : (
            <>
              <p className="rpx-talent__drawer-label rpx-mono">{text('解析版本', 'Parse versions')}</p>
              <div className="rpx-talent__drawer-card">
                {currentVersion && (
                  <p className="rpx-talent__drawer-version">
                    {`${currentVersion.version} · ${formatDateTimeMinute(currentVersion.date)} · ${text('置信度', 'confidence')} ${formatConfidence(currentVersion.confidence)}`}
                  </p>
                )}
                {pastVersions.length > 0 && (
                  <p className="rpx-talent__drawer-version-past">
                    {`${pastVersions
                      .map(
                        (version) =>
                          `${version.version} · ${formatDateMD(version.date)}`,
                      )
                      .join(' ｜ ')}（可回溯）`}
                  </p>
                )}
              </div>

              <p className="rpx-talent__drawer-label rpx-mono">{text('最近诊断', 'Latest diagnosis')}</p>
              {drawerProfile.history_truncated && (
                <p className="rpx-talent__drawer-scope">
                  {text('仅展示最近 100 条诊断记录。', 'Only the latest 100 diagnosis records are shown.')}
                </p>
              )}
              <div className="rpx-talent__drawer-card rpx-talent__drawer-card--report">
                {drawerProfile.latest_report ? (
                  <>
                    <p className="rpx-talent__drawer-score-row">
                      <span className="rpx-talent__drawer-score rpx-mono">
                        {drawerProfile.latest_report.score}
                      </span>
                      <span className="rpx-talent__drawer-score-job">
                        {drawerProfile.latest_report.job_name}
                      </span>
                    </p>
                    <p className="rpx-talent__drawer-score-stats">
                      {`${text('缺失', 'Missing')} ${drawerProfile.latest_report.missing} · ${text('待提升', 'Improve')} ${drawerProfile.latest_report.improve} · ${text('已具备', 'Owned')} ${drawerProfile.latest_report.owned}`}
                    </p>
                  </>
                ) : (
                  <p className="rpx-talent__drawer-score-empty rpx-mono">
                    {text('暂无诊断记录', 'No diagnosis records')}
                  </p>
                )}
              </div>
            </>
          )}

          <div className="rpx-talent__drawer-actions">
            <button
              type="button"
              className="rpx-btn rpx-btn--primary rpx-talent__drawer-btn"
              onClick={() => onOpenProfile(selectedRow.id)}
            >
              {text('查看完整画像', 'View full profile')}
            </button>
            <button
              type="button"
              className="rpx-btn rpx-talent__drawer-btn"
              disabled={!drawerProfile?.latest_report}
              onClick={() => {
                const report = drawerProfile?.latest_report
                if (report) onOpenReport(report.report_id)
              }}
            >
              {text('查看诊断报告', 'View diagnosis report')}
            </button>
            <button
              type="button"
              className="rpx-btn rpx-talent__drawer-btn"
              disabled={reparseBusy}
              onClick={() => void handleReparse(selectedRow.id)}
            >
              {reparseBusy ? text('提交中…', 'Submitting…') : text('重新解析（保留版本）', 'Reparse (keep versions)')}
            </button>
            <button
              type="button"
              className="rpx-btn rpx-talent__drawer-btn"
              onClick={onOpenParse}
            >
              {text('导入新简历', 'Import new resume')}
            </button>
          </div>
        </aside>
      )}
    </div>
  )
}
