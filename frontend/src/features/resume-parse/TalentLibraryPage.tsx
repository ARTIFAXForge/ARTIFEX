import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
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
function confidenceText(row: TalentRow): string {
  const percent = formatConfidence(row.confidence)
  return row.manual_confirmed ? `${percent}*人工确认` : percent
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
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [skillFilter, setSkillFilter] = useState<string | null>(null)
  const [jobFilter, setJobFilter] = useState<string | null>(null)
  const [openMenu, setOpenMenu] = useState<MenuKey | null>(null)
  const [data, setData] = useState<TalentPage | null>(null)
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
      page: 1,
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
  }, [keyword, skillFilter, jobFilter, reloadToken])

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
  const jobOptions = [
    ...new Set(
      rows.flatMap((row) => {
        const job = row.target_job?.trim()
        return job ? [job] : []
      }),
    ),
  ]

  const handleExportCsv = () => {
    const lines = [
      tableHeaders.slice(0, 6).map(csvCell).join(','),
      ...rows.map((row) =>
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
        <h1 className="rpx-talent__title">人才库</h1>
        <span className="rpx-talent__count rpx-mono">
          {`共 ${data?.total ?? 0} 人 · 画像可用`}
        </span>
        <input
          type="search"
          className="rpx-talent__search"
          placeholder="搜索姓名 / 技能 / 意向岗位…"
          aria-label="搜索人才库"
          value={keywordInput}
          onChange={(event) => setKeywordInput(event.target.value)}
        />
        <button type="button" className="rpx-talent__export" onClick={handleExportCsv}>
          导出筛选结果
        </button>
      </header>

      <div className="rpx-talent__filters">
        {jobFilter ? (
          <button
            type="button"
            className="rpx-talent__chip rpx-talent__chip--active"
            onClick={() => setJobFilter(null)}
          >
            {`岗位: ${jobFilter} ✕`}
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
              意向岗位 ▾
            </button>
            {openMenu === 'job' && (
              <span className="rpx-talent__menu" role="menu">
                {jobOptions.length === 0 ? (
                  <span className="rpx-talent__menu-empty">暂无岗位</span>
                ) : (
                  jobOptions.map((job) => (
                    <button
                      key={job}
                      type="button"
                      role="menuitem"
                      className="rpx-talent__menu-item"
                      onClick={() => {
                        setJobFilter(job)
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
              {menuKey === 'time' ? '导入时间 ▾' : '匹配分区间 ▾'}
            </button>
            {openMenu === menuKey && (
              <span className="rpx-talent__menu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  className="rpx-talent__menu-item"
                  onClick={() => setOpenMenu(null)}
                >
                  全部
                </button>
              </span>
            )}
          </span>
        ))}

        {skillFilter && (
          <button
            type="button"
            className="rpx-talent__chip rpx-talent__chip--active"
            onClick={() => setSkillFilter(null)}
          >
            {`技能: ${skillFilter} ✕`}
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
        <p className="rpx-loading">人才库加载中…</p>
      ) : loadError ? (
        <p className="rpx-error">
          {loadError}{' '}
          <button
            type="button"
            className="rpx-link"
            onClick={() => setReloadToken((token) => token + 1)}
          >
            重试
          </button>
        </p>
      ) : (
        <div className="rpx-talent__table" role="grid" aria-label="人才库列表">
          <div className="rpx-talent__table-head" role="row">
            {tableHeaders.map((header) => (
              <span key={header} role="columnheader">
                {header}
              </span>
            ))}
          </div>
          {rows.length === 0 ? (
            <p className="rpx-talent__empty rpx-mono">暂无符合筛选条件的候选人</p>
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
                    {confidenceText(row)}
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
                      <span className="rpx-talent__op-open">快览打开 ›</span>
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
                          画像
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
                              报告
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

      {selectedRow && (
        <aside className="rpx-talent__drawer" aria-label="候选人快览">
          <header className="rpx-talent__drawer-head">
            <h2 className="rpx-talent__drawer-title">候选人快览</h2>
            <button
              type="button"
              className="rpx-talent__drawer-close"
              aria-label="关闭快览"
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
            <p className="rpx-talent__drawer-loading rpx-mono">快览加载中…</p>
          ) : (
            <>
              <p className="rpx-talent__drawer-label rpx-mono">解析版本</p>
              <div className="rpx-talent__drawer-card">
                {currentVersion && (
                  <p className="rpx-talent__drawer-version">
                    {`${currentVersion.version} · ${formatDateTimeMinute(currentVersion.date)} · 置信度 ${formatConfidence(currentVersion.confidence)}`}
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

              <p className="rpx-talent__drawer-label rpx-mono">最近诊断</p>
              {drawerProfile.history_truncated && (
                <p className="rpx-talent__drawer-scope">
                  仅展示最近 100 条诊断记录。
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
                      {`缺失 ${drawerProfile.latest_report.missing} · 待提升 ${drawerProfile.latest_report.improve} · 已具备 ${drawerProfile.latest_report.owned}`}
                    </p>
                  </>
                ) : (
                  <p className="rpx-talent__drawer-score-empty rpx-mono">
                    暂无诊断记录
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
              查看完整画像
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
              查看诊断报告
            </button>
            <button
              type="button"
              className="rpx-btn rpx-talent__drawer-btn"
              disabled={reparseBusy}
              onClick={() => void handleReparse(selectedRow.id)}
            >
              {reparseBusy ? '提交中…' : '重新解析（保留版本）'}
            </button>
            <button
              type="button"
              className="rpx-btn rpx-talent__drawer-btn"
              onClick={onOpenParse}
            >
              导入新简历
            </button>
          </div>
        </aside>
      )}
    </div>
  )
}
