<script setup lang="ts">
// Date field with our own calendar popup: the native one can't be given a Today button (Firefox's has only Clear).
// The field itself stays a native date input, for typing and validation. Our button covers Firefox's calendar icon
// (CSS can't remove it), so the field keeps its normal right padding: more would move that icon out from under it.
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { isoDay, todayIso } from '../utils'

const props = defineProps<{
  id: string
  /** Names the calendar ("Open calendar for Applied Date"); the parent's <label for> names the field. */
  label: string
  /** YYYY-MM-DD, or '' / null when empty. */
  modelValue: string | null
  /** Earliest day the calendar offers. */
  min?: string
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string | null] }>()

const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']
const GAP = 4

const input = ref<HTMLInputElement | null>(null)
const button = ref<HTMLButtonElement | null>(null)
const popup = ref<HTMLElement | null>(null)
const open = ref(false)
const position = ref({ left: 0, top: 0 })
const today = ref(todayIso())
/** The day the keyboard is on; the calendar shows its month. */
const cursor = ref(today.value)

const isDay = (v: string | null | undefined): v is string => /^\d{4}-\d{2}-\d{2}$/.test(v ?? '')
const tooEarly = (iso: string) => isDay(props.min) && iso < props.min
const notTooEarly = (iso: string) => (tooEarly(iso) ? props.min! : iso)

function toDate(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  const date = new Date(2000, m - 1, d)
  date.setFullYear(y, m - 1, d) // the constructor reads years 0-99 as 19xx
  return date
}
function addDays(iso: string, n: number): string {
  const d = toDate(iso)
  d.setDate(d.getDate() + n)
  return isoDay(d)
}
/** Same day n months away, or that month's last day. */
function addMonths(iso: string, n: number): string {
  const d = toDate(iso)
  const day = d.getDate()
  d.setDate(1)
  d.setMonth(d.getMonth() + n + 1, 0)
  d.setDate(Math.min(day, d.getDate()))
  return isoDay(d)
}

const monthTitle = computed(() => toDate(cursor.value).toLocaleDateString('en-US', { month: 'long', year: 'numeric' }))
const dayName = (iso: string) => toDate(iso).toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
/** Always six weeks, so the popup keeps its height from month to month. */
const weeks = computed(() => {
  const first = `${cursor.value.slice(0, 8)}01`
  const start = addDays(first, -toDate(first).getDay())
  return Array.from({ length: 6 }, (_, w) => Array.from({ length: 7 }, (_, d) => addDays(start, w * 7 + d)))
})
const noEarlierMonth = computed(() => tooEarly(addDays(`${cursor.value.slice(0, 8)}01`, -1)))

function place() {
  if (!input.value || !popup.value) return
  const field = input.value.getBoundingClientRect()
  const { offsetWidth: w, offsetHeight: h } = popup.value
  const { clientWidth, clientHeight } = document.documentElement
  const below = field.bottom + GAP
  const top = below + h <= clientHeight - GAP ? below : field.top - GAP - h
  const within = (v: number, size: number, room: number) => Math.max(GAP, Math.min(v, room - size - GAP))
  // Page coordinates: the popup scrolls with its field.
  position.value = {
    left: within(field.right - w, w, clientWidth) + window.scrollX,
    top: within(top, h, clientHeight) + window.scrollY,
  }
}

async function focusCursor() {
  await nextTick()
  popup.value?.querySelector<HTMLElement>(`[data-day="${cursor.value}"]`)?.focus({ preventScroll: true })
}

async function show() {
  if (open.value) return
  today.value = todayIso()
  cursor.value = notTooEarly(isDay(props.modelValue) ? props.modelValue : today.value)
  open.value = true
  document.addEventListener('pointerdown', onOutsidePointer, true)
  document.addEventListener('keydown', onEscape, true)
  window.addEventListener('resize', place)
  await nextTick()
  place()
  await focusCursor()
}

function stopListening() {
  document.removeEventListener('pointerdown', onOutsidePointer, true)
  document.removeEventListener('keydown', onEscape, true)
  window.removeEventListener('resize', place)
}
onBeforeUnmount(stopListening)

function close() {
  open.value = false
  stopListening()
  button.value?.focus({ preventScroll: true })
}

function onOutsidePointer(ev: Event) {
  const target = ev.target as Node
  if (popup.value?.contains(target) || button.value?.contains(target)) return
  close()
  // A press on empty page drops the focus; a press on another field keeps it there.
  setTimeout(() => {
    if (document.activeElement === document.body) button.value?.focus({ preventScroll: true })
  })
}

function onEscape(ev: KeyboardEvent) {
  if (ev.key !== 'Escape') return
  ev.preventDefault()
  ev.stopPropagation()
  close()
}

function pick(iso: string | null) {
  // Also drops a half-typed date, which the model never saw.
  if (input.value) input.value.value = iso ?? ''
  emit('update:modelValue', iso)
  close()
}

function moveTo(iso: string, focus = true) {
  cursor.value = notTooEarly(iso)
  if (focus) void focusCursor()
}

function onDayKey(ev: KeyboardEvent) {
  const weekday = toDate(cursor.value).getDay()
  const target = {
    ArrowLeft: () => addDays(cursor.value, -1),
    ArrowRight: () => addDays(cursor.value, 1),
    ArrowUp: () => addDays(cursor.value, -7),
    ArrowDown: () => addDays(cursor.value, 7),
    Home: () => addDays(cursor.value, -weekday),
    End: () => addDays(cursor.value, 6 - weekday),
    PageUp: () => addMonths(cursor.value, -1),
    PageDown: () => addMonths(cursor.value, 1),
  }[ev.key]
  if (!target) return
  ev.preventDefault()
  moveTo(target())
}

/** Tab stays inside the popup, which sits at the end of the page. */
function onTab(ev: KeyboardEvent) {
  const stops = [...(popup.value?.querySelectorAll<HTMLElement>('button:not(:disabled):not([tabindex="-1"])') ?? [])]
  const last = stops.length - 1
  const at = stops.indexOf(document.activeElement as HTMLElement)
  ev.preventDefault()
  stops[ev.shiftKey ? (at <= 0 ? last : at - 1) : at === last ? 0 : at + 1]?.focus()
}

/**
 * The browser's own shortcuts for its popup open ours instead (capture: before the browser's handling).
 * Enter: Firefox's covered calendar icon is still a Tab stop inside the field, and Enter there opens its popup.
 */
function onFieldKey(ev: KeyboardEvent) {
  const opens = [' ', 'Enter', 'F4'].includes(ev.key) || (ev.altKey && (ev.key === 'ArrowDown' || ev.key === 'ArrowUp'))
  if (!opens || ev.target !== input.value) return
  ev.preventDefault()
  ev.stopPropagation()
  void show()
}

function onInput(ev: Event) {
  emit('update:modelValue', (ev.target as HTMLInputElement).value || null)
}
</script>

<template>
  <div class="relative" @keydown.capture="onFieldKey">
    <input :id="id" ref="input" type="date" class="input date-input" :value="modelValue ?? ''" :min="min || undefined" @input="onInput" />
    <button
      ref="button"
      type="button"
      class="absolute inset-y-px right-px flex w-8 items-center justify-center rounded-r-md bg-white text-slate-500 hover:text-indigo-600 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-indigo-600"
      :aria-label="`Open calendar for ${label}`"
      title="Open calendar"
      aria-haspopup="dialog"
      :aria-expanded="open"
      @click="open ? close() : show()"
    >
      <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <rect x="3" y="4" width="18" height="18" rx="2" />
        <path d="M16 2v4M8 2v4M3 10h18" />
      </svg>
    </button>

    <Teleport to="body">
      <div
        v-if="open"
        ref="popup"
        role="dialog"
        aria-modal="true"
        :aria-label="`Calendar for ${label}`"
        tabindex="-1"
        class="absolute z-50 w-64 rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-700 shadow-lg focus:outline-none"
        :style="{ left: `${position.left}px`, top: `${position.top}px` }"
        @keydown.tab="onTab"
      >
        <div class="mb-1 flex items-center justify-between">
          <button type="button" class="calendar-button h-7 w-7" :class="noEarlierMonth ? 'cursor-not-allowed text-slate-300' : ''" aria-label="Previous month" :aria-disabled="noEarlierMonth || undefined" @click="moveTo(addMonths(cursor, -1), false)">
            <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
          </button>
          <p class="font-semibold" aria-live="polite">{{ monthTitle }}</p>
          <button type="button" class="calendar-button h-7 w-7" aria-label="Next month" @click="moveTo(addMonths(cursor, 1), false)">
            <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg>
          </button>
        </div>
        <table class="w-full table-fixed text-center" @keydown="onDayKey">
          <thead>
            <tr><th v-for="w in WEEKDAYS" :key="w" class="py-1 text-xs font-medium text-slate-400">{{ w }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="week in weeks" :key="week[0]">
              <td v-for="d in week" :key="d" class="p-0">
                <button
                  type="button"
                  class="calendar-button h-7 w-full tabular-nums"
                  :class="{
                    'calendar-selected': d === modelValue,
                    'font-semibold text-indigo-700 ring-1 ring-inset ring-indigo-400': d === today && d !== modelValue,
                    'text-slate-400': d.slice(0, 7) !== cursor.slice(0, 7) && d !== modelValue && d !== today,
                  }"
                  :data-day="d"
                  :aria-label="dayName(d)"
                  :aria-current="d === today ? 'date' : undefined"
                  :aria-pressed="d === modelValue"
                  :tabindex="d === cursor ? 0 : -1"
                  :disabled="tooEarly(d)"
                  @click="pick(d)"
                >{{ Number(d.slice(8)) }}</button>
              </td>
            </tr>
          </tbody>
        </table>
        <div class="mt-2 flex justify-between border-t border-slate-100 pt-2">
          <button type="button" class="calendar-button px-2 py-1 font-medium text-slate-600" @click="pick(null)">Clear</button>
          <button type="button" class="calendar-button px-2 py-1 font-medium text-indigo-700" :disabled="tooEarly(today)" @click="pick(today)">Today</button>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
/* Chromium / Edge: no native calendar icon (Firefox's is covered by our button). */
.date-input::-webkit-calendar-picker-indicator {
  display: none;
}
.calendar-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 0.375rem;
}
.calendar-button:hover:not(:disabled) {
  background: var(--color-slate-100);
}
.calendar-button:focus-visible {
  outline: 2px solid var(--color-indigo-600);
}
.calendar-button:disabled {
  cursor: not-allowed;
  opacity: 0.35;
}
.calendar-selected,
.calendar-selected:hover:not(:disabled) {
  background: var(--color-indigo-600);
  color: white;
  font-weight: 600;
}
</style>
