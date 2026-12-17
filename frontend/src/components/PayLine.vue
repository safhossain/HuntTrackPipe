<script setup lang="ts">
// Compensation card, visual mode: the saved pay on a number line (read-only, except its ends).
// Grey line with end circles (double-click one to change it; saved per application at once).
// Green: the Comp_ columns, with a callout (value boxes, dashed connectors, name box) always shown.
// Yellow: the other pay bands, each in its own lane close to the line (1st below, 2nd above, 3rd
// below the 1st, ...). Hovering one greys out everything else and shows its callout instead;
// hovering the green greys out the bands.
// Everything is drawn in ``currency``: other currencies are converted with ``rates`` (the name box
// says so), and pay that can't be converted is listed under the line instead of drawn.
// The math (scale, matching band, lanes, conversion, callout layout) is in ../payLine.ts.
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import type { FxRates, PayLineEnds } from '../api/client'
import { BOX_H, CALLOUT_H, DEFAULT_MAX, DEFAULT_MIN, HOURS_PER_YEAR, callout, lane, lineRange, mark, money, nameText, onLine, pct, rangeText, type Mark, type Pay } from '../payLine'

const props = defineProps<{
  comp: Pay
  bands: Pay[]
  ends: PayLineEnds
  saving?: boolean
  /** The form has unsaved pay edits (the line shows saved values only). */
  stale?: boolean
  /** The currency everything is drawn in. */
  currency: string
  rates: FxRates | null
  ratesLoading?: boolean
}>()
const emit = defineEmits<{ 'set-ends': [ends: PayLineEnds] }>()

const LANE = 10 // px between the main line and each yellow lane
const END_LABEL_H = 20

const drawn = computed(() => onLine(props.comp, props.bands, props.currency, props.rates?.rates ?? null))
const converted = computed(() => [drawn.value.green, ...drawn.value.yellow].some((m) => m?.from))
const noPay = computed(() => !mark(props.comp))
const yellow = computed(() => drawn.value.yellow.map((m, i) => ({ m, ...lane(i) })))
const range = computed(() => lineRange([...(drawn.value.green ? [drawn.value.green] : []), ...drawn.value.yellow], props.ends))
const aboveDepth = computed(() => Math.max(0, ...yellow.value.filter((y) => y.side === 'above').map((y) => y.depth)))
const belowDepth = computed(() => Math.max(0, ...yellow.value.filter((y) => y.side === 'below').map((y) => y.depth)))
const mainY = computed(() => CALLOUT_H + aboveDepth.value * LANE + 8)
const height = computed(() => mainY.value + belowDepth.value * LANE + 10 + END_LABEL_H)
const laneY = (side: 'above' | 'below', depth: number) => mainY.value + (side === 'above' ? -1 : 1) * depth * LANE
const at = (v: number) => pct(v, range.value)
const hourly = computed(() => [drawn.value.green, ...drawn.value.yellow].some((m) => m?.hourly))
const endCurrency = computed(() => props.currency)
const endLabelStyle = (p: number) => ({ left: `${p}%`, top: `${height.value - END_LABEL_H + 4}px`, transform: `translateX(-${p}%)` })

const root = ref<HTMLElement | null>(null)
const width = ref(0)
const font = ref('500 12px sans-serif')
let observer: ResizeObserver | undefined
onMounted(() => {
  if (root.value) font.value = `500 12px ${getComputedStyle(root.value).fontFamily}`
  observer = new ResizeObserver(() => (width.value = root.value?.clientWidth ?? 0))
  if (root.value) observer.observe(root.value)
})
onBeforeUnmount(() => observer?.disconnect())

// Box width for its text: text-xs medium, px-1.5, ring.
const canvas = typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d')
function measure(text: string) {
  if (!canvas) return text.length * 7 + 14
  canvas.font = font.value
  return Math.ceil(canvas.measureText(text).width) + 14
}

// ---- which callout shows: the hovered yellow band's, else the green's ----
const hovered = ref<number | null>(null)
const greenHovered = ref(false)
const focus = computed<{ m: Mark; y: number; tone: 'green' | 'amber' } | null>(() => {
  const h = hovered.value === null ? null : yellow.value[hovered.value]
  if (h) return { m: h.m, y: laneY(h.side, h.depth), tone: 'amber' }
  return drawn.value.green ? { m: drawn.value.green, y: mainY.value, tone: 'green' } : null
})
const shown = computed(() => {
  const f = focus.value
  if (!f || !width.value) return null
  return { tone: f.tone, ...callout(f.m, (v) => (at(v) / 100) * width.value, f.y, width.value, measure) }
})
const greenDimmed = computed(() => hovered.value !== null)
const bandColor = (i: number) =>
  greenHovered.value || (hovered.value !== null && hovered.value !== i) ? 'bg-slate-300' : 'bg-amber-400'
const TONES = {
  green: { box: 'bg-emerald-50 text-emerald-800 ring-emerald-300', name: 'bg-emerald-100 text-emerald-900 ring-emerald-400', line: 'stroke-emerald-500' },
  amber: { box: 'bg-amber-50 text-amber-900 ring-amber-300', name: 'bg-amber-100 text-amber-900 ring-amber-400', line: 'stroke-amber-500' },
} as const

// ---- changing an end (double-click its circle) ----
const editing = ref<'min' | 'max' | null>(null)
const draft = ref('')
const problem = ref('')
const input = ref<HTMLInputElement | null>(null)

async function startEdit(end: 'min' | 'max') {
  editing.value = end
  draft.value = String(range.value[end])
  problem.value = ''
  await nextTick()
  input.value?.select()
}

function submit(value: number | null) {
  const end = editing.value
  if (!end) return
  if (value !== null) {
    if (!Number.isFinite(value) || value < 0) return (problem.value = 'Type 0 or more.')
    if (end === 'min' && value >= range.value.max) return (problem.value = `Must be below ${money(range.value.max, endCurrency.value)}.`)
    if (end === 'max' && value <= range.value.min) return (problem.value = `Must be above ${money(range.value.min, endCurrency.value)}.`)
  }
  emit('set-ends', { ...props.ends, [end]: value })
  editing.value = null
}

const endTitle = (end: 'min' | 'max') =>
  `Line ${end === 'min' ? 'start' : 'end'}: ${money(range.value[end], endCurrency.value)}${props.ends[end] === null ? ' (automatic)' : ''}. Double-click to change.`
</script>

<template>
  <figure class="space-y-2" aria-label="Pay number line">
    <div ref="root" class="relative mx-2" :style="{ height: `${height}px` }">
      <!-- grey line and its ends -->
      <div class="absolute inset-x-0 h-1 -translate-y-1/2 rounded-full bg-slate-300" :style="{ top: `${mainY}px` }" />
      <button
        v-for="end in (['min', 'max'] as const)"
        :key="end"
        type="button"
        class="absolute z-10 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-slate-400 hover:bg-slate-500 focus-visible:outline-2 focus-visible:outline-indigo-600"
        :style="{ left: end === 'min' ? '0%' : '100%', top: `${mainY}px` }"
        :title="endTitle(end)"
        :aria-label="endTitle(end)"
        :disabled="saving"
        @dblclick="startEdit(end)"
        @keydown.enter.prevent="startEdit(end)"
      />
      <span class="absolute text-xs text-slate-500" :style="endLabelStyle(0)">{{ money(range.min, endCurrency) }}</span>
      <span class="absolute text-xs text-slate-500" :style="endLabelStyle(100)">{{ money(range.max, endCurrency) }}</span>

      <!-- yellow: the other pay bands, each in its own lane; hover one to see it alone -->
      <div
        v-for="(y, i) in yellow"
        :key="i"
        class="absolute z-20 h-2.5 -translate-y-1/2 cursor-default outline-none"
        :style="{ left: `${at(y.m.lo)}%`, width: `${at(y.m.hi) - at(y.m.lo)}%`, top: `${laneY(y.side, y.depth)}px` }"
        tabindex="0"
        :aria-label="`${nameText(y.m)}: ${rangeText(y.m)}`"
        data-pay-mark="band"
        @mouseenter="hovered = i"
        @mouseleave="hovered = null"
        @focus="hovered = i"
        @blur="hovered = null"
      >
        <div class="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full transition-colors" :class="bandColor(i)" />
        <span class="absolute left-0 top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-1 ring-white transition-colors" :class="bandColor(i)" />
        <span v-if="!y.m.single" class="absolute left-full top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-1 ring-white transition-colors" :class="bandColor(i)" />
      </div>

      <!-- green: the Comp_ columns, on top (grey while a yellow band is hovered) -->
      <template v-if="drawn.green">
        <div
          v-if="!drawn.green.single"
          class="pointer-events-none absolute z-30 h-1.5 -translate-y-1/2 rounded-full transition-colors"
          :class="greenDimmed ? 'bg-slate-300' : 'bg-emerald-500'"
          :style="{ left: `${at(drawn.green.lo)}%`, width: `${at(drawn.green.hi) - at(drawn.green.lo)}%`, top: `${mainY}px` }"
        />
        <span
          v-for="v in (drawn.green.single ? [drawn.green.lo] : [drawn.green.lo, drawn.green.hi])"
          :key="v"
          class="pointer-events-none absolute z-40 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-white transition-colors"
          :class="greenDimmed ? 'bg-slate-300' : 'bg-emerald-500'"
          :style="{ left: `${at(v)}%`, top: `${mainY}px` }"
          data-pay-mark="comp"
        />
        <!-- hover area over the green range and its circles -->
        <div
          class="absolute z-40 h-3 -translate-y-1/2 cursor-default outline-none"
          :style="{ left: `calc(${at(drawn.green.lo)}% - 7px)`, width: `calc(${at(drawn.green.hi) - at(drawn.green.lo)}% + 14px)`, top: `${mainY}px` }"
          tabindex="0"
          :aria-label="`${nameText(drawn.green)}: ${rangeText(drawn.green)}`"
          data-pay-mark="comp-area"
          @mouseenter="greenHovered = true"
          @mouseleave="greenHovered = false"
          @focus="greenHovered = true"
          @blur="greenHovered = false"
        />
      </template>

      <!-- the callout: value boxes, dashed connectors, name box -->
      <template v-if="shown">
        <svg class="pointer-events-none absolute inset-0 z-40 h-full w-full overflow-visible" aria-hidden="true">
          <line
            v-for="(l, i) in shown.lines"
            :key="i"
            :x1="l[0]" :y1="l[1]" :x2="l[2]" :y2="l[3]"
            :class="TONES[shown.tone].line"
            stroke-width="1.25"
            stroke-dasharray="3 3"
            stroke-opacity="0.6"
          />
        </svg>
        <span
          v-for="b in shown.values"
          :key="b.text"
          class="pointer-events-none absolute z-50 -translate-x-1/2 whitespace-nowrap rounded px-1.5 text-xs font-medium leading-5 ring-1"
          :class="TONES[shown.tone].box"
          :style="{ left: `${b.x}px`, top: `${b.top}px`, height: `${BOX_H}px` }"
          :data-pay-value="shown.tone"
        >{{ b.text }}</span>
        <span
          class="pointer-events-none absolute z-50 -translate-x-1/2 whitespace-nowrap rounded px-1.5 text-xs font-semibold leading-5 ring-1"
          :class="TONES[shown.tone].name"
          :style="{ left: `${shown.name.x}px`, top: `${shown.name.top}px`, height: `${BOX_H}px` }"
          :data-pay-name="shown.tone"
        >{{ shown.name.text }}</span>
      </template>

      <!-- changing an end -->
      <form
        v-if="editing"
        class="absolute z-50 w-56 space-y-2 rounded-md border border-slate-200 bg-white p-2 shadow-lg"
        :class="editing === 'min' ? 'left-0' : 'right-0'"
        :style="{ top: `${mainY + 12}px` }"
        @submit.prevent="submit(Number(draft))"
        @keydown.esc="editing = null"
      >
        <label class="block">
          <span class="label">New {{ editing === 'min' ? 'start' : 'end' }} (yearly)</span>
          <input ref="input" v-model="draft" type="number" min="0" step="1000" class="input" required />
        </label>
        <p v-if="problem" class="text-xs text-red-700">{{ problem }}</p>
        <p v-else class="text-xs text-slate-500">The line still stretches to fit the pay.</p>
        <div class="flex justify-end gap-1">
          <button type="button" class="btn-secondary px-2 py-1 text-xs" @click="editing = null">Cancel</button>
          <button type="button" class="btn-secondary px-2 py-1 text-xs" :title="`${money(DEFAULT_MIN, endCurrency)} for the start and ${money(DEFAULT_MAX, endCurrency)} for the end, moved out when pay falls outside`" @click="submit(null)">Automatic</button>
          <button type="submit" class="btn-primary px-2 py-1 text-xs">Save</button>
        </div>
      </form>
    </div>

    <figcaption class="space-y-0.5 text-xs text-slate-500">
      <p v-if="noPay">No compensation saved.</p>
      <p v-if="converted && rates" data-pay-note="converted">
        ≈ Converted to {{ currency }} using {{ rates.source }} ({{ rates.date }}).
        <span v-if="rates.stale" class="text-amber-700">Couldn't refresh them, so these are the latest saved rates.</span>
      </p>
      <div v-if="drawn.off.length && !ratesLoading" class="text-amber-700" data-pay-note="off">
        <p>{{ rates ? `Not on the line: no exchange rate to ${currency} for` : `Not on the line: exchange rates are unavailable, so only pay in ${currency} is drawn. Left out:` }}</p>
        <ul class="list-disc pl-5">
          <li v-for="(m, i) in drawn.off" :key="i">{{ m.label }}: {{ rangeText(m) }}</li>
        </ul>
      </div>
      <p v-if="hourly" class="flex items-center gap-1">
        <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="10" />
          <path d="M12 6v6l4 2" />
        </svg>
        Hourly pay is placed as yearly ({{ HOURS_PER_YEAR.toLocaleString('en-US') }} hours a year).
      </p>
      <p v-if="stale" class="text-amber-700">Showing saved pay: save to see your edits here.</p>
    </figcaption>
  </figure>
</template>
