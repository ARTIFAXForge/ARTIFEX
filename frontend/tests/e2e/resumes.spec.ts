import { expect, test, type Page } from '@playwright/test'

async function loginAsPreviewOwner(page: Page) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill('owner@example.com')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
}

async function scrollPageToTop(page: Page) {
  await page.evaluate(() => {
    document.documentElement.scrollTop = 0
    document.body.scrollTop = 0
    window.scrollTo(0, 0)
  })
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
}

async function expectNoHorizontalOverflow(page: Page) {
  const widths = await page.evaluate(() => ({
    viewport: window.innerWidth,
    document: document.documentElement.scrollWidth,
  }))
  expect(widths.document).toBeLessThanOrEqual(widths.viewport)
}

async function expectResultColumns(page: Page, expectedSidebarWidth: number) {
  const mainBox = await page.locator('.resume-main').boundingBox()
  const sidebarBox = await page.locator('.resume-side').boundingBox()
  expect(mainBox).not.toBeNull()
  expect(sidebarBox).not.toBeNull()
  expect(Math.abs((sidebarBox?.width ?? 0) - expectedSidebarWidth))
    .toBeLessThanOrEqual(2)
  expect(Math.abs(
    (sidebarBox?.x ?? 0) - ((mainBox?.x ?? 0) + (mainBox?.width ?? 0) + 24),
  )).toBeLessThanOrEqual(2)
}

test('简历解析保持暖中性界面并完成上传、轮询与响应式结果展示', async ({ page }, testInfo) => {
  await loginAsPreviewOwner(page)
  await page.getByRole('button', { name: '简历解析', exact: true }).click()
  await expect(page).toHaveURL('/app/resources/resumes')
  await expect(page.getByRole('heading', { name: '简历解析' })).toBeVisible()

  await page.setViewportSize({ width: 1440, height: 900 })
  const intake = page.getByLabel('简历上传')
  const hero = page.locator('.resume-hero')
  await expect(intake).toBeVisible()
  await expect(hero).toBeVisible()
  await expect(page.locator('.resume-intake')).toHaveCount(0)
  await expect(page.getByLabel('简历解析结果')).toHaveCount(0)
  const heroBox = await hero.boundingBox()
  const pageBox = await page.locator('.resumes-page').boundingBox()
  expect(heroBox).not.toBeNull()
  expect(pageBox).not.toBeNull()
  expect(Math.abs(
    (heroBox?.x ?? 0) - (pageBox?.x ?? 0),
  )).toBeLessThanOrEqual(1)
  expect(Math.abs((heroBox?.width ?? 0) - (pageBox?.width ?? 0)))
    .toBeLessThanOrEqual(1)
  const leadBox = await page.locator('.resume-hero__lead').boundingBox()
  expect(leadBox).not.toBeNull()
  expect(Math.abs(
    (leadBox?.x ?? 0) + (leadBox?.width ?? 0) / 2
      - ((heroBox?.x ?? 0) + (heroBox?.width ?? 0) / 2),
  )).toBeLessThanOrEqual(1)
  await expect(page.locator('.resume-hero__lead')).toHaveCSS('text-align', 'center')
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth))
    .toBe(false)

  await page.setViewportSize({ width: 768, height: 1024 })
  await expect(hero).toBeVisible()
  await expect(page.locator('.resume-hero__lead')).toHaveCSS('font-size', '26px')
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth))
    .toBe(false)

  await page.setViewportSize({ width: 1280, height: 720 })

  const workspaceBackground = await page.locator('.workspace-content').evaluate(
    (element) => getComputedStyle(element).backgroundColor,
  )
  expect(workspaceBackground).toBe('rgb(251, 250, 246)')
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth))
    .toBe(false)

  const fileInput = page.getByLabel('选择简历文件')
  await expect(fileInput).toHaveAttribute('tabindex', '-1')
  const openExistingButton = page.getByRole('button', { name: '打开已有编号' })
  await openExistingButton.click()
  const stageAResumeIdInput = page.getByLabel('已有解析编号')
  await expect(stageAResumeIdInput).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: '打开已有编号' })).toBeFocused()

  await fileInput.setInputFiles({
    name: '候选人简历.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('熟悉 Python 后端开发，参与 FastAPI 与 Neo4j 项目。'),
  })
  await page.getByRole('button', { name: '开始解析' }).click()
  await expect(page).toHaveURL(/\/app\/resources\/resumes\/resume_preview_/)
  await expect(page.getByText('解析完成', { exact: true })).toBeVisible({
    timeout: 10_000,
  })
  await expect(page.getByText('Python', { exact: true })).toBeVisible()
  await expect(page.getByLabel('简历上传')).toHaveCount(0)

  const resultPanel = page.getByLabel('简历解析结果')
  const objectHeader = page.locator('.resume-object-header')
  await expect(resultPanel).toBeVisible()
  await expect(objectHeader).toBeVisible()
  await expect(page.getByRole('heading', { name: '候选人简历.txt' })).toBeVisible()

  await page.setViewportSize({ width: 1440, height: 900 })
  await scrollPageToTop(page)
  await expectNoHorizontalOverflow(page)
  await expectResultColumns(page, 300)

  await page.setViewportSize({ width: 1280, height: 720 })
  await expectNoHorizontalOverflow(page)
  await expectResultColumns(page, 300)

  await page.setViewportSize({ width: 1024, height: 768 })
  await expectNoHorizontalOverflow(page)
  await expectResultColumns(page, 264)

  await page.setViewportSize({ width: 1280, height: 720 })
  await page.getByRole('button', { name: '更改' }).click()
  const radioSize = await page.locator(
    '.resume-side .resume-review-mode input[type="radio"]',
  ).first().evaluate((element) => {
    const style = getComputedStyle(element)
    return { width: style.width, height: style.height, minHeight: style.minHeight }
  })
  expect(radioSize).toEqual({ width: '16px', height: '16px', minHeight: '16px' })
  const completedStatus = page.getByText('解析完成', { exact: true })
  await expect(completedStatus).not.toHaveAttribute('role', 'status')
  const completionAnnouncement = page.getByRole('status').filter({
    hasText: '当前解析状态：解析完成',
  })
  await expect(completionAnnouncement).toHaveAttribute('aria-live', 'polite')
  const refreshButton = page.getByRole('button', { name: '刷新状态' })
  await refreshButton.click()
  await expect(refreshButton).toBeFocused()
  await page.getByText('Python', { exact: true }).click()
  await expect(page.getByText('熟悉 Python 后端开发')).toBeVisible()
  await scrollPageToTop(page)

  const headingBox = await page.getByRole('heading', { name: '候选人简历.txt' }).boundingBox()
  expect(headingBox).not.toBeNull()
  expect(headingBox?.y ?? 0).toBeGreaterThanOrEqual(52)

  if (process.env.ARTIFEX_CAPTURE_RESUME_QA === '1') {
    await page.setViewportSize({ width: 1440, height: 900 })
    await scrollPageToTop(page)
    await page.screenshot({
      path: testInfo.outputPath('resume-desktop.png'),
    })
  }

  await page.locator('.resume-open-form-disclosure > summary').click()
  const resumeIdInput = page.getByLabel('已有解析编号')
  await resumeIdInput.focus()
  await page.setViewportSize({ width: 768, height: 1024 })
  await expect(resumeIdInput).toBeFocused()
  const headerBox = await objectHeader.boundingBox()
  const summaryBox = await page.locator('.resume-side__block--summary').boundingBox()
  const mainBox = await page.locator('.resume-main').boundingBox()
  const uploadBox = await page.locator('.resume-side__block--upload').boundingBox()
  const openByIdBox = await page.locator('.resume-side__block--open-by-id').boundingBox()
  expect(headerBox).not.toBeNull()
  expect(summaryBox).not.toBeNull()
  expect(mainBox).not.toBeNull()
  expect(uploadBox).not.toBeNull()
  expect(openByIdBox).not.toBeNull()
  expect(summaryBox?.y ?? 0).toBeGreaterThanOrEqual(
    (headerBox?.y ?? 0) + (headerBox?.height ?? 0) - 1,
  )
  expect(mainBox?.y ?? 0).toBeGreaterThanOrEqual(
    (summaryBox?.y ?? 0) + (summaryBox?.height ?? 0) - 1,
  )
  expect(uploadBox?.y ?? 0).toBeGreaterThanOrEqual(
    (mainBox?.y ?? 0) + (mainBox?.height ?? 0) - 1,
  )
  expect(openByIdBox?.y ?? 0).toBeGreaterThanOrEqual(
    (uploadBox?.y ?? 0) + (uploadBox?.height ?? 0) - 1,
  )
  await expectNoHorizontalOverflow(page)

})

test('删除简历使用受控确认对话框并在结果区反馈', async ({ page }) => {
  await loginAsPreviewOwner(page)
  await page.getByRole('button', { name: '简历解析', exact: true }).click()
  await page.getByLabel('选择简历文件').setInputFiles({
    name: '待删除简历.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('熟悉 Python 后端开发。'),
  })
  await page.getByRole('button', { name: '开始解析' }).click()
  await expect(page.getByText('解析完成', { exact: true })).toBeVisible({
    timeout: 10_000,
  })

  const moreButton = page.getByRole('button', { name: '更多操作' })
  await moreButton.click()
  const deleteButton = page.getByRole('menuitem', { name: '删除简历' })
  await expect(deleteButton).toBeFocused()
  await deleteButton.click()
  const dialog = page.getByRole('dialog', { name: '确认删除简历' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByText('原文件和全部解析结果都会永久移除')).toBeVisible()
  await expect(dialog.getByRole('button', { name: '取消' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(moreButton).toBeFocused()

  await moreButton.click()
  await expect(page.getByRole('menuitem', { name: '删除简历' })).toBeFocused()
  await page.getByRole('menuitem', { name: '删除简历' }).click()
  await page.getByRole('dialog', { name: '确认删除简历' })
    .getByRole('button', { name: '永久删除' })
    .click()
  await expect(page).toHaveURL('/app/resources/resumes')
  const intake = page.getByLabel('简历上传')
  await expect(intake.getByText('简历已删除')).toBeVisible()
  await expect(page.getByLabel('简历解析结果')).toHaveCount(0)
  await expect(intake).toBeFocused()
})

test('移动端上传完成后把真实结果送到用户眼前且没有横向溢出', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsPreviewOwner(page)
  await page.getByRole('button', { name: '打开功能导航' }).click()
  await page.getByRole('button', { name: /^简历解析/ }).click()

  const intake = page.getByLabel('简历上传')
  await expect(intake).toBeVisible()
  await expect(page.getByLabel('简历解析结果')).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth))
    .toBe(false)
  const intakeTouchTargets = await page.locator(
    '.resume-hero__pick, .resume-hero__idtoggle, .resume-hero__text',
  ).evaluateAll((elements) => elements.map((element) => ({
    label: element.textContent?.trim() ?? element.getAttribute('aria-label') ?? '',
    height: element.getBoundingClientRect().height,
  })))
  expect(intakeTouchTargets.length).toBeGreaterThanOrEqual(3)
  expect(intakeTouchTargets.filter(({ height }) => height < 44)).toEqual([])

  await page.getByRole('button', { name: '打开已有编号' }).click()
  const compactIdControls = [
    page.getByLabel('已有解析编号'),
    page.getByRole('button', { name: '打开结果' }),
    page.getByRole('button', { name: '收起已有编号输入' }),
  ]
  for (const control of compactIdControls) {
    const box = await control.boundingBox()
    expect(box).not.toBeNull()
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(44)
  }
  const closeIdButtonBox = await page.getByRole('button', { name: '收起已有编号输入' }).boundingBox()
  expect(closeIdButtonBox?.width ?? 0).toBeGreaterThanOrEqual(44)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: '打开已有编号' })).toBeFocused()

  await page.getByLabel('选择简历文件').setInputFiles({
    name: '移动端候选人.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('熟悉 Python 后端开发，参与 FastAPI 与 Neo4j 项目。'),
  })
  for (const controlName of [
    '开始解析',
    '换一个文件',
    '移除已选文件',
    '改为仅解析',
  ]) {
    const control = page.getByRole('button', { name: controlName })
    await expect(control).toBeVisible()
    const box = await control.boundingBox()
    expect(box).not.toBeNull()
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(44)
  }
  await page.getByRole('button', { name: '开始解析' }).click()

  const resultPanel = page.locator('.resume-result-panel')
  await expect(page).toHaveURL(/\/app\/resources\/resumes\/resume_preview_/)
  await expect(resultPanel).toBeFocused()
  await expect(page.getByText('解析完成', { exact: true })).toBeVisible({ timeout: 10_000 })

  const resultBox = await resultPanel.boundingBox()
  expect(resultBox).not.toBeNull()
  expect(resultBox?.y ?? 844).toBeLessThan(844)
  await expectNoHorizontalOverflow(page)

  const actions = page.locator('.resume-object-header__actions')
  const primaryAction = page.getByRole('button', { name: '发起人岗匹配' })
  const refreshAction = page.getByRole('button', { name: '刷新状态' })
  const moreAction = page.getByRole('button', { name: '更多操作' })
  const actionsBox = await actions.boundingBox()
  const primaryActionBox = await primaryAction.boundingBox()
  const refreshActionBox = await refreshAction.boundingBox()
  const moreActionBox = await moreAction.boundingBox()
  expect(actionsBox).not.toBeNull()
  expect(primaryActionBox).not.toBeNull()
  expect(refreshActionBox).not.toBeNull()
  expect(moreActionBox).not.toBeNull()
  expect(Math.abs((primaryActionBox?.x ?? 0) - (actionsBox?.x ?? 0)))
    .toBeLessThanOrEqual(1)
  expect(Math.abs((primaryActionBox?.width ?? 0) - (actionsBox?.width ?? 0)))
    .toBeLessThanOrEqual(1)
  expect(Math.abs((refreshActionBox?.y ?? 0) - (moreActionBox?.y ?? 0)))
    .toBeLessThanOrEqual(1)

  const mobileSkillGrid = await page.locator('.resume-skill-row > summary').first()
    .evaluate((element) => getComputedStyle(element).gridTemplateAreas)
  expect(mobileSkillGrid).toContain('name confidence chev')
  expect(mobileSkillGrid).toContain('category status chev')

  const firstRecordField = page.locator('.resume-record dl > div').first()
  const recordFieldStyle = await firstRecordField.evaluate((element) => {
    const style = getComputedStyle(element)
    return { display: style.display, columns: style.gridTemplateColumns }
  })
  expect(recordFieldStyle.display).toBe('grid')
  expect(recordFieldStyle.columns.trim().split(/\s+/)).toHaveLength(1)

  const touchTargets = await page.locator(
    '.resume-object-header__actions .rw-button, .resume-object-header__actions .rw-icon-button, .resume-id-copy .rw-button, .resume-side-upload .rw-button, .resume-side .resume-review-summary .rw-button, .resume-side .resume-open-form-disclosure > summary, .resume-skill-filters button, .resume-skill-row > summary',
  ).evaluateAll((elements) => elements.filter((element) => element.getClientRects().length > 0).map((element) => ({
    label: element.textContent?.trim() ?? element.getAttribute('aria-label') ?? '',
    height: element.getBoundingClientRect().height,
  })))
  expect(touchTargets.length).toBeGreaterThanOrEqual(8)
  expect(touchTargets.filter(({ height }) => height < 44)).toEqual([])

  await moreAction.click()
  const mobileDeleteItem = page.getByRole('menuitem', { name: '删除简历' })
  await expect(mobileDeleteItem).toBeVisible()
  const mobileDeleteItemBox = await mobileDeleteItem.boundingBox()
  expect(mobileDeleteItemBox).not.toBeNull()
  expect(mobileDeleteItemBox?.height ?? 0).toBeGreaterThanOrEqual(44)
  await expectNoHorizontalOverflow(page)
  await page.keyboard.press('Escape')
  await expect(moreAction).toBeFocused()

  if (process.env.ARTIFEX_CAPTURE_RESUME_QA === '1') {
    await page.screenshot({
      path: testInfo.outputPath('resume-mobile.png'),
    })
  }
})
