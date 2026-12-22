import { expect, test as base, type APIRequestContext, type Locator, type Page } from '@playwright/test'

export interface Application {
  folder: string
  organization: string
  requisitionId: string
  url: string
}

let serial = 0
function unique() {
  serial += 1
  return `${Date.now().toString(36)}-${serial}`
}

/** A posting the fake providers can read (see scripts/dev/fake_providers.py). */
export function postingText(organization: string, requisitionId: string, extra = '') {
  return [
    `Platform Developer - ${organization}`,
    `Req ID: ${requisitionId}`,
    'Location: Toronto, Canada',
    `${organization} is hiring a Platform Developer (hybrid, full-time). You will build Python services.`,
    'Salary: CAD 90,000-110,000 per year',
    'Apply by 2027-03-31',
    'Contact: Sam Example, sam@example.test',
    extra,
  ].join('\n')
}

export function newIds() {
  const id = unique()
  return { organization: `Testco ${id}`, requisitionId: `E2E-${id}` }
}

async function createApplication(request: APIRequestContext, extra = ''): Promise<Application> {
  const { organization, requisitionId } = newIds()
  const text = postingText(organization, requisitionId, extra)
  const extraction = await request.post('/api/extract', { data: { posting_text: text } })
  expect(extraction.ok(), await extraction.text()).toBeTruthy()
  const created = await request.post('/api/sessions', {
    data: { posting_text: text, extraction: await extraction.json() },
  })
  expect(created.ok(), await created.text()).toBeTruthy()
  const folder: string = (await created.json()).session.folder
  return { folder, organization, requisitionId, url: `/sessions/${encodeURIComponent(folder)}` }
}

/**
 * fill() on a number field appends in Firefox instead of replacing: type with real keys there.
 * Patched for every locator, so tests can use fill() everywhere.
 */
function fillNumberFieldsWithKeys(page: Page) {
  const proto = Object.getPrototypeOf(page.locator('body')) as Locator & { fillsNumbersWithKeys?: true }
  if (proto.fillsNumbersWithKeys) return
  proto.fillsNumbersWithKeys = true
  const fill = proto.fill
  proto.fill = async function (this: Locator, value, options) {
    const isNumber = await this.evaluate((el) => el instanceof HTMLInputElement && el.type === 'number', undefined, options)
    if (!isNumber) return fill.call(this, value, options)
    await this.press('ControlOrMeta+a', options)
    if (value) await this.pressSequentially(value, options)
    else await this.press('Delete', options)
  }
}

export const test = base.extend<{
  /** Make a fresh application through the API, so tests don't depend on each other. */
  newApplication: (extraPostingLine?: string) => Promise<Application>
  /** Server errors the test expects; anything else fails it. */
  expectedServerErrors: number[]
  noPageErrors: void
}>({
  newApplication: async ({ request }, use) => {
    await use((extra) => createApplication(request, extra))
  },
  expectedServerErrors: async ({}, use) => {
    await use([])
  },
  noPageErrors: [
    async ({ page, expectedServerErrors }, use) => {
      fillNumberFieldsWithKeys(page)
      const problems: string[] = []
      page.on('pageerror', (e) => problems.push(`page error: ${e.message}`))
      page.on('console', (m) => {
        // Failed requests are judged by status below; the app also expects 409 / 423.
        if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) problems.push(`console: ${m.text()}`)
      })
      page.on('response', (r) => {
        if (r.status() >= 500 && !expectedServerErrors.includes(r.status())) problems.push(`${r.status()} ${r.url()}`)
      })
      await use()
      expect(problems).toEqual([])
    },
    { auto: true },
  ],
})

export { expect }
