<script setup lang="ts">
// Every pay band the posting lists (session.pay_bands), edited in place. "Apply" copies one band
// into Comp_Min / Comp_Max / Comp_Currency / Comp_Period of the form; like every edit here it is
// saved only when the application is saved.
import { computed } from 'vue'
import type { PayBand } from '../api/client'
import { emptyBand } from '../pay'
import { useAppStore } from '../stores/app'

const props = defineProps<{ modelValue: PayBand[]; edited?: boolean; reading?: boolean; canRead?: boolean }>()
const emit = defineEmits<{
  'update:modelValue': [value: PayBand[]]
  apply: [band: PayBand]
  read: []
}>()
const app = useAppStore()
const currencies = computed(() => app.meta?.options.Comp_Currency ?? [])
const periods = computed(() => app.meta?.options.Comp_Period ?? [])

function update(i: number, key: keyof PayBand, raw: string) {
  const value = raw.trim() === '' ? null : raw
  emit('update:modelValue', props.modelValue.map((b, j) => (j === i ? { ...b, [key]: value } : b)))
}
const add = () => emit('update:modelValue', [...props.modelValue, emptyBand()])
const remove = (i: number) => emit('update:modelValue', props.modelValue.filter((_, j) => j !== i))
const text = (v: unknown) => (v === null || v === undefined ? '' : String(v))
</script>

<template>
  <section class="rounded-md border border-slate-200 bg-slate-50/60 p-2.5" aria-label="Pay bands">
    <div class="mb-1.5 flex flex-wrap items-center gap-2">
      <span class="label mb-0">Pay bands</span>
      <span v-if="edited" class="text-xs text-slate-400">• edited</span>
      <span class="text-xs text-slate-500">{{ modelValue.length ? 'Apply copies a band into Comp Min / Max / Currency / Period (saved with the application).' : 'None saved.' }}</span>
      <span class="ml-auto flex gap-1.5">
        <button type="button" class="btn-secondary px-2 py-0.5 text-xs" :disabled="reading || !canRead" title="Replace the bands with those in the Compensation text above" @click="emit('read')">{{ reading ? 'Reading…' : 'Read from Compensation' }}</button>
        <button type="button" class="btn-secondary px-2 py-0.5 text-xs" @click="add">Add band</button>
      </span>
    </div>
    <div v-if="modelValue.length" class="space-y-1.5">
      <div v-for="(b, i) in modelValue" :key="i" class="grid grid-cols-[minmax(6rem,2fr)_minmax(5rem,1fr)_minmax(5rem,1fr)_5.5rem_5.5rem_auto_auto] items-center gap-1.5">
        <input class="input py-1" :aria-label="`Band ${i + 1} label`" :value="text(b.label)" placeholder="Label (e.g. Toronto)" @input="update(i, 'label', ($event.target as HTMLInputElement).value)" />
        <input class="input py-1" inputmode="decimal" :aria-label="`Band ${i + 1} min`" :value="text(b.min)" placeholder="Min" @input="update(i, 'min', ($event.target as HTMLInputElement).value)" />
        <input class="input py-1" inputmode="decimal" :aria-label="`Band ${i + 1} max`" :value="text(b.max)" placeholder="Max" @input="update(i, 'max', ($event.target as HTMLInputElement).value)" />
        <select class="input py-1" :aria-label="`Band ${i + 1} currency`" :value="text(b.currency)" @change="update(i, 'currency', ($event.target as HTMLSelectElement).value)">
          <option value="">—</option>
          <option v-for="c in currencies" :key="c" :value="c">{{ c }}</option>
        </select>
        <select class="input py-1" :aria-label="`Band ${i + 1} period`" :value="text(b.period)" @change="update(i, 'period', ($event.target as HTMLSelectElement).value)">
          <option value="">—</option>
          <option v-for="p in periods" :key="p" :value="p">{{ p }}</option>
        </select>
        <button type="button" class="btn-secondary px-2 py-1 text-xs" :aria-label="`Apply band ${i + 1}`" title="Copy this band into Comp Min / Max / Currency / Period" @click="emit('apply', b)">Apply</button>
        <button type="button" class="px-1 text-slate-400 hover:text-red-600" :aria-label="`Remove band ${i + 1}`" title="Remove this band" @click="remove(i)">✕</button>
      </div>
    </div>
  </section>
</template>
