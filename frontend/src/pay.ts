// Pay bands: every band a posting lists, saved per application (session.pay_bands). The Comp_
// columns hold the one that applies. Everything here works on the form's current values; nothing
// is saved until the user saves the application.
import { api, type PayBand, type Row, type RowValue } from './api/client'

/** A typed amount as a number: 85000, "85,000", "$85k", "21.50". null when blank, NaN when not a number.
 * Mirrors parse_amount in backend/compensation.py, which decides on save. */
export function amount(v: unknown): number | null {
  if (v === null || v === undefined || (typeof v === 'string' && v.trim() === '')) return null
  if (typeof v === 'number') return v
  const m = String(v).trim().replace(/^(CAD|USD|EUR|GBP|CA|US)?\s*[$€£]?\s*/i, '')
    .match(/^(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*([kK])?$/)
  if (!m) return NaN
  const n = Number(m[1].replace(/,/g, '') + (m[2] ?? ''))
  return m[3] ? n * 1000 : n
}

const same = (a: number | null, b: number | null) => a !== null && b !== null && Math.abs(a - b) < 0.005

/** Warning for Comp_Min / Comp_Max when its value matches no band's minimum / maximum (each
 * checked on its own, so a span across bands, e.g. grade 15 min to grade 16 max, is fine). */
export function bandWarning(column: string, value: RowValue, bands: PayBand[]): string | undefined {
  const side = column === 'Comp_Min' ? 'min' : column === 'Comp_Max' ? 'max' : null
  const n = amount(value)
  if (!side || n === null) return undefined
  if (Number.isNaN(n)) return 'Not a number: type digits only, e.g. 85000.'
  const figures = bands.map((b) => amount(b[side] ?? (side === 'max' ? b.min : b.max)))
  if (!figures.some((f) => f !== null && !Number.isNaN(f))) return undefined
  if (figures.some((f) => same(f, n))) return undefined
  return `Matches no pay band's ${side === 'min' ? 'minimum' : 'maximum'}.`
}

/** The pay bands card shows by itself only for several bands; with one or none it waits
 * for "Add pay bands". The bands are stored the same either way. */
export const showsBandsByDefault = (bands: PayBand[]) => bands.length > 1

/** The mismatch warning, pointing at "Add pay bands" while the card is hidden. */
export const visibleBandWarning = (column: string, value: RowValue, bands: PayBand[], cardShown: boolean) => {
  const w = bandWarning(column, value, bands)
  return w && !cardShown && !w.startsWith('Not a number') ? `${w} Press Add pay bands on Compensation to see it.` : w
}

/** Apply: put a band's figures (and its currency / period, when it has them) into the form. */
export function applyBand(band: PayBand, set: (column: string, value: RowValue) => void) {
  const lo = amount(band.min ?? band.max)
  const hi = amount(band.max ?? band.min)
  set('Comp_Min', lo !== null && !Number.isNaN(lo) ? lo : (band.min as RowValue))
  set('Comp_Max', hi !== null && !Number.isNaN(hi) ? hi : (band.max as RowValue))
  if (band.currency) set('Comp_Currency', band.currency)
  if (band.period) set('Comp_Period', band.period)
}

/** "Read from Compensation": the bands in the form's Compensation text (backend parser). */
export async function readBands(row: Row): Promise<{ bands: PayBand[]; notes: string[] }> {
  const r = await api.parseCompensation(row.Compensation ?? null, row.Location_Country ?? null)
  return { bands: r.bands, notes: r.notes }
}

export const emptyBand = (): PayBand => ({ label: null, min: null, max: null, currency: null, period: null })

/** Comparable form, so retyping a saved value is not an edit. */
export const bandsKey = (bands: PayBand[]) =>
  JSON.stringify(bands.map((b) => [b.label || null, amount(b.min), amount(b.max), b.currency || null, b.period || null]))

const fmt = (v: unknown) => {
  const n = amount(v)
  return n === null ? '?' : Number.isNaN(n) ? String(v) : n.toLocaleString('en-US')
}

/** One line for the re-extract table: "Toronto 125,320–142,783 CAD/Year; …". */
export const bandsSummary = (bands: PayBand[]) =>
  bands.map((b) => `${b.label ? b.label + ' ' : ''}${fmt(b.min)}–${fmt(b.max)}${b.currency ? ' ' + b.currency : ''}${b.period ? '/' + b.period : ''}`).join('; ') || null
