import assert from 'node:assert/strict'
import test from 'node:test'
import { BOX_H, callout, inCurrency, lane, lineRange, mark, marks, money, nameText, onLine, rangeText } from '../src/payLine.ts'

const pay = (min, max, extra = {}) => ({ min, max, currency: 'CAD', period: 'Year', ...extra })

test('a stated salary is one point; a missing side takes the other', () => {
  assert.deepEqual([mark(pay(90000, null)).lo, mark(pay(90000, null)).single], [90000, true])
  assert.deepEqual([mark(pay(null, 95000)).hi, mark(pay(null, 95000)).single], [95000, true])
  assert.equal(mark(pay(90000, 110000)).single, false)
  assert.equal(mark(pay(null, null)), null)
})

test('the band that is the green range is not drawn again; the others are yellow', () => {
  const bands = [pay(90000, 110000, { label: 'Toronto' }), pay(80000, 100000, { label: 'Halifax' })]
  const one = marks(pay(90000, 110000), bands)
  assert.deepEqual(one.yellow.map((m) => m.label), ['Halifax'])
  assert.equal(one.green.label, 'Toronto') // the green takes the matching band's name
  // Comp_ figures that match no band: every band is yellow, plus the green.
  const none = marks(pay(70000, 75000), bands)
  assert.equal(none.yellow.length, 2)
  assert.equal(none.green.label, 'Selected range')
  assert.equal(marks(pay(90000, null), []).green.label, 'Salary')
  assert.deepEqual(marks(pay(1, 2), [pay(5, 6), pay(7, 8, { label: 'Remote' })]).yellow.map((m) => m.label), ['Band 1', 'Remote'])
  // Matching one side only is not the same stretch.
  assert.equal(marks(pay(90000, 120000), bands).yellow.length, 2)
  // Same figures, but hourly: not the same.
  assert.equal(marks(pay(45, 55), [pay(45, 55, { period: 'Hour' }), pay(45, 55, { period: null })]).yellow.length, 1)
})

test('yellow lanes alternate below and above, moving outward', () => {
  assert.deepEqual([0, 1, 2, 3].map(lane), [
    { side: 'below', depth: 1 },
    { side: 'above', depth: 1 },
    { side: 'below', depth: 2 },
    { side: 'above', depth: 2 },
  ])
})

test('the line runs 30k to 200k, stretches 5% past pay outside it, and keeps saved ends that fit', () => {
  assert.deepEqual(lineRange([mark(pay(90000, 110000))], { min: null, max: null }), { min: 30000, max: 200000 })
  assert.deepEqual(lineRange([mark(pay(150000, 220000))], { min: null, max: null }), { min: 30000, max: 240000 })
  assert.deepEqual(lineRange([mark(pay(25000, 28000))], { min: null, max: null }), { min: 20000, max: 200000 })
  assert.deepEqual(lineRange([], { min: null, max: null }), { min: 30000, max: 200000 })
  assert.deepEqual(lineRange([mark(pay(90000, 110000))], { min: 50000, max: 150000 }), { min: 50000, max: 150000 })
  // Saved ends that cut pay off are moved out again (and never below 0).
  assert.deepEqual(lineRange([mark(pay(40000, 160000))], { min: 50000, max: 150000 }), { min: 30000, max: 170000 })
  // Hourly pay is placed as yearly: 160/h = 332,800/yr.
  assert.equal(lineRange([mark(pay(150, 160, { period: 'Hour' }))], { min: null, max: null }).max, 350000)
})

test('labels: $ for CAD/USD, € and £, the code otherwise; hourly also shows the yearly figure', () => {
  assert.equal(money(90000, 'CAD'), '$90k')
  assert.equal(money(72500, 'EUR'), '€72.5k')
  assert.equal(money(60000, 'GBP'), '£60k')
  assert.equal(money(90000, 'CHF'), 'CHF 90k')
  assert.equal(rangeText(mark(pay(45, 45, { period: 'Hour' }))), '$45/h (≈ $93.6k/yr)')
  assert.equal(money(48.5, 'GBP', true), '£48.50/h')
})

test('callout: value boxes centered over their circles, joined, with the name above the middle', () => {
  const x = (v) => v / 1000 // 1px per 1,000
  const w = () => 40
  const c = callout(mark(pay(100000, 200000, { label: 'Toronto' })), x, 120, 1000, w)
  assert.deepEqual(c.values.map((b) => [b.x, b.text]), [[100, '$100k'], [200, '$200k']])
  assert.deepEqual(c.name, { x: 150, top: 0, w: 40, text: 'Toronto' })
  const mid = c.values[0].top + BOX_H / 2
  assert.deepEqual(c.lines, [
    [100, c.values[0].top + BOX_H, 100, 120], // drops to the circles
    [200, c.values[0].top + BOX_H, 200, 120],
    [120, mid, 180, mid], // right of the min box to left of the max box
    [150, mid, 150, BOX_H], // stub up to the name
  ])
  // Taller than a box: the stub reaches well above the value boxes.
  assert.ok(mid - BOX_H > BOX_H)
})

test('callout: close values share one box; boxes stay inside the line', () => {
  const x = (v) => v / 1000
  const merged = callout(mark(pay(100000, 120000)), x, 120, 1000, () => 40)
  assert.deepEqual(merged.values.map((b) => [b.x, b.text]), [[110, '$100k – $120k']])
  const edge = callout(mark(pay(5000, null)), x, 120, 1000, () => 40)
  assert.equal(edge.values[0].x, 20) // half its width from the left end
  assert.deepEqual(edge.lines[0].slice(2), [5, 120]) // still points at the circle
})

test('currency: other currencies are converted with the rates, and say so', () => {
  const rates = { EUR: 1, CAD: 1.5, USD: 1.2, INR: 90 }
  const usd = inCurrency(mark(pay(100000, 120000, { currency: 'USD', label: 'US' })), 'CAD', rates)
  assert.deepEqual([usd.lo, usd.hi, usd.currency, usd.from], [125000, 150000, 'CAD', 'USD'])
  assert.equal(rangeText(usd), '≈ $125k – ≈ $150k')
  assert.equal(nameText(usd), 'US · converted from USD')
  // Already in the chosen currency: untouched. No currency stated: drawn as stated, and named so.
  assert.equal(inCurrency(mark(pay(90000, null)), 'CAD', rates).from, undefined)
  const unstated = inCurrency(mark(pay(90000, null, { currency: null, label: 'Salary' })), 'CAD', rates)
  assert.deepEqual([unstated.lo, nameText(unstated)], [90000, 'Salary · currency not stated'])
  // Hourly converts the hourly figure, then places it as yearly.
  const hourly = inCurrency(mark(pay(40, 40, { currency: 'USD', period: 'Hour' })), 'CAD', rates)
  assert.equal(rangeText(hourly), '≈ $50/h (≈ $104k/yr)')
})

test('currency: pay without a rate is left off the line, not drawn unconverted', () => {
  const comp = pay(100000, 120000, { currency: 'USD' })
  const bands = [pay(100000, 120000, { currency: 'USD', label: 'US' }), pay(5000000, 6000000, { currency: 'XYZ', label: 'Moon' })]
  const shown = onLine(comp, bands, 'CAD', { EUR: 1, CAD: 1.5, USD: 1.2 })
  assert.equal(shown.green.from, 'USD')
  assert.deepEqual(shown.off.map((m) => m.label), ['Moon'])
  // No rates at all: only pay already in the chosen currency (or stating none) is drawn.
  const offline = onLine(comp, [pay(80000, 90000, { label: 'Toronto' })], 'CAD', null)
  assert.equal(offline.green, null)
  assert.deepEqual(offline.yellow.map((m) => m.label), ['Toronto'])
  assert.deepEqual(offline.off.map((m) => m.label), ['Selected range'])
})
