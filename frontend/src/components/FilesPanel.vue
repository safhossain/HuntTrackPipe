<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, type FilesView, type InputFile } from '../api/client'
import {
  emptyRailOverrides,
  existingConversions,
  isEligible,
  liveSource,
  pruneRailOverrides,
  railWarnings,
  resolvedChecked,
  toggleRailOverride,
  unconvertedNonPdfCount,
  warningForCheckbox,
  type RailKind,
  type RailOverrides,
} from '../fileRails'
import { useAppStore } from '../stores/app'
import { UPLOAD_MODE_LABELS, errorText, extOf, fmtBytes } from '../utils'
import ConvertAllPdfButton from './ConvertAllPdfButton.vue'
import ConvertTargetButton from './ConvertTargetButton.vue'
import InfoTip from './InfoTip.vue'
import RevealFileButton from './RevealFileButton.vue'

const props = defineProps<{ folder: string }>()
const emit = defineEmits<{ changed: [view: FilesView] }>()
const app = useAppStore()

const RAILS: readonly { key: RailKind; lineClass: string }[] = [
  { key: 'finals', lineClass: 'bg-slate-800' },
  { key: 'combine', lineClass: 'bg-indigo-600' },
  { key: 'remove', lineClass: 'bg-red-500' },
]

const view = ref<FilesView | null>(null)
const busy = ref<string | null>(null) // label of the running action
const dragOver = ref(false)
const dragIndex = ref<number | null>(null)
const overIndex = ref<number | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const brokenThumbs = ref<Set<string>>(new Set())
const railOverrides = ref<RailOverrides>(emptyRailOverrides())

const inputs = computed(() => view.value?.files.inputs ?? [])
const totalFileCount = computed(() =>
  inputs.value.length + (view.value?.files.finals.length ?? 0) + (view.value?.files.combined ? 1 : 0),
)
const checked = computed(() => resolvedChecked(inputs.value, railOverrides.value))
const warnings = computed(() => railWarnings(inputs.value, checked.value))
const finalsIndices = computed(() => inputs.value.filter((i) => checked.value.finals.has(i.id)).map((i) => i.index))
const combineIndices = computed(() => inputs.value.filter((i) => checked.value.combine.has(i.id)).map((i) => i.index))
const removeIndices = computed(() => inputs.value.filter((i) => checked.value.remove.has(i.id)).map((i) => i.index))
const convertibleNonPdfCount = computed(() => unconvertedNonPdfCount(inputs.value))
const hasAnyNonPdf = computed(() => inputs.value.some((i) => extOf(i.file) !== 'pdf'))

const finalsHighlight = computed(() => view.value?.upload_mode === 'separate_uploads' || view.value?.upload_mode === 'single_document')
const candidate = computed(() => (view.value?.candidate ?? 'Candidate').trim().replace(/\s+/g, '-'))
const combinedName = computed(() => (view.value ? `${candidate.value}_${view.value.x}.pdf` : ''))
const convertTargets = computed(() => view.value?.tools.targets ?? ['pdf', 'docx', 'png', 'jpg'])
const uploadModes = computed(() => [...(app.meta?.upload_modes ?? Object.keys(UPLOAD_MODE_LABELS))]
  .sort((a, b) => (UPLOAD_MODE_LABELS[a] ?? a).localeCompare(UPLOAD_MODE_LABELS[b] ?? b)))

function finalName(i: InputFile) {
  if (!view.value || !i.doc_type) return ''
  if (i.doc_type === 'ParseeResume') {
    return `Parsee_${candidate.value}_Resume_${view.value.x}.${extOf(i.file)}`
  }
  return `${candidate.value}_${i.doc_type}_${view.value.x}.${extOf(i.file)}`
}

function sourceOf(i: InputFile): InputFile | null {
  return liveSource(i, inputs.value)
}

function isAdjacentDerived(i: InputFile, pos: number): boolean {
  const src = sourceOf(i)
  if (!src || pos === 0) return false
  const prev = inputs.value[pos - 1]
  return Boolean(prev && (prev.id === src.id || prev.source_id === src.id))
}

function existingFor(i: InputFile): Record<string, InputFile[]> {
  return existingConversions(i, inputs.value)
}

function targetsFor(i: InputFile) {
  const e = extOf(i.file)
  return convertTargets.value.filter((t) => {
    if (t === e || (t === 'jpg' && e === 'jpeg')) return false
    if (t === 'docx') return e === 'pdf' && !!view.value?.tools.pdf2docx
    if (t === 'pdf') return true
    return true // png / jpg from anything that can be rendered
  })
}

function convertTitle(i: InputFile, t: string): string {
  const src = sourceOf(i)
  if (src) return `Converted from ${src.file} — convert ${src.file} instead`
  const prior = existingFor(i)[t] ?? []
  if (prior.length === 1) return `Already converted to ${prior[0]!.file} — click to re-convert and overwrite`
  if (prior.length > 1) return `Already converted to ${prior.length} ${t.toUpperCase()} files — click to re-convert and overwrite`
  return t === 'docx'
    ? 'Convert → DOCX (lossy); result inserted after this file'
    : `Convert → ${t.toUpperCase()}; result inserted after this file`
}

function checkboxWarning(rail: RailKind, i: InputFile): string | null {
  return warningForCheckbox(warnings.value, rail, i.id)
}

function railCheckboxLabel(rail: RailKind, i: InputFile): string {
  if (rail === 'finals') return `Include ${i.file} in Make finals`
  if (rail === 'combine') return `Include ${i.file} in Combine → PDF`
  return `Include ${i.file} in Remove inputs`
}

function railCheckboxTitle(rail: RailKind, i: InputFile): string {
  if (rail === 'finals' && !i.doc_type) return 'Pick a document type first'
  const warn = checkboxWarning(rail, i)
  if (warn) return warn
  const isChecked = checked.value[rail].has(i.id)
  if (rail === 'finals') return isChecked ? 'Included in Make finals (click to exclude)' : 'Excluded from Make finals (click to include)'
  if (rail === 'combine') return isChecked ? 'Included in Combine → PDF (click to exclude)' : 'Excluded from Combine → PDF (click to include)'
  return isChecked ? 'Selected for Remove inputs (click to keep)' : 'Kept when removing inputs (click to select for removal)'
}

function railBoxClass(rail: RailKind, i: InputFile): string {
  if (!isEligible(rail, i)) {
    return 'cursor-not-allowed border-slate-300 bg-slate-100 text-slate-400'
  }
  const isChecked = checked.value[rail].has(i.id)
  const warn = checkboxWarning(rail, i)
  if (isChecked && warn) {
    return 'cursor-pointer border-amber-500 bg-amber-500 text-white shadow-xs ring-2 ring-amber-200 hover:bg-amber-600 focus-visible:ring-amber-400'
  }
  if (rail === 'finals') {
    return isChecked
      ? 'cursor-pointer border-slate-800 bg-slate-800 text-white shadow-xs hover:bg-slate-700 focus-visible:ring-slate-500'
      : 'cursor-pointer border-slate-700 bg-white hover:bg-slate-100 focus-visible:ring-slate-500'
  }
  if (rail === 'combine') {
    return isChecked
      ? 'cursor-pointer border-indigo-600 bg-indigo-600 text-white shadow-xs hover:bg-indigo-700 focus-visible:ring-indigo-500'
      : 'cursor-pointer border-indigo-500 bg-white hover:bg-indigo-50 focus-visible:ring-indigo-500'
  }
  return isChecked
    ? 'cursor-pointer border-red-600 bg-red-600 text-white shadow-xs hover:bg-red-700 focus-visible:ring-red-500'
    : 'cursor-pointer border-red-500 bg-white hover:bg-red-50 focus-visible:ring-red-500'
}

function toggleRail(rail: RailKind, i: InputFile) {
  railOverrides.value = toggleRailOverride(inputs.value, railOverrides.value, rail, i.id)
}

function apply(v: FilesView) {
  view.value = v
  railOverrides.value = pruneRailOverrides(v.files.inputs, railOverrides.value)
  emit('changed', v)
}

async function run<T extends FilesView>(label: string, fn: () => Promise<T>, okMsg?: string) {
  busy.value = label
  try {
    apply(await fn())
    if (okMsg) app.toast(okMsg, 'success', 3000)
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    busy.value = null
  }
}

async function load() {
  try {
    apply(await api.files(props.folder))
  } catch (e) {
    app.toast(errorText(e), 'error')
  }
}
onMounted(load)
watch(() => props.folder, () => {
  railOverrides.value = emptyRailOverrides()
  brokenThumbs.value = new Set()
  void load()
})

// ---- uploads ----
function pick() {
  fileInput.value?.click()
}
async function onPicked(ev: Event) {
  const el = ev.target as HTMLInputElement
  const files = Array.from(el.files ?? [])
  el.value = ''
  if (files.length) await addFiles(files)
}
async function onDrop(ev: DragEvent) {
  dragOver.value = false
  if (dragIndex.value !== null) return // internal reorder drag, not a file drop
  const files = Array.from(ev.dataTransfer?.files ?? [])
  if (files.length) await addFiles(files)
}
async function addFiles(files: File[]) {
  await run('upload', () => api.uploadFiles(props.folder, files), `Added ${files.length} file(s)`)
}

// ---- reorder (drag handle or arrows) ----
function onRowDragStart(i: number, ev: DragEvent) {
  dragIndex.value = i
  ev.dataTransfer?.setData('text/plain', String(i))
  if (ev.dataTransfer) {
    ev.dataTransfer.effectAllowed = 'move'
    const row = (ev.currentTarget as HTMLElement | null)?.closest('li')
    if (row) ev.dataTransfer.setDragImage(row, 16, 24)
  }
}
function onRowDragOver(i: number, ev: DragEvent) {
  if (dragIndex.value === null) return
  ev.preventDefault()
  overIndex.value = i
}
async function onRowDrop(i: number) {
  const from = dragIndex.value
  dragIndex.value = null
  overIndex.value = null
  if (from === null || from === i) return
  await move(from, i)
}
function onRowDragEnd() {
  dragIndex.value = null
  overIndex.value = null
}
async function move(from: number, to: number) {
  const order = inputs.value.map((x) => x.index)
  const [item] = order.splice(from, 1)
  order.splice(to, 0, item!)
  await run('reorder', () => api.reorderFiles(props.folder, order))
}

// ---- per-file & rail actions ----
const setDocType = (i: InputFile, v: string) => run('doctype', () => api.setDocType(props.folder, i.index, v || null))
const remove = (i: InputFile) => {
  if (!confirm(`Move ${i.file} to the Recycle Bin?`)) return
  return run('delete', () => api.deleteInput(props.folder, i.index), `Moved ${i.file} to the Recycle Bin`)
}
const removeSelectedInputs = () => {
  const indices = removeIndices.value
  const n = indices.length
  if (!n) return
  const msg =
    n === inputs.value.length
      ? `Move all ${n} input file(s) to the Recycle Bin? Final files and the combined PDF will be kept.`
      : `Move ${n} selected input file(s) to the Recycle Bin? Remaining inputs, final files, and the combined PDF will be kept.`
  if (!confirm(msg)) return
  return run('delete-inputs', () => api.deleteInputs(props.folder, indices), `Moved ${n} input file(s) to the Recycle Bin`)
}
const removeAllFiles = () => {
  const n = totalFileCount.value
  if (!n) return
  if (!confirm(`Move all ${n} tracked file(s) (inputs, finals, and combined PDF) to the Recycle Bin?`)) return
  return run('delete-all-files', () => api.deleteAllFiles(props.folder), `Moved ${n} file(s) to the Recycle Bin`)
}
const convertOne = (i: InputFile, target: string) => {
  if (!target || sourceOf(i)) return
  const label = target === 'docx' ? 'DOCX (lossy)' : target.toUpperCase()
  const prior = existingFor(i)[target] ?? []
  const okMsg =
    prior.length === 1
      ? `Re-converted ${i.file} → ${label} (overwrote ${prior[0]!.file})`
      : prior.length > 1
        ? `Re-converted ${i.file} → ${label} (overwrote ${prior.length} files)`
        : `Converted ${i.file} → ${label}`
  return run(`convert-${i.index}-${target}`, () => api.convertInput(props.folder, i.index, target), okMsg)
}
const makeFinal = (i: InputFile) => run(`final-${i.index}`, () => api.makeFinals(props.folder, [i.index]), `Made ${finalName(i)}`)
const makeSelectedFinals = () => {
  const indices = finalsIndices.value
  if (!indices.length) return
  return run('finals', () => api.makeFinals(props.folder, indices), `Made ${indices.length} final file(s)`)
}
const combineSelected = () => {
  const indices = combineIndices.value
  if (!indices.length) return
  return run('combine', () => api.combine(props.folder, indices), `Combined ${indices.length} input(s) into ${combinedName.value}`)
}
const convertAllPdf = () => {
  const n = convertibleNonPdfCount.value
  if (!n) return
  return run(
    'convert-all-pdf',
    () => api.convertAllToPdf(props.folder),
    `Converted ${n} file(s) to PDF`,
  )
}
const deleteOutput = (name: string) => {
  if (!confirm(`Move ${name} to the Recycle Bin?`)) return
  return run('delete-output', () => api.deleteOutput(props.folder, name), `Moved ${name} to the Recycle Bin`)
}
const adopt = (name: string) => run('adopt', () => api.adoptFile(props.folder, name), `Adopted ${name}`)
const setMode = (mode: string) => run('mode', () => api.setUploadMode(props.folder, mode))

const thumbKey = (i: InputFile) => `${i.file}:${i.added_at}`
const thumb = (i: InputFile) => api.thumbUrl(props.folder, i.file, i.added_at)
const dl = (name: string, inline = false) => api.downloadUrl(props.folder, name, inline)
const fromLabel = (idx: number | null) => (idx === null ? 'source removed' : (inputs.value[idx]?.file ?? `#${idx}`))

// Delayed "Copy to ..." tooltip for the Make final button, suppressed whenever hovering its InfoTip.
const COPY_TIP_DELAY_MS = 450
const copyTip = ref<{ text: string; left: number; top: number } | null>(null)
const copyTipEl = ref<HTMLElement | null>(null)
let copyTipTimer: ReturnType<typeof setTimeout> | null = null
let copyTipHoveringInfo = false

function clearCopyTip() {
  if (copyTipTimer) {
    clearTimeout(copyTipTimer)
    copyTipTimer = null
  }
  copyTip.value = null
}

function scheduleCopyTip(btn: HTMLElement | null, text: string) {
  clearCopyTip()
  if (!btn || !text || copyTipHoveringInfo) return
  copyTipTimer = setTimeout(async () => {
    copyTipTimer = null
    if (copyTipHoveringInfo || !btn.isConnected) return
    copyTip.value = { text, left: 0, top: 0 }
    await nextTick()
    const rect = btn.getBoundingClientRect()
    const tipRect = copyTipEl.value?.getBoundingClientRect()
    const tipW = tipRect?.width ?? 220
    const tipH = tipRect?.height ?? 32
    const pad = 12
    const left = Math.max(pad, Math.min(rect.left + rect.width / 2 - tipW / 2, window.innerWidth - tipW - pad))
    const above = rect.top - tipH - 8
    const top = above >= pad ? above : rect.bottom + 8
    copyTip.value = { text, left, top }
  }, COPY_TIP_DELAY_MS)
}

function onMakeFinalEnter(i: InputFile, ev: MouseEvent) {
  if (!i.doc_type) return
  scheduleCopyTip(ev.currentTarget as HTMLElement | null, `Copy to ${finalName(i)}`)
}

function onMakeFinalLeave() {
  copyTipHoveringInfo = false
  clearCopyTip()
}

function onMakeFinalInfoEnter() {
  copyTipHoveringInfo = true
  clearCopyTip()
}

function onMakeFinalInfoLeave(i: InputFile, ev: MouseEvent) {
  copyTipHoveringInfo = false
  if (!i.doc_type) return
  const btn = (ev.currentTarget as HTMLElement | null)?.closest('button') ?? null
  scheduleCopyTip(btn, `Copy to ${finalName(i)}`)
}

onUnmounted(clearCopyTip)
</script>

<template>
  <div v-if="view" class="space-y-4">
    <!-- mode + hints -->
    <div class="card flex flex-wrap items-center gap-4 text-sm">
      <label class="flex items-center gap-2">
        <span class="label mb-0">Upload mode</span>
        <select class="input w-auto" :value="view.upload_mode" :disabled="!!busy" @change="setMode(($event.target as HTMLSelectElement).value)">
          <option v-for="m in uploadModes" :key="m" :value="m">{{ UPLOAD_MODE_LABELS[m] ?? m }}</option>
        </select>
        <span class="text-xs text-slate-500">{{ view.upload_mode_source === 'jev' ? 'from Jev' : 'your override' }}</span>
      </label>
      <div v-if="view.required_docs.length" class="flex items-center gap-1 text-xs text-slate-600">
        Posting asks for:
        <span v-for="d in view.required_docs" :key="d" class="chip bg-sky-100 text-sky-800">{{ d }}</span>
      </div>
      <div class="ml-auto flex flex-wrap items-center gap-3 text-xs text-slate-500">
        <span v-if="!view.tools.soffice" class="text-amber-700">LibreOffice not found: Office → PDF disabled.</span>
        <span v-else>{{ '{X}' }} = <span class="font-mono">{{ view.x }}</span></span>
        <button
          type="button"
          class="btn-primary border border-transparent bg-red-600 text-white hover:bg-red-700"
          :disabled="!!busy || !totalFileCount"
          title="Move all inputs, final files, and the combined PDF to the Recycle Bin"
          @click="removeAllFiles"
        >
          {{ busy === 'delete-all-files' ? 'Removing…' : 'Remove all files' }}
        </button>
      </div>
    </div>

    <div v-if="view.missing.length" class="rounded-md bg-red-50 p-3 text-sm text-red-800">
      Missing on disk: <span class="font-mono">{{ view.missing.join(', ') }}</span>. They were moved or deleted outside the app.
    </div>

    <!-- drop zone -->
    <div
      class="flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed p-6 text-sm transition"
      :class="dragOver ? 'border-indigo-500 bg-indigo-50' : 'border-slate-300 bg-white hover:bg-slate-50'"
      @click="pick"
      @dragover.prevent="dragOver = dragIndex === null"
      @dragleave="dragOver = false"
      @drop.prevent="onDrop"
    >
      <span class="font-medium">Drop files here or click to browse</span>
      <span class="mt-1 text-xs text-slate-500">PDF, DOCX, PNG, JPG… Saved as <span class="font-mono">{count}_&lt;name&gt;.&lt;ext&gt;</span> in the application folder.</span>
      <input ref="fileInput" type="file" multiple class="hidden" @change="onPicked" />
    </div>

    <!-- inputs + vertical action rails -->
    <div class="card">
      <div class="-m-1 overflow-x-auto p-1">
        <div :class="inputs.length ? 'min-w-[54rem]' : ''">
          <!-- Header row sharing the exact rail column tracks as every input row -->
          <div class="grid grid-cols-[minmax(0,1fr)_7.25rem_9rem_8.5rem] items-stretch gap-x-2">
            <div class="flex items-center justify-between gap-2 pr-1" :class="inputs.length ? 'pb-2.5' : ''">
              <h3 class="font-semibold">Inputs <span class="text-xs font-normal text-slate-500">({{ inputs.length }})</span></h3>
              <ConvertAllPdfButton
                :disabled="!!busy || !convertibleNonPdfCount"
                :busy="busy === 'convert-all-pdf'"
                :title="convertibleNonPdfCount
                  ? `Convert ${convertibleNonPdfCount} unconverted non-PDF input(s) to PDF (inserted after each source)`
                  : (hasAnyNonPdf ? 'All non-PDF originals already have a PDF copy' : 'No non-PDF inputs')"
                @click="convertAllPdf"
              />
            </div>

            <div class="flex flex-col items-center" data-rail-header="finals">
              <button
                type="button"
                class="btn-secondary w-full justify-center whitespace-nowrap"
                :class="finalsHighlight && 'ring-2 ring-indigo-300'"
                :disabled="!!busy || !finalsIndices.length"
                :title="finalsIndices.length
                  ? `Make finals for ${finalsIndices.length} selected input(s) (${candidate}_{DocType}_${view.x}.<ext>; ParseeResume: Parsee_${candidate}_Resume_${view.x}.<ext>)`
                  : 'Select at least one typed input'"
                @click="makeSelectedFinals"
              >
                {{ busy === 'finals' ? 'Working…' : 'Make finals' }}
              </button>
              <span v-if="inputs.length" class="block min-h-2.5 w-[2.5px] flex-1 bg-slate-800" aria-hidden="true" />
            </div>

            <div class="flex flex-col items-center" data-rail-header="combine">
              <button
                type="button"
                class="btn-primary w-full justify-center whitespace-nowrap border border-transparent"
                :disabled="!!busy || !combineIndices.length"
                :title="combineIndices.length
                  ? `Merge ${combineIndices.length} selected input(s) into ${combinedName}`
                  : 'Select at least one input to combine'"
                @click="combineSelected"
              >
                {{ busy === 'combine' ? 'Combining…' : 'Combine → PDF' }}
              </button>
              <span v-if="inputs.length" class="block min-h-2.5 w-[2.5px] flex-1 bg-indigo-600" aria-hidden="true" />
            </div>

            <div class="flex flex-col items-center" data-rail-header="remove">
              <button
                type="button"
                class="btn-secondary w-full justify-center whitespace-nowrap text-red-600 hover:bg-red-50"
                :disabled="!!busy || !removeIndices.length"
                :title="removeIndices.length
                  ? `Move ${removeIndices.length} selected input(s) to the Recycle Bin (keeps final files and combined PDF)`
                  : 'Select at least one input to remove'"
                @click="removeSelectedInputs"
              >
                {{ busy === 'delete-inputs' ? 'Removing…' : 'Remove inputs' }}
              </button>
              <span v-if="inputs.length" class="block min-h-2.5 w-[2.5px] flex-1 bg-red-500" aria-hidden="true" />
            </div>
          </div>

          <p v-if="!inputs.length" class="pt-1 text-sm text-slate-500">No files yet.</p>
          <ul v-else class="divide-y divide-slate-100">
            <li
              v-for="(i, pos) in inputs"
              :key="i.id"
              class="grid grid-cols-[minmax(0,1fr)_7.25rem_9rem_8.5rem] items-stretch gap-x-2"
              :class="[overIndex === pos && dragIndex !== pos ? 'bg-indigo-50' : '', dragIndex === pos ? 'opacity-50' : '']"
              @dragover="onRowDragOver(pos, $event)"
              @drop.prevent="onRowDrop(pos)"
            >
              <div class="flex min-w-0 items-center gap-3 py-2.5 pr-1">
                <span
                  class="cursor-grab select-none px-1 py-2 text-slate-400 hover:text-slate-600"
                  title="Drag to reorder"
                  draggable="true"
                  @dragstart="onRowDragStart(pos, $event)"
                  @dragend="onRowDragEnd"
                >⋮⋮</span>
                <div
                  class="flex min-w-0 flex-1 items-center gap-3"
                  :class="isAdjacentDerived(i, pos) ? 'border-l-2 border-indigo-200 pl-2.5' : ''"
                >
                  <a :href="dl(i.file, true)" target="_blank" class="block h-20 w-16 shrink-0 overflow-hidden rounded border border-slate-200 bg-slate-50" :title="`Open ${i.file}`">
                    <img v-if="!brokenThumbs.has(thumbKey(i))" :src="thumb(i)" :alt="i.file" class="h-full w-full object-cover object-top" loading="lazy" @error="brokenThumbs.add(thumbKey(i))" />
                    <span v-else class="flex h-full items-center justify-center font-mono text-xs uppercase text-slate-500">{{ extOf(i.file) }}</span>
                  </a>
                  <div class="min-w-0 flex-1 space-y-1.5">
                    <div class="min-w-0 select-text">
                      <div class="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
                        <div class="truncate font-mono text-sm">{{ i.file }}</div>
                        <span
                          v-if="sourceOf(i)"
                          class="inline-flex shrink-0 items-center rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[11px] text-indigo-700 ring-1 ring-inset ring-indigo-200/70"
                          :title="`Converted from ${sourceOf(i)!.file}`"
                        >
                          ↳ from {{ sourceOf(i)!.file }}
                        </span>
                      </div>
                      <div class="truncate text-xs text-slate-500">
                        {{ i.original }} · {{ fmtBytes(i.size) }}<span v-if="i.pages"> · {{ i.pages }} page{{ i.pages === 1 ? '' : 's' }}</span>
                      </div>
                    </div>
                    <div class="flex flex-wrap items-center gap-1">
                      <select class="input w-36" :value="i.doc_type ?? ''" :disabled="!!busy" @change="setDocType(i, ($event.target as HTMLSelectElement).value)">
                        <option value="">— type —</option>
                        <option v-for="d in app.meta?.doc_types ?? []" :key="d" :value="d">{{ d }}</option>
                      </select>
                      <ConvertTargetButton
                        v-for="t in targetsFor(i)"
                        :key="t"
                        :target="t"
                        :disabled="!!busy || !!sourceOf(i)"
                        :busy="busy === `convert-${i.index}-${t}`"
                        :exists="!sourceOf(i) && Boolean(existingFor(i)[t]?.length)"
                        :title="convertTitle(i, t)"
                        @click="convertOne(i, t)"
                      />
                      <span class="mx-1 h-5 border-l border-slate-200" />
                      <button class="btn-secondary px-2" :disabled="!!busy || pos === 0" title="Move up" @click="move(pos, pos - 1)">▲</button>
                      <button class="btn-secondary px-2" :disabled="!!busy || pos === inputs.length - 1" title="Move down" @click="move(pos, pos + 1)">▼</button>
                      <button
                        class="btn-secondary inline-flex items-center gap-1.5"
                        :disabled="!!busy || !i.doc_type"
                        :title="i.doc_type ? undefined : 'Pick a document type first'"
                        @mouseenter="onMakeFinalEnter(i, $event)"
                        @mouseleave="onMakeFinalLeave"
                        @click="clearCopyTip(); makeFinal(i)"
                      >
                        <span>{{ busy === `final-${i.index}` ? '…' : 'Make final' }}</span>
                        <span
                          v-if="i.doc_type"
                          class="inline-flex items-center"
                          @mouseenter="onMakeFinalInfoEnter"
                          @mouseleave="onMakeFinalInfoLeave(i, $event)"
                        >
                          <InfoTip :text="`final → ${finalName(i)}`" />
                        </span>
                      </button>
                      <RevealFileButton :folder="folder" :name="i.file" />
                      <button class="btn-secondary px-2 text-red-600 hover:bg-red-50" :disabled="!!busy" title="Delete input" @click="remove(i)">✕</button>
                    </div>
                  </div>
                </div>
              </div>

              <!-- Vertical rail checkboxes -->
              <div
                v-for="rail in RAILS"
                :key="rail.key"
                class="relative flex items-center justify-center"
              >
                <span
                  class="pointer-events-none absolute -top-px left-1/2 w-[2.5px] -translate-x-1/2"
                  :class="[rail.lineClass, pos === inputs.length - 1 ? 'bottom-1/2' : 'bottom-0']"
                  aria-hidden="true"
                />
                <button
                  type="button"
                  role="checkbox"
                  :aria-checked="checked[rail.key].has(i.id)"
                  :aria-label="railCheckboxLabel(rail.key, i)"
                  :disabled="!!busy || !isEligible(rail.key, i)"
                  :title="railCheckboxTitle(rail.key, i)"
                  :data-rail="rail.key"
                  :data-rail-file="i.file"
                  :data-rail-warning="checkboxWarning(rail.key, i) ? 'true' : undefined"
                  class="relative z-10 flex h-6 w-6 items-center justify-center rounded-md border-2 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-1 active:scale-95"
                  :class="railBoxClass(rail.key, i)"
                  @click="toggleRail(rail.key, i)"
                >
                  <svg
                    v-if="checked[rail.key].has(i.id)"
                    class="h-3.5 w-3.5"
                    viewBox="0 0 16 16"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2.75"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                    aria-hidden="true"
                  >
                    <polyline points="3.25 8.5 6.5 11.75 12.75 4.5" />
                  </svg>
                  <svg
                    v-else-if="!isEligible(rail.key, i)"
                    class="h-3 w-3"
                    viewBox="0 0 16 16"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2.25"
                    stroke-linecap="round"
                    aria-hidden="true"
                  >
                    <line x1="4" y1="8" x2="12" y2="8" />
                  </svg>
                  <span
                    v-if="checkboxWarning(rail.key, i)"
                    class="pointer-events-none absolute -right-1.5 -top-1.5 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-amber-600 text-[9px] font-bold leading-none text-white ring-1 ring-white"
                    aria-hidden="true"
                  >!</span>
                </button>
              </div>
            </li>
          </ul>
        </div>
      </div>

      <div
        v-if="warnings.length"
        role="alert"
        class="mt-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
      >
        <ul class="space-y-1">
          <li v-for="(w, idx) in warnings" :key="idx" class="flex items-start gap-1.5">
            <span class="font-semibold text-amber-600" aria-hidden="true">⚠</span>
            <span>{{ w.message }}</span>
          </li>
        </ul>
      </div>
    </div>

    <!-- outputs -->
    <div class="grid gap-4 lg:grid-cols-2">
      <div class="card space-y-2">
        <div class="flex items-center gap-1.5">
          <h3 class="font-semibold">Final files</h3>
          <InfoTip :text="`${candidate}_{DocType}_${view.x}`" />
        </div>
        <p v-if="!view.files.finals.length" class="text-sm text-slate-500">None yet. Set a document type on an input and click "Make final".</p>
        <ul v-else class="space-y-1 text-sm">
          <li v-for="f in view.files.finals" :key="f.file" class="flex items-center gap-2">
            <span class="chip bg-slate-100 text-slate-700">{{ f.doc_type }}</span>
            <a :href="dl(f.file, true)" target="_blank" class="min-w-0 flex-1 truncate font-mono text-indigo-700 hover:underline" :title="`from ${fromLabel(f.from)}`">{{ f.file }}</a>
            <a :href="dl(f.file)" class="btn-secondary inline-flex items-center px-2" title="Download" aria-label="Download">
              <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" y1="15" x2="12" y2="3" />
              </svg>
            </a>
            <RevealFileButton :folder="folder" :name="f.file" />
            <button class="btn-secondary px-2 text-red-600 hover:bg-red-50" :disabled="!!busy" @click="deleteOutput(f.file)">✕</button>
          </li>
        </ul>
      </div>
      <div class="card space-y-2">
        <div class="flex items-center gap-1.5">
          <h3 class="font-semibold">Combined PDF</h3>
          <InfoTip :text="combinedName" />
        </div>
        <p v-if="!view.files.combined" class="text-sm text-slate-500">None yet. "Combine → PDF" merges selected inputs, in order, converting non-PDFs first.</p>
        <div v-else class="flex items-center gap-2 text-sm">
          <a :href="dl(view.files.combined.file, true)" target="_blank" class="min-w-0 flex-1 truncate font-mono text-indigo-700 hover:underline">{{ view.files.combined.file }}</a>
          <span class="text-xs text-slate-500">{{ view.files.combined.pages ?? '?' }} pages · {{ view.files.combined.from_indices.length }} inputs · {{ view.files.combined.at.slice(0, 16).replace('T', ' ') }}</span>
          <a :href="dl(view.files.combined.file)" class="btn-secondary inline-flex items-center px-2" title="Download" aria-label="Download">
            <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="7 10 12 15 17 10" />
              <line x1="12" y1="15" x2="12" y2="3" />
            </svg>
          </a>
          <RevealFileButton :folder="folder" :name="view.files.combined.file" />
          <button class="btn-secondary px-2 text-red-600 hover:bg-red-50" :disabled="!!busy" @click="deleteOutput(view.files.combined.file)">✕</button>
        </div>
      </div>
    </div>

    <!-- untracked -->
    <div v-if="view.untracked.length" class="card space-y-2">
      <h3 class="font-semibold">Untracked files in the folder</h3>
      <ul class="space-y-1 text-sm">
        <li v-for="n in view.untracked" :key="n" class="flex items-center gap-2">
          <a :href="dl(n, true)" target="_blank" class="min-w-0 flex-1 truncate font-mono hover:underline">{{ n }}</a>
          <RevealFileButton :folder="folder" :name="n" />
          <button class="btn-secondary" :disabled="!!busy" @click="adopt(n)">Adopt as input</button>
        </li>
      </ul>
    </div>

    <Teleport to="body">
      <span
        v-if="copyTip"
        ref="copyTipEl"
        role="tooltip"
        class="pointer-events-none fixed z-50 w-max max-w-[min(20rem,calc(100vw-24px))] rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-normal text-slate-700 shadow-md"
        :style="{ left: `${copyTip.left}px`, top: `${copyTip.top}px` }"
      >
        {{ copyTip.text }}
      </span>
    </Teleport>
  </div>
  <div v-else class="text-sm text-slate-500">Loading files…</div>
</template>
