<script setup lang="ts">
// Tracker fields grouped into cards (Session page and New application review).
// Each row lists its columns in order; a row fills its card's width (1 = full, 2 = halves, ...)
// and wraps to 2 columns, then 1, on narrower windows. Columns not in `columns` are left out
// (e.g. Reapplied_Date when the tracker has no such column).
// The parent renders each field through the #field slot and the pay bands through #bands.
// #actions sits at the right of a card's title; a card listed in `replaced` shows #body instead of its fields.
import { computed } from 'vue'

type Icon = 'briefcase' | 'pin' | 'dollar' | 'layers' | 'clipboard' | 'contact'
/** Not a tracker column yet: shown as a disabled, empty box. */
const POSTED_DATE = 'Posted_Date'
const BANDS = 'bands'
type Row = string[] | typeof BANDS

const CARDS: { title: string; icon: Icon; rows: Row[] }[] = [
  { title: 'Position', icon: 'briefcase', rows: [['Requisition_ID', 'Organization', 'Position_Title'], ['Work_Mode', 'Employment_Type']] },
  {
    title: 'Application Details',
    icon: 'clipboard',
    rows: [['Posting_URL', 'Found_From'], [POSTED_DATE, 'Deadline', 'Applied_Date', 'Reapplied_Date'], ['Application_Status', 'Outcome', 'Applied_Through']],
  },
  { title: 'Role details', icon: 'layers', rows: [['Role_Category', 'Subrole_Categories', 'Position_Level']] },
  { title: 'Location', icon: 'pin', rows: [['Location_Raw'], ['Location_Country', 'Location_Region', 'Location_City']] },
  {
    title: 'Compensation',
    icon: 'dollar',
    rows: [['Compensation'], BANDS, ['Comp_Min', 'Comp_Max', 'Comp_Currency'], ['Comp_Period', 'Comp_Source']],
  },
  { title: 'Contact', icon: 'contact', rows: [['Recruiter_Name', 'Recruiter_Contact']] },
]

const GRID: Record<number, string> = {
  1: 'grid gap-3',
  2: 'grid gap-3 sm:grid-cols-2',
  3: 'grid gap-3 sm:grid-cols-2 lg:grid-cols-3',
  4: 'grid gap-3 sm:grid-cols-2 lg:grid-cols-4',
}

const props = defineProps<{ columns: string[]; replaced?: string[] }>()
defineSlots<{
  field(props: { column: string }): unknown
  bands(): unknown
  actions(props: { card: string }): unknown
  body(props: { card: string }): unknown
}>()

const cards = computed(() => {
  const shown = new Set([...props.columns, POSTED_DATE])
  return CARDS.map((card) => ({
    ...card,
    rows: card.rows
      .map((row) => (row === BANDS ? row : row.filter((c) => shown.has(c))))
      .filter((row) => row === BANDS || row.length > 0),
  })).filter((card) => card.rows.some((row) => row !== BANDS))
})
</script>

<template>
  <div class="space-y-4">
    <section v-for="card in cards" :key="card.title" class="card space-y-3" :data-field-card="card.title">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="flex items-center gap-2 font-semibold">
          <span class="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-indigo-50 text-indigo-600">
            <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <template v-if="card.icon === 'briefcase'">
                <rect x="2" y="7" width="20" height="14" rx="2" />
                <path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16" />
              </template>
              <template v-else-if="card.icon === 'pin'">
                <path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z" />
                <circle cx="12" cy="10" r="3" />
              </template>
              <template v-else-if="card.icon === 'dollar'">
                <circle cx="12" cy="12" r="10" />
                <path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8" />
                <path d="M12 18V6" />
              </template>
              <template v-else-if="card.icon === 'layers'">
                <path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z" />
                <path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65" />
                <path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65" />
              </template>
              <template v-else-if="card.icon === 'clipboard'">
                <rect x="8" y="2" width="8" height="4" rx="1" />
                <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" />
                <path d="M12 11h4" />
                <path d="M12 16h4" />
                <path d="M8 11h.01" />
                <path d="M8 16h.01" />
              </template>
              <template v-else>
                <path d="M16 2v2" />
                <path d="M8 2v2" />
                <path d="M7 22v-2a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v2" />
                <circle cx="12" cy="11" r="3" />
                <rect x="3" y="4" width="18" height="18" rx="2" />
              </template>
            </svg>
          </span>
          {{ card.title }}
        </h3>
        <slot name="actions" :card="card.title" />
      </div>
      <slot v-if="replaced?.includes(card.title)" name="body" :card="card.title" />
      <template v-for="(row, i) in card.rows" v-else :key="i">
        <slot v-if="row === BANDS" name="bands" />
        <div v-else :class="GRID[row.length]">
          <template v-for="c in row" :key="c">
            <label v-if="c === POSTED_DATE" class="block min-w-0" title="Not tracked yet">
              <span class="label">Posted Date</span>
              <input type="date" class="input disabled:cursor-not-allowed disabled:bg-slate-50" disabled />
            </label>
            <slot v-else name="field" :column="c" />
          </template>
        </div>
      </template>
    </section>
  </div>
</template>
