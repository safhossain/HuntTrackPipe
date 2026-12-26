<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { StageEntry } from '../api/client'
import { stageWarnings } from '../stageChecks'
import { useAppStore } from '../stores/app'
import DateInput from './DateInput.vue'
import InfoTip from './InfoTip.vue'

const props = defineProps<{
  stages: StageEntry[]
  status?: string | null
  appliedDate?: string | null
  saving?: boolean
  syncingStatus?: boolean
}>()

const emit = defineEmits<{
  save: [stages: StageEntry[], syncToStatus: string | null]
  syncStatus: [stage: string]
}>()

const app = useAppStore()
const draft = ref<StageEntry[]>([])
const syncStatusOnSave = ref(true)

function clone(list: StageEntry[]): StageEntry[] {
  return list.map((s) => ({ stage: s.stage, date: s.date ?? null }))
}

watch(() => props.stages, (next) => {
  draft.value = clone(next ?? [])
}, { immediate: true, deep: true })

const NON_PROGRESSED = new Set(['Not Applied', 'Applied'])

const stageChoices = computed(() => {
  const fromMeta = (app.meta?.options.Application_Status ?? []).filter((s) => !NON_PROGRESSED.has(s))
  const extra = draft.value.map((s) => s.stage).filter((s) => s && !fromMeta.includes(s))
  return [...fromMeta, ...extra]
})

const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(clone(props.stages ?? [])))

const valid = computed(() => draft.value.every((s) => s.stage.trim().length > 0))

const lastStage = computed(() => {
  if (!draft.value.length) return null
  const name = draft.value[draft.value.length - 1]!.stage.trim()
  return name || null
})

const statusDiffers = computed(() => Boolean(lastStage.value && lastStage.value !== (props.status ?? '').trim()))

const warnings = computed(() => stageWarnings(draft.value, props.status, props.appliedDate))
const hasStatusMismatch = computed(() => warnings.value.some((w) => w.kind === 'status_mismatch'))

function addStage() {
  const defaultStage = stageChoices.value[0] ?? 'Initial Contact'
  draft.value.push({ stage: defaultStage, date: null })
}

function removeStage(idx: number) {
  draft.value.splice(idx, 1)
}

function moveStage(idx: number, delta: -1 | 1) {
  const target = idx + delta
  if (target < 0 || target >= draft.value.length) return
  const [item] = draft.value.splice(idx, 1)
  draft.value.splice(target, 0, item!)
}

function submit() {
  if (!dirty.value || !valid.value || props.saving) return
  const clean = draft.value.map((s) => ({ stage: s.stage.trim(), date: s.date || null }))
  const syncTarget = syncStatusOnSave.value && statusDiffers.value && !app.trackerLocked ? lastStage.value : null
  emit('save', clean, syncTarget)
}
</script>

<template>
  <div class="card space-y-3" data-stage-history>
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-1.5">
        <h3 class="font-semibold">Stage history</h3>
        <InfoTip text="Saved in session.json; traces this application's path in the dashboard funnel" />
      </div>
      <div class="flex items-center gap-2">
        <button type="button" class="btn-secondary text-xs" :disabled="saving" @click="addStage">+ Add stage</button>
        <button
          type="button"
          class="btn-primary text-xs"
          :disabled="!dirty || !valid || saving"
          :title="!dirty ? 'No stage history changes' : undefined"
          @click="submit"
        >{{ saving ? 'Saving…' : 'Save stages' }}</button>
      </div>
    </div>

    <div
      v-if="warnings.length"
      class="flex flex-wrap items-start justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
      role="status"
      data-stage-warnings
    >
      <ul class="space-y-1">
        <li v-for="(w, i) in warnings" :key="i" class="flex items-start gap-1.5">
          <span class="shrink-0" aria-hidden="true">⚠</span>
          <span>{{ w.message }}</span>
        </li>
      </ul>
      <button
        v-if="hasStatusMismatch && !dirty && lastStage"
        type="button"
        class="btn-secondary shrink-0 border-amber-300 bg-white text-xs text-amber-900 hover:bg-amber-100"
        :disabled="app.trackerLocked || syncingStatus || saving"
        :title="app.trackerLocked ? 'Close Excel first' : `Update Application_Status in Excel to ${lastStage}`"
        @click="emit('syncStatus', lastStage)"
      >{{ syncingStatus ? 'Updating…' : `Set Application Status to "${lastStage}"` }}</button>
    </div>

    <div v-if="dirty && statusDiffers && lastStage" class="flex flex-wrap items-center gap-2 text-xs text-slate-700">
      <label class="inline-flex cursor-pointer items-center gap-2">
        <input
          v-model="syncStatusOnSave"
          type="checkbox"
          class="accent-indigo-600"
          :disabled="app.trackerLocked"
        />
        Also update Application_Status to <span class="font-medium">{{ lastStage }}</span>
      </label>
      <span v-if="app.trackerLocked" class="text-amber-700">(close Excel first to sync status)</span>
    </div>

    <p v-if="!draft.length" class="text-xs text-slate-500">
      No stages recorded yet. The dashboard Outcome funnel falls back to Application Status until you add stages here (advancing Application Status also appends a stage automatically).
    </p>

    <ol v-else class="space-y-2">
      <li
        v-for="(entry, i) in draft"
        :key="i"
        class="flex flex-wrap items-center gap-2 rounded-md border border-slate-200 bg-slate-50/70 px-2.5 py-2 text-xs"
      >
        <span class="w-5 shrink-0 text-center font-mono text-slate-400">{{ i + 1 }}</span>
        <select
          v-model="entry.stage"
          class="input h-8 w-52 py-0 text-xs"
          :aria-label="`Stage ${i + 1}`"
        >
          <option v-for="opt in stageChoices" :key="opt" :value="opt">{{ opt }}</option>
        </select>
        <div class="w-40">
          <DateInput
            :id="`stage-date-${i}`"
            :label="`Stage ${i + 1} date`"
            :model-value="entry.date"
            @update:model-value="(v) => (entry.date = v)"
          />
        </div>
        <div class="ml-auto flex items-center gap-1">
          <button
            type="button"
            class="btn-secondary h-7 w-7 justify-center p-0 text-xs"
            :disabled="i === 0"
            :aria-label="`Move stage ${i + 1} up`"
            title="Move up"
            @click="moveStage(i, -1)"
          >▲</button>
          <button
            type="button"
            class="btn-secondary h-7 w-7 justify-center p-0 text-xs"
            :disabled="i === draft.length - 1"
            :aria-label="`Move stage ${i + 1} down`"
            title="Move down"
            @click="moveStage(i, 1)"
          >▼</button>
          <button
            type="button"
            class="btn-secondary h-7 w-7 justify-center p-0 text-xs text-red-700"
            :aria-label="`Remove stage ${i + 1}`"
            title="Remove stage"
            @click="removeStage(i)"
          >✕</button>
        </div>
      </li>
    </ol>
  </div>
</template>
