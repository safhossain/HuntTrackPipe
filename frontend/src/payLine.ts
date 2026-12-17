// The Compensation card's number line (visual mode): what to draw from the saved pay.
// Plain numbers in, plain numbers out (no imports), so tests/payLine.test.mjs can run it in Node.
// Everything is placed in yearly amounts: hourly pay is multiplied by HOURS_PER_YEAR.
// Everything is drawn in one currency, the one picked on the card: other currencies are converted
// with the exchange rates from /api/fx/rates (backend/fx.py), or left off the line without a rate.

export const HOURS_PER_YEAR = 2080
export const DEFAULT_MIN = 30_000
export const DEFAULT_MAX = 200_000
const STEP = 10_000

export interface Pay {
  min: number | null
  max: number | null
  currency: string | null
  period: string | null
  label?: string | null
}

/** One stretch on the line: a range, or a single figure when lo === hi. */
export interface Mark {
  lo: number // yearly
  hi: number // yearly
  single: boolean
  hourly: boolean
  /** The figures as stated (hourly stays hourly), for labels. */
  statedLo: number
  statedHi: number
  currency: string | null
  label: string | null
  /** Converted from this currency (figures above are already in ``currency``). */
  from?: string
  /** The pay gives no currency: drawn as stated. */
  unstated?: boolean
}

/** Yellow bands sit in lanes: 1st below the main line, 2nd above, 3rd below the 1st, ... */
export interface Lane {
  side: 'below' | 'above'
  depth: number // 1 = next to the main line
}

const usable = (n: number | null): n is number => n !== null && Number.isFinite(n) && n >= 0
const same = (a: number, b: number) => Math.abs(a - b) < 0.005

export function mark(p: Pay): Mark | null {
  const lo = usable(p.min) ? p.min : usable(p.max) ? p.max : null
  const hi = usable(p.max) ? p.max : lo
  if (lo === null || hi === null) return null
  const [a, b] = lo <= hi ? [lo, hi] : [hi, lo]
  const hourly = p.period === 'Hour'
  const k = hourly ? HOURS_PER_YEAR : 1
  return { lo: a * k, hi: b * k, single: same(a, b), hourly, statedLo: a, statedHi: b, currency: p.currency, label: p.label ?? null }
}

/** The green mark (Comp_ columns) and the yellow ones: every band except one that is exactly the
 * green range, so the same stretch is never drawn twice (the green takes that band's name). A band
 * in another period or currency than the Comp_ columns is never "the same". Every mark has a name:
 * its band's label, else "Band 2" (its place in the list), "Salary" or "Selected range". */
export function marks(comp: Pay, bands: Pay[]): { green: Mark | null; yellow: Mark[] } {
  const green = mark(comp)
  let skipped = false
  const yellow: Mark[] = []
  bands.forEach((b, i) => {
    const m = mark({ ...b, currency: b.currency ?? comp.currency, period: b.period ?? comp.period })
    if (!m) return
    const isGreen = green && !skipped && same(m.lo, green.lo) && same(m.hi, green.hi)
      && m.hourly === green.hourly && (m.currency ?? null) === (green.currency ?? null)
    if (isGreen) {
      skipped = true
      green.label = b.label || null
    } else yellow.push({ ...m, label: b.label || `Band ${i + 1}` })
  })
  if (green && !green.label) green.label = green.single ? 'Salary' : 'Selected range'
  return { green, yellow }
}

/** Exchange rates: units per 1 of the rates' base currency (the base included, as 1). */
export type Rates = Record<string, number>

/** The mark in currency ``to``: as is when already there or when it states no currency; converted
 * when both rates are known; null when it can't be placed (no rate, or no rates at all). */
export function inCurrency(m: Mark, to: string, rates: Rates | null): Mark | null {
  const code = (m.currency ?? '').trim().toUpperCase()
  if (!code) return { ...m, unstated: true }
  if (code === to) return { ...m, currency: to }
  const from = rates?.[code]
  const into = rates?.[to]
  if (!from || !into) return null
  const k = into / from
  return { ...m, lo: m.lo * k, hi: m.hi * k, statedLo: m.statedLo * k, statedHi: m.statedHi * k, currency: to, from: code }
}

/** What the line draws in currency ``to``, and the marks it can't place (``off``, as stated). */
export function onLine(comp: Pay, bands: Pay[], to: string, rates: Rates | null): { green: Mark | null; yellow: Mark[]; off: Mark[] } {
  const all = marks(comp, bands)
  const off: Mark[] = []
  const place = (m: Mark) => {
    const placed = inCurrency(m, to, rates)
    if (!placed) off.push(m)
    return placed
  }
  const green = all.green && place(all.green)
  const yellow = all.yellow.map(place).filter((m): m is Mark => m !== null)
  return { green, yellow, off }
}

export const lane = (i: number): Lane => ({ side: i % 2 === 0 ? 'below' : 'above', depth: Math.floor(i / 2) + 1 })

const up = (n: number) => Math.ceil(n / STEP) * STEP
const down = (n: number) => Math.floor(n / STEP) * STEP

/** The line's ends: the saved ones (else DEFAULT_MIN and DEFAULT_MAX), stretched so every mark fits.
 * Pay past an end moves that end 5% beyond the figure, rounded out to 10,000 (never below 0). */
export function lineRange(all: Mark[], saved: { min: number | null; max: number | null }): { min: number; max: number } {
  const hi = Math.max(0, ...all.map((m) => m.hi))
  const lo = Math.min(Infinity, ...all.map((m) => m.lo))
  let max = saved.max ?? DEFAULT_MAX
  if (hi > max) max = up(hi * 1.05)
  let min = Math.max(0, saved.min ?? DEFAULT_MIN)
  if (lo < min) min = Math.max(0, down(lo * 0.95))
  if (min >= max) min = 0
  return { min, max }
}

/** Position on the line, 0-100. */
export const pct = (v: number, r: { min: number; max: number }) =>
  Math.min(100, Math.max(0, ((v - r.min) / (r.max - r.min)) * 100))

const SYMBOLS: Record<string, string> = { CAD: '$', USD: '$', EUR: '€', GBP: '£' }

/** "$90k", "€72.5k", "CHF 90k"; hourly: "$45/h", "$45.50/h". No currency reads as dollars. */
export function money(n: number, currency: string | null, hourly = false): string {
  const code = (currency ?? '').toUpperCase()
  const sym = code ? SYMBOLS[code] ?? `${code} ` : '$'
  if (hourly) return `${sym}${Number.isInteger(n) ? n : n.toFixed(2)}/h`
  const short = n >= 1000 ? `${Number((n / 1000).toFixed(1))}k` : String(Math.round(n))
  return `${sym}${short}`
}

/** Hourly marks also give the yearly figure they are drawn at; converted ones start with ≈. */
export const markText = (m: Mark, v: 'lo' | 'hi') => {
  const stated = v === 'lo' ? m.statedLo : m.statedHi
  const text = m.hourly ? `${money(stated, m.currency, true)} (≈ ${money(stated * HOURS_PER_YEAR, m.currency)}/yr)` : money(stated, m.currency)
  return m.from ? `≈ ${text}` : text
}

/** The name box: the mark's name, and whether its figures were converted. */
export const nameText = (m: Mark) =>
  `${m.label ?? ''}${m.from ? ` · converted from ${m.from}` : m.unstated ? ' · currency not stated' : ''}`

export const rangeText = (m: Mark) => (m.single ? markText(m, 'lo') : `${markText(m, 'lo')} – ${markText(m, 'hi')}`)

// ---- callout: the boxes above a mark (px) ----
//   [ name ]            name box
//      ┆                stub, a bit taller than a box
//  [min]┄┄┄┄┄┄[max]     value boxes, joined at their middles
//    ┆          ┆       drops to the circles
//    ●━━━━━━━━━━●
export const BOX_H = 20
const STUB = 26
const MIN_GAP = 24 // closer value boxes merge into one "$90k – $95k"
/** Height the callout needs above the top yellow lane. */
export const CALLOUT_H = BOX_H + STUB + BOX_H + 12

export interface Box { x: number; top: number; w: number; text: string } // x = center
export type Segment = [x1: number, y1: number, x2: number, y2: number]
export interface Callout { values: Box[]; name: Box; lines: Segment[] }

/** Lay out a mark's callout. ``xOf`` places a yearly amount in px; ``circleY`` is the mark's
 * lane; ``measure`` gives a box's width for its text. Boxes stay inside 0..width. */
export function callout(m: Mark, xOf: (v: number) => number, circleY: number, width: number, measure: (text: string) => number): Callout {
  const nameTop = 0
  const valueTop = BOX_H + STUB
  const valueMid = valueTop + BOX_H / 2
  const valueBottom = valueTop + BOX_H
  const inside = (x: number, w: number) => Math.min(width - w / 2, Math.max(w / 2, x))
  const box = (x: number, top: number, text: string): Box => {
    const w = measure(text)
    return { x: inside(x, w), top, w, text }
  }
  const lines: Segment[] = []
  let values: Box[]
  let stubX: number
  let stubFrom: number
  const lo = box(xOf(m.lo), valueTop, markText(m, 'lo'))
  const hi = box(xOf(m.hi), valueTop, markText(m, 'hi'))
  if (m.single) {
    values = [lo]
    lines.push([lo.x, valueBottom, xOf(m.lo), circleY])
    ;[stubX, stubFrom] = [lo.x, valueTop]
  } else if (lo.x + lo.w / 2 + MIN_GAP > hi.x - hi.w / 2) {
    const one = box((xOf(m.lo) + xOf(m.hi)) / 2, valueTop, `${lo.text} – ${hi.text}`)
    values = [one]
    lines.push([one.x, valueBottom, xOf(m.lo), circleY], [one.x, valueBottom, xOf(m.hi), circleY])
    ;[stubX, stubFrom] = [one.x, valueTop]
  } else {
    values = [lo, hi]
    lines.push([lo.x, valueBottom, xOf(m.lo), circleY], [hi.x, valueBottom, xOf(m.hi), circleY])
    lines.push([lo.x + lo.w / 2, valueMid, hi.x - hi.w / 2, valueMid])
    ;[stubX, stubFrom] = [(lo.x + lo.w / 2 + hi.x - hi.w / 2) / 2, valueMid]
  }
  const name = box(stubX, nameTop, nameText(m))
  lines.push([stubX, stubFrom, stubX, nameTop + BOX_H])
  return { values, name, lines }
}
