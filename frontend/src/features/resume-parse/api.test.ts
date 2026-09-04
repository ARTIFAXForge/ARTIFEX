import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  addReviewProfileItem,
  addReviewSkill,
  cancelParseItem,
  confirmResume,
  createResumeEditVersion,
  createManualEntry,
  createMatchReport,
  deleteParseItem,
  generateLearningPlan,
  getMatchReport,
  getParseQueue,
  getResumeVersions,
  getResumeVersion,
  getTalentProfile,
  getTalents,
  getTodayStats,
  ignoreParseItem,
  patchReviewItem,
  reparseResume,
  resetResumeParseApiCache,
  restoreResumeVersion,
  retryParseItem,
  searchGraphJobs,
  uploadParseFiles,
} from './api.ts'

const originalFetch = globalThis.fetch
const browserTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone

type RecordedRequest = {
  url: string
  method: string
  body: BodyInit | null | undefined
  headers: Headers
}

const requests: RecordedRequest[] = []

function success<T>(data: T, status = 200): Response {
  return new Response(
    JSON.stringify({
      success: true,
      data,
      error: null,
      meta: { request_id: 'req_test', timestamp: '2026-08-27T00:00:00Z' },
    }),
    { status, headers: { 'Content-Type': 'application/json' } },
  )
}

function stubFetch(
  responder: (url: string, init: RequestInit) => Response | Promise<Response>,
): void {
  globalThis.fetch = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input)
    requests.push({
      url,
      method: init.method ?? 'GET',
      body: init.body,
      headers: new Headers(init.headers),
    })
    return responder(url, init)
  }) as typeof fetch
}

const facadeTalentPage = {
  items: [
    {
      id: 'talent/1',
      name: '张明',
      target_job: '大模型算法工程师',
      top_skills: ['Python', 'RAG'],
      skill_total: 8,
      confidence: 94,
      manual_confirmed: true,
      last_score: 82,
      imported_at: '2026-08-28T00:01:00Z',
    },
  ],
  page: 2,
  page_size: 5,
  total: 6,
  has_next: false,
  snapshot_limit: 100,
  snapshot_truncated: false,
}

const facadeTalentProfile = {
  id: 'talent/1',
  name: '张明',
  status_label: '已确认',
  confidence: 94,
  manual_confirmed: true,
  degree: '本科',
  years_label: '3 年',
  city: null,
  target_job: '大模型算法工程师',
  skill_total: 8,
  skill_groups: [],
  versions: [],
  history_reports: [],
  history_truncated: false,
  latest_report: null,
}

const facadeJobs = {
  items: [
    {
      id: 'job_1',
      name: '大模型算法工程师',
      graph_version: 'v3',
      required_count: 4,
      must_count: 2,
      bonus_count: 2,
      estimated_score: null,
    },
  ],
  // 岗位查询是分页的：调用方拿到的是一页结果和真实的 total / has_next。
  page: 1,
  page_size: 20,
  total: 37,
  has_next: true,
}

const facadeMatchReport = {
  id: 'report/1',
  talent_id: 'talent/1',
  talent_name: '张明',
  job_id: 'job_1',
  job_name: '大模型算法工程师',
  graph_version: 'v3',
  created_at: '2026-08-28T01:00:00Z',
  total_score: 82,
  verdict: '匹配良好',
  dims: [],
  gaps: { owned: [], improve: [], missing: [] },
  path: null,
}

const facadeLearningPlan = {
  learning_path_id: 'lp_1',
  strategy: '优先补齐工程实践',
  stages: [
    {
      label: '阶段一 · 实践强化',
      title: '完成服务化项目',
      content: '交付一个可运行项目',
      resources: '官方文档',
      retest_from: null,
      retest_to: null,
    },
  ],
}

afterEach(() => {
  globalThis.fetch = originalFetch
  requests.length = 0
  resetResumeParseApiCache()
})

describe('resume-parse real backend integration', () => {
  it('loads queue and today stats directly from the workbench facade', async () => {
    const queueResponse = {
      items: [
        {
          id: 'resume_waiting',
          file_name: '等待中.pdf',
          file_type: 'pdf',
          candidate_name: null,
          status: 'waiting',
          queue_position: 2,
          progress: 0,
          stage: 'queued',
          stage_label: '等待解析',
          confidence: null,
          low_confidence_count: null,
          skill_count: null,
          submitted_at: '2026-08-28T00:00:00Z',
          talent_id: null,
          error: null,
        },
      ],
      counts: { all: 6, parsing: 2, confirmed: 3, failed: 1 },
      page: 2,
      page_size: 5,
      total: 2,
      has_next: false,
      snapshot_limit: 100,
      snapshot_truncated: false,
    }
    const statsResponse = {
      parsed_count: 12,
      imported_count: 11,
      success_rate: 0.92,
      avg_seconds: 4.6,
      snapshot_limit: 100,
      snapshot_truncated: false,
    }
    stubFetch((url) => {
      if (
        url ===
        '/api/v1/resume-workbench/queue?page=2&page_size=5&status=confirmed&keyword=%E5%BC%A0+%E6%98%8E'
      ) {
        return success(queueResponse)
      }
      if (url.startsWith('/api/v1/resume-workbench/stats/today')) {
        return success(statsResponse)
      }
      throw new Error(`unexpected request: ${url}`)
    })

    const queue = await getParseQueue({
      status: 'confirmed',
      keyword: '  张 明  ',
      page: 2,
      pageSize: 5,
    })
    const stats = await getTodayStats()

    assert.deepEqual(queue, queueResponse)
    assert.deepEqual(stats, statsResponse)
    assert.deepEqual(
      requests.map(({ url, method }) => ({ url, method })),
      [
        {
          url: '/api/v1/resume-workbench/queue?page=2&page_size=5&status=confirmed&keyword=%E5%BC%A0+%E6%98%8E',
          method: 'GET',
        },
        {
          // 今日概览按时区划自然日，必须带上浏览器时区，否则它和队列时间的
          // 渲染口径会在非 UTC+8 环境下互相矛盾（F077）。断言里的时区取自运行
          // 环境本身，不写死——写死就等于把这条测试绑在某一个 TZ 上。
          url: `/api/v1/resume-workbench/stats/today?timezone=${encodeURIComponent(browserTimeZone)}`,
          method: 'GET',
        },
      ],
    )
  })

  it('uploads all files and parse settings in one multipart request', async () => {
    stubFetch((url, init) => {
      assert.equal(url, '/api/v1/resumes/parse')
      const body = init.body
      assert.ok(body instanceof FormData)
      const files = body.getAll('files')
      assert.deepEqual(files.map((entry) => (entry as File).name), ['甲.pdf', '乙.txt'])
      assert.deepEqual(JSON.parse(String(body.get('settings'))), {
        normalize_skills: true,
        hallucination_guard: true,
      })
      return success(
        {
          accepted: 2,
          items: files.map((entry, index) => ({
            resume_id: `resume_${index + 1}`,
            file_name: (entry as File).name,
            parse_status: 'pending',
          })),
          rejected: [],
        },
        202,
      )
    })
    const files = [
      new File(['%PDF-1.7'], '甲.pdf', { type: 'application/pdf' }),
      new File(['hello'], '乙.txt', { type: 'text/plain' }),
    ]

    const receipt = await uploadParseFiles(files, {
      normalize_skills: true,
      hallucination_guard: true,
    })

    assert.deepEqual(receipt, {
      accepted: 2,
      items: [
        { resume_id: 'resume_1', file_name: '甲.pdf', parse_status: 'pending' },
        { resume_id: 'resume_2', file_name: '乙.txt', parse_status: 'pending' },
      ],
      rejected: [],
    })
    assert.equal(requests.length, 1)
    for (const request of requests) {
      assert.equal(request.url, '/api/v1/resumes/parse')
      assert.equal(request.method, 'POST')
      assert.equal(request.headers.has('Content-Type'), false)
    }
  })

  it('keeps successful item ids and per-file backend rejections from the batch receipt', async () => {
    stubFetch((_url, init) => {
      assert.deepEqual(
        (init.body as FormData).getAll('files').map((entry) => (entry as File).name),
        ['坏.pdf', '好.pdf'],
      )
      return success({
        accepted: 1,
        items: [{ resume_id: 'resume_ok', file_name: '好.pdf', parse_status: 'pending' }],
        rejected: [{ file_name: '坏.pdf', reason: '简历文件已损坏' }],
      }, 202)
    })

    const receipt = await uploadParseFiles(
      [new File(['bad'], '坏.pdf'), new File(['%PDF-'], '好.pdf')],
      {
        normalize_skills: true,
        hallucination_guard: true,
      },
    )

    assert.deepEqual(receipt, {
      accepted: 1,
      items: [{ resume_id: 'resume_ok', file_name: '好.pdf', parse_status: 'pending' }],
      rejected: [{ file_name: '坏.pdf', reason: '简历文件已损坏' }],
    })
  })

  it('uses dedicated retry/cancel/ignore routes and DELETE only for explicit deletion', async () => {
    stubFetch(() => new Response(null, { status: 204 }))

    await retryParseItem('resume/1')
    await cancelParseItem('resume/1')
    await ignoreParseItem('resume/1')
    await deleteParseItem('resume/1')

    assert.deepEqual(
      requests.map(({ url, method }) => ({ url, method })),
      [
        { url: '/api/v1/resumes/resume%2F1/retry', method: 'POST' },
        { url: '/api/v1/resumes/resume%2F1/cancel', method: 'POST' },
        { url: '/api/v1/resumes/resume%2F1/ignore', method: 'POST' },
        { url: '/api/v1/resumes/resume%2F1', method: 'DELETE' },
      ],
    )
  })

  it('uses server review mutations, confirmation, versions and retained-history reparse', async () => {
    stubFetch((url, init) => {
      if (url.endsWith('/fields')) return success({ pending_count: 2 })
      if (url.endsWith('/profile-items')) {
        assert.deepEqual(JSON.parse(String(init.body)), {
          target_type: 'education',
          value: '示例大学 · 计算机科学 · 硕士',
        })
        return success({ pending_count: 2 }, 201)
      }
      if (url.endsWith('/skills')) {
        return success({
          skill: {
            id: 'rskill_rag',
            name: 'RAG',
            confidence: 1,
            state: 'default',
            normalized_to: null,
            note: null,
            status: 'confirmed',
            evidence_count: 0,
            evidence_snippet: null,
            manually_confirmed: true,
            block_id: 'b_skill',
            level: '熟练',
          },
          pending_count: 2,
        }, 201)
      }
      if (url.endsWith('/confirm')) {
        return success({ status: 'confirmed', talent_id: 'resume/1', version: 'v3' })
      }
      if (url.endsWith('/versions')) {
        return success({ items: [
          {
            parse_run_id: 'run_3',
            run_no: 3,
            created_at: '2026-08-28T00:00:00Z',
            overall_confidence: 0.94,
            current: true,
            parse_status: 'succeeded',
          },
        ] })
      }
      if (url.endsWith('/reparse')) {
        const body = init.body
        assert.ok(body instanceof FormData)
        assert.equal((body.get('file') as File).name, '新版.pdf')
        assert.deepEqual(JSON.parse(String(body.get('settings'))), {
          normalize_skills: true,
          hallucination_guard: true,
        })
        return success({
          resume_id: 'resume/1',
          parse_run_id: 'run_4',
          status: 'pending',
          run_no: 4,
        }, 202)
      }
      if (url.endsWith('/manual-entry')) {
        return success({
          resume_id: 'resume/1',
          status: 'manual_entry',
          parse_run_id: 'run_3',
          run_no: 3,
        })
      }
      throw new Error(`unexpected request: ${url}`)
    })

    assert.deepEqual(
      await patchReviewItem('resume/1', {
        target_type: 'experience',
        target_id: 'exp_1',
        action: 'update',
        value: '示例科技 · 算法工程师',
      }),
      { pending_count: 2 },
    )
    await addReviewProfileItem('resume/1', {
      target_type: 'education',
      value: '示例大学 · 计算机科学 · 硕士',
    })
    await addReviewSkill('resume/1', { name: 'RAG', level: '熟练' })
    await confirmResume('resume/1')
    const versions = await getResumeVersions('resume/1')
    const reparse = await reparseResume(
      'resume/1',
      new File(['%PDF-'], '新版.pdf'),
      {
        normalize_skills: true,
        hallucination_guard: true,
      },
    )
    const manualEntry = await createManualEntry('resume/1')

    assert.deepEqual(versions, [
      {
        parse_run_id: 'run_3',
        run_no: 3,
        version: 'v3',
        date: '2026-08-28T00:00:00Z',
        confidence: 0.94,
        current: true,
        status: 'succeeded',
      },
    ])
    assert.equal(reparse.parse_run_id, 'run_4')
    assert.equal(reparse.version, 'v4')
    assert.deepEqual(manualEntry, {
      talent_id: null,
      resume_id: 'resume/1',
      status: 'manual_entry',
    })
    assert.deepEqual(
      requests.map(({ url, method }) => ({ url, method })),
      [
        { url: '/api/v1/resumes/resume%2F1/fields', method: 'PATCH' },
        { url: '/api/v1/resumes/resume%2F1/profile-items', method: 'POST' },
        { url: '/api/v1/resumes/resume%2F1/skills', method: 'POST' },
        { url: '/api/v1/resumes/resume%2F1/confirm', method: 'POST' },
        { url: '/api/v1/resumes/resume%2F1/versions', method: 'GET' },
        { url: '/api/v1/resumes/resume%2F1/reparse', method: 'POST' },
        { url: '/api/v1/resumes/resume%2F1/manual-entry', method: 'POST' },
      ],
    )
  })

  it('creates, previews and restores immutable edit versions', async () => {
    stubFetch((url, init) => {
      if (url === '/api/v1/resumes/resume%2F1/versions' && init.method === 'POST') {
        // 结构化经历逐字段回传，并带上 source_index 指回原记录（F046）。
        assert.deepEqual(JSON.parse(String(init.body)), {
          candidate_name: '张明',
          work_experience_years: 3,
        education: [{
          source_index: 0,
          school: '示例大学',
          major: '人工智能',
          degree: '本科',
          start_date: '2018-09',
          end_date: '2022-06',
          description: null,
        }],
        work_experiences: [{
          source_index: 0,
          company: '示例科技',
          title: '后端工程师',
          start_date: '2022-07',
          end_date: '至今',
          description: null,
        }],
        project_experiences: [{
          source_index: null,
          project_name: '检索平台',
          role: '核心开发',
          start_date: null,
          end_date: null,
          description: null,
        }],
          skills: [{ name: 'Python', level: '熟练' }],
          change_reason: '更新近期经历',
          expected_parse_run_id: 'run_3',
        })
        return success({
          resume_id: 'resume/1', parse_run_id: 'run_4', run_no: 4,
          version: 'v4', status: 'confirmed', change_reason: '更新近期经历',
        })
      }
      if (url === '/api/v1/resumes/resume%2F1/versions/4') {
        return success({ resume_id: 'resume/1', candidate_name: '张明' })
      }
      if (url === '/api/v1/resumes/resume%2F1/versions/2/restore') {
        assert.deepEqual(JSON.parse(String(init.body)), { change_reason: '恢复历史内容' })
        return success({
          resume_id: 'resume/1', parse_run_id: 'run_5', run_no: 5,
          version: 'v5', status: 'confirmed', change_reason: '恢复历史内容',
        })
      }
      throw new Error(`unexpected request: ${url}`)
    })

    const created = await createResumeEditVersion('resume/1', {
      candidate_name: '张明',
      work_experience_years: 3,
      education: [{
        source_index: 0,
        school: '示例大学',
        major: '人工智能',
        degree: '本科',
        start_date: '2018-09',
        end_date: '2022-06',
        description: null,
      }],
      work_experiences: [{
        source_index: 0,
        company: '示例科技',
        title: '后端工程师',
        start_date: '2022-07',
        end_date: '至今',
        description: null,
      }],
      project_experiences: [{
        source_index: null,
        project_name: '检索平台',
        role: '核心开发',
        start_date: null,
        end_date: null,
        description: null,
      }],
      skills: [{ name: 'Python', level: '熟练' }],
      change_reason: '更新近期经历',
      expected_parse_run_id: 'run_3',
    })
    const preview = await getResumeVersion('resume/1', 4)
    const restored = await restoreResumeVersion('resume/1', 2, '恢复历史内容')

    assert.equal(created.version, 'v4')
    assert.equal(preview.candidate_name, '张明')
    assert.equal(restored.version, 'v5')
  })

  it('only includes reparse settings in multipart when explicitly supplied', async () => {
    stubFetch((url, init) => {
      const body = init.body
      assert.ok(body instanceof FormData)
      if (url === '/api/v1/resumes/resume%2Fwithout-settings/reparse') {
        assert.equal((body.get('file') as File).name, '仅换文件.pdf')
        assert.equal(body.has('settings'), false)
        return success({
          resume_id: 'resume/without-settings',
          parse_run_id: 'run_without_settings',
          parse_status: 'pending',
        }, 202)
      }
      if (url === '/api/v1/resumes/resume%2Fwith-settings/reparse') {
        assert.equal(body.has('file'), false)
        assert.deepEqual(JSON.parse(String(body.get('settings'))), {
          normalize_skills: false,
          hallucination_guard: true,
        })
        return success({
          resume_id: 'resume/with-settings',
          parse_run_id: 'run_with_settings',
          status: 'running',
        }, 202)
      }
      throw new Error(`unexpected request: ${url}`)
    })

    const withoutSettings = await reparseResume(
      'resume/without-settings',
      new File(['%PDF-'], '仅换文件.pdf'),
    )
    const withSettings = await reparseResume(
      'resume/with-settings',
      undefined,
      {
        normalize_skills: false,
        hallucination_guard: true,
      },
    )

    assert.deepEqual(withoutSettings, {
      resume_id: 'resume/without-settings',
      parse_run_id: 'run_without_settings',
      parse_status: 'pending',
    })
    assert.deepEqual(withSettings, {
      resume_id: 'resume/with-settings',
      parse_run_id: 'run_with_settings',
      parse_status: 'running',
    })
    assert.deepEqual(
      requests.map(({ url, method, headers }) => ({
        url,
        method,
        hasContentType: headers.has('Content-Type'),
      })),
      [
        {
          url: '/api/v1/resumes/resume%2Fwithout-settings/reparse',
          method: 'POST',
          hasContentType: false,
        },
        {
          url: '/api/v1/resumes/resume%2Fwith-settings/reparse',
          method: 'POST',
          hasContentType: false,
        },
      ],
    )
  })

  it('uses the real workbench facade for jobs, matching, reports and learning paths', async () => {
    stubFetch((url, init) => {
      if (
        url
        === '/api/v1/resume-workbench/jobs?page=1&page_size=20&query=%E5%A4%A7%E6%A8%A1%E5%9E%8B'
      ) {
        return success(facadeJobs)
      }
      if (url === '/api/v1/resume-workbench/match' && init.method === 'POST') {
        return success({ report_id: 'report/1' }, 201)
      }
      if (url === '/api/v1/resume-workbench/match/reports/report%2F1') {
        return success(facadeMatchReport)
      }
      if (
        url === '/api/v1/resume-workbench/learning-paths' &&
        init.method === 'POST'
      ) {
        return success(facadeLearningPlan, 201)
      }
      throw new Error(`unexpected request: ${url}`)
    })

    const jobs = await searchGraphJobs('  大模型  ')
    const created = await createMatchReport('talent/1', 'job_1')
    const report = await getMatchReport('report/1')
    const plan = await generateLearningPlan('report/1')

    assert.deepEqual(jobs, facadeJobs)
    assert.deepEqual(created, { report_id: 'report/1' })
    assert.deepEqual(report, facadeMatchReport)
    assert.deepEqual(plan, facadeLearningPlan)

    const matchPost = requests.find(
      (request) =>
        request.url === '/api/v1/resume-workbench/match' &&
        request.method === 'POST',
    )
    assert.deepEqual(JSON.parse(String(matchPost?.body)), {
      talent_id: 'talent/1',
      job_id: 'job_1',
    })
    const learningPost = requests.find(
      (request) => request.url === '/api/v1/resume-workbench/learning-paths',
    )
    assert.deepEqual(JSON.parse(String(learningPost?.body)), {
      report_id: 'report/1',
    })
    assert.deepEqual(
      requests.map(({ url, method }) => ({ url, method })),
      [
        {
          url: '/api/v1/resume-workbench/jobs?page=1&page_size=20&query=%E5%A4%A7%E6%A8%A1%E5%9E%8B',
          method: 'GET',
        },
        { url: '/api/v1/resume-workbench/match', method: 'POST' },
        {
          url: '/api/v1/resume-workbench/match/reports/report%2F1',
          method: 'GET',
        },
        { url: '/api/v1/resume-workbench/learning-paths', method: 'POST' },
      ],
    )
  })

  it('uses the workbench talent list/profile facade with filters and passes responses through', async () => {
    stubFetch((url) => {
      if (
        url ===
        '/api/v1/resume-workbench/talents?page=2&page_size=5&keyword=%E5%BC%A0+%E6%98%8E&skill=Python+%2F+ML&job=%E7%AE%97%E6%B3%95%26%E5%B9%B3%E5%8F%B0'
      ) {
        return success(facadeTalentPage)
      }
      if (url === '/api/v1/resume-workbench/talents/talent%2F1') {
        return success(facadeTalentProfile)
      }
      throw new Error(`unexpected request: ${url}`)
    })

    const talents = await getTalents({
      keyword: '  张 明  ',
      skill: ' Python / ML ',
      job: ' 算法&平台 ',
      page: 2,
      pageSize: 5,
    })
    const talent = await getTalentProfile('talent/1')

    assert.deepEqual(talents, facadeTalentPage)
    assert.deepEqual(talent, facadeTalentProfile)
    assert.deepEqual(
      requests.map(({ url, method }) => ({ url, method })),
      [
        {
          url: '/api/v1/resume-workbench/talents?page=2&page_size=5&keyword=%E5%BC%A0+%E6%98%8E&skill=Python+%2F+ML&job=%E7%AE%97%E6%B3%95%26%E5%B9%B3%E5%8F%B0',
          method: 'GET',
        },
        {
          url: '/api/v1/resume-workbench/talents/talent%2F1',
          method: 'GET',
        },
      ],
    )
  })
})
