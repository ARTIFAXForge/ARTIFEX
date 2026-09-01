import { useEffect, useMemo, useState, type FormEvent } from 'react'

import { useResource } from '../../api/resource'
import { getOccupationFields } from '../fields/api'
import { getJobs, type JobSummary } from '../jobs/api'
import { getFieldGraph, getJobGraph } from './api'
import {
  buildGraphAxisLegend,
  type GraphExplorerView,
} from './graphAxis'
import {
  applyGraphJobQuery,
  buildGraphJobsQuery,
  buildGraphSnapshotFromData,
  graphExplorerJobPageSize,
  readGraphJobQuery,
  selectDefaultField,
  type GraphExplorerQueryKind,
} from './graphExplorerLogic'
import { jobTitle } from './jobLabels'
import { useDebouncedValue } from './useDebouncedValue'
import {
  buildGraphModel,
  readString,
  resolveNodeIdentifier,
  type GraphViewNode,
} from '../../components/graph/model'
import type { FieldGraphData, JobGraphData, JsonObject } from './types'
import type { GraphExplorerProps } from './GraphExplorer'

const jobQueryDebounceMs = 300

function currentRelativeHref(): string {
  return `${window.location.pathname}${window.location.search}${window.location.hash}`
}

function useExplorerBase({ graphField, graphJobId }: GraphExplorerProps) {
  const [fallbackSource, setFallbackSource] = useState<GraphExplorerQueryKind>('field')
  const [fallbackFieldCode, setFallbackFieldCode] = useState('')
  const [fallbackJobId, setFallbackJobId] = useState('')
  const [selectedJob, setSelectedJob] = useState<JobSummary | null>(null)
  const graphSource: GraphExplorerQueryKind = graphJobId
    ? 'job'
    : graphField
      ? 'field'
      : fallbackSource
  const fieldsQuery = useResource(
    ['graphs', 'explorer', 'fields'],
    ({ signal }) => getOccupationFields({ page: 1, pageSize: 100, signal }),
    { staleTime: 120_000 },
  )
  const fields = useMemo(() => fieldsQuery.data?.items ?? [], [fieldsQuery.data])
  const fieldsFailed = fieldsQuery.status === 'error'
  const isFallbackRoute = !graphField && !graphJobId
  const resolvedFallbackFieldCode = isFallbackRoute
    && !fields.some((field) => field.code === fallbackFieldCode)
    ? selectDefaultField(fields)?.code ?? fallbackFieldCode
    : fallbackFieldCode

  return {
    fallback: {
      setFieldCode: setFallbackFieldCode,
      setJobId: setFallbackJobId,
      setSource: setFallbackSource,
    },
    fields,
    fieldsFailed,
    fieldsQuery,
    graphSource,
    selectedFieldCode: graphField ?? resolvedFallbackFieldCode,
    selectedJob,
    selectedJobId: graphJobId ?? fallbackJobId,
    setSelectedJob,
  }
}

function useExplorerJobs(base: ReturnType<typeof useExplorerBase>) {
  const [jobListQuery, setJobListQuery] = useState(
    () => (typeof window === 'undefined' ? '' : readGraphJobQuery(window.location.search)),
  )
  const debouncedJobQuery = useDebouncedValue(jobListQuery.trim(), jobQueryDebounceMs)
  const [jobPage, setJobPage] = useState(1)
  const [pagedJobQuery, setPagedJobQuery] = useState(debouncedJobQuery)

  if (pagedJobQuery !== debouncedJobQuery) {
    setPagedJobQuery(debouncedJobQuery)
    setJobPage(1)
  }

  useEffect(() => {
    if (typeof window === 'undefined') return
    const current = currentRelativeHref()
    const next = applyGraphJobQuery(current, debouncedJobQuery)
    if (next !== current) window.history.replaceState(window.history.state, '', next)
  }, [debouncedJobQuery])

  const jobsEnabled = base.graphSource === 'field' && base.selectedFieldCode !== ''
  const jobsRequest = buildGraphJobsQuery({
    keyword: debouncedJobQuery,
    field: base.selectedFieldCode,
    level: '',
    page: jobPage,
    pageSize: graphExplorerJobPageSize,
  })
  const jobsQuery = useResource(
    ['graphs', 'explorer', 'jobs', base.selectedFieldCode, jobPage, debouncedJobQuery],
    ({ signal }) => getJobs({ ...jobsRequest, signal }),
    { enabled: jobsEnabled },
  )
  const page = jobsQuery.data ?? null
  const failed = jobsQuery.status === 'error'
  const loading = base.graphSource === 'field' && (jobsEnabled
    ? page === null && !failed
    : base.fieldsQuery.data === undefined && !base.fieldsFailed)

  return {
    appliedQuery: debouncedJobQuery,
    failed,
    jobListQuery,
    jobPage,
    jobsQuery,
    loading,
    page,
    setJobListQuery,
    setJobPage,
  }
}

type ExplorerBase = ReturnType<typeof useExplorerBase>
type ExplorerModel = ReturnType<typeof buildGraphModel> | null

function getExplorerIdentifier(base: ExplorerBase): string {
  return base.graphSource === 'job' ? base.selectedJobId : base.selectedFieldCode
}

function fetchExplorerGraph(
  base: ExplorerBase,
  identifier: string,
  signal: AbortSignal,
) {
  return base.graphSource === 'job'
    ? getJobGraph(identifier, signal)
    : getFieldGraph(identifier, signal)
}

function resolveExplorerField(base: ExplorerBase, model: ExplorerModel) {
  const fieldRecord = model?.nodes.find((node) => node.kind === 'Field')?.properties ?? null
  const jobRecord = model?.nodes.find((node) => node.kind === 'Job')?.properties ?? null
  const code = base.selectedFieldCode
    || readString(fieldRecord, ['code', 'field_code'])
    || readString(jobRecord, ['field_code', 'field'])
    || ''
  const selected = base.fields.find((field) => field.code === code) ?? null
  const name = selected?.display_name
    ?? readString(fieldRecord, ['display_name', 'name', 'field_name', 'label', 'code'])
    ?? code
  return { code, name, jobRecord }
}

function resolveExplorerJobName(
  base: ExplorerBase,
  jobRecord: JsonObject | null,
): string {
  if (base.selectedJob?.job_id === base.selectedJobId) return jobTitle(base.selectedJob)
  return readString(jobRecord, ['name', 'job_name']) ?? base.selectedJobId
}

function useExplorerGraph(
  base: ExplorerBase,
  activeView: GraphExplorerView,
) {
  const identifier = getExplorerIdentifier(base)
  const query = useResource<FieldGraphData | JobGraphData>(
    ['graphs', 'explorer', 'slice', base.graphSource, identifier],
    ({ signal }) => fetchExplorerGraph(base, identifier, signal),
    { enabled: identifier !== '', staleTime: 0 },
  )
  const snapshot = useMemo(
    () => (query.data === undefined || identifier === ''
      ? null
      : buildGraphSnapshotFromData(base.graphSource, query.data, identifier)),
    [base.graphSource, identifier, query.data],
  )
  const model = useMemo(
    () => (snapshot === null ? null : buildGraphModel(snapshot)),
    [snapshot],
  )
  const field = resolveExplorerField(base, model)

  return {
    failed: query.status === 'error',
    legend: model ? buildGraphAxisLegend(model, activeView) : [],
    loading: identifier !== '' && snapshot === null && query.status !== 'error',
    model,
    query,
    resolvedFieldCode: field.code,
    resolvedFieldName: field.name,
    resolvedJobName: resolveExplorerJobName(base, field.jobRecord),
    skillNodes: base.graphSource === 'job' && model
      ? model.nodes.filter((node) => node.kind === 'Skill')
      : [],
    snapshot,
  }
}

function useExplorerActions(
  props: GraphExplorerProps,
  base: ReturnType<typeof useExplorerBase>,
  jobs: ReturnType<typeof useExplorerJobs>,
) {
  const [activeSkill, setActiveSkill] = useState<GraphViewNode | null>(null)
  const [focusedNodeId, setFocusedNodeId] = useState<string | null>(null)
  const [manualIdentifier, setManualIdentifier] = useState('')
  const [manualError, setManualError] = useState('')

  function clearActiveSkill() {
    setActiveSkill(null)
    setFocusedNodeId(null)
  }
  function handleFieldChange(value: string) {
    if (!value) return
    clearActiveSkill()
    jobs.setJobListQuery('')
    jobs.setJobPage(1)
    if (props.onOpenField) return props.onOpenField(value)
    base.fallback.setFieldCode(value)
    base.fallback.setJobId('')
    base.setSelectedJob(null)
    base.fallback.setSource('field')
  }
  function handleJobSelect(job: JobSummary) {
    clearActiveSkill()
    if (props.onOpenJob) return props.onOpenJob(job.job_id)
    base.fallback.setJobId(job.job_id)
    base.setSelectedJob(job)
    base.fallback.setSource('job')
  }
  function handleManualSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const identifier = manualIdentifier.trim()
    if (!identifier) return setManualError('请输入领域代码')
    setManualError('')
    props.onManualQuery('field', identifier)
  }
  function handleNodeDrillDown(node: GraphViewNode): boolean {
    const identifier = resolveNodeIdentifier(node)
    if (!identifier) return false
    if (node.kind === 'Field' && props.onOpenField) {
      props.onOpenField(identifier)
      return true
    }
    if (node.kind === 'Job' && props.onOpenJob) {
      props.onOpenJob(identifier)
      return true
    }
    return false
  }
  function handleSkillSelect(skill: GraphViewNode) {
    setActiveSkill(skill)
    setFocusedNodeId(skill.id)
  }
  function handleActiveNodeChange(node: GraphViewNode | null) {
    setActiveSkill(node?.kind === 'Skill' ? node : null)
    if (node?.kind !== 'Skill') setFocusedNodeId(null)
  }

  return {
    activeSkill,
    clearActiveSkill,
    focusedNodeId,
    handleActiveNodeChange,
    handleFieldChange,
    handleJobSelect,
    handleManualSubmit,
    handleNodeDrillDown,
    handleSkillSelect,
    manualError,
    manualIdentifier,
    setManualError,
    setManualIdentifier,
  }
}

export function useGraphExplorerController(props: GraphExplorerProps) {
  const [localActiveView, setLocalActiveView] = useState<GraphExplorerView>('technology')
  const activeView: GraphExplorerView = props.colorMode === 'tech'
    ? 'technology'
    : props.colorMode === 'level' ? 'level' : localActiveView
  const base = useExplorerBase(props)
  const jobs = useExplorerJobs(base)
  const graph = useExplorerGraph(base, activeView)
  const actions = useExplorerActions(props, base, jobs)

  function setActiveView(next: GraphExplorerView): void {
    setLocalActiveView(next)
    props.onColorModeChange?.(next)
  }

  return { actions, activeView, base, graph, jobs, props, setActiveView }
}

export type GraphExplorerController = ReturnType<typeof useGraphExplorerController>
