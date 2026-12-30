import { expect, test } from './fixtures'

const textFile = (name: string) => ({ name, mimeType: 'text/plain', buffer: Buffer.from(`Sandbox ${name}`) })

test('files: upload, make a final and combine into one PDF', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=files`)
  await page.locator('input[type=file]').setInputFiles([textFile('resume.txt'), textFile('cover-letter.txt')])
  await expect(page.getByText('0_resume.txt', { exact: true })).toBeVisible()
  await expect(page.getByText('1_cover-letter.txt', { exact: true })).toBeVisible()

  const revealed = page.waitForResponse((r) => r.url().includes('/files/reveal/0_resume.txt'))
  await page.getByRole('button', { name: 'Open 0_resume.txt in folder' }).click()
  expect((await revealed).ok()).toBe(true)

  await page.getByRole('button', { name: 'Make finals (2)' }).click()
  const resumeFinal = `Sandbox-Candidate_Resume_${application.requisitionId}.txt`
  await expect(page.getByRole('link', { name: resumeFinal })).toBeVisible()

  await page.getByRole('button', { name: 'Combine → PDF' }).click()
  await expect(page.getByRole('link', { name: `Sandbox-Candidate_${application.requisitionId}.pdf` })).toBeVisible({
    timeout: 60_000, // LibreOffice's first run creates its profile
  })
  await expect(page.getByText(/2 pages · 2 inputs/)).toBeVisible()
})

test('files: deleting an input goes to the Recycle Bin and keeps its final', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=files`)
  await page.locator('input[type=file]').setInputFiles([textFile('resume.txt')])
  await page.getByRole('button', { name: 'Make finals (1)' }).click()
  const resumeFinal = `Sandbox-Candidate_Resume_${application.requisitionId}.txt`
  await expect(page.getByRole('link', { name: resumeFinal })).toBeVisible()

  let asked = ''
  page.once('dialog', (dialog) => {
    asked = dialog.message()
    void dialog.accept()
  })
  await page.getByTitle('Delete input').click()
  await expect(page.getByText('0_resume.txt', { exact: true })).toHaveCount(0)
  expect(asked).toBe('Move 0_resume.txt to the Recycle Bin?')
  await expect(page.getByRole('link', { name: resumeFinal })).toBeVisible()
})

test('questions: add, answer, and find it on the Questions page', async ({ page, newApplication }) => {
  const application = await newApplication()
  const question = `Why ${application.organization}?`
  await page.goto(`${application.url}?tab=questions`)
  await page.getByPlaceholder('Paste the question from the application form').fill(question)
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await page.getByRole('button', { name: 'Answer pending (1)' }).click()
  await expect(page.locator('textarea').last()).toHaveValue(/sandbox answer/)

  await page.getByRole('link', { name: 'Questions', exact: true }).click()
  await page.getByLabel('Search').fill(application.organization)
  await expect(page.getByRole('article')).toHaveCount(1)
  await expect(page.getByRole('article')).toContainText('answered')
})

test('notes are saved', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  const notesTab = page.getByRole('button', { name: 'notes' })
  await expect(notesTab).not.toHaveClass(/text-emerald-600/)
  await notesTab.click()
  await expect(page).toHaveURL(/\?tab=notes$/)
  const saved = page.waitForResponse((r) => r.url().endsWith('/notes'))
  await page.locator('textarea').fill('Call back on Friday')
  await expect(notesTab).toHaveClass(/text-emerald-600/)
  await saved
  await expect(page.getByRole('status', { name: 'Saving notes' })).toBeVisible()
  await expect(page.getByRole('status', { name: 'Saving notes' })).toHaveCount(0, { timeout: 2500 })
  await page.reload()
  // Stays on the notes tab after reload without re-clicking it, and keeps the green title.
  await expect(page.locator('textarea')).toHaveValue('Call back on Friday')
  await expect(notesTab).toHaveClass(/text-emerald-600/)
  // Switching away to overview keeps the Notes tab title persistently green.
  await page.getByRole('button', { name: 'overview' }).click()
  await expect(notesTab).toHaveClass(/text-emerald-600/)
})

test('notes typed while a question is being answered are kept', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=questions`)
  await page.getByPlaceholder('Paste the question from the application form').fill('Why us? [[slow:4]]')
  await page.getByRole('button', { name: 'Add', exact: true }).click()

  const answered = page.waitForResponse((r) => r.url().endsWith('/qa/answer'))
  await page.getByRole('button', { name: 'Answer pending (1)' }).click()
  await page.getByRole('button', { name: 'notes' }).click()
  const saved = page.waitForResponse((r) => r.url().endsWith('/notes'))
  await page.locator('textarea').fill('Typed during the model call')
  await saved
  await answered

  await page.reload()
  await page.getByRole('button', { name: 'notes' }).click()
  await expect(page.locator('textarea')).toHaveValue('Typed during the model call')
})

test('two office files uploaded together both get a preview', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=files`)
  const statuses: number[] = []
  page.on('response', (r) => {
    if (r.url().includes('/files/thumb/')) statuses.push(r.status())
  })
  await page.locator('input[type=file]').setInputFiles([textFile('resume.txt'), textFile('cover-letter.txt')])
  await expect.poll(() => statuses.length, { timeout: 60_000 }).toBe(2)
  expect(statuses).toEqual([200, 200])
})

test('the converter turns a text file into a downloaded PDF', async ({ page }) => {
  await page.goto('/convert')
  await page.locator('input[type=file]').setInputFiles(textFile('letter.txt'))
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Convert & download' }).click()
  expect((await download).suggestedFilename()).toBe('letter.pdf')
})

test('settings shows the sandbox configuration', async ({ page }) => {
  await page.goto('/settings')
  await expect(page.getByText('ANTHROPIC_API_KEY set')).toBeVisible()
  await expect(page.getByLabel('Candidate name (file names)')).toHaveValue('Sandbox Candidate')
})

test('settings saves your location for picking pay bands', async ({ page }) => {
  await page.goto('/settings')
  const location = page.getByLabel('Your location (picks the pay band)')
  await location.fill('Toronto, ON, Canada')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeDisabled()
  await page.reload()
  await expect(location).toHaveValue('Toronto, ON, Canada')
})

test('files: remove all inputs keeps finals, remove all files clears everything', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=files`)
  const removeAllInputs = page.getByRole('button', { name: 'Remove all inputs' })
  const removeAllFiles = page.getByRole('button', { name: 'Remove all files' })
  await expect(removeAllInputs).toBeDisabled()
  await expect(removeAllFiles).toBeDisabled()

  await page.locator('input[type=file]').setInputFiles([textFile('resume.txt'), textFile('cover-letter.txt')])
  await expect(page.getByText('0_resume.txt', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Make finals (2)' }).click()
  const resumeFinal = `Sandbox-Candidate_Resume_${application.requisitionId}.txt`
  await expect(page.getByRole('link', { name: resumeFinal })).toBeVisible()

  page.once('dialog', (dialog) => void dialog.accept())
  await removeAllInputs.click()
  await expect(page.getByText('0_resume.txt', { exact: true })).toHaveCount(0)
  await expect(page.getByText('1_cover-letter.txt', { exact: true })).toHaveCount(0)
  await expect(removeAllInputs).toBeDisabled()
  // Final files remain intact and Remove all files stays enabled.
  await expect(page.getByRole('link', { name: resumeFinal })).toBeVisible()
  await expect(removeAllFiles).toBeEnabled()

  page.once('dialog', (dialog) => void dialog.accept())
  await removeAllFiles.click()
  await expect(page.getByRole('link', { name: resumeFinal })).toHaveCount(0)
  await expect(removeAllFiles).toBeDisabled()
})

test('questions: sanitize and save to Q&A Bank, then manage on Questions page', async ({ page, newApplication }) => {
  const application = await newApplication()
  const qText = `What AI tools do you use at ${application.organization}?`
  await page.goto(`${application.url}?tab=questions`)
  await page.getByPlaceholder('Paste the question from the application form').fill(qText)
  await page.getByRole('button', { name: 'Add', exact: true }).click()

  const answerBox = page.getByPlaceholder('No answer yet. Click Answer, or type your own.')
  await answerBox.fill('I use Cursor daily. Contact me at me@example.com.')
  await page.getByRole('button', { name: 'Save answer' }).click()

  await page.getByRole('button', { name: 'Add to Bank…' }).click()
  await expect(page.getByText('Add to Q&A Bank (Sanitize & Review)')).toBeVisible()
  const sanitized = page.getByLabel('Sanitized answer (edit any [PLACEHOLDERS] before saving)')
  await expect(sanitized).toHaveValue(/\[EMAIL\]/)
  await page.getByLabel('Pin as verified voice anchor').check()
  await page.getByRole('button', { name: 'Save to Q&A Bank' }).click()
  await expect(page.getByText('In Bank', { exact: true })).toBeVisible()

  await page.getByRole('link', { name: 'Questions', exact: true }).click()
  await page.getByRole('button', { name: /Q&A Bank/ }).click()
  await expect(page.getByText(qText)).toBeVisible()
  await expect(page.locator('article').filter({ hasText: qText }).getByText('Voice anchor', { exact: true })).toBeVisible()
})

test('questions: salary helper uses posted band first, then independent research and saves estimate', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=questions`)
  await page.getByPlaceholder('Paste the question from the application form').fill('What are your salary expectations?')
  await page.getByRole('button', { name: 'Add', exact: true }).click()

  await page.getByRole('button', { name: 'Salary range…' }).click()
  await expect(page.getByText('Posted pay band (0 API calls)')).toBeVisible()

  await page.getByRole('button', { name: 'Research market range independently' }).click()
  await expect(page.getByText('Market research (web search)')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Levels.fyi Sandbox' })).toBeVisible()

  await page.getByRole('button', { name: 'Use in draft' }).click()
  await expect(page.locator('textarea').last()).toHaveValue(/95,000/)
  await page.getByRole('button', { name: 'Save as Estimated compensation' }).click()
  await expect(page.getByText('Saved Estimated compensation to tracker and pay bands.')).toBeVisible()
})

test('files tab badge counts inputs, finals, and combined PDF; Open folder works on session and dashboard', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=files`)
  await expect(page.getByRole('button', { name: 'files (0)' })).toBeVisible()

  await page.locator('input[type=file]').setInputFiles([textFile('resume.txt')])
  await expect(page.getByRole('button', { name: 'files (1)' })).toBeVisible()

  await page.getByRole('button', { name: 'Make finals (1)' }).click()
  await expect(page.getByRole('button', { name: 'files (2)' })).toBeVisible()

  await page.getByRole('button', { name: 'Combine → PDF' }).click()
  await expect(page.getByRole('button', { name: 'files (3)' })).toBeVisible({ timeout: 60_000 })

  // Deleting the input leaves the final + combined PDF: badge must show 2, including after reload.
  page.once('dialog', (dialog) => void dialog.accept())
  await page.getByTitle('Delete input').click()
  await expect(page.getByRole('button', { name: 'files (2)' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: 'files (2)' })).toBeVisible()

  // Open folder button beside Copy path in Session header.
  const openedSession = page.waitForResponse((r) => r.url().endsWith(`/sessions/${encodeURIComponent(application.folder)}/open-folder`))
  await page.getByRole('button', { name: 'Open folder' }).click()
  expect((await openedSession).ok()).toBe(true)

  // Dashboard Folder column has a folder icon right beside the folder link.
  await page.getByRole('link', { name: 'Dashboard' }).click()
  const row = page.getByRole('row', { name: new RegExp(application.organization) })
  const openedDash = page.waitForResponse((r) => r.url().endsWith(`/sessions/${encodeURIComponent(application.folder)}/open-folder`))
  await row.getByRole('button', { name: 'Open application folder in File Explorer' }).click()
  expect((await openedDash).ok()).toBe(true)

  // All Dashboard folder-icon buttons align vertically along the same right edge.
  const folderBtns = page.getByRole('button', { name: 'Open application folder in File Explorer' })
  const btnCount = await folderBtns.count()
  expect(btnCount).toBeGreaterThanOrEqual(2)
  const rights = await folderBtns.evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().right)))
  expect(new Set(rights).size).toBe(1)
})

test('files: input text is selectable (drag via handle only) and final hints live in InfoTips', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(`${application.url}?tab=files`)
  await page.locator('input[type=file]').setInputFiles([textFile('resume.txt')])

  const fileLabel = page.getByText('0_resume.txt', { exact: true })
  await expect(fileLabel).toBeVisible()

  // The row <li> is not draggable (so text can be selected); the ⋮⋮ handle is draggable.
  const rowLi = page.locator('li', { hasText: '0_resume.txt' }).first()
  await expect(rowLi).not.toHaveAttribute('draggable', 'true')
  await expect(rowLi.getByTitle('Drag to reorder')).toHaveAttribute('draggable', 'true')

  // Drag-selecting the input filename actually selects text instead of dragging the row.
  const box = await fileLabel.boundingBox()
  expect(box).not.toBeNull()
  await page.mouse.move(box!.x + 2, box!.y + box!.height / 2)
  await page.mouse.down()
  await page.mouse.move(box!.x + 80, box!.y + box!.height / 2, { steps: 5 })
  await page.mouse.up()
  const selected = await page.evaluate(() => window.getSelection()?.toString() ?? '')
  expect(selected.length).toBeGreaterThan(0)

  // "final → ..." is not inline in the subtitle; it's in the Make final button's InfoTip.
  const expectedFinal = `Sandbox-Candidate_Resume_${application.requisitionId}.txt`
  await expect(rowLi.getByText(`final → ${expectedFinal}`)).toHaveCount(0)
  const makeFinalBtn = rowLi.getByRole('button', { name: /Make final/ })
  await expect(makeFinalBtn).not.toHaveAttribute('title', /.+/)
  const infoIcon = makeFinalBtn.locator(`[aria-label="final → ${expectedFinal}"]`)
  await expect(infoIcon).toBeVisible()

  // Hovering the Make final text shows the delayed "Copy to ..." tooltip; moving to the InfoTip
  // hides "Copy to ..." and shows only "final → ...".
  await makeFinalBtn.getByText('Make final', { exact: true }).hover()
  await expect(page.getByRole('tooltip', { name: `Copy to ${expectedFinal}` })).toBeVisible({ timeout: 2000 })
  await infoIcon.hover()
  await expect(page.getByRole('tooltip', { name: `final → ${expectedFinal}` })).toBeVisible()
  await expect(page.getByRole('tooltip', { name: `Copy to ${expectedFinal}` })).toHaveCount(0)

  // Final files and Combined PDF titles use InfoTip icons instead of inline filename patterns.
  await expect(page.locator(`[aria-label="Sandbox-Candidate_{DocType}_${application.requisitionId}"]`)).toBeVisible()
  await expect(page.locator(`[aria-label="Sandbox-Candidate_${application.requisitionId}.pdf"]`)).toBeVisible()
})

test('error toast supports copy button and stays open while text is selected', async ({ page }) => {
  await page.goto('/new')
  // Trigger a client-side error toast (no 5xx response) by submitting an empty manual entry.
  await page.getByRole('button', { name: 'Manual entry (no posting)' }).click()
  await page.getByRole('button', { name: 'Create application' }).click()

  const toast = page.locator('[role="status"]').filter({ hasText: /Enter at least an Organization or Position Title/i }).first()
  await expect(toast).toBeVisible()
  const copyBtn = toast.getByRole('button', { name: 'Copy error message' })
  await expect(copyBtn).toBeVisible()
  await copyBtn.click()
  // Clicking Copy does not dismiss the toast immediately.
  await expect(toast).toBeVisible()

  // Drag-selecting text inside the toast must NOT dismiss it on mouse-up.
  const textSpan = toast.locator('span').first()
  const box = await textSpan.boundingBox()
  expect(box).not.toBeNull()
  await page.mouse.move(box!.x + 4, box!.y + 8)
  await page.mouse.down()
  await page.mouse.move(box!.x + Math.min(120, box!.width - 4), box!.y + 8, { steps: 5 })
  await page.mouse.up()
  await expect(toast).toBeVisible()
  const selected = await page.evaluate(() => window.getSelection()?.toString() ?? '')
  expect(selected.length).toBeGreaterThan(0)
})

test('settings saves per-task routing and PII redaction toggles', async ({ page }) => {
  await page.goto('/settings')
  const qaProvider = page.getByLabel('Application Q&A provider')
  const githubToggle = page.getByLabel('GitHub URLs')
  const nextProvider = (await qaProvider.inputValue()) === 'ollama' ? 'openai' : 'ollama'
  const nextGithub = !(await githubToggle.isChecked())
  await qaProvider.selectOption(nextProvider)
  await githubToggle.setChecked(nextGithub)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeDisabled()
  await page.reload()
  await expect(qaProvider).toHaveValue(nextProvider)
  if (nextGithub) await expect(githubToggle).toBeChecked()
  else await expect(githubToggle).not.toBeChecked()
})
