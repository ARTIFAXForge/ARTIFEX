import { expect, test, type Page } from '@playwright/test'

async function loginAsPreviewOwner(page: Page) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill('owner@example.com')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
}

async function createManualMatch(page: Page) {
  await page.goto('/app/analysis/matches')
  await expect(
    page.getByRole('heading', { name: '人岗匹配与能力差距' }),
  ).toBeVisible()

  await page.getByLabel('目标岗位').selectOption('job_ai_application_engineer')
  await expect(page.getByText('面向业务场景设计、开发和集成大模型应用的工程岗位。')).toBeVisible()
  await page.getByRole('radio', { name: /人工技能/ }).check()
  await page.getByLabel('候选人名称（选填）').fill('本地验收候选人')

  const skill = page.locator('.matching-skill-row').first()
  await skill.getByLabel('技能 ID').fill('skill_python')
  await skill.getByLabel('技能名称').fill('Python')
  await skill.getByLabel('证据来源').selectOption('project_experience')
  await skill.getByLabel('熟练度（选填）').fill('熟练')
  await skill.getByLabel('经验年限（选填）').fill('3')
  await skill.getByLabel('候选证据（选填）').fill('在企业知识库项目中交付 Python 检索服务。')

  await page.getByRole('button', { name: '开始匹配' }).click()
  await expect(page).toHaveURL(/\/app\/analysis\/matches\/match_preview_/)
  await expect(page.getByText('诊断已创建')).toBeVisible()
  await expect(page.getByRole('heading', { name: '能力差距', exact: true })).toBeVisible()
}

test('人岗匹配完成真实诊断、差距、建议和学习路径闭环', async ({ page }) => {
  await loginAsPreviewOwner(page)
  await createManualMatch(page)

  const workspaceBackground = await page.locator('.workspace-content').evaluate(
    (element) => getComputedStyle(element).backgroundColor,
  )
  expect(workspaceBackground).toBe('rgb(251, 250, 246)')

  await expect(page.getByText('RAG', { exact: true })).toBeVisible()
  await expect(
    page.getByLabel('能力差距', { exact: true }).getByText('ev_002', { exact: true }),
  ).toBeVisible()
  await expect(page.getByRole('heading', { name: '改进建议' })).toBeVisible()
  await expect(page.getByRole('button', { name: '重新生成建议' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '学习路径' })).toBeVisible()
  await expect(page.getByRole('button', { name: '重新生成路径' })).toBeVisible()

  const pathSection = page.getByLabel('学习路径', { exact: true })
  await pathSection.getByLabel('计划周期').fill('4')
  await pathSection.getByLabel('每周投入').fill('12')
  await pathSection.getByRole('button', { name: '重新生成路径' }).click()
  await expect(pathSection.getByText('48 小时', { exact: true })).toBeVisible()

  await page.reload()
  await expect(page.getByRole('heading', { name: '能力差距', exact: true })).toBeVisible()
  await expect(page.getByText('48 小时', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: '本地验收候选人' })).toBeVisible()

  await page.getByRole('button', { name: '打开完整建议' }).click()
  await expect(page).toHaveURL(/\/app\/analysis\/matches\/match_preview_.+\/recommendations\/rec_preview_/)
  await expect(page.getByRole('heading', { name: '建议与学习路径' })).toBeVisible()
  await expect(page.getByText(/建议编号 rec_preview_/)).toBeVisible()
  await expect(page.getByText(/当前匹配度为.+建议优先处理/)).toBeVisible()

  await page.getByRole('button', { name: /学习路径/ }).click()
  await expect(page).toHaveURL(/\/development\?view=learning-path$/)
  await expect(page.getByText('提交一份可核验的RAG实践成果')).toBeVisible()
  await page.getByRole('spinbutton', { name: /计划周期/ }).fill('6')
  await page.getByRole('spinbutton', { name: /每周投入/ }).fill('8')
  await page.getByRole('button', { name: '重新生成路径' }).click()
  await expect(page).toHaveURL(/\/learning-paths\/path_preview_/)
  await expect(page.getByText(/路径编号 path_preview_/)).toBeVisible()

  await page.reload()
  await expect(page.getByText(/路径编号 path_preview_/)).toBeVisible()
  await expect(page.getByText('48 小时', { exact: true })).toBeVisible()
})

test('人岗匹配在窄屏保持单列、可操作且无横向溢出', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsPreviewOwner(page)
  await createManualMatch(page)

  await expect(page.getByLabel('匹配详情')).toBeFocused()
  await expect(page.getByRole('heading', { name: '能力差距', exact: true })).toBeVisible()
  expect(await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  )).toBe(false)

  const touchTargets = await page.locator('.matching-result .rw-button').evaluateAll(
    (elements) => elements.map((element) => {
      const box = element.getBoundingClientRect()
      return { width: box.width, height: box.height }
    }),
  )
  expect(touchTargets.every(({ height }) => height >= 40)).toBe(true)

  await page.getByRole('button', { name: '打开完整路径' }).click()
  await expect(page.getByRole('heading', { name: '建议与学习路径' })).toBeVisible()
  expect(await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  )).toBe(false)
  const developmentTargets = await page.locator(
    '.development-plan-tabs > button, .development-workspace .rw-button, .development-path-timeline summary',
  ).evaluateAll((elements) => elements.map((element) => ({
    label: element.textContent?.trim() ?? '',
    height: element.getBoundingClientRect().height,
  })))
  expect(developmentTargets.filter(({ height }) => height < 44)).toEqual([])
})
