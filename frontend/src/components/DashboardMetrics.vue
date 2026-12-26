<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { SessionSummary } from '../api/client'
import { outcomeColorBuckets } from '../applicationColors'
import ScrollHintPane from './ScrollHintPane.vue'

interface WeekTip {
  label: string
  n: number
  avgPerDay: number
  days: number
  x: number
  y: number
}

const props = defineProps<{ sessions: SessionSummary[] }>()

const PALETTE = ['#4f46e5', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#64748b', '#ec4899', '#14b8a6']

const STATUS_COLOR: Record<string, string> = {
  'Not Applied': '#94a3b8',
  Applied: '#3b82f6',
  'AI Interview': '#E8EEF6',
  'Video Upload Request': '#E8EEF6',
  'Recruiter-Screening': '#6366f1',
  'Technical Interview': '#8b5cf6',
  'Final Round': '#d946ef',
}

type CreatedGrain = 'month' | 'week'

interface Bucket {
  key?: string
  label: string
  n: number
  color: string
  /** Week chart only: top line under the bar (`26-Oct`). */
  monthLabel?: string
  /** Week chart only: bottom line under the bar (`(W1)`). */
  weekLabel?: string
  /** Week chart only: applications / days in that week-of-month bucket. */
  avgPerDay?: number
  /** Week chart only: calendar days in the bucket (1–7). */
  days?: number
}
interface Slice extends Bucket { d: string; full: boolean }

/** Local UI preference only; defaults to week. */
const createdGrain = ref<CreatedGrain>('week')
const countryGrain = ref<'country' | 'region'>('country')
const cityGrain = ref<'city' | 'metro'>('city')
const weekTip = ref<WeekTip | null>(null)
watch(createdGrain, () => { weekTip.value = null })

function cell(s: SessionSummary, col: string): string {
  const v = s.row?.[col]
  return v === null || v === undefined || String(v).trim() === '' ? 'Not set' : String(v).trim()
}

/** Split a location cell ("Toronto; Montreal", stored with "; ") for metrics. Lenient about hand-typed
 * separators; keeps "Toronto, ON" intact (no bare commas). */
function splitLocations(raw: string): string[] {
  const text = raw.trim()
  if (!text || text === 'Not set') return ['Not set']
  const parts = text
    .split(/\s*(?:;|\||\/|\s+and\s+|\s+or\s+|\s+&\s+)\s*/i)
    .map((p) => p.trim())
    .filter(Boolean)
  // De-dupe within one cell so "Toronto; Toronto" counts once for that application.
  return [...new Set(parts.length ? parts : [text])]
}

/** Subrole_Categories is stored as "A, B, C". */
function splitCategories(raw: string): string[] {
  const text = raw.trim()
  if (!text || text === 'Not set') return ['Not set']
  const parts = text.split(',').map((p) => p.trim()).filter(Boolean)
  return [...new Set(parts.length ? parts : [text])]
}

function isoCell(s: SessionSummary, col: string): string | null {
  const v = s.row?.[col]
  if (v === null || v === undefined || String(v).trim() === '') return null
  const iso = String(v).slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso : null
}

const appliedIso = (s: SessionSummary) => isoCell(s, 'Applied_Date')
/** A re-apply only counts when the original Applied_Date is set too. */
const reappliedIso = (s: SessionSummary) => (appliedIso(s) ? isoCell(s, 'Reapplied_Date') : null)

const MONTH_ABBR = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const

/** Week-within-month: days 1–7 → W1, 8–14 → W2, … Display lines e.g. `26-Oct` + `(W1)`. */
function monthWeekBucket(isoDate: string): { key: string; label: string; monthLabel: string; weekLabel: string } {
  const [y, m, d] = isoDate.split('-').map(Number)
  const week = Math.ceil(d! / 7)
  const yy = String(y!).slice(-2)
  const mon = MONTH_ABBR[m! - 1]!
  const monthLabel = `${yy}-${mon}`
  const weekLabel = `(W${week})`
  return {
    key: `${y}-${String(m!).padStart(2, '0')}-W${week}`,
    label: `${monthLabel} ${weekLabel}`,
    monthLabel,
    weekLabel,
  }
}

function createdPeriodBucket(
  createdAt: string,
  grain: CreatedGrain,
): { key: string; label: string; monthLabel?: string; weekLabel?: string } {
  const iso = (createdAt || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return { key: 'Unknown', label: 'Unknown' }
  if (grain === 'month') {
    const key = iso.slice(0, 7)
    return { key, label: key }
  }
  return monthWeekBucket(iso)
}

/** Days covered by week-of-month key `YYYY-MM-Wn` (W5 is shorter in short months). */
function weekBucketDays(key: string): number | null {
  const m = /^(\d{4})-(\d{2})-W(\d+)$/.exec(key)
  if (!m) return null
  const y = Number(m[1])
  const month = Number(m[2])
  const week = Number(m[3])
  const dim = new Date(Date.UTC(y, month, 0)).getUTCDate()
  const start = (week - 1) * 7 + 1
  const end = Math.min(week * 7, dim)
  return Math.max(1, end - start + 1)
}

function showWeekTip(ev: FocusEvent | MouseEvent, s: Bucket) {
  if (s.avgPerDay === undefined || s.days === undefined) return
  // Anchor to the colored bar fill (currentTarget), not the full h-36 track.
  const el = ev.currentTarget as HTMLElement
  const rect = el.getBoundingClientRect()
  weekTip.value = {
    label: s.label,
    n: s.n,
    avgPerDay: s.avgPerDay,
    days: s.days,
    x: rect.left + rect.width / 2,
    y: rect.top,
  }
}

function hideWeekTip() {
  weekTip.value = null
}

function tally(pick: (s: SessionSummary) => string, colors?: Record<string, string>): Bucket[] {
  const map = new Map<string, number>()
  for (const s of props.sessions) {
    const key = pick(s)
    map.set(key, (map.get(key) ?? 0) + 1)
  }
  return [...map.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([label, n], i) => ({ label, n, color: colors?.[label] ?? PALETTE[i % PALETTE.length] }))
}

/** Like tally, but each application can contribute multiple labels (location lists). */
function tallyMulti(pick: (s: SessionSummary) => string[], colors?: Record<string, string>): Bucket[] {
  const map = new Map<string, number>()
  for (const s of props.sessions) {
    for (const key of pick(s)) {
      map.set(key, (map.get(key) ?? 0) + 1)
    }
  }
  return [...map.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([label, n], i) => ({ label, n, color: colors?.[label] ?? PALETTE[i % PALETTE.length] }))
}

function arc(cx: number, cy: number, r: number, start: number, end: number): string {
  const pt = (a: number) => {
    const rad = ((a - 90) * Math.PI) / 180
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)]
  }
  const [x1, y1] = pt(start)
  const [x2, y2] = pt(end)
  const large = end - start > 180 ? 1 : 0
  return `M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${large} 1 ${x2} ${y2} Z`
}

function slices(items: Bucket[]): Slice[] {
  const sum = items.reduce((n, i) => n + i.n, 0)
  if (!sum) return []
  let angle = 0
  return items.filter((i) => i.n > 0).map((it) => {
    const sweep = (it.n / sum) * 360
    const full = sweep >= 359.99
    const d = full ? '' : arc(50, 50, 42, angle, angle + sweep)
    angle += sweep
    return { ...it, d, full }
  })
}

function barWidth(items: Bucket[], n: number): string {
  const max = Math.max(1, ...items.map((i) => i.n))
  return `${Math.round((n / max) * 100)}%`
}

function barHeight(items: Bucket[], n: number): string {
  const max = Math.max(1, ...items.map((i) => i.n))
  return `${Math.round((n / max) * 100)}%`
}

const total = computed(() => props.sessions.length)
const reappliedTotal = computed(() => props.sessions.filter((s) => reappliedIso(s)).length)
const byOutcome = computed(() => outcomeColorBuckets(props.sessions.map((s) => s.row)))
const byStatus = computed(() => tally((s) => cell(s, 'Application_Status'), STATUS_COLOR))
const byWorkMode = computed(() => tally((s) => cell(s, 'Work_Mode')))
const byCountry = computed(() => tallyMulti((s) => splitLocations(
  cell(s, countryGrain.value === 'region' ? 'Location_Region' : 'Location_Country'),
)))
/** Metro mode uses the server's city -> metro lookup (backend/locations.py). */
const byCity = computed(() => tallyMulti((s) => (
  cityGrain.value === 'metro' && s.metros?.length ? s.metros : splitLocations(cell(s, 'Location_City'))
)))
const byRoleCategory = computed(() => tally((s) => cell(s, 'Role_Category')))
const bySubrole = computed(() => tallyMulti((s) => splitCategories(cell(s, 'Subrole_Categories'))))
const byEmploymentType = computed(() => tally((s) => cell(s, 'Employment_Type')))
const byPositionLevel = computed(() => tally((s) => cell(s, 'Position_Level')))
const byChannel = computed(() => tally((s) => cell(s, 'Applied_Through')))
const byCreated = computed(() => {
  const grain = createdGrain.value
  const map = new Map<string, { label: string; n: number; monthLabel?: string; weekLabel?: string }>()
  // One submission per session (its creation), plus one on the re-apply date.
  const events = props.sessions.flatMap((s) => [s.created_at || '', ...(reappliedIso(s) ? [reappliedIso(s)!] : [])])
  for (const at of events) {
    const bucket = createdPeriodBucket(at, grain)
    const cur = map.get(bucket.key)
    if (cur) cur.n += 1
    else {
      map.set(bucket.key, {
        label: bucket.label,
        n: 1,
        monthLabel: bucket.monthLabel,
        weekLabel: bucket.weekLabel,
      })
    }
  }
  return [...map.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([key, v], i) => {
      const days = grain === 'week' ? weekBucketDays(key) : null
      return {
        key,
        label: v.label,
        n: v.n,
        color: PALETTE[i % PALETTE.length],
        monthLabel: v.monthLabel,
        weekLabel: v.weekLabel,
        days: days ?? undefined,
        avgPerDay: days ? v.n / days : undefined,
      }
    })
})

/** Sent = each Applied_Date plus each Reapplied_Date. Avg = sent / inclusive calendar span of first→last date. */
const sentStats = computed(() => {
  const byDate = new Map<string, number>()
  const byOrg = new Map<string, number>()
  const dates: string[] = []
  let reapplied = 0
  for (const s of props.sessions) {
    const again = reappliedIso(s)
    if (again) reapplied += 1
    for (const d of [appliedIso(s), again]) {
      if (!d) continue
      dates.push(d)
      byDate.set(d, (byDate.get(d) ?? 0) + 1)
      const org = cell(s, 'Organization')
      if (org !== 'Not set') byOrg.set(org, (byOrg.get(org) ?? 0) + 1)
    }
  }
  if (!dates.length) return null
  dates.sort()
  const first = dates[0]!
  const last = dates[dates.length - 1]!
  const spanDays = Math.round((Date.parse(last + 'T00:00:00') - Date.parse(first + 'T00:00:00')) / 86_400_000) + 1
  let peakDate = first
  let peakN = 0
  for (const [d, n] of byDate) {
    if (n > peakN || (n === peakN && d < peakDate)) {
      peakDate = d
      peakN = n
    }
  }
  const topOrgs = [...byOrg.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 3)
    .map(([label, n]) => ({ label, n }))
  return {
    sent: dates.length,
    reapplied,
    avgPerDay: dates.length / Math.max(1, spanDays),
    spanDays,
    peakDate,
    peakN,
    topOrgs,
  }
})

const outcomeSlices = computed(() => slices(byOutcome.value))
const workSlices = computed(() => slices(byWorkMode.value))
const countrySlices = computed(() => slices(byCountry.value))
const citySlices = computed(() => slices(byCity.value))
const roleCategorySlices = computed(() => slices(byRoleCategory.value))
const subroleSlices = computed(() => slices(bySubrole.value))
const employmentSlices = computed(() => slices(byEmploymentType.value))
const positionLevelSlices = computed(() => slices(byPositionLevel.value))
const countryCount = computed(() => byCountry.value.filter((b) => b.label !== 'Not set').length)
const cityCount = computed(() => byCity.value.filter((b) => b.label !== 'Not set').length)
const roleCategoryCount = computed(() => byRoleCategory.value.filter((b) => b.label !== 'Not set').length)
const subroleCount = computed(() => bySubrole.value.filter((b) => b.label !== 'Not set').length)
</script>

<template>
  <section class="space-y-4">
    <h2 class="text-lg font-semibold">Metrics</h2>

    <!-- Row 1: Total applications + Outcome -->
    <div class="metrics-row-2 grid gap-4" data-metrics-row="1">
      <div class="card flex flex-col items-center justify-center text-center">
        <p class="text-xs font-medium uppercase tracking-wide text-slate-500">Total applications</p>
        <p class="mt-1 text-4xl font-semibold tabular-nums text-indigo-700">{{ total }}</p>
        <p class="mt-1 text-xs text-slate-500">Managed sessions<template v-if="reappliedTotal"> · {{ reappliedTotal }} re-applied</template></p>
      </div>

      <div class="card">
        <h3 class="mb-2 text-sm font-semibold">Outcome</h3>
        <p v-if="!byOutcome.length" class="text-sm text-slate-500">No applications yet.</p>
        <div v-else class="flex items-center gap-4">
          <ul class="min-w-0 space-y-1 text-xs">
            <li v-for="s in byOutcome" :key="s.key" class="flex items-start gap-2">
              <span class="mt-0.5 h-2.5 w-2.5 shrink-0 rounded-sm ring-1 ring-inset ring-slate-300" :style="{ background: s.color }" />
              <span class="min-w-0 break-words" :title="s.label">{{ s.label }}</span>
              <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
            </li>
          </ul>
          <div class="flex flex-1 items-center justify-center px-4">
            <svg viewBox="0 0 100 100" class="h-44 w-44 shrink-0" role="img" aria-label="Outcomes grouped by dashboard row color">
              <template v-for="s in outcomeSlices" :key="s.key">
                <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" stroke="var(--color-slate-300)" stroke-width="0.5">
                  <title>{{ s.label }}: {{ s.n }}</title>
                </circle>
                <path v-else :d="s.d" :fill="s.color" stroke="var(--color-slate-300)" stroke-width="0.5">
                  <title>{{ s.label }}: {{ s.n }}</title>
                </path>
              </template>
            </svg>
          </div>
        </div>
      </div>
    </div>

    <!-- Row 2: Work mode + Location country + Location city -->
    <div class="metrics-row-3 grid gap-4" data-metrics-row="2">
      <div class="card">
        <h3 class="mb-2 text-sm font-semibold">Work mode</h3>
        <p v-if="!byWorkMode.length" class="text-sm text-slate-500">No applications yet.</p>
        <div v-else class="flex items-center gap-4">
          <svg viewBox="0 0 100 100" class="h-28 w-28 shrink-0" role="img" aria-label="Work mode pie chart">
            <template v-for="s in workSlices" :key="s.label">
              <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" />
              <path v-else :d="s.d" :fill="s.color" />
            </template>
          </svg>
          <ul class="min-w-0 space-y-1 text-xs">
            <li v-for="s in byWorkMode" :key="s.label" class="flex items-center gap-2">
              <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: s.color }" />
              <span class="min-w-0 flex-1 truncate" :title="s.label">{{ s.label }}</span>
              <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
            </li>
          </ul>
        </div>
      </div>

      <div class="card">
        <div class="mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <h3 class="text-sm font-semibold">Location {{ countryGrain === 'region' ? 'province / state' : 'country' }}</h3>
          <div class="flex items-center gap-3 text-xs text-slate-600" role="radiogroup" aria-label="Location by">
            <label class="inline-flex cursor-pointer items-center gap-1.5">
              <input v-model="countryGrain" type="radio" value="country" class="accent-indigo-600" />
              country
            </label>
            <label class="inline-flex cursor-pointer items-center gap-1.5">
              <input v-model="countryGrain" type="radio" value="region" class="accent-indigo-600" />
              province
            </label>
          </div>
        </div>
        <p class="mb-2 text-[11px] text-slate-400">
          <template v-if="countryGrain === 'region'">{{ countryCount }} province{{ countryCount === 1 ? '' : 's' }} / state{{ countryCount === 1 ? '' : 's' }} identified</template>
          <template v-else>{{ countryCount }} countr{{ countryCount === 1 ? 'y' : 'ies' }} identified</template>
        </p>
        <p v-if="!byCountry.length" class="text-sm text-slate-500">No applications yet.</p>
        <div v-else class="flex items-center gap-4">
          <svg viewBox="0 0 100 100" class="h-28 w-28 shrink-0" role="img" aria-label="Location country pie chart">
            <template v-for="s in countrySlices" :key="s.label">
              <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" />
              <path v-else :d="s.d" :fill="s.color" />
            </template>
          </svg>
          <ScrollHintPane>
            <ul class="space-y-1 text-xs">
              <li v-for="s in byCountry" :key="s.label" class="flex items-center gap-2">
                <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: s.color }" />
                <span class="min-w-0 flex-1 truncate" :title="s.label">{{ s.label }}</span>
                <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
              </li>
            </ul>
          </ScrollHintPane>
        </div>
      </div>

      <div class="card">
        <div class="mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <h3 class="text-sm font-semibold">Location {{ cityGrain === 'metro' ? 'metro area' : 'city' }}</h3>
          <div class="flex items-center gap-3 text-xs text-slate-600" role="radiogroup" aria-label="City by">
            <label class="inline-flex cursor-pointer items-center gap-1.5">
              <input v-model="cityGrain" type="radio" value="city" class="accent-indigo-600" />
              city
            </label>
            <label class="inline-flex cursor-pointer items-center gap-1.5">
              <input v-model="cityGrain" type="radio" value="metro" class="accent-indigo-600" />
              metro
            </label>
          </div>
        </div>
        <p class="mb-2 text-[11px] text-slate-400">
          <template v-if="cityGrain === 'metro'">{{ cityCount }} metro area{{ cityCount === 1 ? '' : 's' }} identified</template>
          <template v-else>{{ cityCount }} cit{{ cityCount === 1 ? 'y' : 'ies' }} identified</template>
        </p>
        <p v-if="!byCity.length" class="text-sm text-slate-500">No applications yet.</p>
        <div v-else class="flex items-center gap-4">
          <svg viewBox="0 0 100 100" class="h-28 w-28 shrink-0" role="img" aria-label="Location city pie chart">
            <template v-for="s in citySlices" :key="s.label">
              <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" />
              <path v-else :d="s.d" :fill="s.color" />
            </template>
          </svg>
          <ScrollHintPane>
            <ul class="space-y-1 text-xs">
              <li v-for="s in byCity" :key="s.label" class="flex items-center gap-2">
                <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: s.color }" />
                <span class="min-w-0 flex-1 truncate" :title="s.label">{{ s.label }}</span>
                <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
              </li>
            </ul>
          </ScrollHintPane>
        </div>
      </div>
    </div>

    <!-- Row 3: Role/Subrole category + Employment type/Position level + Applied through -->
    <div class="metrics-row-3 grid gap-4" data-metrics-row="3">
      <div class="card">
        <div class="space-y-4">
          <div>
            <h3 class="mb-2 text-sm font-semibold">Role category</h3>
            <p class="mb-2 text-[11px] text-slate-400">
              {{ roleCategoryCount }} categor{{ roleCategoryCount === 1 ? 'y' : 'ies' }} defined
            </p>
            <p v-if="!byRoleCategory.length" class="text-sm text-slate-500">No applications yet.</p>
            <div v-else class="flex items-center gap-3">
              <svg viewBox="0 0 100 100" class="h-28 w-28 shrink-0" role="img" aria-label="Role category pie chart">
                <template v-for="s in roleCategorySlices" :key="s.label">
                  <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" />
                  <path v-else :d="s.d" :fill="s.color" />
                </template>
              </svg>
              <ScrollHintPane>
                <ul class="space-y-1 text-xs">
                  <li v-for="s in byRoleCategory" :key="s.label" class="flex items-center gap-2">
                    <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: s.color }" />
                    <span class="min-w-0 flex-1 truncate" :title="s.label">{{ s.label }}</span>
                    <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
                  </li>
                </ul>
              </ScrollHintPane>
            </div>
          </div>
          <div>
            <h3 class="mb-2 text-sm font-semibold">Subrole categories</h3>
            <p class="mb-2 text-[11px] text-slate-400">
              {{ subroleCount }} categor{{ subroleCount === 1 ? 'y' : 'ies' }} defined
            </p>
            <p v-if="!bySubrole.length" class="text-sm text-slate-500">No applications yet.</p>
            <div v-else class="flex items-center gap-3">
              <svg viewBox="0 0 100 100" class="h-28 w-28 shrink-0" role="img" aria-label="Subrole categories pie chart">
                <template v-for="s in subroleSlices" :key="s.label">
                  <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" />
                  <path v-else :d="s.d" :fill="s.color" />
                </template>
              </svg>
              <ScrollHintPane>
                <ul class="space-y-1 text-xs">
                  <li v-for="s in bySubrole" :key="s.label" class="flex items-center gap-2">
                    <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: s.color }" />
                    <span class="min-w-0 flex-1 truncate" :title="s.label">{{ s.label }}</span>
                    <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
                  </li>
                </ul>
              </ScrollHintPane>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="space-y-4">
          <div>
            <h3 class="mb-2 text-sm font-semibold">Employment type</h3>
            <p v-if="!byEmploymentType.length" class="text-sm text-slate-500">No applications yet.</p>
            <div v-else class="flex items-center gap-3">
              <svg viewBox="0 0 100 100" class="h-28 w-28 shrink-0" role="img" aria-label="Employment type pie chart">
                <template v-for="s in employmentSlices" :key="s.label">
                  <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" />
                  <path v-else :d="s.d" :fill="s.color" />
                </template>
              </svg>
              <ScrollHintPane>
                <ul class="space-y-1 text-xs">
                  <li v-for="s in byEmploymentType" :key="s.label" class="flex items-center gap-2">
                    <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: s.color }" />
                    <span class="min-w-0 flex-1 truncate" :title="s.label">{{ s.label }}</span>
                    <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
                  </li>
                </ul>
              </ScrollHintPane>
            </div>
          </div>
          <div>
            <h3 class="mb-2 text-sm font-semibold">Position level</h3>
            <p v-if="!byPositionLevel.length" class="text-sm text-slate-500">No applications yet.</p>
            <div v-else class="flex items-center gap-3">
              <svg viewBox="0 0 100 100" class="h-28 w-28 shrink-0" role="img" aria-label="Position level pie chart">
                <template v-for="s in positionLevelSlices" :key="s.label">
                  <circle v-if="s.full" cx="50" cy="50" r="42" :fill="s.color" />
                  <path v-else :d="s.d" :fill="s.color" />
                </template>
              </svg>
              <ScrollHintPane>
                <ul class="space-y-1 text-xs">
                  <li v-for="s in byPositionLevel" :key="s.label" class="flex items-center gap-2">
                    <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: s.color }" />
                    <span class="min-w-0 flex-1 truncate" :title="s.label">{{ s.label }}</span>
                    <span class="shrink-0 tabular-nums text-slate-500">{{ s.n }}</span>
                  </li>
                </ul>
              </ScrollHintPane>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <h3 class="mb-2 text-sm font-semibold">Applied through</h3>
        <p v-if="!byChannel.length" class="text-sm text-slate-500">No applications yet.</p>
        <ul v-else class="space-y-1.5">
          <li v-for="s in byChannel" :key="s.label" class="flex items-center gap-2 text-xs">
            <span class="w-24 shrink-0 truncate" :title="s.label">{{ s.label }}</span>
            <span class="h-3 flex-1 overflow-hidden rounded bg-slate-100">
              <span class="block h-3 rounded" :style="{ width: barWidth(byChannel, s.n), background: s.color }" />
            </span>
            <span class="w-6 text-right tabular-nums text-slate-500">{{ s.n }}</span>
          </li>
        </ul>
      </div>
    </div>

    <div class="card">
        <h3 class="mb-2 text-sm font-semibold">Status</h3>
        <div v-if="sentStats" class="mb-3 grid gap-2 sm:grid-cols-3 text-xs">
          <div class="rounded-md bg-slate-50 px-2.5 py-2">
            <p class="text-[11px] uppercase tracking-wide text-slate-500">Avg applications / day</p>
            <p class="mt-0.5 text-lg font-semibold tabular-nums text-indigo-700">{{ sentStats.avgPerDay.toFixed(2) }}</p>
            <p class="text-[11px] text-slate-400">{{ sentStats.sent }} sent<template v-if="sentStats.reapplied"> ({{ sentStats.reapplied }} re-applied)</template> · {{ sentStats.spanDays }} day span</p>
          </div>
          <div class="rounded-md bg-slate-50 px-2.5 py-2">
            <p class="text-[11px] uppercase tracking-wide text-slate-500">Busiest apply day</p>
            <p class="mt-0.5 text-lg font-semibold tabular-nums text-indigo-700">{{ sentStats.peakDate }}</p>
            <p class="text-[11px] text-slate-400">{{ sentStats.peakN }} application{{ sentStats.peakN === 1 ? '' : 's' }}</p>
          </div>
          <div class="rounded-md bg-slate-50 px-2.5 py-2">
            <p class="text-[11px] uppercase tracking-wide text-slate-500">Top organizations</p>
            <ul v-if="sentStats.topOrgs.length" class="mt-1 space-y-0.5">
              <li v-for="o in sentStats.topOrgs" :key="o.label" class="flex items-baseline justify-between gap-2">
                <span class="min-w-0 truncate font-medium" :title="o.label">{{ o.label }}</span>
                <span class="shrink-0 tabular-nums text-slate-500">{{ o.n }}</span>
              </li>
            </ul>
            <p v-else class="mt-1 text-slate-400">None yet</p>
          </div>
        </div>
        <p v-else class="mb-3 text-xs text-slate-400">No Applied_Date values yet — apply-day stats appear once you set them.</p>
        <p v-if="!byStatus.length" class="text-sm text-slate-500">No applications yet.</p>
        <ul v-else class="space-y-1.5">
          <li v-for="s in byStatus" :key="s.label" class="flex items-center gap-2 text-xs">
            <span class="w-40 shrink-0 truncate" :title="s.label">{{ s.label }}</span>
            <span class="h-3 flex-1 overflow-hidden rounded bg-slate-100">
              <span class="block h-3 rounded" :style="{ width: barWidth(byStatus, s.n), background: s.color }" />
            </span>
            <span class="w-6 text-right tabular-nums text-slate-500">{{ s.n }}</span>
          </li>
        </ul>
      </div>

      <div class="card">
        <div class="mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <h3 class="text-sm font-semibold">Application submission count by …</h3>
          <div
            class="flex items-center gap-3 text-xs text-slate-600"
            role="radiogroup"
            aria-label="Application submission count by"
          >
            <label class="inline-flex cursor-pointer items-center gap-1.5">
              <input v-model="createdGrain" type="radio" value="week" class="accent-indigo-600" />
              week
            </label>
            <label class="inline-flex cursor-pointer items-center gap-1.5">
              <input v-model="createdGrain" type="radio" value="month" class="accent-indigo-600" />
              month
            </label>
          </div>
        </div>
        <!-- Height locked to the week column chart (count + h-36 bars + two-line labels). -->
        <div class="min-h-[14.5rem]">
          <p v-if="!byCreated.length" class="text-sm text-slate-500">No applications yet.</p>
          <ul v-else-if="createdGrain === 'month'" class="space-y-1.5">
            <li v-for="s in byCreated" :key="s.label" class="flex items-center gap-2 text-xs">
              <span class="w-28 shrink-0 truncate tabular-nums">{{ s.label }}</span>
              <span class="h-3 flex-1 overflow-hidden rounded bg-slate-100">
                <span class="block h-3 rounded" :style="{ width: barWidth(byCreated, s.n), background: s.color }" />
              </span>
              <span class="w-6 text-right tabular-nums text-slate-500">{{ s.n }}</span>
            </li>
          </ul>
          <div v-else class="overflow-x-auto">
            <ul class="flex items-end gap-4 px-1 py-1" role="list">
              <li
                v-for="s in byCreated"
                :key="s.key ?? s.label"
                class="flex w-16 shrink-0 flex-col items-center"
              >
                <span class="mb-1 text-xs tabular-nums text-slate-500">{{ s.n }}</span>
                <span class="flex h-36 w-10 items-end justify-center border-b border-slate-200">
                  <button
                    type="button"
                    class="block w-full cursor-default rounded-t focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-indigo-600"
                    :style="{ height: barHeight(byCreated, s.n), background: s.color, minHeight: s.n ? '4px' : '0' }"
                    :aria-label="`${s.label}: ${s.n} applications, ${s.avgPerDay?.toFixed(2) ?? '—'} per day`"
                    @mouseenter="showWeekTip($event, s)"
                    @mousemove="showWeekTip($event, s)"
                    @mouseleave="hideWeekTip"
                    @focus="showWeekTip($event, s)"
                    @blur="hideWeekTip"
                  />
                </span>
                <span class="mt-2 flex flex-col items-center text-center text-xs leading-snug text-slate-700">
                  <span class="font-medium">{{ s.monthLabel }}</span>
                  <span class="text-slate-500">{{ s.weekLabel }}</span>
                </span>
              </li>
            </ul>
          </div>
        </div>
      </div>

    <Teleport to="body">
      <div
        v-if="weekTip"
        class="pointer-events-none fixed z-50 -translate-x-1/2 -translate-y-full rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 shadow-lg"
        :style="{ left: `${weekTip.x}px`, top: `${weekTip.y - 8}px` }"
        role="tooltip"
      >
        <p class="font-medium text-slate-800">{{ weekTip.label }}</p>
        <p class="mt-0.5 tabular-nums text-slate-600">
          {{ weekTip.n }} application{{ weekTip.n === 1 ? '' : 's' }}
          · {{ weekTip.days }} day{{ weekTip.days === 1 ? '' : 's' }}
        </p>
        <p class="mt-0.5 tabular-nums text-indigo-700">
          {{ weekTip.avgPerDay.toFixed(2) }} / day
        </p>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
/* Try to keep the intended 2-card / 3-card rows at wide viewports while allowing mild
   squeezing, and wrap automatically before cards become unreadable. */
.metrics-row-2 {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr));
}
.metrics-row-3 {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 19rem), 1fr));
}
</style>
