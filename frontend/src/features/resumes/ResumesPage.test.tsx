import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ResumeAccepted, ResumeDetail } from './api'
import { deleteResume, getResume, parseResume } from './api'
import { ResumesPage } from './ResumesPage'

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    deleteResume: vi.fn(),
    getResume: vi.fn(),
    parseResume: vi.fn(),
  }
})

const acceptedResume: ResumeAccepted = {
  resume_id: 'resume_01',
  file_name: 'candidate.pdf',
  parse_status: 'pending',
  skill_review_mode: 'manual',
}

const succeededResume: ResumeDetail = {
  ...acceptedResume,
  parse_status: 'succeeded',
  candidate_profile: {
    schema_version: '1.0',
    education: [{ school: '示例大学', major: '计算机科学' }],
    work_experience_years: 3.5,
    work_experiences: [{ company: '示例科技', position: '数据工程师' }],
    project_experiences: [{ name: '岗位知识图谱', role: '核心开发' }],
    skills: [{
      resume_skill_id: 'resume_skill_01',
      skill_name: 'Python',
      category: '编程语言',
      level: '熟练',
      experience_months: 36,
      confidence: 0.94,
      evidence_segment_ids: ['segment_01'],
      evidence_text: '负责 Python 数据管道与质量治理。',
      resolution_status: 'resolved',
      resolution_method: 'exact_name',
      mapped_job_skills: [{
        skill_id: 'skill_python',
        mapping_type: 'exact',
        confidence: 0.98,
      }],
    }],
    overall_confidence: 0.91,
    warnings: ['部分项目未提供起止时间'],
  },
  warnings: ['部分项目未提供起止时间'],
  failure: null,
}

const mockedParseResume = vi.mocked(parseResume)
const mockedGetResume = vi.mocked(getResume)
const mockedDeleteResume = vi.mocked(deleteResume)
const showModalDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'showModal',
)
const closeDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'close',
)
const clipboardDescriptor = Object.getOwnPropertyDescriptor(
  navigator,
  'clipboard',
)

beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})

afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'showModal',
      showModalDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'close',
      closeDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
  if (clipboardDescriptor) {
    Object.defineProperty(navigator, 'clipboard', clipboardDescriptor)
  } else {
    Reflect.deleteProperty(navigator, 'clipboard')
  }
})

function ResumeRouteHarness({
  initialResumeId,
  canManage = true,
  isSessionTransitionPending = false,
  onResumeSelected = vi.fn(),
  onResumeClosed = vi.fn(),
  onUploadPendingChange,
}: {
  initialResumeId?: string
  canManage?: boolean
  isSessionTransitionPending?: boolean
  onResumeSelected?: (resumeId: string) => void
  onResumeClosed?: () => void
  onUploadPendingChange?: (isPending: boolean) => void
}) {
  const [resumeId, setResumeId] = useState(initialResumeId)

  return (
    <ResumesPage
      initialResumeId={resumeId}
      canManage={canManage}
      isSessionTransitionPending={isSessionTransitionPending}
      onResumeSelected={(nextResumeId) => {
        onResumeSelected(nextResumeId)
        setResumeId(nextResumeId)
      }}
      onResumeClosed={() => {
        onResumeClosed()
        setResumeId(undefined)
      }}
      onUploadPendingChange={onUploadPendingChange}
    />
  )
}

beforeEach(() => {
  mockedParseResume.mockReset()
  mockedGetResume.mockReset()
  mockedDeleteResume.mockReset()
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: {
      writeText: vi.fn().mockResolvedValue(undefined),
    },
  })
})

describe('ResumesPage', () => {
  it('uploads a supported file and renders the real structured result', async () => {
    mockedParseResume.mockResolvedValue(acceptedResume)
    mockedGetResume.mockResolvedValue(succeededResume)
    const onResumeSelected = vi.fn()
    const onUploadPendingChange = vi.fn()
    const user = userEvent.setup()

    render(
      <ResumeRouteHarness
        onResumeSelected={onResumeSelected}
        onUploadPendingChange={onUploadPendingChange}
      />,
    )

    const file = new File(['%PDF-test'], 'candidate.pdf', {
      type: 'application/pdf',
    })
    await user.upload(screen.getByLabelText('选择简历文件'), file)
    expect(screen.getByLabelText('选择简历文件')).toHaveAttribute('tabindex', '-1')
    expect(screen.getByText('candidate.pdf')).toBeVisible()

    await user.click(screen.getByRole('button', { name: '开始解析' }))

    await waitFor(() => {
      expect(mockedParseResume).toHaveBeenCalledWith(
        file,
        'manual',
        expect.any(AbortSignal),
      )
      expect(onResumeSelected).toHaveBeenCalledWith('resume_01')
      expect(mockedGetResume).toHaveBeenCalledWith(
        'resume_01',
        expect.any(AbortSignal),
      )
    })
    const skillName = await screen.findByText('Python')
    expect(skillName).toBeVisible()
    await user.click(skillName.closest('summary') as HTMLElement)
    expect(screen.getByText('负责 Python 数据管道与质量治理。')).toBeVisible()
    expect(screen.getByText('91%')).toBeVisible()
    expect(screen.getAllByText('部分项目未提供起止时间')).toHaveLength(1)
    expect(screen.queryByRole('button', { name: '开始解析' }))
      .not.toBeInTheDocument()
    expect(screen.getByLabelText('选择简历文件')).toHaveValue('')
    expect(onUploadPendingChange).toHaveBeenCalledWith(true)
    expect(onUploadPendingChange).toHaveBeenLastCalledWith(false)
  })

  it('opens the file picker from the page-level upload surface', async () => {
    const user = userEvent.setup()
    render(<ResumeRouteHarness />)

    const fileInput = screen.getByLabelText('选择简历文件')
    const clickFileInput = vi.spyOn(fileInput, 'click').mockImplementation(() => {})
    const hero = screen.getByRole('region', { name: '简历上传' })

    await user.click(hero)
    expect(clickFileInput).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: '选择文件', exact: true }))
    expect(clickFileInput).toHaveBeenCalledTimes(2)

    expect(screen.getAllByRole('button', { name: '选择文件', exact: true }))
      .toHaveLength(1)
    expect(hero).toHaveClass('resume-hero')
    expect(screen.getByRole('heading', { level: 1, name: '简历解析' }))
      .toHaveAttribute('id', 'resumes-heading')
    expect(document.querySelector('.rw-header')).not.toBeInTheDocument()
    expect(screen.getByText('拖入简历，提取技能证据')).toBeVisible()
    expect(screen.getByText('或把文件拖到页面任意位置')).toBeVisible()
    expect(fileInput).toHaveAttribute('aria-describedby', 'resume-hero-meta')
    expect(document.getElementById('resume-hero-meta')).toBeVisible()
    expect(screen.queryByLabelText('简历解析结果')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '开始解析' }))
      .not.toBeInTheDocument()

    await user.upload(
      fileInput,
      new File(['resume'], 'candidate.txt', { type: 'text/plain' }),
    )
    await screen.findByRole('button', { name: '开始解析' })
    const pickerCallsAfterSelection = clickFileInput.mock.calls.length
    await user.click(hero)
    expect(clickFileInput).toHaveBeenCalledTimes(pickerCallsAfterSelection)
  })

  it('hands focus between the file actions when the selected-file UI changes', async () => {
    const user = userEvent.setup()
    render(<ResumeRouteHarness />)

    await user.upload(
      screen.getByLabelText('选择简历文件'),
      new File(['resume'], 'candidate.txt', { type: 'text/plain' }),
    )

    const submitButton = screen.getByRole('button', { name: '开始解析' })
    await waitFor(() => expect(submitButton).toHaveFocus())
    expect(screen.queryByRole('button', { name: '选择文件', exact: true }))
      .not.toBeInTheDocument()
    expect(screen.getByText('准备开始解析')).toBeVisible()

    await user.click(screen.getByRole('button', { name: '移除已选文件' }))
    const pickButton = screen.getByRole('button', { name: '选择文件', exact: true })
    await waitFor(() => expect(pickButton).toHaveFocus())
    expect(screen.getByText('拖入简历，提取技能证据')).toBeVisible()
  })

  it('toggles the stage A review policy and submits the selected value', async () => {
    const acceptedSkipResume = {
      ...acceptedResume,
      skill_review_mode: 'skip' as const,
    }
    mockedParseResume.mockResolvedValue(acceptedSkipResume)
    const user = userEvent.setup()
    const onResumeSelected = vi.fn()
    render(
      <ResumesPage
        canManage
        onResumeSelected={onResumeSelected}
        onResumeClosed={vi.fn()}
      />,
    )

    const reviewStatus = screen.getByText('新技能默认保留为待人工复核候选')
    expect(reviewStatus).toBeVisible()
    expect(reviewStatus.closest('.resume-hero__opts')).toHaveAttribute('aria-live', 'polite')
    await user.click(screen.getByRole('button', { name: '改为仅解析' }))
    expect(screen.getByText('本次解析将跳过新技能的人工复核')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '改回人工复核' }))
    expect(screen.getByText('新技能默认保留为待人工复核候选')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '改为仅解析' }))

    const file = new File(['resume'], 'candidate.txt', { type: 'text/plain' })
    await user.upload(screen.getByLabelText('选择简历文件'), file)
    await user.click(screen.getByRole('button', { name: '开始解析' }))

    await waitFor(() => {
      expect(mockedParseResume).toHaveBeenCalledWith(
        file,
        'skip',
        expect.any(AbortSignal),
      )
      expect(onResumeSelected).toHaveBeenCalledWith('resume_01')
    })
  })

  it('focuses and closes the compact resume ID form with Escape', async () => {
    const user = userEvent.setup()
    render(<ResumeRouteHarness />)

    const openButton = screen.getByRole('button', { name: '打开已有编号' })
    await user.click(openButton)
    const input = screen.getByLabelText('已有解析编号')
    await waitFor(() => expect(input).toHaveFocus())

    await user.keyboard('{Tab}')
    expect(screen.getByRole('button', { name: '打开结果' })).toHaveFocus()
    await user.keyboard('{Escape}')

    const restoredOpenButton = screen.getByRole('button', { name: '打开已有编号' })
    await waitFor(() => expect(restoredOpenButton).toHaveFocus())
    expect(screen.queryByLabelText('已有解析编号')).not.toBeInTheDocument()
  })

  it('shows an indeterminate busy state and locks the upload surface', async () => {
    mockedParseResume.mockImplementation(() => new Promise(() => {}))
    const user = userEvent.setup()
    render(<ResumeRouteHarness />)

    await user.upload(
      screen.getByLabelText('选择简历文件'),
      new File(['resume'], 'candidate.txt', { type: 'text/plain' }),
    )
    await user.click(screen.getByRole('button', { name: '开始解析' }))

    const submittingButton = screen.getByRole('button', { name: '正在上传……' })
    expect(submittingButton).toBeDisabled()
    expect(submittingButton).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByRole('region', { name: '简历上传' }))
      .toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByLabelText('选择简历文件')).toBeDisabled()
    expect(screen.getByRole('button', { name: '换一个文件' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '移除已选文件' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '打开已有编号' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '改为仅解析' })).toBeDisabled()
  })

  it('keeps the intake and result layouts mutually exclusive', async () => {
    const { rerender } = render(
      <ResumesPage
        canManage
        onResumeSelected={vi.fn()}
        onResumeClosed={vi.fn()}
      />,
    )

    expect(screen.getByRole('region', { name: '简历上传' })).toBeVisible()
    expect(document.querySelectorAll('#resumes-heading')).toHaveLength(1)
    expect(screen.queryByRole('region', { name: '简历解析结果' }))
      .not.toBeInTheDocument()
    expect(document.querySelector('.resume-result-workspace')).not.toBeInTheDocument()

    mockedGetResume.mockResolvedValue(succeededResume)
    rerender(
      <ResumesPage
        initialResumeId="resume_01"
        canManage
        onResumeSelected={vi.fn()}
        onResumeClosed={vi.fn()}
      />,
    )

    expect(await screen.findByRole('region', { name: '简历解析结果' })).toBeVisible()
    expect(screen.queryByRole('region', { name: '简历上传' }))
      .not.toBeInTheDocument()
    expect(document.querySelector('.resume-result-workspace')).toBeVisible()
    expect(screen.getByRole('heading', { level: 3, name: '上传新的简历' }))
      .toBeVisible()
    expect(screen.getByRole('heading', { level: 1, name: 'candidate.pdf' }))
      .toHaveAttribute('id', 'resumes-heading')
    expect(document.querySelector('.rw-header')).not.toBeInTheDocument()
    expect(document.querySelectorAll('#resumes-heading')).toHaveLength(1)
  })

  it('reveals compact upload controls only when the user needs them', async () => {
    mockedGetResume.mockResolvedValue(succeededResume)
    const user = userEvent.setup()
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    await screen.findByText('Python')
    expect(screen.queryByRole('group', { name: '新技能处理' }))
      .not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '开始解析' }))
      .not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '更改' }))
    const reviewMode = screen.getByRole('group', { name: '新技能处理' })
    expect(reviewMode).toBeVisible()
    await waitFor(() => {
      expect(within(reviewMode).getByRole('radio', { name: /^人工复核/ }))
        .toHaveFocus()
    })
    expect(screen.queryByRole('button', { name: '开始解析' }))
      .not.toBeInTheDocument()

    await user.upload(
      screen.getByLabelText('选择简历文件'),
      new File(['resume'], 'replacement.txt', { type: 'text/plain' }),
    )
    expect(screen.getByRole('group', { name: '新技能处理' })).toBeVisible()
    expect(screen.getByRole('button', { name: '开始解析' })).toBeEnabled()
  })

  it('accepts file drops on the stage container and ignores non-file drops', () => {
    render(<ResumeRouteHarness />)
    const intake = screen.getByRole('region', { name: '简历上传' })
    const stage = intake.querySelector('.resume-hero__stage') as HTMLElement
    const file = new File(['resume'], 'candidate.txt', { type: 'text/plain' })
    const fileTransfer = {
      types: ['Files'],
      files: [file],
      dropEffect: 'none',
    }

    fireEvent.dragEnter(intake, { dataTransfer: fileTransfer })
    expect(intake).toHaveClass('is-dragging')
    expect(screen.getByText('松开即可上传')).toBeVisible()
    expect(screen.getByRole('button', { name: '选择文件', exact: true })).toBeDisabled()
    const nestedDragLeave = new Event('dragleave', {
      bubbles: true,
      cancelable: true,
    })
    Object.defineProperties(nestedDragLeave, {
      dataTransfer: { value: fileTransfer },
      relatedTarget: { value: stage },
    })
    intake.dispatchEvent(nestedDragLeave)
    expect(intake).toHaveClass('is-dragging')

    fireEvent.dragLeave(intake, {
      dataTransfer: fileTransfer,
      relatedTarget: document.body,
    })
    expect(intake).not.toHaveClass('is-dragging')
    expect(screen.getByText('拖入简历，提取技能证据')).toBeVisible()

    fireEvent.dragEnter(intake, { dataTransfer: fileTransfer })
    expect(intake).toHaveClass('is-dragging')

    const dragOver = new Event('dragover', { bubbles: true, cancelable: true })
    Object.defineProperty(dragOver, 'dataTransfer', { value: fileTransfer })
    expect(intake.dispatchEvent(dragOver)).toBe(false)
    expect(fileTransfer.dropEffect).toBe('copy')
    fireEvent.drop(intake, { dataTransfer: fileTransfer })
    expect(intake).not.toHaveClass('is-dragging')
    expect(screen.getByText('candidate.txt')).toBeVisible()

    fireEvent.drop(intake, {
      dataTransfer: { types: ['text/plain'], files: [] },
    })
    expect(screen.getByText('candidate.txt')).toBeVisible()
  })

  it('does not leak a stage A drag state into the result workspace', async () => {
    const { rerender } = render(
      <ResumesPage
        canManage
        onResumeSelected={vi.fn()}
        onResumeClosed={vi.fn()}
      />,
    )
    const intake = screen.getByRole('region', { name: '简历上传' })
    fireEvent.dragEnter(intake, {
      dataTransfer: {
        types: ['Files'],
        files: [new File(['resume'], 'candidate.txt', { type: 'text/plain' })],
      },
    })
    expect(intake).toHaveClass('is-dragging')

    mockedGetResume.mockResolvedValue(succeededResume)
    rerender(
      <ResumesPage
        initialResumeId="resume_01"
        canManage
        onResumeSelected={vi.fn()}
        onResumeClosed={vi.fn()}
      />,
    )

    await screen.findByText('Python')
    const workspace = document.querySelector('.resume-result-workspace') as HTMLElement
    expect(workspace).not.toHaveClass('is-dragging')
    expect(screen.queryByText('松开以上传新简历')).not.toBeInTheDocument()
  })

  it('locks every stage A entry point while the session context changes', async () => {
    const user = userEvent.setup()
    render(<ResumeRouteHarness isSessionTransitionPending />)

    const intake = screen.getByRole('region', { name: '简历上传' })
    const input = screen.getByLabelText('选择简历文件')
    const clickFileInput = vi.spyOn(input, 'click').mockImplementation(() => {})
    expect(intake).toHaveAttribute('aria-disabled', 'true')
    expect(input).toBeDisabled()
    expect(screen.getByRole('button', { name: '选择文件', exact: true })).toBeDisabled()
    expect(screen.getByRole('button', { name: '打开已有编号' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '改为仅解析' })).toBeDisabled()
    await user.click(intake)
    expect(clickFileInput).not.toHaveBeenCalled()

    const dataTransfer = {
      types: ['Files'],
      files: [new File(['resume'], 'blocked.txt', { type: 'text/plain' })],
      dropEffect: 'copy',
    }
    const dragOver = new Event('dragover', { bubbles: true, cancelable: true })
    Object.defineProperty(dragOver, 'dataTransfer', { value: dataTransfer })
    expect(intake.dispatchEvent(dragOver)).toBe(false)
    expect(dataTransfer.dropEffect).toBe('none')
    fireEvent.drop(intake, { dataTransfer })
    expect(screen.queryByText('blocked.txt')).not.toBeInTheDocument()
  })

  it('uses the result workspace as the compact file drop target', async () => {
    mockedGetResume.mockResolvedValue(succeededResume)
    render(<ResumeRouteHarness initialResumeId="resume_01" />)
    await screen.findByText('Python')

    const workspace = document.querySelector('.resume-result-workspace') as HTMLElement
    const file = new File(['resume'], 'replacement.txt', { type: 'text/plain' })
    const dataTransfer = {
      types: ['Files'],
      files: [file],
      dropEffect: 'none',
    }
    fireEvent.dragEnter(workspace, { dataTransfer })
    expect(screen.getByText('松开以上传新简历')).toBeVisible()

    const uploadSlot = document.querySelector('.resume-side-upload') as HTMLElement
    fireEvent.dragLeave(workspace, {
      dataTransfer,
      relatedTarget: uploadSlot,
    })
    expect(workspace.contains(uploadSlot)).toBe(true)

    const dragOver = new Event('dragover', { bubbles: true, cancelable: true })
    Object.defineProperty(dragOver, 'dataTransfer', { value: dataTransfer })
    expect(workspace.dispatchEvent(dragOver)).toBe(false)
    expect(dataTransfer.dropEffect).toBe('copy')

    fireEvent.drop(workspace, { dataTransfer })
    expect(screen.queryByText('松开以上传新简历')).not.toBeInTheDocument()
    expect(screen.getByText('replacement.txt')).toBeVisible()
    expect(screen.getByText('新技能处理')).toBeVisible()
    expect(screen.getByRole('button', { name: '更改' })).toBeVisible()
    expect(screen.getByRole('button', { name: '开始解析' })).toBeEnabled()
  })

  it('rejects file drops on the result workspace while operations are locked', async () => {
    render(
      <ResumeRouteHarness
        initialResumeId="resume_01"
        isSessionTransitionPending
      />,
    )
    const workspace = document.querySelector('.resume-result-workspace') as HTMLElement
    const dataTransfer = {
      types: ['Files'],
      files: [new File(['resume'], 'blocked.txt', { type: 'text/plain' })],
      dropEffect: 'copy',
    }
    const dragOver = new Event('dragover', { bubbles: true, cancelable: true })
    Object.defineProperty(dragOver, 'dataTransfer', { value: dataTransfer })

    expect(workspace.dispatchEvent(dragOver)).toBe(false)
    expect(dataTransfer.dropEffect).toBe('none')
    fireEvent.drop(workspace, { dataTransfer })
    expect(screen.queryByText('blocked.txt')).not.toBeInTheDocument()
    expect(screen.queryByText('松开以上传新简历')).not.toBeInTheDocument()
  })

  it('copies the parse ID and reports clipboard failures without hiding it', async () => {
    mockedGetResume.mockResolvedValue(succeededResume)
    const user = userEvent.setup()
    const writeText = vi
      .spyOn(navigator.clipboard, 'writeText')
      .mockResolvedValue(undefined)
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    const copyButton = await screen.findByRole('button', { name: '复制解析编号' })
    await user.click(copyButton)
    expect(writeText).toHaveBeenCalledWith('resume_01')
    expect(screen.getByText('已复制')).toBeVisible()
    expect(screen.getByText('resume_01')).toBeVisible()

    writeText.mockRejectedValueOnce(new Error('clipboard denied'))
    await user.click(copyButton)
    expect(screen.getByText('复制失败，请手动选择编号')).toBeVisible()
    expect(screen.getByText('resume_01')).toBeVisible()
  })

  it('exposes the overflow menu state and supports keyboard navigation', async () => {
    mockedGetResume.mockResolvedValue(succeededResume)
    const user = userEvent.setup()
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    const trigger = await screen.findByRole('button', { name: '更多操作' })
    expect(trigger).toHaveAttribute('aria-haspopup', 'menu')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()

    trigger.focus()
    await user.keyboard('{ArrowDown}')
    const menu = screen.getByRole('menu')
    const deleteItem = within(menu).getByRole('menuitem', { name: '删除简历' })
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    expect(trigger).toHaveAttribute('aria-controls', menu.id)
    await waitFor(() => expect(deleteItem).toHaveFocus())

    await user.keyboard('{ArrowDown}{ArrowUp}')
    expect(deleteItem).toHaveFocus()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(trigger).toHaveFocus())
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()

    await user.keyboard('{ArrowUp}')
    await waitFor(() => {
      expect(screen.getByRole('menuitem', { name: '删除简历' })).toHaveFocus()
    })
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
  })

  it('sorts and filters skills so review work appears first', async () => {
    const createSkill = (
      name: string,
      status: 'resolved' | 'needs_review' | 'unresolved' | 'ambiguous',
    ) => ({
      ...succeededResume.candidate_profile!.skills[0],
      resume_skill_id: `resume_skill_${name}`,
      skill_name: name,
      resolution_status: status,
    })
    mockedGetResume.mockResolvedValue({
      ...succeededResume,
      candidate_profile: {
        ...succeededResume.candidate_profile!,
        skills: [
          createSkill('已识别技能', 'resolved'),
          createSkill('未映射技能', 'unresolved'),
          createSkill('歧义技能', 'ambiguous'),
          createSkill('待审核技能', 'needs_review'),
        ],
      },
    })
    const user = userEvent.setup()
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    await screen.findByText('待审核技能')
    expect(
      Array.from(document.querySelectorAll('.resume-skill-row__identity strong'))
        .map((element) => element.textContent),
    ).toEqual(['待审核技能', '歧义技能', '未映射技能', '已识别技能'])

    const filters = screen.getByRole('group', { name: '按识别状态筛选技能' })
    await user.click(within(filters).getByRole('button', { name: /待审核\s*1/ }))
    expect(screen.getByText('待审核技能')).toBeVisible()
    expect(screen.queryByText('已识别技能')).not.toBeInTheDocument()
    expect(within(filters).getByRole('button', { name: /待审核\s*1/ }))
      .toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('.resume-skill-head'))
      .toHaveAttribute('aria-hidden', 'true')
    expect(document.querySelector('.resume-confidence-bar'))
      .toHaveAttribute('aria-hidden', 'true')
    expect(document.querySelector('.resume-profile-summary__bar'))
      .toHaveAttribute('aria-hidden', 'true')
  })

  it('disables zero-count skill filters and keeps nonzero filters actionable', async () => {
    mockedGetResume.mockResolvedValue(succeededResume)
    const user = userEvent.setup()
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    const filters = await screen.findByRole('group', {
      name: '按识别状态筛选技能',
    })
    const emptyFilter = within(filters).getByRole('button', { name: /待审核\s*0/ })
    const resolvedFilter = within(filters).getByRole('button', { name: /已识别\s*1/ })
    expect(emptyFilter).toBeDisabled()
    expect(resolvedFilter).toBeEnabled()

    await user.click(resolvedFilter)
    expect(resolvedFilter).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('Python')).toBeVisible()
  })

  it('keeps unknown and structured fields readable instead of printing dense JSON', async () => {
    mockedGetResume.mockResolvedValue({
      ...succeededResume,
      candidate_profile: {
        ...succeededResume.candidate_profile!,
        education: [{
          school: '示例大学',
          custom_payload: { campus: '东区' },
        }],
      },
    })
    const user = userEvent.setup()
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    expect(await screen.findByText('custom_payload')).toBeVisible()
    expect(screen.getByText('原始字段')).toBeVisible()
    expect(screen.getByText(/"campus": "东区"/)).not.toBeVisible()

    await user.click(screen.getByText('查看结构化内容（1 项）'))
    expect(screen.getByText(/"campus": "东区"/)).toBeVisible()
  })

  it('keeps empty experience sections compact and single-record headings accessible', async () => {
    mockedGetResume.mockResolvedValue({
      ...succeededResume,
      candidate_profile: {
        ...succeededResume.candidate_profile!,
        work_experiences: [],
      },
    })
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    const workHeading = await screen.findByRole('heading', {
      level: 3,
      name: '工作经历',
    })
    const workSection = workHeading.closest('.resume-profile-section') as HTMLElement
    const emptyHeader = workHeading.closest('header') as HTMLElement
    expect(emptyHeader).toHaveClass('is-empty')
    expect(within(emptyHeader).getByText('未提取到工作经历')).toBeVisible()
    expect(workSection.querySelector('.resume-record-list')).not.toBeInTheDocument()
    expect(workSection.querySelector('.resume-profile-section__empty'))
      .not.toBeInTheDocument()

    const educationItemHeading = screen.getByRole('heading', {
      level: 4,
      name: '教育经历 1',
    })
    expect(educationItemHeading).toHaveClass('sr-only')
    expect(educationItemHeading.closest('.resume-record')).toHaveClass('is-single')
  })

  it('rejects unsupported files before calling the API', async () => {
    render(
      <ResumeRouteHarness />,
    )

    fireEvent.drop(screen.getByLabelText('简历上传'), {
      dataTransfer: {
        types: ['Files'],
        files: [
          new File(['resume'], 'candidate.doc', {
            type: 'application/msword',
          }),
        ],
      },
    })

    expect(screen.getByRole('alert')).toHaveTextContent(
      '仅支持 PDF、DOCX、TXT 和 Markdown 简历',
    )
    expect(screen.getByText('拖入简历，提取技能证据')).toBeVisible()
    expect(screen.getByRole('button', { name: '选择文件', exact: true })).toBeEnabled()
    expect(screen.queryByRole('button', { name: '开始解析' }))
      .not.toBeInTheDocument()
    expect(mockedParseResume).not.toHaveBeenCalled()
  })

  it('does not carry a failed picker focus intent into a later file drop', async () => {
    render(<ResumeRouteHarness />)

    const unsupportedFile = new File(['resume'], 'candidate.doc', {
      type: 'application/msword',
    })
    fireEvent.change(screen.getByLabelText('选择简历文件'), {
      target: {
        files: {
          0: unsupportedFile,
          length: 1,
          item: (index: number) => index === 0 ? unsupportedFile : null,
        },
      },
    })
    expect(screen.getByRole('alert')).toBeVisible()

    fireEvent.drop(screen.getByLabelText('简历上传'), {
      dataTransfer: {
        types: ['Files'],
        files: [new File(['resume'], 'candidate.txt', { type: 'text/plain' })],
      },
    })
    const submitButton = screen.getByRole('button', { name: '开始解析' })
    await act(async () => {
      await new Promise<void>((resolve) => {
        window.requestAnimationFrame(() => resolve())
      })
    })
    expect(submitButton).not.toHaveFocus()
  })

  it('does not request personal data for a role without DATA_MANAGE', () => {
    render(
      <ResumeRouteHarness
        initialResumeId="resume_private"
        canManage={false}
      />,
    )

    expect(screen.getByText('当前角色没有简历管理权限')).toBeVisible()
    expect(document.querySelector('.rw-header')).toBeVisible()
    expect(document.querySelectorAll('#resumes-heading')).toHaveLength(1)
    expect(mockedGetResume).not.toHaveBeenCalled()
  })

  it('confirms irreversible deletion and closes the deep link', async () => {
    mockedGetResume.mockResolvedValue(succeededResume)
    mockedDeleteResume.mockResolvedValue(undefined)
    const onResumeClosed = vi.fn()
    const user = userEvent.setup()

    render(
      <ResumeRouteHarness
        initialResumeId="resume_01"
        onResumeClosed={onResumeClosed}
      />,
    )

    await user.click(await screen.findByRole('button', { name: '更多操作' }))
    await user.click(screen.getByRole('menuitem', { name: '删除简历' }))

    const dialog = screen.getByRole('dialog', { name: '确认删除简历' })
    expect(within(dialog).getByText('candidate.pdf')).toBeVisible()
    expect(within(dialog).getByText('resume_01')).toBeVisible()
    expect(mockedDeleteResume).not.toHaveBeenCalled()

    await user.click(within(dialog).getByRole('button', { name: '永久删除' }))

    await waitFor(() => {
      expect(mockedDeleteResume).toHaveBeenCalledWith(
        'resume_01',
        expect.any(AbortSignal),
      )
      expect(onResumeClosed).toHaveBeenCalledOnce()
    })
    const intake = screen.getByLabelText('简历上传')
    expect(within(intake).getByText('简历已删除')).toBeVisible()
    expect(within(intake).getByText('“candidate.pdf”及其解析结果已永久删除。')).toBeVisible()
    expect(within(intake).getByText('拖入简历，提取技能证据')).toBeVisible()
    expect(within(intake).getByRole('button', { name: '选择文件' })).toBeVisible()
    expect(screen.queryByLabelText('简历解析结果')).not.toBeInTheDocument()
    await waitFor(() => expect(intake).toHaveFocus())
  })

  it('cancels deletion without calling the API and restores trigger focus', async () => {
    mockedGetResume.mockResolvedValue(succeededResume)
    const user = userEvent.setup()
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    const moreMenuButton = await screen.findByRole('button', { name: '更多操作' })
    await user.click(moreMenuButton)
    await user.click(screen.getByRole('menuitem', { name: '删除简历' }))
    const dialog = screen.getByRole('dialog', { name: '确认删除简历' })
    const cancelButton = within(dialog).getByRole('button', { name: '取消' })
    await waitFor(() => expect(cancelButton).toHaveFocus())
    await user.click(cancelButton)

    expect(screen.queryByRole('dialog', { name: '确认删除简历' }))
      .not.toBeInTheDocument()
    expect(mockedDeleteResume).not.toHaveBeenCalled()
    await waitFor(() => expect(moreMenuButton).toHaveFocus())
  })

  it('disables refresh while a manual reload is in progress', async () => {
    mockedGetResume
      .mockResolvedValueOnce(succeededResume)
      .mockImplementationOnce(() => new Promise(() => {}))
    const user = userEvent.setup()
    render(<ResumeRouteHarness initialResumeId="resume_01" />)

    const refreshButton = await screen.findByRole('button', { name: '刷新状态' })
    await user.click(refreshButton)

    const busyButton = screen.getByRole('button', { name: '正在刷新' })
    expect(busyButton).toBeDisabled()
    expect(busyButton).toHaveAttribute('aria-busy', 'true')
    expect(busyButton).toHaveClass('is-busy')
  })

  it('keeps the result ID input aligned with external history navigation', async () => {
    mockedGetResume.mockImplementation(async (resumeId) => ({
      ...succeededResume,
      resume_id: resumeId,
      file_name: `${resumeId}.txt`,
    }))
    const props = {
      canManage: true,
      onResumeSelected: vi.fn(),
      onResumeClosed: vi.fn(),
    }
    const { rerender } = render(
      <ResumesPage {...props} initialResumeId="resume_A" />,
    )

    expect(screen.getByLabelText('已有解析编号')).toHaveValue('resume_A')
    expect(await screen.findByText('resume_A.txt')).toBeVisible()

    rerender(<ResumesPage {...props} initialResumeId="resume_B" />)

    expect(screen.getByLabelText('已有解析编号')).toHaveValue('resume_B')
    expect(await screen.findByText('resume_B.txt')).toBeVisible()

    rerender(<ResumesPage {...props} initialResumeId="resume_A" />)

    expect(screen.getByLabelText('已有解析编号')).toHaveValue('resume_A')
    expect(await screen.findByText('resume_A.txt')).toBeVisible()
  })

  it('resumes a failed backoff request when the page becomes visible again', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    mockedGetResume
      .mockRejectedValueOnce(new Error('网络短暂中断'))
      .mockResolvedValueOnce(succeededResume)

    render(
      <ResumeRouteHarness initialResumeId="resume_01" />,
    )

    await waitFor(() => expect(mockedGetResume).toHaveBeenCalledTimes(1))
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(screen.getByRole('heading', {
      level: 1,
      name: '正在读取简历解析结果',
    })).toHaveAttribute('id', 'resumes-heading')

    hidden.mockReturnValue(true)
    fireEvent(document, new Event('visibilitychange'))
    hidden.mockReturnValue(false)
    fireEvent(document, new Event('visibilitychange'))

    expect(await screen.findByText('Python')).toBeVisible()
    expect(mockedGetResume).toHaveBeenCalledTimes(2)
    hidden.mockRestore()
  })

  it('keeps automatic polling paused after the retry limit is exhausted', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    mockedGetResume.mockRejectedValue(new Error('网络持续中断'))
    render(
      <ResumeRouteHarness initialResumeId="resume_01" />,
    )

    for (const attempt of [1, 2, 3]) {
      await waitFor(() => expect(mockedGetResume).toHaveBeenCalledTimes(attempt))
      await act(async () => {
        await Promise.resolve()
        await Promise.resolve()
      })
      hidden.mockReturnValue(true)
      fireEvent(document, new Event('visibilitychange'))
      hidden.mockReturnValue(false)
      fireEvent(document, new Event('visibilitychange'))
    }

    expect(await screen.findByText('无法读取解析结果')).toBeVisible()
    expect(screen.getByRole('heading', { level: 1, name: 'resume_01' }))
      .toHaveAttribute('id', 'resumes-heading')
    expect(document.querySelector('.rw-header')).not.toBeInTheDocument()
    expect(mockedGetResume).toHaveBeenCalledTimes(4)

    hidden.mockReturnValue(true)
    fireEvent(document, new Event('visibilitychange'))
    hidden.mockReturnValue(false)
    fireEvent(document, new Event('visibilitychange'))
    await Promise.resolve()

    expect(mockedGetResume).toHaveBeenCalledTimes(4)
    hidden.mockRestore()
  })

  it('locks resume operations while the session context is changing', async () => {
    const user = userEvent.setup()
    render(
      <ResumeRouteHarness
        initialResumeId="resume_01"
        isSessionTransitionPending
      />,
    )

    const fileInput = screen.getByLabelText('选择简历文件')
    const clickFileInput = vi.spyOn(fileInput, 'click').mockImplementation(() => {})
    const uploadForm = fileInput.closest('.resume-side-upload') as HTMLElement
    const pickButton = within(uploadForm).getByRole('button', { name: '选择文件' })
    expect(fileInput).toBeDisabled()
    expect(uploadForm).toBeVisible()
    expect(pickButton).toBeDisabled()
    await user.click(pickButton)
    expect(clickFileInput).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: '开始解析' }))
      .not.toBeInTheDocument()
    expect(screen.getByLabelText('已有解析编号')).toBeDisabled()
    expect(screen.getByRole('heading', {
      level: 1,
      name: '正在读取简历解析结果',
    })).toHaveAttribute('id', 'resumes-heading')
    expect(document.querySelector('.rw-header')).not.toBeInTheDocument()
    expect(mockedGetResume).not.toHaveBeenCalled()
  })

  it('dismisses an unsubmitted delete confirmation when the route changes', async () => {
    mockedGetResume.mockImplementation(async (resumeId) => ({
      ...succeededResume,
      resume_id: resumeId,
      file_name: `${resumeId}.txt`,
    }))
    const props = {
      canManage: true,
      onResumeSelected: vi.fn(),
      onResumeClosed: vi.fn(),
    }
    const user = userEvent.setup()
    const { rerender } = render(
      <ResumesPage {...props} initialResumeId="resume_A" />,
    )

    await user.click(await screen.findByRole('button', { name: '更多操作' }))
    await user.click(screen.getByRole('menuitem', { name: '删除简历' }))
    expect(screen.getByRole('dialog', { name: '确认删除简历' })).toBeVisible()

    rerender(<ResumesPage {...props} initialResumeId="resume_B" />)

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: '确认删除简历' }))
        .not.toBeInTheDocument()
    })
    expect(await screen.findByText('resume_B.txt')).toBeVisible()

    rerender(<ResumesPage {...props} initialResumeId="resume_A" />)
    expect(await screen.findByText('resume_A.txt')).toBeVisible()
    expect(screen.queryByRole('dialog', { name: '确认删除简历' }))
      .not.toBeInTheDocument()
    expect(mockedDeleteResume).not.toHaveBeenCalled()
  })

  it('does not close a newer route when deletion of the previous result finishes', async () => {
    mockedGetResume.mockImplementation(async (resumeId) => ({
      ...succeededResume,
      resume_id: resumeId,
      file_name: `${resumeId}.txt`,
    }))
    let resolveDelete!: () => void
    mockedDeleteResume.mockImplementation(() => new Promise<void>((resolve) => {
      resolveDelete = resolve
    }))
    const onResumeClosed = vi.fn()
    const props = {
      canManage: true,
      onResumeSelected: vi.fn(),
      onResumeClosed,
    }
    const user = userEvent.setup()
    const { rerender } = render(
      <ResumesPage {...props} initialResumeId="resume_A" />,
    )

    await user.click(await screen.findByRole('button', { name: '更多操作' }))
    await user.click(screen.getByRole('menuitem', { name: '删除简历' }))
    await user.click(screen.getByRole('button', { name: '永久删除' }))
    expect(screen.getByLabelText('选择简历文件')).toBeDisabled()
    expect(screen.getByLabelText('已有解析编号')).toBeDisabled()

    rerender(<ResumesPage {...props} initialResumeId="resume_B" />)
    resolveDelete()

    await waitFor(() => expect(mockedDeleteResume).toHaveResolved())
    expect(onResumeClosed).not.toHaveBeenCalled()
    expect(await screen.findByText('resume_B.txt')).toBeVisible()

    rerender(<ResumesPage {...props} />)
    expect(screen.getByRole('region', { name: '简历上传' })).toBeVisible()
    expect(screen.queryByText('简历已删除')).not.toBeInTheDocument()
  })
})
