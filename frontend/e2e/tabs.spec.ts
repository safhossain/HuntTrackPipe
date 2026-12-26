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
  await page.getByRole('button', { name: 'notes' }).click()
  const saved = page.waitForResponse((r) => r.url().endsWith('/notes'))
  await page.locator('textarea').fill('Call back on Friday')
  await saved
  await page.reload()
  await page.getByRole('button', { name: 'notes' }).click()
  await expect(page.locator('textarea')).toHaveValue('Call back on Friday')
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
