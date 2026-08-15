import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import {
  Archive,
  Download,
  Network,
  Search,
  X,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import {
  createGraphSnapshot,
  getFieldGraph,
  getGraphSnapshotExport,
  getJobGraph,
} from './api'
import { GraphCanvas } from './GraphCanvas'
import {
  getSnapshotDownloadFileName,
  serializeSnapshotExport,
} from './graphRequests'
import type {
  CreateGraphSnapshotInput,
  FieldGraphData,
  GraphEvidenceEdge,
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
  JobGraphData,
  JobSkillGraphEdge,
  JsonObject,
  JsonValue,
} from './types'
import './GraphsPage.css'

type GraphQueryKind = 'job' | 'field'
type GraphWorkspaceMode = 'explore' | 'snapshots'

type GraphQueryState =
  | { status: 'idle' }
  | { status: 'loading' }
  | {
      status: 'success'
      identifier: string
      result:
        | { kind: 'job'; data: JobGraphData }
        | { kind: 'field'; data: FieldGraphData }
    }
  | { status: 'error'; message: string }

type SnapshotBuildState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: GraphSnapshotBuildResult }
  | { status: 'error'; message: string }

type SnapshotExportState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: GraphSnapshotExport }
  | { status: 'error'; message: string }

const recordTitleKeys = [
  'name',
  'display_name',
  'job_name',
  'skill_name',
  'code',
  'job_id',
  'skill_id',
  'evidence_id',
  'source_id',
] as const

const recordIdentifierKeys = [
  'job_id',
  'skill_id',
  'evidence_id',
  'source_id',
  'code',
  'edge_id',
] as const

function getErrorMessage(error: unknown, resource: string): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return `无法连接${resource}服务，请确认后端服务已启动`
  }

  if (error instanceof Error) {
    return error.message
  }

  return `加载${resource}时发生未知错误`
}

function getScalarText(value: JsonValue | undefined): string | null {
  if (
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    return String(value)
  }

  return null
}

function getRecordValue(
  record: JsonObject,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const value = getScalarText(record[key])

    if (value) {
      return value
    }
  }

  return null
}

function getRecordTitle(
  record: JsonObject,
  fallback: string,
): string {
  return getRecordValue(record, recordTitleKeys) ?? fallback
}

function getRecordIdentifier(record: JsonObject): string | null {
  return getRecordValue(record, recordIdentifierKeys)
}

function getRelationshipSummary(
  relationship: JsonObject,
): string {
  const relationType = getRecordValue(relationship, [
    'type',
    'rel_type',
  ])
  const weight = getScalarText(relationship.weight)
  const confidence = getScalarText(relationship.confidence)

  return [
    relationType,
    weight ? `权重 ${weight}` : null,
    confidence ? `置信度 ${confidence}` : null,
  ]
    .filter((item): item is string => item !== null)
    .join(' · ') || '关系详情见结构数据'
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function JsonDetails({
  label,
  value,
}: {
  label: string
  value: JsonValue | JsonObject
}) {
  return (
    <details className="graph-json-details">
      <summary>{label}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  )
}

function RecordSummary({
  title,
  record,
}: {
  title: string
  record: JsonObject
}) {
  const scalarEntries = Object.entries(record)
    .map(([key, value]) => [key, getScalarText(value)] as const)
    .filter((entry): entry is readonly [string, string] => entry[1] !== null)
    .slice(0, 8)

  return (
    <section className="graph-record-summary">
      <h4>{title}</h4>
      {scalarEntries.length > 0 && (
        <dl>
          {scalarEntries.map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
      <JsonDetails label="查看原始结构" value={record} />
    </section>
  )
}

function SkillEdgeList({
  edges,
}: {
  edges: JobSkillGraphEdge[]
}) {
  if (edges.length === 0) {
    return <p className="graph-section-empty">暂无技能关系。</p>
  }

  return (
    <ul className="graph-structure-list">
      {edges.map((edge, index) => {
        const identifier = getRecordIdentifier(edge.skill)

        return (
          <li key={identifier ?? `skill-edge-${index}`}>
            <div className="graph-structure-list__heading">
              <div>
                <strong>
                  {getRecordTitle(edge.skill, `技能 ${index + 1}`)}
                </strong>
                {identifier && <code>{identifier}</code>}
              </div>
              <span>{getRelationshipSummary(edge.relationship)}</span>
            </div>
            <div className="graph-structure-list__details">
              <JsonDetails label="技能属性" value={edge.skill} />
              <JsonDetails label="关系属性" value={edge.relationship} />
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function EvidenceList({
  evidences,
}: {
  evidences: GraphEvidenceEdge[]
}) {
  if (evidences.length === 0) {
    return <p className="graph-section-empty">暂无证据关系。</p>
  }

  return (
    <ul className="graph-structure-list">
      {evidences.map((edge, index) => {
        const evidenceId = getRecordIdentifier(edge.evidence)
        const sourceName = edge.source
          ? getRecordTitle(edge.source, '来源记录')
          : '未关联来源'

        return (
          <li key={evidenceId ?? `evidence-edge-${index}`}>
            <div className="graph-structure-list__heading">
              <div>
                <strong>
                  {getRecordTitle(edge.evidence, `证据 ${index + 1}`)}
                </strong>
                {evidenceId && <code>{evidenceId}</code>}
              </div>
              <span>{sourceName}</span>
            </div>
            <div className="graph-structure-list__details">
              <JsonDetails label="证据属性" value={edge.evidence} />
              {edge.source && (
                <JsonDetails label="来源属性" value={edge.source} />
              )}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function JobGraphResult({ data }: { data: JobGraphData }) {
  return (
    <div className="graph-result-sections">
      <div className="graph-result-summary-grid">
        <RecordSummary title="岗位" record={data.job} />
        {data.field ? (
          <RecordSummary title="所属领域" record={data.field} />
        ) : (
          <section className="graph-record-summary">
            <h4>所属领域</h4>
            <p>当前图谱没有返回领域节点。</p>
          </section>
        )}
      </div>

      <section className="graph-result-section">
        <header>
          <h4>技能关系</h4>
          <span>{data.skills.length} 条</span>
        </header>
        <SkillEdgeList edges={data.skills} />
      </section>

      <section className="graph-result-section">
        <header>
          <h4>证据与来源</h4>
          <span>{data.evidences.length} 条</span>
        </header>
        <EvidenceList evidences={data.evidences} />
      </section>
    </div>
  )
}

function FieldGraphResult({ data }: { data: FieldGraphData }) {
  const evidenceGroups = Object.entries(data.evidences_by_job)

  return (
    <div className="graph-result-sections">
      <RecordSummary title="领域" record={data.field} />

      <section className="graph-result-section">
        <header>
          <h4>岗位节点</h4>
          <span>{data.jobs.length} 个</span>
        </header>
        {data.jobs.length === 0 ? (
          <p className="graph-section-empty">暂无岗位节点。</p>
        ) : (
          <ul className="graph-structure-list graph-structure-list--compact">
            {data.jobs.map((job, index) => {
              const jobId = getRecordIdentifier(job)

              return (
                <li key={jobId ?? `field-job-${index}`}>
                  <div className="graph-structure-list__heading">
                    <div>
                      <strong>
                        {getRecordTitle(job, `岗位 ${index + 1}`)}
                      </strong>
                      {jobId && <code>{jobId}</code>}
                    </div>
                  </div>
                  <JsonDetails label="岗位属性" value={job} />
                </li>
              )
            })}
          </ul>
        )}
      </section>

      <section className="graph-result-section">
        <header>
          <h4>岗位技能关系</h4>
          <span>{data.skill_edges.length} 条</span>
        </header>
        <SkillEdgeList edges={data.skill_edges} />
      </section>

      <section className="graph-result-section">
        <header>
          <h4>按岗位归集的证据</h4>
          <span>{evidenceGroups.length} 组</span>
        </header>
        {evidenceGroups.length === 0 ? (
          <p className="graph-section-empty">暂无岗位证据关系。</p>
        ) : (
          <div className="graph-evidence-groups">
            {evidenceGroups.map(([jobId, evidences]) => (
              <details key={jobId}>
                <summary>
                  <span>{jobId}</span>
                  <small>{evidences.length} 条证据</small>
                </summary>
                <EvidenceList evidences={evidences} />
              </details>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

function SnapshotStats({
  snapshot,
}: {
  snapshot: GraphSnapshotBuildResult
}) {
  return (
    <dl className="graph-snapshot-stats">
      <div>
        <dt>岗位</dt>
        <dd>{snapshot.job_count}</dd>
      </div>
      <div>
        <dt>技能</dt>
        <dd>{snapshot.skill_count}</dd>
      </div>
      <div>
        <dt>领域</dt>
        <dd>{snapshot.field_count}</dd>
      </div>
      <div>
        <dt>证据</dt>
        <dd>{snapshot.evidence_count}</dd>
      </div>
      <div>
        <dt>来源</dt>
        <dd>{snapshot.source_count}</dd>
      </div>
      <div>
        <dt>关系</dt>
        <dd>{snapshot.edge_count}</dd>
      </div>
    </dl>
  )
}

export type GraphsPageProps = {
  /**
   * Mirrors the server's knowledge.rebuild guard on POST /graphs/snapshots.
   * Reading and exporting a snapshot only needs catalog.read, so those stay
   * available to every role.
   */
  canRebuild?: boolean
}

export function GraphsPage({ canRebuild = true }: GraphsPageProps = {}) {
  const [workspaceMode, setWorkspaceMode] = useState<GraphWorkspaceMode>('explore')
  const [queryKind, setQueryKind] = useState<GraphQueryKind>('job')
  const [identifierInput, setIdentifierInput] = useState('')
  const [isQueryResultOpen, setIsQueryResultOpen] = useState(false)
  const queryDialogRef = useRef<HTMLDialogElement>(null)
  const queryBackdropPressRef = useRef(false)
  const [queryState, setQueryState] = useState<GraphQueryState>({
    status: 'idle',
  })
  const [snapshotLabel, setSnapshotLabel] = useState('')
  const [rebuildBeforeSnapshot, setRebuildBeforeSnapshot] =
    useState(false)
  const [pendingSnapshot, setPendingSnapshot] =
    useState<CreateGraphSnapshotInput | null>(null)
  const [snapshotBuildState, setSnapshotBuildState] =
    useState<SnapshotBuildState>({ status: 'idle' })
  const [snapshotIdInput, setSnapshotIdInput] = useState('')
  const [snapshotExportState, setSnapshotExportState] =
    useState<SnapshotExportState>({ status: 'idle' })
  const graphControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    const dialog = queryDialogRef.current
    if (!dialog) return
    const shouldOpen = isQueryResultOpen && queryState.status === 'success'
    if (shouldOpen && !dialog.open) dialog.showModal()
    if (!shouldOpen && dialog.open) dialog.close()
  }, [isQueryResultOpen, queryState.status])
  const snapshotControllerRef = useRef<AbortController | null>(null)
  const exportControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      graphControllerRef.current?.abort()
      snapshotControllerRef.current?.abort()
      exportControllerRef.current?.abort()
    }
  }, [])

  async function handleGraphQuery(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    const identifier = identifierInput.trim()

    if (!identifier) {
      setQueryState({
        status: 'error',
        message: queryKind === 'job' ? '请输入岗位 ID' : '请输入领域代码',
      })
      return
    }

    graphControllerRef.current?.abort()
    const controller = new AbortController()
    graphControllerRef.current = controller
    setQueryState({ status: 'loading' })

    try {
      const result =
        queryKind === 'job'
          ? {
              kind: 'job' as const,
              data: await getJobGraph(identifier, controller.signal),
            }
          : {
              kind: 'field' as const,
              data: await getFieldGraph(identifier, controller.signal),
            }

      if (!controller.signal.aborted) {
        setQueryState({
          status: 'success',
          identifier,
          result,
        })
        setIsQueryResultOpen(true)
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setQueryState({
          status: 'error',
          message: getErrorMessage(error, '图谱查询'),
        })
      }
    }
  }

  async function runSnapshotBuild(input: CreateGraphSnapshotInput) {
    snapshotControllerRef.current?.abort()
    const controller = new AbortController()
    snapshotControllerRef.current = controller
    setPendingSnapshot(null)
    setSnapshotBuildState({ status: 'loading' })

    try {
      const data = await createGraphSnapshot(input, controller.signal)

      if (!controller.signal.aborted) {
        setSnapshotBuildState({ status: 'success', data })
        setSnapshotIdInput(data.snapshot_id)
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setSnapshotBuildState({
          status: 'error',
          message: getErrorMessage(error, '图谱快照'),
        })
      }
    }
  }

  function handleSnapshotSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const input: CreateGraphSnapshotInput = {
      rebuild: rebuildBeforeSnapshot,
      label: snapshotLabel.trim() || null,
    }

    if (input.rebuild) {
      setPendingSnapshot(input)
      return
    }

    void runSnapshotBuild(input)
  }

  async function loadSnapshotExport(snapshotId: string) {
    const normalizedSnapshotId = snapshotId.trim()

    if (!normalizedSnapshotId) {
      setSnapshotExportState({
        status: 'error',
        message: '请输入快照 ID',
      })
      return
    }

    exportControllerRef.current?.abort()
    const controller = new AbortController()
    exportControllerRef.current = controller
    setSnapshotExportState({ status: 'loading' })

    try {
      const data = await getGraphSnapshotExport(
        normalizedSnapshotId,
        controller.signal,
      )

      if (!controller.signal.aborted) {
        setSnapshotExportState({ status: 'success', data })
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setSnapshotExportState({
          status: 'error',
          message: getErrorMessage(error, '快照导出'),
        })
      }
    }
  }

  function handleSnapshotExportSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    void loadSnapshotExport(snapshotIdInput)
  }

  function downloadSnapshot(snapshot: GraphSnapshotExport) {
    const blob = new Blob([serializeSnapshotExport(snapshot)], {
      type: 'application/json;charset=utf-8',
    })
    const downloadUrl = URL.createObjectURL(blob)
    const anchor = document.createElement('a')

    anchor.href = downloadUrl
    anchor.download = getSnapshotDownloadFileName(snapshot.snapshot_id)
    document.body.append(anchor)
    anchor.click()
    anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1_000)
  }

  return (
    <section className="resource-page graphs-page" aria-labelledby="graphs-heading">
      <ResourcePageHeader
        icon={Network}
        headingId="graphs-heading"
        eyebrow="Knowledge projection"
        title="能力图谱"
        description="探索岗位、技能、证据与来源的真实投影，或把当前图谱保存为可复用快照。"
        actions={
          <div className="rw-segmented" aria-label="图谱工作模式">
            <button type="button" className={workspaceMode === 'explore' ? 'is-active' : ''} onClick={() => setWorkspaceMode('explore')}>
              <Network size={14} aria-hidden="true" /> 探索
            </button>
            <button type="button" className={workspaceMode === 'snapshots' ? 'is-active' : ''} onClick={() => setWorkspaceMode('snapshots')}>
              <Archive size={14} aria-hidden="true" /> 快照
            </button>
          </div>
        }
      />

      <ResourceFeedback tone="notice" title="运行时事实边界">
        图谱查询按后端实际岗位 / 领域投影展示；快照导出返回内联 JSON，并由浏览器生成下载文件。
      </ResourceFeedback>

      <div className="rw-graph-studio">
        <aside className="rw-graph-studio__controls" aria-label="图谱控制区">
          {workspaceMode === 'explore' ? (
            <section className="graphs-query-panel">
              <div className="graphs-section-heading">
                <div><p>关系查询</p><h3>定位图谱对象</h3></div>
              </div>
              <form className="graphs-query-form" onSubmit={handleGraphQuery}>
                <label>
                  <span>查询对象</span>
                  <select
                    value={queryKind}
                    onChange={(event) => {
                      setQueryKind(event.target.value as GraphQueryKind)
                      setQueryState({ status: 'idle' })
                    }}
                  >
                    <option value="job">岗位图谱</option>
                    <option value="field">领域图谱</option>
                  </select>
                </label>
                <label className="graphs-query-form__identifier">
                  <span>{queryKind === 'job' ? '岗位 ID' : '领域代码'}</span>
                  <input
                    value={identifierInput}
                    placeholder={queryKind === 'job' ? '例如 job_ai_engineer' : '例如 artificial_intelligence'}
                    onChange={(event) => setIdentifierInput(event.target.value)}
                  />
                </label>
                <button type="submit" disabled={queryState.status === 'loading'}>
                  <Search size={15} aria-hidden="true" /> {queryState.status === 'loading' ? '查询中…' : '查询图谱'}
                </button>
              </form>
            </section>
          ) : (
            <>
              <section className="graphs-snapshot-panel">
                <div className="graphs-section-heading"><div><p>持久成果</p><h3>创建快照</h3></div></div>
                {!canRebuild ? (
                  <p className="graphs-snapshot-form__help">
                    创建快照需要知识重建权限，当前角色只能打开并导出已有快照。
                  </p>
                ) : (
                <form className="graphs-snapshot-form" onSubmit={handleSnapshotSubmit}>
                  <label>
                    <span>快照标签</span>
                    <input value={snapshotLabel} maxLength={200} placeholder="可选，便于识别用途" onChange={(event) => setSnapshotLabel(event.target.value)} />
                  </label>
                  <label className="graphs-snapshot-form__check">
                    <input
                      type="checkbox"
                      checked={rebuildBeforeSnapshot}
                      onChange={(event) => {
                        setRebuildBeforeSnapshot(event.target.checked)
                        setPendingSnapshot(null)
                      }}
                    />
                    <span><strong>创建前重建业务图谱</strong><small>会从 PostgreSQL 重建 Neo4j 投影。</small></span>
                  </label>
                  <button type="submit" disabled={snapshotBuildState.status === 'loading'}>
                    <Archive size={15} aria-hidden="true" /> {snapshotBuildState.status === 'loading' ? '创建中…' : '创建快照'}
                  </button>
                  {pendingSnapshot && (
                    <div className="graphs-rebuild-confirmation" role="alert">
                      <strong>确认先重建再创建？</strong>
                      <p>这会替换 Neo4j 中的业务图谱投影。</p>
                      <div>
                        <button type="button" onClick={() => void runSnapshotBuild(pendingSnapshot)}>确认重建</button>
                        <button type="button" onClick={() => setPendingSnapshot(null)}>取消</button>
                      </div>
                    </div>
                  )}
                </form>
                )}
              </section>
              <section className="graphs-snapshot-panel">
                <div className="graphs-section-heading"><div><p>读取成果</p><h3>打开快照</h3></div></div>
                <form className="graphs-snapshot-form" onSubmit={handleSnapshotExportSubmit}>
                  <label>
                    <span>快照 ID</span>
                    <input value={snapshotIdInput} placeholder="例如 snapshot_..." onChange={(event) => setSnapshotIdInput(event.target.value)} />
                  </label>
                  <p className="graphs-snapshot-form__help">后端暂无快照列表接口，请保留创建返回的 ID。</p>
                  <button type="submit" disabled={snapshotExportState.status === 'loading'}>
                    <Download size={15} aria-hidden="true" /> {snapshotExportState.status === 'loading' ? '读取中…' : '读取 JSON'}
                  </button>
                </form>
              </section>
            </>
          )}
        </aside>

        <main className="rw-graph-studio__canvas">
          {workspaceMode === 'explore' ? (
            <>
              {queryState.status === 'idle' && (
                <ResourceEmpty title="输入一个真实标识开始探索" description="图谱尚未同步时，后端会返回明确的 404，而不是伪造空关系。" />
              )}
              {queryState.status === 'loading' && <ResourceFeedback tone="loading">正在读取图谱结构……</ResourceFeedback>}
              {queryState.status === 'error' && <ResourceFeedback tone="error" title="图谱查询失败">{queryState.message}</ResourceFeedback>}
              {queryState.status === 'success' && (
                <ResourceEmpty
                  title={`${queryState.result.kind === 'job' ? '岗位图谱' : '领域图谱'}已就绪`}
                  description={`${queryState.identifier} 的投影结果在弹窗中查看；关闭后可继续查询其他标识。`}
                  action={(
                    <button
                      type="button"
                      className="graphs-result-reopen"
                      onClick={() => setIsQueryResultOpen(true)}
                    >
                      查看查询结果
                    </button>
                  )}
                />
              )}
            </>
          ) : (
            <>
              {snapshotBuildState.status === 'idle' && snapshotExportState.status === 'idle' && (
                <ResourceEmpty title="创建或打开一个图谱快照" description="快照是当前后端已经实现的可复用图谱成果；此处不模拟快照历史。" />
              )}
              {snapshotBuildState.status === 'loading' && <ResourceFeedback tone="loading">正在创建图谱快照……</ResourceFeedback>}
              {snapshotBuildState.status === 'error' && <ResourceFeedback tone="error" title="快照创建失败">{snapshotBuildState.message}</ResourceFeedback>}
              {snapshotBuildState.status === 'success' && (
                <section className="graphs-snapshot-result">
                  <div className="graphs-snapshot-result__heading">
                    <div><p>快照已创建</p><h4>{snapshotBuildState.data.snapshot_id}</h4></div>
                    <div>
                      <time dateTime={snapshotBuildState.data.created_at}>{formatDateTime(snapshotBuildState.data.created_at)}</time>
                      <span>{snapshotBuildState.data.rebuild_performed ? '已执行重建' : '使用现有图谱'}</span>
                    </div>
                  </div>
                  <SnapshotStats snapshot={snapshotBuildState.data} />
                  <button type="button" onClick={() => void loadSnapshotExport(snapshotBuildState.data.snapshot_id)}>读取这个快照</button>
                </section>
              )}
              {snapshotExportState.status === 'loading' && <ResourceFeedback tone="loading">正在读取快照 JSON……</ResourceFeedback>}
              {snapshotExportState.status === 'error' && <ResourceFeedback tone="error" title="快照读取失败">{snapshotExportState.message}</ResourceFeedback>}
              {snapshotExportState.status === 'success' && (
                <section className="graphs-export-result">
                  <div className="graphs-snapshot-result__heading">
                    <div><p>快照 JSON</p><h4>{snapshotExportState.data.snapshot_id}</h4></div>
                    <button type="button" onClick={() => downloadSnapshot(snapshotExportState.data)}><Download size={15} aria-hidden="true" /> 下载 JSON</button>
                  </div>
                  <dl className="graphs-export-summary">
                    <div><dt>标签</dt><dd>{snapshotExportState.data.label ?? '未设置'}</dd></div>
                    <div><dt>节点</dt><dd>{snapshotExportState.data.nodes.length}</dd></div>
                    <div><dt>关系</dt><dd>{snapshotExportState.data.edges.length}</dd></div>
                    <div><dt>创建时间</dt><dd>{formatDateTime(snapshotExportState.data.created_at)}</dd></div>
                  </dl>
                  <GraphCanvas snapshot={snapshotExportState.data} />
                  <div className="graphs-export-collections">
                    <details>
                      <summary>节点列表（{snapshotExportState.data.nodes.length}）</summary>
                      <ul>{snapshotExportState.data.nodes.map((node, index) => <li key={`${node.labels.join(':')}-${index}`}><strong>{node.labels.join(' / ') || '未标注节点'}</strong><JsonDetails label="节点属性" value={node.properties} /></li>)}</ul>
                    </details>
                    <details>
                      <summary>关系列表（{snapshotExportState.data.edges.length}）</summary>
                      <ul>{snapshotExportState.data.edges.map((edge) => <li key={edge.relationship_id}><strong>{edge.rel_type}</strong><code>{edge.source_element_id} → {edge.target_element_id}</code><JsonDetails label="关系属性" value={edge.properties} /></li>)}</ul>
                    </details>
                  </div>
                </section>
              )}
            </>
          )}
        </main>
      </div>

      <dialog
        className="graphs-query-dialog"
        ref={queryDialogRef}
        aria-label="图谱查询结果"
        onClose={() => setIsQueryResultOpen(false)}
        /*
         * 与节点详情弹窗同一套遮罩判定：打开弹窗的那次 click 会继续传播到刚出现
         * 的遮罩上，只看 click.target 会让弹窗一开即关，必须用 mousedown 配对。
         */
        onMouseDown={(event) => {
          queryBackdropPressRef.current = event.target === queryDialogRef.current
        }}
        onClick={(event) => {
          if (queryBackdropPressRef.current && event.target === queryDialogRef.current) {
            setIsQueryResultOpen(false)
          }
          queryBackdropPressRef.current = false
        }}
      >
        {queryState.status === 'success' && (
          <article className="graphs-query-dialog__body">
            <header>
              <div>
                <p>{queryState.result.kind === 'job' ? '岗位图谱' : '领域图谱'}</p>
                <h3>{queryState.identifier}</h3>
              </div>
              <button
                type="button"
                aria-label="关闭查询结果"
                onClick={() => setIsQueryResultOpen(false)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </header>
            {queryState.result.kind === 'job'
              ? <JobGraphResult data={queryState.result.data} />
              : <FieldGraphResult data={queryState.result.data} />}
          </article>
        )}
      </dialog>
    </section>
  )
}
