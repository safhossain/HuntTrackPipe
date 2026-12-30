import { rm, writeFile } from 'node:fs/promises'
import { LOCK_FILE } from './env'
import type { Page } from '@playwright/test'
import { expect, newIds, postingText, test } from './fixtures'

/** The page's clock stands still at noon today, so "today" can't change mid-test. Returns today as YYYY-MM-DD. */
async function freezeToday(page: Page) {
  const noon = new Date()
  noon.setHours(12, 0, 0, 0)
  await page.clock.setFixedTime(noon)
  return [noon.getFullYear(), noon.getMonth() + 1, noon.getDate()].map((n) => String(n).padStart(2, '0')).join('-')
}

test('new application: extract, review, create, and see it on the dashboard', async ({ page }) => {
  const { organization, requisitionId } = newIds()
  await page.goto('/new')
  await page.getByPlaceholder('Paste the full posting here').fill(postingText(organization, requisitionId))
  await page.getByRole('button', { name: 'Run extraction' }).click()
  await expect(page.getByLabel(/^organization/i)).toHaveValue(organization)
  await expect(page.getByLabel(/^requisition id/i)).toHaveValue(requisitionId)
  // Extracted and manual fields share the Session page's cards (Reapplied Date comes later).
  await expect(page.locator('[data-field-card] h3')).toHaveText(['Position', 'Application Details', 'Role details', 'Location', 'Compensation', 'Contact'])
  await expect(page.locator('[data-field-card="Application Details"]').getByLabel(/^applied date/i)).toHaveValue('')
  await expect(page.getByLabel(/^reapplied date/i)).toHaveCount(0)
  // The structured pay columns are read from the extracted Compensation text.
  await expect(page.getByLabel(/^comp min/i)).toHaveValue('90000')
  await expect(page.getByLabel(/^comp source/i)).toHaveValue('Posted')
  // One band: stored, but its card waits for "Add pay bands".
  await expect(page.getByLabel('Band 1 max')).toHaveCount(0)
  await page.getByRole('button', { name: 'Add pay bands' }).click()
  await expect(page.getByLabel('Band 1 max')).toHaveValue('110000')
  await expect(page.getByRole('button', { name: 'Add pay bands' })).toHaveCount(0)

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
  const filterBtn = page.getByRole('search', { name: 'Filter applications' }).getByRole('button')
  await expect(filterBtn).toBeVisible()
  await expect(filterBtn).toBeDisabled()
  await expect(filterBtn).toHaveAccessibleName('No active filters')

  await page.getByLabel(/^organization/i).fill('fabrikam')
  await expect(page).toHaveURL(/org=fabrikam/)
  await expect(page.getByRole('row')).toHaveCount(2) // header + Fabrikam
  await expect(filterBtn).toBeEnabled()
  await expect(filterBtn).toHaveAccessibleName('Clear filters')

  const positionInput = page.getByRole('searchbox', { name: 'Position' })
  await positionInput.fill('analyst')
  await expect(page).toHaveURL(/position=analyst/)
  await expect(page.getByRole('row')).toHaveCount(2)

  await page.getByRole('link', { name: /FB-202_Fabrikam/ }).click()
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(page.getByLabel(/^organization/i)).toHaveValue('fabrikam')
  await expect(positionInput).toHaveValue('analyst')
  await expect(page.getByRole('row')).toHaveCount(2)

  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(page.getByLabel(/^organization/i)).toHaveValue('')
  await expect(positionInput).toHaveValue('')
  await expect(page).not.toHaveURL(/org=|position=/)
  await expect(filterBtn).toBeVisible()
  await expect(filterBtn).toBeDisabled()
  await expect(filterBtn).toHaveAccessibleName('No active filters')
})

test('application fields are grouped into cards under one floating Save', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  const card = (title: string) => page.locator(`[data-field-card="${title}"]`)
  await expect(page.locator('[data-field-card] h3')).toHaveText(['Position', 'Application Details', 'Role details', 'Location', 'Compensation', 'Contact'])
  await expect(card('Position').getByLabel(/^employment type/i)).toBeVisible()
  await expect(card('Location').getByLabel(/^location raw/i)).toBeVisible()
  await expect(card('Compensation').getByRole('button', { name: 'Visual' })).toBeVisible()
  await expect(card('Role details').getByLabel(/^subrole categories/i)).toBeVisible()
  await expect(card('Application Details').getByLabel(/^reapplied date/i)).toBeVisible()
  await expect(card('Contact').getByLabel(/^recruiter contact/i)).toBeVisible()
  await expect(card('Application Details').getByLabel(/^posted date/i)).toBeEditable()

  // The one Save stays on screen while the cards scroll by.
  await card('Contact').getByLabel(/^recruiter name/i).fill('Robin Example')
  await card('Contact').scrollIntoViewIfNeeded()
  await expect(card('Position')).not.toBeInViewport()
  await expect(page.getByRole('button', { name: 'Save (1)' })).toBeInViewport()
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()
})

test('an edited field is written to the tracker', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  // With nothing edited, Save is greyed out and its tooltip says why.
  const nothingToSave = 'Nothing to save: no changes since the last save'
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toHaveAttribute('title', nothingToSave)
  await page.getByLabel(/^position level/i).fill('Intermediate')
  await expect(page.getByRole('button', { name: 'Save (1)' })).not.toHaveAttribute('title')
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toHaveAttribute('title', nothingToSave)
  await page.reload()
  await expect(page.getByLabel(/^position level/i)).toHaveValue('Intermediate')
})

test('fields are filled in when the column list arrives after the application', async ({ page, newApplication }) => {
  const application = await newApplication()
  let release = () => {}
  const held = new Promise<void>((ok) => (release = ok))
  await page.route('**/api/meta', async (route) => {
    await held
    await route.continue()
  })
  await page.goto(application.url)
  await expect(page.getByRole('heading', { name: 'Tracker row' })).toBeVisible() // the application is here, its columns are not
  release()
  await expect(page.getByLabel(/^organization/i)).toHaveValue(application.organization)
  await expect(page.getByLabel(/^application status/i)).toHaveValue('Not Applied')
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeDisabled()
})

test('pay bands: read from the text, apply one, warn on mismatches, save only on Save', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  await page.getByRole('button', { name: 'Edit', exact: true }).click() // the choice is kept across reloads
  const compMin = page.getByLabel(/^comp min/i)
  const compMax = page.getByLabel(/^comp max/i)
  const addBands = page.getByRole('button', { name: 'Add pay bands' })
  await expect(page.getByLabel('Band 1 min')).toHaveCount(0) // one band: card hidden
  await addBands.click()
  await expect(page.getByLabel('Band 1 min')).toHaveValue('90000') // saved at creation
  await expect(compMin).not.toHaveAttribute('aria-invalid', 'true')

  async function readTwoBands() {
    if (await addBands.isVisible()) await addBands.click()
    await page.getByLabel(/^compensation/i).fill('$97,600 - $139,000 USD (US); $125,320 - $142,783 CAD (Toronto)')
    await page.getByRole('button', { name: 'Read from Compensation' }).click()
    await expect(page.getByLabel('Band 2 label')).toHaveValue('Toronto')
  }
  await readTwoBands()
  // 90000 is no longer any band's minimum.
  await expect(compMin).toHaveAttribute('aria-invalid', 'true')
  await page.getByRole('button', { name: 'Apply band 2' }).click()
  await expect(compMin).toHaveValue('125320')
  await expect(compMax).toHaveValue('142783')
  await expect(page.getByLabel(/^comp currency/i)).toHaveValue('CAD')
  await expect(compMin).not.toHaveAttribute('aria-invalid', 'true')

  // Min and max are checked separately, against the bands on screen (saved or not).
  await compMax.fill('150000')
  await expect(compMax).toHaveAttribute('aria-invalid', 'true')
  await expect(compMin).not.toHaveAttribute('aria-invalid', 'true')
  await page.getByLabel('Band 2 max').fill('150,000')
  await expect(compMax).not.toHaveAttribute('aria-invalid', 'true')

  // Nothing above was saved: leaving the page drops it.
  await page.reload()
  await expect(page.getByLabel('Band 2 label')).toHaveCount(0)
  await expect(compMin).toHaveValue('90000')

  await readTwoBands()
  await page.getByRole('button', { name: 'Apply band 2' }).click()
  await page.getByRole('button', { name: /^Save \(\d+\)/ }).click()
  await expect(page.getByText(/and the pay bands/)).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Band 2 min')).toHaveValue('125320') // several bands: shown without asking
  await expect(compMin).toHaveValue('125320')
  await expect(page.getByLabel(/^comp period/i)).toHaveValue('Year')
})

test('compensation visual mode: saved pay on a number line, ends saved per application', async ({ page, newApplication }) => {
  const application = await newApplication() // CAD 90,000-110,000 a year, one band with the same figures
  await page.goto(application.url)
  const comp = page.locator('[data-field-card="Compensation"]')
  const labels = comp.locator('[data-pay-value]')
  const bandMarks = comp.locator('[data-pay-mark="band"]')
  // Visual is the default: green range, and the band that is the same range is not drawn again.
  await expect(comp.getByRole('button', { name: 'Visual' })).toHaveAttribute('aria-pressed', 'true')
  await expect(comp.getByLabel(/^comp min/i)).toHaveCount(0)
  await expect(labels).toHaveText(['$90k', '$110k'])
  await expect(comp.locator('[data-pay-name="green"]')).toBeVisible()
  await expect(comp.locator('[data-pay-mark="comp"]')).toHaveCount(2)
  await expect(bandMarks).toHaveCount(0)

  // Double-click an end to change it; it is saved at once, for this application.
  await expect(comp.getByRole('button', { name: /^Line start: \$30k \(automatic\)/ })).toBeVisible()
  await comp.getByRole('button', { name: /^Line end: \$200k \(automatic\)/ }).dblclick()
  await expect(comp.getByLabel(/^new end/i)).toBeFocused()
  await comp.getByLabel(/^new end/i).fill('150000')
  await comp.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(comp.getByText('$150k', { exact: true })).toBeVisible()
  await page.reload()
  await expect(comp.getByRole('button', { name: /^Line end: \$150k\./ })).toBeVisible()

  // Edits show on the line only once saved; the band no longer matching becomes yellow.
  await comp.getByRole('button', { name: 'Edit', exact: true }).click()
  await comp.getByLabel(/^comp min/i).fill('70000')
  await comp.getByRole('button', { name: 'Visual' }).click()
  await expect(comp.getByText('Showing saved pay')).toBeVisible()
  await expect(labels).toHaveText(['$90k', '$110k'])
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(labels).toHaveText(['$70k', '$110k'])
  await expect(comp.getByText('Showing saved pay')).toHaveCount(0)
  await expect(bandMarks).toHaveCount(1)
  // Hovering a band shows its callout alone; the green goes grey until the pointer leaves.
  await bandMarks.first().hover()
  await expect(comp.locator('[data-pay-value="amber"]')).toHaveText(['$90k', '$110k'])
  await expect(comp.locator('[data-pay-name="amber"]')).toBeVisible()
  await expect(comp.locator('[data-pay-value="green"]')).toHaveCount(0)
  await expect(comp.locator('[data-pay-mark="comp"]').first()).toHaveClass(/bg-slate-300/)
  await page.mouse.move(0, 0)
  await expect(labels).toHaveText(['$70k', '$110k'])
  // Hovering the green greys out the bands and keeps the green callout.
  const bandLine = bandMarks.first().locator('div').first()
  await expect(bandLine).toHaveClass(/bg-amber-400/)
  await comp.locator('[data-pay-mark="comp-area"]').hover()
  await expect(bandLine).toHaveClass(/bg-slate-300/)
  await expect(labels).toHaveText(['$70k', '$110k'])
  await page.mouse.move(0, 0)
  await expect(bandLine).toHaveClass(/bg-amber-400/)
})

test('compensation visual mode converts other currencies and says so', async ({ page, newApplication }) => {
  const application = await newApplication() // CAD 90,000-110,000 a year
  // A second band in USD (sandbox rates per 1 EUR: CAD 1.5, USD 1.08).
  const saved = await page.request.put(`/api/sessions/${encodeURIComponent(application.folder)}/row`, {
    data: { values: {}, pay_bands: [
      { label: 'Toronto', min: 90000, max: 110000, currency: 'CAD', period: 'Year' },
      { label: 'US', min: 100000, max: 120000, currency: 'USD', period: 'Year' },
    ] },
  })
  expect(saved.ok(), await saved.text()).toBeTruthy()
  await page.goto(application.url)
  const comp = page.locator('[data-field-card="Compensation"]')
  const currency = comp.getByLabel('Currency on the line')
  await expect(currency).toHaveValue('CAD')
  await expect(comp.locator('[data-pay-value="green"]')).toHaveText(['$90k', '$110k'])
  await expect(comp.locator('[data-pay-name="green"]')).toHaveText('Toronto')

  await comp.locator('[data-pay-mark="band"]').hover()
  await expect(comp.locator('[data-pay-value="amber"]')).toHaveText(['≈ $138.9k', '≈ $166.7k'])
  await expect(comp.locator('[data-pay-name="amber"]')).toHaveText('US · converted from USD')
  await expect(comp.locator('[data-pay-note="converted"]')).toContainText('Converted to CAD')
  await page.mouse.move(0, 0)

  // In USD the Comp_ figures are the converted ones; the choice is kept across reloads.
  await currency.selectOption('USD')
  await expect(comp.locator('[data-pay-value="green"]')).toHaveText(['≈ $64.8k', '≈ $79.2k'])
  await expect(comp.locator('[data-pay-name="green"]')).toHaveText('Toronto · converted from CAD')
  await page.reload()
  await expect(currency).toHaveValue('USD')
  await expect(comp.locator('[data-pay-mark="band"]')).toHaveCount(1)
  await expect(comp.locator('[data-pay-note="off"]')).toHaveCount(0)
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
  await expect(page.getByRole('button', { name: 'Apply', exact: true })).toBeDisabled()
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

test('calendar: pick a day, Today and Clear; Escape and outside clicks change nothing', async ({ page, newApplication }) => {
  await page.clock.setFixedTime(new Date(2026, 5, 17, 12)) // 17 June 2026: nothing here is saved
  const application = await newApplication()
  await page.goto(application.url)
  const field = page.getByLabel(/^applied date/i)
  const button = page.getByRole('button', { name: 'Open calendar for Applied Date' })
  const calendar = page.getByRole('dialog', { name: 'Calendar for Applied Date' })

  // Empty field: opens on the current month, on today.
  await button.click()
  await expect(calendar.getByText('June 2026')).toBeVisible()
  await expect(calendar.locator('[aria-current="date"]')).toHaveAccessibleName('Wednesday, June 17, 2026')
  await calendar.getByRole('button', { name: 'Today' }).click()
  await expect(field).toHaveValue('2026-06-17')
  await expect(calendar).toBeHidden()
  await expect(button).toBeFocused()

  // Opens on the chosen day's month.
  await field.fill('2026-03-31')
  await button.click()
  await expect(calendar.getByText('March 2026')).toBeVisible()
  await expect(calendar.getByRole('button', { name: 'Tuesday, March 31, 2026' })).toHaveAttribute('aria-pressed', 'true')
  await calendar.getByRole('button', { name: 'Previous month' }).click()
  await expect(calendar.getByText('February 2026')).toBeVisible()
  await calendar.getByRole('button', { name: 'Thursday, February 5, 2026' }).click()
  await expect(field).toHaveValue('2026-02-05')

  // Keyboard: a browser shortcut for its own popup opens this one; arrows move, Enter picks.
  await field.focus()
  await page.keyboard.press('Alt+ArrowDown')
  await expect(calendar.getByRole('button', { name: 'Thursday, February 5, 2026' })).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('Enter')
  await expect(field).toHaveValue('2026-02-13')

  await button.click()
  await page.keyboard.press('Escape')
  await expect(calendar).toBeHidden()
  await expect(button).toBeFocused()
  await button.click()
  await page.getByRole('heading', { name: 'Application Details' }).click()
  await expect(calendar).toBeHidden()
  await expect(field).toHaveValue('2026-02-13')

  await button.click()
  await calendar.getByRole('button', { name: 'Clear' }).click()
  await expect(field).toHaveValue('')
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeDisabled() // back to the saved blank
})

test('the re-apply calendar offers no day before the Applied Date', async ({ page, newApplication }) => {
  await page.clock.setFixedTime(new Date(2026, 5, 17, 12))
  const application = await newApplication()
  await page.goto(application.url)
  await page.getByLabel(/^applied date/i).fill('2026-06-20') // after "today"
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await page.getByRole('button', { name: 'Re-applied…' }).click()
  await page.getByRole('button', { name: 'Open calendar for the re-apply date' }).click()
  const calendar = page.getByRole('dialog', { name: 'Calendar for the re-apply date' })
  await expect(calendar.getByRole('button', { name: 'Friday, June 19, 2026' })).toBeDisabled()
  await expect(calendar.getByRole('button', { name: 'Today' })).toBeDisabled()
  await calendar.getByRole('button', { name: 'Previous month' }).click({ force: true })
  await expect(calendar.getByText('June 2026')).toBeVisible()
  await calendar.getByRole('button', { name: 'Saturday, June 20, 2026' }).click()
  await expect(page.locator('#reapply-date')).toHaveValue('2026-06-20')
})

test('Applied Now fills the date and status, and only Save writes them', async ({ page, newApplication }) => {
  const today = await freezeToday(page)
  const application = await newApplication()
  await page.goto(application.url)
  const appliedNow = page.locator('[data-field-card="Application Details"]').getByRole('button', { name: 'Applied Now' })
  const applied = page.getByLabel(/^applied date/i)
  const status = page.getByLabel(/^application status/i)
  await expect(appliedNow).toHaveAttribute('title', /Not saved until you press Save/)
  await appliedNow.click()
  await expect(applied).toHaveValue(today)
  await expect(status).toHaveValue('Applied')
  await expect(page.getByLabel(/^outcome/i)).toHaveValue('Pending')
  await expect(page.getByRole('button', { name: 'Save (2)' })).toBeEnabled()

  await page.reload()
  await expect(applied).toHaveValue('')
  await expect(status).toHaveValue('Not Applied')

  await appliedNow.click()
  await page.getByRole('button', { name: 'Save (2)' }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()
  await page.reload()
  await expect(applied).toHaveValue(today)
  await expect(status).toHaveValue('Applied')
})

test('new application: Applied Now and Posted Date are saved by Create', async ({ page }) => {
  const today = await freezeToday(page)
  const { organization, requisitionId } = newIds()
  await page.goto('/new')
  await page.getByPlaceholder('Paste the full posting here').fill(postingText(organization, requisitionId))
  await page.getByRole('button', { name: 'Run extraction' }).click()
  await page.getByLabel(/^posted date/i).fill('2026-01-12')
  await page.getByRole('button', { name: 'Applied Now' }).click()
  await expect(page.getByLabel(/^applied date/i)).toHaveValue(today)
  await expect(page.getByLabel(/^application status/i)).toHaveValue('Applied')
  await expect(page).toHaveURL(/\/new$/) // filled in, not created
  await page.getByRole('button', { name: 'Create application' }).click()
  await expect(page).toHaveURL(new RegExp(`/sessions/${requisitionId}_`))
  await expect(page.getByLabel(/^posted date/i)).toHaveValue('2026-01-12')
  await expect(page.getByLabel(/^applied date/i)).toHaveValue(today)
  await expect(page.getByLabel(/^application status/i)).toHaveValue('Applied')
})

test('Posted Date is saved, and can be cleared again', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  const posted = page.getByLabel(/^posted date/i)
  await expect(posted).toHaveValue('')
  await posted.fill('2026-01-12')
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()
  await page.reload()
  await expect(posted).toHaveValue('2026-01-12')

  await page.getByRole('button', { name: 'Open calendar for Posted Date' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Clear' }).click()
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page.getByText(/Saved \d+ cell/)).toBeVisible()
  await page.reload()
  await expect(posted).toHaveValue('')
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

test('Outcome and submission-count cards fill the metrics row at every window width', async ({ page }) => {
  await page.goto('/')
  const card = (title: string) => page.locator('.card').filter({ has: page.getByRole('heading', { name: title }) })
  const outcome = card('Outcome')
  const count = card('Application submission count by')
  const width = async (locator: typeof outcome) => Math.round((await locator.boundingBox())!.width)
  for (const window of [1440, 900, 500]) {
    await page.setViewportSize({ width: window, height: 900 })
    const grid = await width(count.locator('..'))
    expect(await width(outcome), `Outcome at ${window}px`).toBe(grid)
    expect(await width(count), `submission count at ${window}px`).toBe(grid)
  }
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

test('re-extract offers changed pay bands as a row to apply', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  await page.getByRole('button', { name: 'Edit', exact: true }).click()
  await page.getByRole('button', { name: 'Add pay bands' }).click()
  await page.getByLabel('Band 1 min').fill('95000')
  await page.getByRole('button', { name: 'Save (1)' }).click()
  await expect(page.getByText('Saved the pay bands')).toBeVisible()

  await page.getByRole('button', { name: 'Re-extract', exact: true }).click()
  const bandsRow = page.locator('tbody tr', { hasText: 'Pay bands' })
  await expect(bandsRow).toContainText('95,000–110,000 CAD/Year')
  await expect(bandsRow).toContainText('90,000–110,000 CAD/Year')
  await expect(bandsRow.getByRole('checkbox')).toBeChecked()
  await page.getByRole('button', { name: /^Apply \(\d+\)$/ }).click()
  await expect(page.getByText(/and the pay bands/)).toBeVisible()
  await page.getByRole('button', { name: 'Add pay bands' }).click()
  await expect(page.getByLabel('Band 1 min')).toHaveValue('90000')
})

test('dashboard metrics layout rows and bottom-left scroll-to-metrics button', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')

  // Bottom-left scroll-to-metrics button is pinned near the bottom-left and scrolls to Metrics.
  const scrollBtn = page.getByRole('button', { name: 'Scroll to metrics' })
  await expect(scrollBtn).toBeVisible()
  const btnBox = (await scrollBtn.boundingBox())!
  expect(btnBox.x).toBeLessThan(60)
  expect(btnBox.y).toBeGreaterThan(800)
  await scrollBtn.click()
  await expect(page.getByRole('heading', { name: 'Metrics' })).toBeInViewport()

  const topsOf = (row: ReturnType<typeof page.locator>) =>
    row.evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top)))

  // Row 1: full-width Outcome Sankey card.
  const row1 = page.locator('[data-metrics-row="1"] > .card')
  await expect(row1).toHaveCount(1)
  await expect(row1.nth(0)).toContainText('Outcome')
  await expect(row1.nth(0).locator('svg[aria-label="Application outcome funnel"]')).toBeVisible()
  expect(await row1.nth(0).locator('[data-sankey-node]').count()).toBeGreaterThanOrEqual(2)

  // Row 2: Work mode, Location country, Location city (3 cards on the same row).
  const row2 = page.locator('[data-metrics-row="2"] > .card')
  await expect(row2).toHaveCount(3)
  await expect(row2.nth(0)).toContainText('Work mode')
  await expect(row2.nth(1)).toContainText('Location country')
  await expect(row2.nth(2)).toContainText('Location city')
  const r2ys = await topsOf(row2)
  expect(Math.max(...r2ys) - Math.min(...r2ys)).toBeLessThanOrEqual(2)

  // Row 3: combined Role/Subrole card, Employment type/Position level card, Applied through card.
  const row3 = page.locator('[data-metrics-row="3"] > .card')
  await expect(row3).toHaveCount(3)
  await expect(row3.nth(0)).toContainText('Role category')
  await expect(row3.nth(0)).toContainText('Subrole categories')
  await expect(row3.nth(1)).toContainText('Employment type')
  await expect(row3.nth(1)).toContainText('Position level')
  await expect(row3.nth(2)).toContainText('Applied through')
  const r3ys = await topsOf(row3)
  expect(Math.max(...r3ys) - Math.min(...r3ys)).toBeLessThanOrEqual(2)

  // Row 4: Total applications (left) + Status (right) on the same row at wide viewport.
  const row4 = page.locator('[data-metrics-row="4"] > .card')
  await expect(row4).toHaveCount(2)
  await expect(row4.nth(0)).toContainText('Total applications')
  await expect(row4.nth(1)).toContainText('Status')
  const r4ys = await topsOf(row4)
  expect(Math.max(...r4ys) - Math.min(...r4ys)).toBeLessThanOrEqual(2)
  const totalBox = (await row4.nth(0).boundingBox())!
  const statusBox = (await row4.nth(1).boundingBox())!
  expect(statusBox.x).toBeGreaterThan(totalBox.x)

  // Narrow viewport wraps cards cleanly instead of squeezing them unreadably.
  await page.setViewportSize({ width: 500, height: 900 })
  const narrowYs = await topsOf(row2)
  expect(narrowYs[1]).toBeGreaterThan(narrowYs[0]!)
  const narrowR4Ys = await topsOf(row4)
  expect(narrowR4Ys[1]).toBeGreaterThan(narrowR4Ys[0]!)
})

test('stage history saves on a session and flows into the dashboard Outcome funnel', async ({ page, newApplication }) => {
  const application = await newApplication()
  await page.goto(application.url)
  const card = page.locator('[data-stage-history]')
  await expect(card).toBeVisible()
  await card.getByRole('button', { name: '+ Add stage' }).click()
  await card.getByLabel('Stage 1', { exact: true }).selectOption('Video Upload Request')
  await card.getByRole('button', { name: '+ Add stage' }).click()
  await card.getByLabel('Stage 2', { exact: true }).selectOption('Technical Interview')
  // Default-on Option A checkbox syncs Application_Status to the latest stage; uncheck first to test warning + one-click sync.
  const syncCheckbox = card.getByLabel(/Also update Application_Status to Technical Interview/)
  await expect(syncCheckbox).toBeChecked()
  await syncCheckbox.uncheck()
  await card.getByRole('button', { name: 'Save stages' }).click()
  await expect(page.getByText('Saved stage history')).toBeVisible()
  await expect(card.locator('[data-stage-warnings]')).toBeVisible()

  // One-click sync button resolves the mismatch and updates Application_Status.
  await card.getByRole('button', { name: 'Set Application Status to "Technical Interview"' }).click()
  await expect(page.getByLabel(/^application status/i)).toHaveValue('Technical Interview')
  await expect(card.locator('[data-stage-warnings]')).toHaveCount(0)

  await page.reload()
  await expect(card.getByLabel('Stage 1', { exact: true })).toHaveValue('Video Upload Request')
  await expect(card.getByLabel('Stage 2', { exact: true })).toHaveValue('Technical Interview')
  await expect(page.getByLabel(/^application status/i)).toHaveValue('Technical Interview')

  await page.getByRole('link', { name: 'Dashboard' }).click()
  const funnel = page.locator('svg[aria-label="Application outcome funnel"]')
  await expect(funnel.locator('[data-sankey-id="traction"]')).toBeVisible()
  await expect(funnel.locator('[data-sankey-id="async_screen"]')).toBeVisible()
  await expect(funnel.locator('[data-sankey-id="technical"]')).toBeVisible()
})

test('manual no-posting referral creation shows Referred badge and respects time-metrics exclusion', async ({ page }) => {
  const { organization } = newIds()
  await page.goto('/new')
  await page.getByRole('button', { name: 'Manual entry (no posting)' }).click()
  await page.getByLabel(/^organization/i).fill(organization)
  await page.getByLabel(/^position title/i).fill('QA and Automation Engineer')
  await page.getByLabel(/^referred/i).selectOption('Yes')
  await page.getByLabel(/^referrer name/i).fill('Alex Referrer')
  await page.getByLabel(/Exclude from time-period analytics/i).check()
  await page.getByRole('button', { name: 'Create application' }).click()
  await expect(page).toHaveURL(new RegExp(`/sessions/null_${organization.replace(/\s+/g, '-')}_`))
  await expect(page.getByLabel(/Exclude from time-period analytics/i)).toBeChecked()

  await page.getByRole('link', { name: 'Dashboard' }).click()
  const row = page.getByRole('row', { name: new RegExp(organization) })
  await expect(row).toBeVisible()
  await expect(row.getByText('Referred', { exact: true })).toBeVisible()
  await expect(page.getByText(/\d+ historical excluded/).first()).toBeVisible()
})

test('new application: Jev auto-fills Applied_Through from a primary ATS posting URL', async ({ page }) => {
  const { organization, requisitionId } = newIds()
  await page.goto('/new')
  await page.getByPlaceholder('Paste the full posting here').fill(postingText(organization, requisitionId))
  await page.getByLabel('Posting URL (optional)').fill('https://omers.wd3.myworkdayjobs.com/en-US/Careers/job/JR-8654')
  await page.getByRole('button', { name: 'Run extraction' }).click()
  await expect(page.getByLabel(/^applied through/i)).toHaveValue('Workday')
  await expect(page.locator('[data-field-card="Application Details"]').getByText('(Jev)')).toBeVisible()
})
