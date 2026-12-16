import { rm, writeFile } from 'node:fs/promises'
import { LOCK_FILE } from './env'
import { expect, newIds, postingText, test } from './fixtures'

test('new application: extract, review, create, and see it on the dashboard', async ({ page }) => {
  const { organization, requisitionId } = newIds()
  await page.goto('/new')
  await page.getByPlaceholder('Paste the full posting here').fill(postingText(organization, requisitionId))
  await page.getByRole('button', { name: 'Run extraction' }).click()
  await expect(page.getByLabel(/^organization/i)).toHaveValue(organization)
  await expect(page.getByLabel(/^requisition id/i)).toHaveValue(requisitionId)
  // The structured pay columns are read from the extracted Compensation text.
  await expect(page.getByLabel(/^comp min/i)).toHaveValue('90000')
  await expect(page.getByLabel(/^comp source/i)).toHaveValue('Posted')

  await page.getByRole('button', { name: 'Create application' }).click()
  await expect(page).toHaveURL(new RegExp(`/sessions/${requisitionId}_`))
  await expect(page.getByLabel(/^location city/i)).toHaveValue('Toronto')

  await page.getByRole('link', { name: 'Dashboard' }).click()
  await expect(page.getByRole('row', { name: new RegExp(organization) })).toBeVisible()
})

test('a repeated posting is flagged and needs confirmation', async ({ page, newApplication }) => {
  const first = await newApplication()
  await page.goto('/new')
  await page.getByPlaceholder('Paste the full posting here').fill(postingText(first.organization, first.requisitionId))
  await page.getByRole('button', { name: 'Run extraction' }).click()
  await expect(page.getByText('Possible duplicate')).toBeVisible()

  let asked = ''
  page.once('dialog', (dialog) => {
    asked = dialog.message()
    void dialog.dismiss()
  })
  await page.getByRole('button', { name: 'Create application' }).click()
  expect(asked).toContain(first.folder)
  await expect(page).toHaveURL(/\/new$/)
})

test('dashboard filters stay in the URL and survive Back', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel(/^organization/i).fill('fabrikam')
  await expect(page).toHaveURL(/org=fabrikam/)
  await expect(page.getByRole('row')).toHaveCount(2) // header + Fabrikam
  await page.getByRole('link', { name: /FB-202_Fabrikam/ }).click()
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(page.getByLabel(/^organization/i)).toHaveValue('fabrikam')
  await expect(page.getByRole('row')).toHaveCount(2)
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(page.getByLabel(/^organization/i)).toHaveValue('')
  await expect(page).not.toHaveURL(/org=/)
  await expect(page.getByRole('button', { name: 'Clear filters' })).toBeHidden()
})

test('an edited field is written to the tracker', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  await page.getByLabel(/^position level/i).fill('Intermediate')
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()
  await page.reload()
  await expect(page.getByLabel(/^position level/i)).toHaveValue('Intermediate')
})

test('pay fields are filled from the Compensation text and saved as numbers', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  await page.getByLabel(/^compensation/i).fill('$20/hour - $25/hour CAD')
  await page.getByRole('button', { name: 'Fill pay fields' }).click()
  await expect(page.getByLabel(/^comp min/i)).toHaveValue('20')
  await expect(page.getByLabel(/^comp max/i)).toHaveValue('25')
  await expect(page.getByLabel(/^comp currency/i)).toHaveValue('CAD')
  await expect(page.getByLabel(/^comp period/i)).toHaveValue('Hour')
  await page.getByLabel(/^comp source/i).selectOption('Estimated')
  await page.getByRole('button', { name: /^Save \(\d+\)/ }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()
  await page.reload()
  await expect(page.getByLabel(/^comp min/i)).toHaveValue('20')
  await expect(page.getByLabel(/^comp period/i)).toHaveValue('Hour')
  await expect(page.getByLabel(/^comp source/i)).toHaveValue('Estimated')
})

test('changing the requisition ID renames the folder after confirmation', async ({ page, newApplication }) => {
  const application = await newApplication()
  const renamed = `${application.requisitionId}-B`
  await page.goto(application.url)
  await page.getByLabel(/^requisition id/i).fill(renamed)
  page.once('dialog', (dialog) => void dialog.accept())
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page).toHaveURL(new RegExp(`/sessions/${renamed}_`))
  await expect(page.getByLabel(/^requisition id/i)).toHaveValue(renamed)
})

test('changing the organization and position title renames the folder after confirmation', async ({ page, newApplication }) => {
  const application = await newApplication()
  const organization = `${application.organization} Labs`
  await page.goto(application.url)
  await page.getByLabel(/^organization/i).fill(organization)
  await page.getByLabel(/^position title/i).fill('Staff Developer')
  let asked = ''
  page.once('dialog', (dialog) => {
    asked = dialog.message()
    void dialog.accept()
  })
  await page.getByRole('button', { name: 'Save (2)' }).click()
  const renamed = `${application.requisitionId}_${organization.replace(/ /g, '-')}_Staff-Developer_`
  await expect(page).toHaveURL(new RegExp(`/sessions/${renamed}`))
  expect(asked).toContain(application.folder)
  await expect(page.getByLabel(/^organization/i)).toHaveValue(organization)
})

test('re-extract ticks real changes but never pre-selects blanking a cell', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  await page.getByLabel(/^position title/i).fill('Renamed Role')
  page.once('dialog', (dialog) => void dialog.accept()) // a new title renames the folder
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()

  const reextract = page.getByRole('button', { name: 'Re-extract', exact: true })
  const row = (column: string) => page.locator('tbody tr', { hasText: column })
  await reextract.click()
  await expect(row('Position_Title').getByRole('checkbox')).toBeChecked()

  // Without the model the run finds almost nothing, so the proposals are blanks.
  await page.getByRole('checkbox', { name: 'Claude' }).uncheck()
  await reextract.click()
  await expect(row('Organization').getByRole('checkbox')).not.toBeChecked()
  await expect(page.locator('tbody input[type=checkbox]:checked')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Apply' })).toBeDisabled()
})

test('re-apply records today and keeps the previous status', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  // New applications have no Applied_Date through this API path.
  await expect(page.getByRole('button', { name: 'Re-applied…' })).toBeDisabled()
  await page.getByLabel(/^applied date/i).fill('2026-01-05')
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await page.getByRole('button', { name: 'Re-applied…' }).click()
  await page.getByRole('button', { name: 'Mark re-applied' }).click()
  await expect(page.getByText(/↻ Re-applied .* before: Not Applied \/ Pending/)).toBeVisible()
  await expect(page.getByLabel(/^application status/i)).toHaveValue('Applied')
})

test('delete removes the application', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  let asked = ''
  page.once('dialog', (dialog) => {
    asked = dialog.message()
    void dialog.accept()
  })
  await page.getByRole('button', { name: 'Delete…' }).click()
  await expect(page.getByText('Application deleted.')).toBeVisible()
  expect(asked).toContain('Recycle Bin')
  await expect(page.getByRole('link', { name: application.folder })).toHaveCount(0)
})

test('writes are disabled while Excel has the tracker open', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  const banner = page.getByText('Tracker workbook is open in Excel.')
  const remove = page.getByRole('button', { name: 'Delete…' })
  await writeFile(LOCK_FILE, '')
  try {
    await expect(banner).toBeVisible()
    await expect(remove).toBeDisabled()
  } finally {
    await rm(LOCK_FILE, { force: true })
  }
  await expect(banner).toBeHidden()
  await expect(remove).toBeEnabled()
})

test('a provider failure is shown to the user', async ({ page, expectedServerErrors }) => {
  expectedServerErrors.push(502)
  const { organization, requisitionId } = newIds()
  await page.goto('/new')
  await page.getByPlaceholder('Paste the full posting here').fill(postingText(organization, requisitionId, '[[fail:llm]]'))
  await page.getByRole('button', { name: 'Run extraction' }).click()
  await expect(page.getByText(/LLM call failed/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Create application' })).toHaveCount(0)
})

test('location cards switch to provinces and metro areas', async ({ page }) => {
  await page.goto('/')
  const countryCard = page.locator('.card').filter({ has: page.getByRole('radiogroup', { name: 'Location by' }) })
  const cityCard = page.locator('.card').filter({ has: page.getByRole('radiogroup', { name: 'City by' }) })
  // Multi-value cells ("Toronto; Montreal", "United States; Canada") count once per value.
  await expect(countryCard.getByText('United States', { exact: true })).toBeVisible()
  await expect(cityCard.getByText('Mississauga', { exact: true })).toBeVisible()

  await countryCard.getByLabel('province').check()
  await expect(countryCard.getByRole('heading', { name: 'Location province / state' })).toBeVisible()
  await expect(countryCard.getByText('QC', { exact: true })).toBeVisible()

  await cityCard.getByLabel('metro').check()
  await expect(cityCard.getByRole('heading', { name: 'Location metro area' })).toBeVisible()
  await expect(cityCard.getByText('Greater Toronto Area', { exact: true })).toBeVisible()
  await expect(cityCard.getByText('Metro Vancouver', { exact: true })).toBeVisible()
  await expect(cityCard.getByText('Mississauga', { exact: true })).toBeHidden()
})
