<script setup lang="ts">
// One tracker column -> the right input (select for dropdown columns, date for Applied_Date / Reapplied_Date, text otherwise).
// Editable option columns (Application_Status, Outcome, Applied_Through, Found_From) can grow via "Add…".
// Compensation has a "Fill pay fields" button: the parent reads Comp_Min / Comp_Max / Comp_Currency /
// Comp_Period from the text (POST /extract/compensation) and puts them in the form for review.
// Number columns (meta.number_columns) take digits; the API also accepts "85k" or "$85,000".
import { computed, ref, useId } from 'vue'
import { api, ApiError, type RowValue } from '../api/client'
import { useAppStore } from '../stores/app'
import { outcomeLabel, postingUrlHref } from '../utils'

const props = defineProps<{
  column: string
  modelValue: RowValue
  hint?: string
}>()
const emit = defineEmits<{
  'update:modelValue': [value: RowValue]
  /** Compensation only: fill the structured pay fields from this text. */
  'fill-pay': []
}>()
const app = useAppStore()

const ADD = '__htp_add__'
// The label names the control by id: its Open / Copy link / Fill pay fields buttons must not become the labelled control.
const controlId = useId()
const options = computed(() => app.meta?.options[props.column] ?? null)
const editable = computed(() => Boolean(app.meta?.editable_option_columns?.includes(props.column)))
const isDate = computed(() => props.column === 'Applied_Date' || props.column === 'Reapplied_Date')
const isCompensation = computed(() => props.column === 'Compensation')
const isNumber = computed(() => Boolean(app.meta?.number_columns?.includes(props.column)))
const str = computed(() => (props.modelValue === null || props.modelValue === undefined ? '' : String(props.modelValue)))
const adding = ref(false)
const selectEl = ref<HTMLSelectElement | null>(null)

const postingHref = computed(() => props.column === 'Posting_URL' ? postingUrlHref(props.modelValue) : '')

async function copyPostingLink() {
  const link = postingHref.value
  if (!link) return
  try {
    await navigator.clipboard.writeText(link)
    app.toast('Link copied.', 'success', 2000)
  } catch {
    app.toast('Could not copy the link.', 'error')
  }
}

function onInput(ev: Event) {
  const v = (ev.target as HTMLInputElement | HTMLSelectElement).value
  if (v === '') return emit('update:modelValue', null)
  // A plain number stays a number, so retyping the stored value is not an edit.
  if (isNumber.value && /^\d+(\.\d+)?$/.test(v.trim())) return emit('update:modelValue', Number(v.trim()))
  emit('update:modelValue', v)
}

async function onSelectChange(ev: Event) {
  const el = ev.target as HTMLSelectElement
  const v = el.value
  if (v !== ADD) {
    emit('update:modelValue', v === '' ? null : v)
    return
  }
  // Restore previous selection while we prompt.
  el.value = str.value
  const label = props.column.replace(/_/g, ' ')
  const raw = window.prompt(`New ${label} value:`)
  if (raw == null) return
  const name = raw.trim()
  if (!name) return
  adding.value = true
  try {
    const res = await api.addOption(props.column, name)
    if (app.meta) app.meta = { ...app.meta, options: { ...app.meta.options, ...res.options } }
    emit('update:modelValue', res.value)
    if (!res.excel_synced) {
      app.toast(res.excel_error || 'Option saved; close Excel so dropdowns can sync on the next write.', 'info')
    } else {
      app.toast(`Added ${res.value} to ${label}`, 'success')
    }
  } catch (e) {
    const msg = e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e)
    app.toast(msg, 'error')
  } finally {
    adding.value = false
  }
}
</script>

<template>
  <label class="block min-w-0" :for="controlId">
    <span class="label">
      {{ column.replace(/_/g, ' ') }}
      <a
        v-if="postingHref"
        :href="postingHref"
        target="_blank"
        rel="noopener noreferrer"
        class="ml-1.5 inline-block rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0 text-[10px] font-semibold normal-case leading-4 tracking-normal text-indigo-700 hover:bg-indigo-100"
        @click.stop
      >Open</a>
      <button
        v-if="postingHref"
        type="button"
        class="ml-1 inline-block rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0 text-[10px] font-semibold normal-case leading-4 tracking-normal text-indigo-700 hover:bg-indigo-100"
        @click.stop="copyPostingLink"
      >Copy link</button>
      <button
        v-if="isCompensation"
        type="button"
        class="ml-1.5 inline-block rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0 text-[10px] font-semibold normal-case leading-4 tracking-normal text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
        :disabled="!str.trim()"
        title="Read min, max, currency and period from this text into the fields below (review, then save)"
        @click.stop.prevent="emit('fill-pay')"
      >Fill pay fields</button>
      <span v-if="hint" class="ml-1 normal-case text-slate-400">{{ hint }}</span>
    </span>
    <select
      v-if="options"
      :id="controlId"
      ref="selectEl"
      class="input"
      :value="str"
      :disabled="adding"
      @change="onSelectChange"
    >
      <option value="">—</option>
      <option v-if="editable" :value="ADD">Add…</option>
      <option v-for="o in options" :key="o" :value="o">{{ column === 'Outcome' ? outcomeLabel(o) : o }}</option>
    </select>
    <input v-else-if="isDate" :id="controlId" type="date" class="input" :value="str.slice(0, 10)" @input="onInput" />
    <input v-else-if="isCompensation" :id="controlId" type="text" class="input" :value="str" placeholder="e.g. CAD 80,000 / year" @input="onInput" />
    <input v-else-if="isNumber" :id="controlId" type="text" inputmode="decimal" class="input" :value="str" placeholder="e.g. 85000" @input="onInput" />
    <input v-else :id="controlId" type="text" class="input" :value="str" :placeholder="column === 'Deadline' ? 'YYYY-MM-DD or phrase' : ''" @input="onInput" />
  </label>
</template>
