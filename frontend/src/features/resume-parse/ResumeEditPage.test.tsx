import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getResume } from '../candidate-workflow/api.ts'
import type { ResumeDetail } from '../candidate-workflow/types.ts'
import { createResumeEditVersion } from './api.ts'
import { ResumeEditPage } from './ResumeEditPage'

vi.mock('../candidate-workflow/api.ts', async (importOriginal) => {
  const original = await importOriginal<typeof import('../candidate-workflow/api.ts')>()
  return { ...original, getResume: vi.fn() }
})

vi.mock('./api.ts', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api.ts')>()
  return { ...original, createResumeEditVersion: vi.fn() }
})

const mockedGetResume = vi.mocked(getResume)
const mockedCreateVersion = vi.mocked(createResumeEditVersion)

/*
 * 抽取结果里的一段教育经历。除了编辑器暴露的字段之外还带着证据锚点和 block_id
 * ——这些正是旧实现（把整段压成一行 `{"degree": "示例大学 · 本科"}`）会丢掉的东西。
 */
const detail: ResumeDetail = {
  resume_id: 'resume_1',
  file_name: '张明_简历.pdf',
  parse_status: 'succeeded',
  warnings: [],
  failure: null,
  candidate_name: '张明',
  latest_run: {
    parse_run_id: 'run_3',
    run_no: 3,
    stage: 'completed',
    progress: 1,
    attempt_count: 1,
  },
  candidate_profile: {
    schema_version: '1.0.0',
    work_experience_years: 3,
    education: [{
      school: '示例大学',
      major: '计算机科学与技术',
      degree: '本科',
      start_date: '2018-09',
      end_date: '2022-06',
      evidence_segment_ids: ['seg_edu_1'],
      block_id: 'b_edu',
    }],
    work_experiences: [{
      company: '示例科技',
      title: '后端工程师',
      start_date: '2022-07',
      end_date: '至今',
      evidence_segment_ids: ['seg_exp_1'],
    }],
    project_experiences: [{
      project_name: '检索平台',
      role: '核心开发',
      description: '负责召回链路。',
    }],
    skills: [{
      resume_skill_id: 'skill_1',
      skill_name: 'Python',
      category: 'software_development',
      level: '熟练',
      experience_months: 36,
      confidence: 0.9,
      evidence_segment_ids: [],
      evidence_text: '',
      resolution_status: 'resolved',
      resolution_method: 'exact_name',
      mapped_job_skills: [],
    }],
    overall_confidence: 0.9,
    warnings: [],
  },
}

beforeEach(() => {
  mockedGetResume.mockResolvedValue(detail)
  mockedCreateVersion.mockResolvedValue({
    resume_id: 'resume_1',
    parse_run_id: 'run_4',
    run_no: 4,
    version: 'v4',
    status: 'confirmed',
    change_reason: '补充专业',
  })
})

describe('ResumeEditPage', () => {
  it('loads every structured field instead of one flattened line', async () => {
    render(
      <ResumeEditPage
        talentId="resume_1"
        canEdit
        onBack={() => undefined}
        onSaved={() => undefined}
        onOpenVersions={() => undefined}
      />,
    )

    expect(await screen.findByDisplayValue('示例大学')).toBeVisible()
    expect(screen.getByDisplayValue('计算机科学与技术')).toBeVisible()
    expect(screen.getByDisplayValue('2018-09')).toBeVisible()
    expect(screen.getByDisplayValue('示例科技')).toBeVisible()
    expect(screen.getByDisplayValue('后端工程师')).toBeVisible()
    expect(screen.getByDisplayValue('检索平台')).toBeVisible()
    expect(screen.getByDisplayValue('负责召回链路。')).toBeVisible()
    // 旧实现把整段拼成 "示例大学 · 计算机科学与技术 · 本科" 塞进一个 textarea。
    expect(screen.queryByDisplayValue(/示例大学 · /)).toBeNull()
  })

  it('submits each field separately and points every row back at its source record', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    render(
      <ResumeEditPage
        talentId="resume_1"
        canEdit
        onBack={() => undefined}
        onSaved={onSaved}
        onOpenVersions={() => undefined}
      />,
    )

    const major = await screen.findByDisplayValue('计算机科学与技术')
    await user.clear(major)
    await user.type(major, '人工智能')
    await user.type(screen.getByLabelText('修改说明'), '补充专业')
    await user.click(screen.getByRole('button', { name: '保存为新版本' }))

    await waitFor(() => expect(mockedCreateVersion).toHaveBeenCalledTimes(1))
    const payload = mockedCreateVersion.mock.calls[0][1]
    expect(payload.education).toEqual([{
      source_index: 0,
      school: '示例大学',
      major: '人工智能',
      degree: '本科',
      start_date: '2018-09',
      end_date: '2022-06',
      description: null,
    }])
    expect(payload.work_experiences).toEqual([{
      source_index: 0,
      company: '示例科技',
      title: '后端工程师',
      start_date: '2022-07',
      end_date: '至今',
      description: null,
    }])
    expect(payload.project_experiences).toEqual([{
      source_index: 0,
      project_name: '检索平台',
      role: '核心开发',
      start_date: null,
      end_date: null,
      description: '负责召回链路。',
    }])
    expect(onSaved).toHaveBeenCalledTimes(1)
  })

  it('marks a hand-added row as having no source record', async () => {
    const user = userEvent.setup()
    render(
      <ResumeEditPage
        talentId="resume_1"
        canEdit
        onBack={() => undefined}
        onSaved={() => undefined}
        onOpenVersions={() => undefined}
      />,
    )

    await screen.findByDisplayValue('示例大学')
    await user.click(screen.getByRole('button', { name: '+ 添加教育经历' }))
    const schoolInputs = screen.getAllByLabelText('学校')
    await user.type(schoolInputs[1], '另一所大学')
    await user.type(screen.getByLabelText('修改说明'), '新增教育经历')
    await user.click(screen.getByRole('button', { name: '保存为新版本' }))

    await waitFor(() => expect(mockedCreateVersion).toHaveBeenCalledTimes(1))
    const payload = mockedCreateVersion.mock.calls[0][1]
    expect(payload.education).toHaveLength(2)
    expect(payload.education[1].source_index).toBeNull()
    expect(payload.education[1].school).toBe('另一所大学')
  })

  it('drops a row whose fields the user cleared', async () => {
    const user = userEvent.setup()
    render(
      <ResumeEditPage
        talentId="resume_1"
        canEdit
        onBack={() => undefined}
        onSaved={() => undefined}
        onOpenVersions={() => undefined}
      />,
    )

    await screen.findByDisplayValue('检索平台')
    await user.click(screen.getByRole('button', { name: '删除04 · 项目经历 1' }))
    await user.type(screen.getByLabelText('修改说明'), '移除项目')
    await user.click(screen.getByRole('button', { name: '保存为新版本' }))

    await waitFor(() => expect(mockedCreateVersion).toHaveBeenCalledTimes(1))
    expect(mockedCreateVersion.mock.calls[0][1].project_experiences).toEqual([])
  })
})
