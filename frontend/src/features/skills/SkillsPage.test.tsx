import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getSkills, type SkillPage } from './api'
import { SkillsPage } from './SkillsPage'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')

  return {
    ...actual,
    archiveSkill: vi.fn(),
    getSkills: vi.fn(),
    unarchiveSkill: vi.fn(),
  }
})

const skillPage: SkillPage = {
  items: [
    {
      skill_id: 'skill_legacy',
      skill_name: '旧技能',
      normalized_name: 'legacy',
      category: 'domain_knowledge',
      description: null,
      aliases: [],
      status: 'archived',
      merged_into_skill_id: null,
    },
    {
      skill_id: 'skill_python',
      skill_name: 'Python',
      normalized_name: 'python',
      category: 'software_development',
      description: '编程语言',
      aliases: [],
      status: 'published',
      merged_into_skill_id: null,
    },
  ],
  page: 1,
  page_size: 20,
  total: 2,
  has_next: false,
}

describe('SkillsPage', () => {
  beforeEach(() => {
    vi.mocked(getSkills).mockResolvedValue(skillPage)
  })

  it('shows only the requested status filters and puts archived skills last', async () => {
    const user = userEvent.setup()
    render(<SkillsPage />)

    const statusFilter = screen.getByLabelText('状态')
    await user.click(statusFilter)
    expect(
      screen.getAllByRole('option').map((option) => option.textContent),
    ).toEqual(['全部', '已归档', '已发布'])

    await screen.findByText('Python')
    expect(
      Array.from(document.querySelectorAll('.rw-skill-card strong')).map(
        (name) => name.textContent,
      ),
    ).toEqual(['Python', '旧技能'])
  })

  it('submits only a published or archived lifecycle value', async () => {
    const user = userEvent.setup()
    render(<SkillsPage />)

    await screen.findByText('Python')
    await user.click(screen.getByLabelText('状态'))
    await user.click(screen.getByRole('option', { name: '已归档' }))
    await user.click(screen.getByRole('button', { name: '应用筛选' }))

    await waitFor(() => {
      expect(getSkills).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1, status: 'archived' }),
      )
    })
  })
})
