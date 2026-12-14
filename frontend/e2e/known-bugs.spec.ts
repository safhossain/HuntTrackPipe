// Bugs that are known and not fixed yet. Each test states the correct behaviour
// and is marked as expected to fail; once a bug is fixed Playwright reports the
// test as unexpectedly passing, so move it to the other specs then.
// HTP_E2E_SHOW_BUGS=1 runs them as ordinary tests, to see each failure.
import { expect, test } from './fixtures'

const expectedToFail = !process.env.HTP_E2E_SHOW_BUGS

test('re-extract does not pre-select changes that would blank a cell', async ({ page, newApplication }) => {
  test.fail(expectedToFail, 'fields the run did not return are proposed as blank and ticked')
  const application = await newApplication()
  await page.goto(application.url)
  await page.getByRole('checkbox', { name: 'Claude' }).uncheck()
  const done = page.waitForResponse((r) => r.url().endsWith('/reextract'))
  await page.getByRole('button', { name: 'Re-extract' }).click()
  await done
  await expect(page.getByRole('button', { name: 'Re-extract' })).toBeEnabled()
  await expect(page.locator('tbody input[type=checkbox]:checked')).toHaveCount(0, { timeout: 2000 })
})

test('notes typed while a question is being answered are kept', async ({ page, newApplication }) => {
  test.fail(expectedToFail, 'the answer request saves its older copy of session.json')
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
  await expect(page.locator('textarea')).toHaveValue('Typed during the model call', { timeout: 2000 })
})

test('two office files uploaded together both get a preview', async ({ page, newApplication }) => {
  test.fail(expectedToFail, 'concurrent LibreOffice runs share one profile and one of them fails')
  const application = await newApplication()
  await page.goto(`${application.url}?tab=files`)
  const statuses: number[] = []
  page.on('response', (r) => {
    if (r.url().includes('/files/thumb/')) statuses.push(r.status())
  })
  const files = ['resume.txt', 'cover-letter.txt'].map((name) => ({ name, mimeType: 'text/plain', buffer: Buffer.from(name) }))
  await page.locator('input[type=file]').setInputFiles(files)
  await expect.poll(() => statuses.length, { timeout: 60_000 }).toBe(2)
  expect(statuses).toEqual([200, 200])
})
