<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, type DiffEntry, type FilesView, type FxRates, type PayBand, type PayLineEnds, type QAView, type ReextractResponse, type Row, type RowValue, type SessionDetail, type StageEntry } from '../api/client'
import AppliedNowButton from '../components/AppliedNowButton.vue'
import DateInput from '../components/DateInput.vue'
import FieldCards from '../components/FieldCards.vue'
import FieldInput from '../components/FieldInput.vue'
import InfoTip from '../components/InfoTip.vue'
import PayBands from '../components/PayBands.vue'
import PayLine from '../components/PayLine.vue'
import StageHistoryCard from '../components/StageHistoryCard.vue'
import type { Pay } from '../payLine'
import { amount, applyBand, bandsKey, bandsSummary, readBands, showsBandsByDefault, visibleBandWarning } from '../pay'
import FilesPanel from '../components/FilesPanel.vue'
import JevPanel from '../components/JevPanel.vue'
import QaPanel from '../components/QaPanel.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { cleanPostingText, errorText, fmtDate, todayIso } from '../utils'

const props = defineProps<{ folder: string }>()
const app = useAppStore()
const router = useRouter()
const route = useRoute()

const detail = ref<SessionDetail | null>(null)
const loading = ref(false)
const saving = ref(false)
type SessionTab = 'overview' | 'files' | 'questions' | 'notes' | 'log'
const TABS: readonly SessionTab[] = ['overview', 'files', 'questions', 'notes', 'log']
const parseTab = (q: unknown): SessionTab => TABS.find((t) => t === q) ?? 'overview'
// Keep the active tab in ?tab=... so page refreshes (and direct links) stay on the same tab.
const tab = ref<SessionTab>(parseTab(route.query.tab))
watch(tab, (next) => {
  const current = parseTab(route.query.tab)
  if (next === current && (next !== 'overview' || !('tab' in route.query))) return
  const query = { ...route.query }
  if (next === 'overview') delete query.tab
  else query.tab = next
  void router.replace({ query })
})
watch(() => route.query.tab, (q) => {
  const next = parseTab(q)
  if (next !== tab.value) tab.value = next
})
const showPosting = ref(false)
const cleanedPosting = computed(() => cleanPostingText(detail.value?.session.posting.text ?? ''))
const postingDraft = ref<string | null>(null)
const postingEditor = ref<HTMLTextAreaElement | null>(null)
const postingSaving = ref(false)
const offerReextract = ref(false)
const canSavePosting = computed(() => Boolean(postingDraft.value?.trim()) && postingDraft.value !== detail.value?.session.posting.text)
const notesDraft = ref('')
const hasNotes = computed(() => notesDraft.value.trim().length > 0)
const notesSavingDots = ref(false)
let notesTimer: ReturnType<typeof setTimeout> | null = null
let notesDotsTimer: ReturnType<typeof setTimeout> | null = null
let notesSeq = 0
const NOTES_DOTS_MIN_MS = 650

const form = reactive<Row>({})
const original = reactive<Row>({})

// Reapplied_Date only shows once the tracker has that column (the row read back from Excel carries it).
const hasReappliedColumn = computed(() => Boolean(detail.value?.row && 'Reapplied_Date' in detail.value.row))
const columns = computed(() => [...(app.meta?.extracted_columns ?? []), ...(app.meta?.manual_columns ?? [])]
  .filter((c) => c !== 'Reapplied_Date' || hasReappliedColumn.value))
const dirty = computed(() => columns.value.filter((c) => (form[c] ?? null) !== (original[c] ?? null)))
// Pay bands (session.json only) are part of the same form: saved with the application's Save.
const bands = ref<PayBand[]>([])
const savedBands = ref<PayBand[]>([])
const bandsDirty = computed(() => bandsKey(bands.value) !== bandsKey(savedBands.value))
const saveCount = computed(() => dirty.value.length + (bandsDirty.value ? 1 : 0))
/** Why Save is greyed out (its hover tooltip); null when it can be clicked. */
const saveBlocked = computed(() => {
  if (saving.value) return 'Saving…'
  if (postingSaving.value) return 'Wait for the posting to finish saving'
  if (!saveCount.value) return 'Nothing to save: no changes since the last save'
  if (app.trackerLocked && dirty.value.length) return 'Close Excel first'
  return null
})
const readingBands = ref(false)
// One band or none: the card waits for "Add pay bands" (the bands are saved the same way).
const bandsOpened = ref(false)
const bandsShown = computed(() => bandsOpened.value || showsBandsByDefault(bands.value))
const folderPath = computed(() => {
  const base = app.settings?.paths.applications_dir ?? ''
  return base ? `${base}\\${props.folder}` : props.folder
})

function hydrate(d: SessionDetail) {
  detail.value = d
  notesDraft.value = d.session.notes ?? ''
  savedBands.value = d.session.pay_bands ?? []
  bands.value = savedBands.value.map((b) => ({ ...b }))
  bandsOpened.value = false
  fillForm(d)
}

function fillForm(d: SessionDetail) {
  const src: Row = d.row ?? d.session.review.values
  for (const c of columns.value) {
    const v = src[c] ?? null
    original[c] = v === null ? null : app.meta?.date_columns.includes(c) ? fmtDate(v) : v
    form[c] = original[c]
  }
}

// On a refresh or a direct link the column list can arrive after the application: fill the fields then.
watch(() => app.meta !== null, (ready) => {
  if (ready && detail.value) fillForm(detail.value)
})

function onNotesInput(ev: Event) {
  notesDraft.value = (ev.target as HTMLTextAreaElement).value
  if (notesTimer) clearTimeout(notesTimer)
  notesTimer = setTimeout(() => {
    void saveNotes()
  }, 500)
}

async function saveNotes() {
  if (!detail.value) return
  const text = notesDraft.value
  if (text === (detail.value.session.notes ?? '')) return
  const seq = ++notesSeq
  const startedAt = performance.now()
  if (notesDotsTimer) {
    clearTimeout(notesDotsTimer)
    notesDotsTimer = null
  }
  notesSavingDots.value = true
  try {
    const r = await api.setSessionNotes(props.folder, text)
    if (seq !== notesSeq) return
    detail.value.session.notes = r.notes
  } catch (e) {
    if (seq === notesSeq) app.toast(errorText(e), 'error')
  } finally {
    if (seq === notesSeq) {
      const remaining = Math.max(0, NOTES_DOTS_MIN_MS - (performance.now() - startedAt))
      notesDotsTimer = setTimeout(() => {
        if (seq === notesSeq) notesSavingDots.value = false
        notesDotsTimer = null
      }, remaining)
    }
  }
}

async function load() {
  loading.value = true
  try {
    hydrate(await api.session(props.folder))
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    loading.value = false
  }
}
onMounted(load)
watch(() => props.folder, () => {
  postingDraft.value = null
  offerReextract.value = false
  reResult.value = null
  void load()
})

async function saveWithRenameConfirmation(values?: Row, payBands?: PayBand[]) {
  const folder = props.folder
  const submit = (confirmed?: string) => values
    ? api.writeRow(folder, values, Object.keys(values), confirmed, payBands)
    : api.retryRow(folder, confirmed)
  let result
  try {
    result = await submit()
  } catch (e) {
    if (!(e instanceof ApiError) || !e.renameTo) throw e
    if (props.folder !== folder || !window.confirm(`Rename this application and save your changes?\n\nFrom: ${folder}\nTo: ${e.renameTo}\n\nHTP will move the folder and update its Excel link.`)) return
    result = await submit(e.renameTo)
  }
  if (props.folder !== folder) return
  if (result.folder !== folder) await router.replace({ name: 'session', params: { folder: result.folder } })
  return result
}

async function save() {
  if (!saveCount.value) return
  saving.value = true
  try {
    const values: Row = {}
    for (const c of dirty.value) values[c] = form[c] ?? null
    const payBands = bandsDirty.value ? bands.value : undefined
    const result = await saveWithRenameConfirmation(values, payBands)
    if (!result) return
    const { report, row, stages } = result
    const cells = Object.keys(report.written).length
    app.toast(payBands && !dirty.value.length ? 'Saved the pay bands' : `Saved ${cells} cell(s) to row ${report.row}${payBands ? ' and the pay bands' : ''}`, 'success')
    const pay_bands = payBands
      ? payBands.map((b) => ({ ...b, min: amount(b.min), max: amount(b.max) }))
      : savedBands.value
    if (detail.value?.session.folder === result.folder) {
      hydrate({
        ...detail.value,
        row,
        session: {
          ...detail.value.session,
          pay_bands,
          stages: stages ?? detail.value.session.stages,
          review: { ...detail.value.session.review, pending_write: null },
        },
      })
    }
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
    await load()
  } finally {
    saving.value = false
  }
}

async function retry() {
  saving.value = true
  try {
    const result = await saveWithRenameConfirmation()
    if (!result) return
    const { report } = result
    app.toast(`Pending write flushed: ${Object.keys(report.written).join(', ') || 'nothing to write'}`, 'success')
    const skipped = Object.keys(report.skipped)
    if (skipped.length) app.toast(`Not overwritten: ${skipped.join(', ')}`, 'info', 8000)
    await load()
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    saving.value = false
  }
}

function setField(c: string, v: RowValue) {
  form[c] = v
}

async function readBandsFromText() {
  readingBands.value = true
  try {
    const r = await readBands(form)
    bands.value = r.bands
    bandsOpened.value = true
    for (const note of r.notes) app.toast(note, 'info', 8000)
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    readingBands.value = false
  }
}

const warningFor = (c: string) => visibleBandWarning(c, form[c] ?? null, bands.value, bandsShown.value)

// ---- Compensation card: Visual (number line of the saved pay) or Edit (the fields) ----
type CompView = 'visual' | 'edit'
const COMP_VIEW_KEY = 'htp.compensationView'  // one choice for every application
const compView = ref<CompView>(localStorage.getItem(COMP_VIEW_KEY) === 'edit' ? 'edit' : 'visual')
watch(compView, (v) => localStorage.setItem(COMP_VIEW_KEY, v))
const LINE_COLUMNS = ['Comp_Min', 'Comp_Max', 'Comp_Currency', 'Comp_Period']
const text = (v: unknown) => (v === null || v === undefined || v === '' ? null : String(v))
const toPay = (min: unknown, max: unknown, currency: unknown, period: unknown, label: string | null = null): Pay =>
  ({ min: amount(min), max: amount(max), currency: text(currency), period: text(period), label })
// Saved values only: the line changes when the application is saved.
const savedPay = computed(() => toPay(original.Comp_Min, original.Comp_Max, original.Comp_Currency, original.Comp_Period))
const savedBandPays = computed(() => savedBands.value.map((b) => toPay(b.min, b.max, b.currency, b.period, b.label)))
const payStale = computed(() => bandsDirty.value || dirty.value.some((c) => LINE_COLUMNS.includes(c)))
const payLineEnds = computed<PayLineEnds>(() => detail.value?.session.pay_line ?? { min: null, max: null })
const savingLine = ref(false)
// The line's currency (one choice for every application) and the exchange rates, fetched once.
const PAY_CURRENCY_KEY = 'htp.payLineCurrency'
const MAIN_CURRENCIES = ['CAD', 'USD', 'EUR', 'GBP']
const payCurrency = ref(localStorage.getItem(PAY_CURRENCY_KEY) || 'CAD')
watch(payCurrency, (v) => localStorage.setItem(PAY_CURRENCY_KEY, v))
const fxRates = ref<FxRates | null>(null)
const fxLoading = ref(false)
let fxRequested = false
const currencyChoices = computed(() => {
  const rest = Object.keys(fxRates.value?.rates ?? {}).filter((c) => !MAIN_CURRENCIES.includes(c)).sort()
  const all = [...MAIN_CURRENCIES, ...rest]
  return all.includes(payCurrency.value) ? all : [...all, payCurrency.value]
})

async function loadRates() {
  if (fxRequested) return
  fxRequested = true
  fxLoading.value = true
  try {
    fxRates.value = await api.fxRates()
  } catch {
    // No rates: the line draws what is already in its currency and lists the rest.
  } finally {
    fxLoading.value = false
  }
}
watch(compView, (v) => v === 'visual' && void loadRates(), { immediate: true })

async function setPayLine(ends: PayLineEnds) {
  const folder = props.folder
  savingLine.value = true
  try {
    const saved = await api.setPayLine(folder, ends)
    if (detail.value?.session.folder === folder) detail.value.session.pay_line = saved
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    savingLine.value = false
  }
}

const deleting = ref(false)

async function deleteApplication() {
  const folder = props.folder
  if (deleting.value || folder !== detail.value?.session.folder) return
  if (!window.confirm(`Delete “${folder}”?\n\nThis moves the application folder, with all files inside it, to the Recycle Bin and removes its Excel tracker row.`)) return
  deleting.value = true
  try {
    const { warning } = await api.deleteSession(folder)
    if (notesTimer) clearTimeout(notesTimer)
    app.toast(warning ?? 'Application deleted.', warning ? 'info' : 'success', warning ? 15000 : 4000)
    if (props.folder === folder) await router.replace({ name: 'dashboard' })
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    deleting.value = false
  }
}

// ---- re-apply (one at most) ----
const showReapply = ref(false)
const reapplying = ref(false)
const reapplyDate = ref(todayIso())
const reappliedOn = computed(() => fmtDate(detail.value?.row?.Reapplied_Date ?? null))
/** History is only shown while it matches the Excel date (the cell can be edited or cleared). */
const reapplyHistory = computed(() => {
  const r = detail.value?.session.reapply
  return r && r.date === reappliedOn.value ? r : null
})
const reapplyBlocked = computed(() => {
  if (app.trackerLocked) return 'Close Excel first'
  if (!detail.value?.row) return 'No tracker row yet'
  if (!hasReappliedColumn.value) return 'The tracker has no Reapplied_Date column yet: close Excel and run python -m scripts.one_time.migrate_reapplied_date'
  if (!detail.value.row.Applied_Date) return 'Set Applied_Date first'
  if (reappliedOn.value) return `Already re-applied on ${reappliedOn.value}`
  if (dirty.value.length) return 'Save or undo your edits first'
  return null
})

function openReapply() {
  reapplyDate.value = todayIso()
  showReapply.value = true
}

async function confirmReapply() {
  const folder = props.folder
  if (reapplyBlocked.value || !reapplyDate.value) return
  reapplying.value = true
  try {
    const { report } = await api.reapply(folder, reapplyDate.value)
    showReapply.value = false
    const ghosted = report.written.Outcome === 'Ghosted'
    app.toast(
      ghosted ? `Re-applied on ${reapplyDate.value}; that was 21+ days ago, so Outcome is Ghosted.` : `Marked re-applied on ${reapplyDate.value}.`,
      ghosted ? 'info' : 'success',
      ghosted ? 10000 : 4000,
    )
    if (props.folder === folder) await load()
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    reapplying.value = false
  }
}

// ---- duplicate ----
/** Fields shown in the Duplicate panel; Requisition_ID first so a new req lands in the folder name. */
const DUPLICATE_FIELDS = [
  'Requisition_ID',
  'Organization',
  'Position_Title',
  'Posting_URL',
  'Applied_Date',
  'Application_Status',
  'Outcome',
  'Applied_Through',
  'Found_From',
] as const
const showDuplicate = ref(false)
const duplicating = ref(false)
const dupForm = reactive<Row>({})

function openDuplicate() {
  for (const c of DUPLICATE_FIELDS) {
    if (c === 'Applied_Date') dupForm[c] = todayIso()
    else if (c === 'Application_Status') dupForm[c] = 'Not Applied'
    else if (c === 'Outcome') dupForm[c] = 'Pending'
    else dupForm[c] = form[c] ?? null
  }
  showDuplicate.value = true
}

function setDupField(c: string, v: RowValue) {
  dupForm[c] = v
}

async function confirmDuplicate() {
  duplicating.value = true
  try {
    const values: Row = {}
    for (const c of DUPLICATE_FIELDS) values[c] = dupForm[c] ?? null
    const { session, report } = await api.duplicateSession(props.folder, values)
    app.toast(`Duplicated as ${session.folder} (row ${report.row})`, 'success')
    showDuplicate.value = false
    router.push({ name: 'session', params: { folder: session.folder } })
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    duplicating.value = false
  }
}

// ---- re-extract ----
const reextracting = ref(false)
const reUseJev = ref(true)
const reUseLlm = ref(true)
const reextractPanel = ref<HTMLElement | null>(null)
const reResult = ref<ReextractResponse | null>(null)
const reSelected = reactive<Record<string, boolean>>({})
const reChanged = computed(() => reResult.value?.diff.filter((d) => d.changed) ?? [])
const reChosen = computed(() => reChanged.value.filter((d) => reSelected[d.column]))
// The re-run's pay bands, offered like a column when they differ from the saved ones.
const BANDS_ROW = 'Pay bands'
const reBands = computed(() => reResult.value?.extraction.pay_bands ?? [])
const reBandsChanged = computed(() => Boolean(reResult.value) && bandsKey(reBands.value) !== bandsKey(savedBands.value))
const reBandsChosen = computed(() => reBandsChanged.value && Boolean(reSelected[BANDS_ROW]))
const reCount = computed(() => reChosen.value.length + (reBandsChosen.value ? 1 : 0))

async function reextract() {
  const folder = props.folder
  if (detail.value?.session.folder !== folder || postingDraft.value !== null) return
  reextracting.value = true
  reResult.value = null
  try {
    const r = await api.reextract(folder, reUseJev.value, reUseLlm.value)
    if (folder !== props.folder) return
    offerReextract.value = false
    reResult.value = r
    for (const k of Object.keys(reSelected)) delete reSelected[k]
    // A blank proposal usually means the run did not find the field, so blanking the cell is opt-in.
    for (const d of r.diff) if (d.changed) reSelected[d.column] = d.proposed !== null && d.proposed !== ''
    reSelected[BANDS_ROW] = (r.extraction.pay_bands ?? []).length > 0
    if (detail.value) {
      if (r.extraction.jev) detail.value.session.jev = r.extraction.jev
      if (r.extraction.llm) detail.value.session.llm = r.extraction.llm
    }
    for (const w of r.extraction.warnings) app.toast(w, 'info', 8000)
    if (!reChanged.value.length && !reBandsChanged.value) app.toast('Re-extraction matches the tracker row; nothing to apply.', 'success')
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    reextracting.value = false
  }
}

async function applyReextract() {
  if (!reCount.value) return
  saving.value = true
  try {
    const values: Row = {}
    for (const d of reChosen.value) values[d.column] = d.proposed
    const result = await saveWithRenameConfirmation(values, reBandsChosen.value ? reBands.value : undefined)
    if (!result) return
    const { report } = result
    app.toast(`Applied ${Object.keys(report.written).length} column(s) to row ${report.row}${reBandsChosen.value ? ' and the pay bands' : ''}`, 'success')
    reResult.value = null
    await load()
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
    await load()
  } finally {
    saving.value = false
  }
}

const cell = (v: DiffEntry['current']) => (v === null || v === undefined || v === '' ? '—' : String(v))

async function editPosting() {
  if (detail.value?.session.folder !== props.folder) return
  postingDraft.value = detail.value.session.posting.text
  showPosting.value = true
  await nextTick()
  postingEditor.value?.focus()
}

async function savePosting() {
  const folder = props.folder
  const text = postingDraft.value
  if (text === null || !canSavePosting.value || postingSaving.value || detail.value?.session.folder !== folder) return
  postingSaving.value = true
  try {
    const posting = await api.setSessionPosting(folder, text)
    if (props.folder !== folder || detail.value?.session.folder !== folder) return
    detail.value.session.posting = posting
    postingDraft.value = null
    reResult.value = null
    offerReextract.value = true
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    postingSaving.value = false
  }
}

function reextractUpdatedPosting() {
  reextractPanel.value?.scrollIntoView({ block: 'nearest' })
  void reextract()
}

async function copyPosting() {
  try {
    await navigator.clipboard.writeText(cleanedPosting.value)
    app.toast('Posting text copied.', 'success', 2000)
  } catch {
    app.toast('Could not copy the posting text.', 'error')
  }
}

async function copyPath() {
  try {
    await navigator.clipboard.writeText(folderPath.value)
    app.toast('Folder path copied.', 'success', 2000)
  } catch {
    app.toast(folderPath.value, 'info', 8000)
  }
}

async function openFolder() {
  try {
    await api.openFolder(props.folder)
  } catch (e) {
    app.toast(errorText(e), 'error')
  }
}

function onFilesChanged(v: FilesView) {
  if (!detail.value) return
  detail.value.session.files = v.files
  detail.value.session.upload_mode = v.upload_mode
  detail.value.session.upload_mode_source = v.upload_mode_source
}

function onQaChanged(v: QAView) {
  if (detail.value) detail.value.session.qa = v.qa
}

const tabLabel = (t: string) => {
  if (!detail.value) return t
  if (t === 'files') {
    const f = detail.value.session.files
    const total = f.inputs.length + f.finals.length + (f.combined ? 1 : 0)
    return `files (${total})`
  }
  if (t === 'questions') {
    const qs = detail.value.session.qa.questions
    const pending = qs.filter((q) => q.status === 'pending').length
    return `questions (${qs.length}${pending ? `, ${pending} pending` : ''})`
  }
  return t
}

const savingStages = ref(false)
const syncingStageStatus = ref(false)

async function syncStageStatus(stage: string, silent = false) {
  if (!detail.value || app.trackerLocked) return
  syncingStageStatus.value = true
  try {
    const result = await api.writeRow(props.folder, { Application_Status: stage }, ['Application_Status'])
    if (detail.value?.session.folder === result.folder) {
      hydrate({
        ...detail.value,
        row: result.row,
        session: {
          ...detail.value.session,
          stages: result.stages ?? detail.value.session.stages,
          review: { ...detail.value.session.review, pending_write: null },
        },
      })
    }
    if (!silent) app.toast(`Updated Application_Status to "${stage}"`, 'success')
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    syncingStageStatus.value = false
  }
}

async function saveStages(next: StageEntry[], syncToStatus: string | null) {
  savingStages.value = true
  try {
    const saved = await api.setSessionStages(props.folder, next)
    if (detail.value?.session.folder === props.folder) {
      detail.value = { ...detail.value, session: { ...detail.value.session, stages: saved } }
    }
    if (syncToStatus && !app.trackerLocked) {
      await syncStageStatus(syncToStatus, true)
      app.toast(`Saved stage history and updated Application_Status to "${syncToStatus}"`, 'success')
    } else {
      app.toast('Saved stage history', 'success')
    }
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    savingStages.value = false
  }
}

const savingFlags = ref(false)
async function toggleExcludeTimeMetrics(ev: Event) {
  if (!detail.value) return
  const next = (ev.target as HTMLInputElement).checked
  savingFlags.value = true
  try {
    const saved = await api.setSessionFlags(props.folder, { exclude_time_metrics: next })
    if (detail.value?.session.folder === props.folder) {
      detail.value = {
        ...detail.value,
        session: { ...detail.value.session, exclude_time_metrics: saved.exclude_time_metrics },
      }
    }
    app.toast(
      saved.exclude_time_metrics ? 'Excluded from time-period analytics' : 'Included in time-period analytics',
      'success',
      3000,
    )
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    savingFlags.value = false
  }
}

const pretty = (o: unknown) => JSON.stringify(o, null, 2)
</script>

<template>
  <div v-if="detail" class="space-y-4" :inert="deleting">
    <PageHeader back>
      <template #default>
        <h1 class="font-mono text-lg font-semibold">{{ folder }}</h1>
        <p class="text-xs text-slate-500">
          created {{ fmtDate(detail.session.created_at) }} · upload mode <span class="font-mono">{{ detail.session.upload_mode }}</span>
          <span v-if="detail.session.review.written_at"> · last Excel write {{ detail.session.review.written_at.slice(0, 16).replace('T', ' ') }}</span>
        </p>
        <p v-if="reappliedOn" class="text-xs text-slate-600">
          ↻ Re-applied {{ reappliedOn }}<template v-if="detail.row?.Applied_Date"> (first applied {{ fmtDate(detail.row.Applied_Date) }})</template>
          <template v-if="reapplyHistory"> · before: {{ reapplyHistory.previous_status ?? '—' }} / {{ reapplyHistory.previous_outcome ?? '—' }}<template v-if="reapplyHistory.previous_stages?.length"> · prior stages: {{ reapplyHistory.previous_stages.map((s) => s.stage).join(' → ') }}</template></template>
        </p>
      </template>
      <template #actions>
        <button type="button" class="btn-secondary toolbar-control text-red-700" :disabled="loading || saving || duplicating || postingSaving || reextracting || deleting || app.trackerLocked || folder !== detail.session.folder" :title="app.trackerLocked ? 'Close Excel first' : undefined" @click="deleteApplication">{{ deleting ? 'Deleting…' : 'Delete…' }}</button>
        <button class="btn-secondary toolbar-control" :disabled="Boolean(reapplyBlocked) || reapplying || saving" :title="reapplyBlocked ?? 'Mark that you applied to this role again'" @click="openReapply">Re-applied…</button>
        <button class="btn-secondary toolbar-control" :disabled="duplicating || app.trackerLocked" :title="app.trackerLocked ? 'Close Excel first' : undefined" @click="openDuplicate">Duplicate…</button>
        <button class="btn-secondary toolbar-control" @click="copyPath" title="Copy folder path">Copy path</button>
        <button type="button" class="btn-secondary toolbar-control inline-flex items-center gap-1.5" title="Open application folder in File Explorer" @click="openFolder">
          <svg class="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
          </svg>
          <span>Open folder</span>
        </button>
      </template>
    </PageHeader>

    <div v-if="showReapply" class="card space-y-3 border-indigo-200">
      <div class="flex items-baseline justify-between gap-2">
        <h3 class="font-semibold">Mark re-applied</h3>
        <button type="button" class="text-sm text-slate-500 hover:text-slate-800" :disabled="reapplying" @click="showReapply = false">Cancel</button>
      </div>
      <p class="text-sm text-slate-600">
        Keeps Applied_Date ({{ fmtDate(detail.row?.Applied_Date ?? null) }}) and sets Reapplied_Date. Status becomes <b>Applied</b> and Outcome <b>Pending</b>;
        the current values ({{ detail.row?.Application_Status || '—' }} / {{ detail.row?.Outcome || '—' }}) are kept as history. Days since applied and the Ghosted rule then count from the re-apply date.
      </p>
      <div class="flex flex-wrap items-end justify-between gap-3">
        <div>
          <label class="label" for="reapply-date">Reapplied date</label>
          <DateInput id="reapply-date" label="the re-apply date" :model-value="reapplyDate" :min="fmtDate(detail.row?.Applied_Date ?? null)" @update:model-value="(v) => (reapplyDate = v ?? '')" />
        </div>
        <button class="btn-primary" :disabled="reapplying || !reapplyDate || Boolean(reapplyBlocked)" :title="reapplyBlocked ?? undefined" @click="confirmReapply">{{ reapplying ? 'Saving…' : 'Mark re-applied' }}</button>
      </div>
    </div>

    <div v-if="showDuplicate" class="card space-y-3 border-indigo-200">
      <div class="flex items-baseline justify-between gap-2">
        <h3 class="font-semibold">Duplicate application <span class="text-xs font-normal text-slate-500">(new folder dated today)</span></h3>
        <button type="button" class="text-sm text-slate-500 hover:text-slate-800" :disabled="duplicating" @click="showDuplicate = false">Cancel</button>
      </div>
      <p class="text-sm text-slate-600">Copies posting + Jev/LLM into a new session. Files and questions start empty. Change Requisition_ID (and anything else) here for a same-role / different-req listing.</p>
      <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <FieldInput v-for="c in DUPLICATE_FIELDS" :key="c" :column="c" :model-value="dupForm[c] ?? null" @update:model-value="(v) => setDupField(c, v)" />
      </div>
      <div class="flex justify-end">
        <button class="btn-primary" :disabled="duplicating || app.trackerLocked" @click="confirmDuplicate">{{ duplicating ? 'Creating…' : 'Create duplicate' }}</button>
      </div>
    </div>

    <div v-if="detail.session.review.pending_write" class="flex items-center justify-between rounded-md bg-amber-50 p-3 text-sm text-amber-900">
      <span>Excel write pending for: <span class="font-mono">{{ Object.keys(detail.session.review.pending_write.values).join(', ') }}</span>. Close Excel, then retry.</span>
      <button class="btn-primary" :disabled="saving || postingSaving || app.trackerLocked" :title="app.trackerLocked ? 'Close Excel first' : undefined" @click="retry">Retry</button>
    </div>
    <div v-if="detail.row_error" class="rounded-md bg-red-50 p-3 text-sm text-red-800">Tracker could not be read: {{ detail.row_error }}</div>
    <div v-else-if="!detail.row" class="rounded-md bg-amber-50 p-3 text-sm text-amber-900">No row in the tracker for this folder yet. Saving will create one.</div>

    <nav class="flex gap-1 border-b border-slate-200 text-sm">
      <button
        v-for="t in TABS"
        :key="t"
        class="-mb-px border-b-2 px-3 py-2 capitalize"
        :class="[
          tab === t ? 'border-indigo-600' : 'border-transparent',
          t === 'notes' && hasNotes
            ? 'font-medium text-emerald-600 hover:text-emerald-700'
            : (tab === t ? 'text-indigo-700' : 'text-slate-500 hover:text-slate-800'),
        ]"
        @click="tab = t"
      >{{ tabLabel(t) }}</button>
    </nav>

    <section v-if="tab === 'overview'" class="space-y-4">
      <div class="space-y-4">
        <!-- One Save for every card; it floats under the navbar while the cards scroll by.
             Save sits on the left and pr-14 keeps the bar clear of App.vue's fixed "Scroll to top" button. -->
        <div class="sticky z-30 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-slate-200 bg-white/95 py-2 pl-4 pr-14 shadow-sm backdrop-blur" style="top: calc(var(--navbar-offset, 0px) + 0.5rem)">
          <button class="btn-primary" :disabled="Boolean(saveBlocked)" :title="saveBlocked ?? undefined" @click="save">{{ saving ? 'Saving…' : `Save ${saveCount ? `(${saveCount})` : ''}` }}</button>
          <h3 class="font-semibold">Tracker row <span class="text-xs font-normal text-slate-500">(values read from Excel; your edits overwrite)</span></h3>
        </div>
        <FieldCards :columns="columns" :replaced="compView === 'visual' ? ['Compensation'] : []">
          <template #actions="{ card }">
            <AppliedNowButton v-if="card === 'Application Details'" save-with="Save" @set="setField" />
            <div v-else-if="card === 'Compensation'" class="flex items-center gap-2">
              <select v-if="compView === 'visual'" v-model="payCurrency" class="input h-7 w-auto py-0 text-xs" aria-label="Currency on the line" title="Currency the line is drawn in; other currencies are converted">
                <option v-for="c in currencyChoices" :key="c" :value="c">{{ c }}</option>
              </select>
              <div class="inline-flex overflow-hidden rounded-md border border-slate-300 text-xs font-medium" role="group" aria-label="Show pay as">
                <button
                  v-for="v in (['visual', 'edit'] as const)"
                  :key="v"
                  type="button"
                  class="px-2.5 py-1"
                  :class="compView === v ? 'bg-indigo-600 text-white' : 'bg-white text-slate-600 hover:bg-slate-100'"
                  :aria-pressed="compView === v"
                  @click="compView = v"
                >{{ v === 'visual' ? 'Visual' : 'Edit' }}</button>
              </div>
            </div>
          </template>
          <template #body>
            <PayLine
              :comp="savedPay"
              :bands="savedBandPays"
              :ends="payLineEnds"
              :saving="savingLine"
              :stale="payStale"
              :currency="payCurrency"
              :rates="fxRates"
              :rates-loading="fxLoading"
              @set-ends="setPayLine"
            />
          </template>
          <template #field="{ column: c }">
            <FieldInput
              :column="c"
              :model-value="form[c] ?? null"
              :hint="dirty.includes(c) ? '• edited' : undefined"
              :warning="warningFor(c)"
              :add-bands="!bandsShown"
              @update:model-value="(v) => setField(c, v)"
              @add-bands="bandsOpened = true"
            />
          </template>
          <template #bands>
            <PayBands
              v-if="bandsShown"
              v-model="bands"
              :edited="bandsDirty"
              :reading="readingBands"
              :can-read="Boolean(String(form.Compensation ?? '').trim())"
              @apply="(b) => applyBand(b, setField)"
              @read="readBandsFromText"
            />
          </template>
        </FieldCards>
      </div>

      <StageHistoryCard
        :stages="detail.session.stages ?? []"
        :status="text(original.Application_Status)"
        :applied-date="text(original.Applied_Date)"
        :saving="savingStages"
        :syncing-status="syncingStageStatus"
        @save="saveStages"
        @sync-status="syncStageStatus"
      />

      <div class="card flex flex-wrap items-center gap-2 py-2.5 text-xs">
        <label class="inline-flex cursor-pointer items-center gap-2 text-slate-700">
          <input
            type="checkbox"
            class="accent-indigo-600"
            :checked="Boolean(detail.session.exclude_time_metrics)"
            :disabled="savingFlags"
            @change="toggleExcludeTimeMetrics"
          />
          Exclude from time-period analytics (avg applications/day, busiest apply day, week/month submission chart)
        </label>
        <InfoTip text="Saved in session.json · still counted in totals and the Outcome funnel" />
      </div>

      <div ref="reextractPanel" class="card space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-1.5">
            <h3 class="font-semibold">Re-extract</h3>
            <InfoTip text="Run the selected services on the stored posting, then review differences" />
          </div>
          <div class="flex items-center gap-3 text-sm">
            <label class="flex items-center gap-1"><input v-model="reUseJev" type="checkbox" /> Jev</label>
            <label class="flex items-center gap-1"><input v-model="reUseLlm" type="checkbox" /> {{ app.modelProviderLabel }}</label>
            <button class="btn-secondary" :disabled="reextracting || saving || postingDraft !== null" @click="reextract">{{ reextracting ? 'Extracting…' : 'Re-extract' }}</button>
          </div>
        </div>
        <template v-if="reResult">
          <p v-if="!reChanged.length && !reBandsChanged" class="text-sm text-slate-500">No differences against the tracker row.</p>
          <template v-else>
            <table class="w-full text-sm">
              <thead class="text-left text-xs uppercase text-slate-500">
                <tr><th class="w-8 py-1"></th><th class="py-1">Column</th><th class="py-1">Tracker</th><th class="py-1">Proposed</th></tr>
              </thead>
              <tbody>
                <tr v-for="d in reChanged" :key="d.column" class="border-t border-slate-100">
                  <td class="py-1"><input v-model="reSelected[d.column]" type="checkbox" /></td>
                  <td class="py-1 font-mono text-xs">{{ d.column }}</td>
                  <td class="py-1 text-slate-500">{{ cell(d.current) }}</td>
                  <td class="py-1" :class="reSelected[d.column] ? 'font-medium text-emerald-700' : ''">{{ cell(d.proposed) }}</td>
                </tr>
                <tr v-if="reBandsChanged" class="border-t border-slate-100">
                  <td class="py-1"><input v-model="reSelected[BANDS_ROW]" type="checkbox" aria-label="Apply the re-extracted pay bands" /></td>
                  <td class="py-1 font-mono text-xs">{{ BANDS_ROW }}</td>
                  <td class="py-1 text-slate-500">{{ cell(bandsSummary(savedBands)) }}</td>
                  <td class="py-1" :class="reSelected[BANDS_ROW] ? 'font-medium text-emerald-700' : ''">{{ cell(bandsSummary(reBands)) }}</td>
                </tr>
              </tbody>
            </table>
            <div class="flex items-center justify-end gap-3">
              <span class="text-xs text-slate-500">Selected columns overwrite the tracker cell. Ticking a “—” clears it.</span>
              <button class="btn-primary" :disabled="saving || postingDraft !== null || !reCount || app.trackerLocked" :title="app.trackerLocked ? 'Close Excel first' : undefined" @click="applyReextract">Apply {{ reCount ? `(${reCount})` : '' }}</button>
            </div>
          </template>
        </template>
      </div>

      <div class="card space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <button type="button" class="text-sm font-semibold" :aria-expanded="showPosting" :disabled="postingDraft !== null" @click="showPosting = !showPosting">{{ showPosting ? '▾' : '▸' }} Posting text<span v-if="detail.session.posting.url" class="ml-2 text-xs font-normal text-slate-500">{{ detail.session.posting.url }}</span></button>
          <div v-if="postingDraft === null" class="flex gap-2">
            <button type="button" class="btn-secondary" :disabled="reextracting || postingSaving" @click="editPosting">Edit posting</button>
            <button type="button" class="btn-secondary" @click="copyPosting">Copy all</button>
          </div>
        </div>
        <form v-if="postingDraft !== null" class="space-y-2" @submit.prevent="savePosting">
          <label class="block">
            <span class="label">Edit posting text</span>
            <textarea ref="postingEditor" v-model="postingDraft" rows="12" class="input resize-y font-mono text-xs" :readonly="postingSaving" required />
          </label>
          <div class="flex justify-end gap-2">
            <button type="button" class="btn-secondary" :disabled="postingSaving" @click="postingDraft = null">Cancel</button>
            <button type="submit" class="btn-primary" :disabled="!canSavePosting || postingSaving || saving">{{ postingSaving ? 'Saving…' : 'Save posting' }}</button>
          </div>
        </form>
        <template v-else>
          <div v-if="offerReextract" class="flex flex-wrap items-center justify-between gap-2 rounded-md bg-indigo-50 p-3 text-sm text-indigo-900">
            <p role="status">Posting saved. Re-extract to review possible updates to the tracker fields.</p>
            <div class="flex gap-2">
              <button type="button" class="btn-primary" :disabled="reextracting || saving" @click="reextractUpdatedPosting">Re-extract now</button>
              <button type="button" class="btn-secondary" @click="offerReextract = false">Dismiss</button>
            </div>
          </div>
          <pre v-if="showPosting" class="scroll-pane max-h-96 whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs">{{ cleanedPosting }}</pre>
        </template>
      </div>
    </section>

    <section v-else-if="tab === 'files'">
      <FilesPanel :folder="folder" @changed="onFilesChanged" />
    </section>

    <section v-else-if="tab === 'questions'">
      <QaPanel :folder="folder" @changed="onQaChanged" />
    </section>

    <section v-else-if="tab === 'notes'" class="space-y-1">
      <div class="flex h-4 items-center justify-start pl-1">
        <span
          v-if="notesSavingDots"
          class="inline-flex items-center gap-1"
          role="status"
          aria-label="Saving notes"
        >
          <span class="notes-save-dot" style="animation-delay: 0ms" />
          <span class="notes-save-dot" style="animation-delay: 140ms" />
          <span class="notes-save-dot" style="animation-delay: 280ms" />
        </span>
      </div>
      <textarea
        class="input min-h-[28rem] w-full resize-y font-normal"
        :value="notesDraft"
        placeholder=""
        @input="onNotesInput"
        @blur="saveNotes"
      />
    </section>

    <section v-else-if="tab === 'log'" class="grid gap-4 lg:grid-cols-2">
      <JevPanel v-if="detail.session.jev" :jev="detail.session.jev" :derived="detail.session.jev.derived" :warnings="detail.session.jev.derived.warnings" />
      <div class="card space-y-2">
        <h3 class="font-semibold">LLM <span v-if="detail.session.llm" class="text-xs font-normal text-slate-500">{{ detail.session.llm.model }} · {{ pretty(detail.session.llm.usage) }}</span></h3>
        <pre v-if="detail.session.llm" class="scroll-pane max-h-80 rounded bg-slate-50 p-3 text-xs">{{ pretty(detail.session.llm.output) }}</pre>
        <p v-else class="text-sm text-slate-500">No LLM call recorded.</p>
      </div>
      <div class="card lg:col-span-2">
        <h3 class="mb-2 font-semibold">Raw Jev answers</h3>
        <pre class="scroll-pane max-h-80 rounded bg-slate-50 p-3 text-xs">{{ pretty(detail.session.jev?.answers ?? null) }}</pre>
      </div>
    </section>
  </div>
  <div v-else class="space-y-4">
    <PageHeader title="Application" back />
    <p class="text-sm text-slate-500">{{ loading ? 'Loading…' : 'Session not found.' }}</p>
  </div>
</template>

<style scoped>
.notes-save-dot {
  display: inline-block;
  width: 0.375rem;
  height: 0.375rem;
  border-radius: 9999px;
  background-color: rgb(16 185 129);
  animation: notes-dot-bounce 0.65s ease-in-out infinite;
}

@keyframes notes-dot-bounce {
  0%, 80%, 100% {
    transform: translateY(0);
    opacity: 0.45;
  }
  40% {
    transform: translateY(-4px);
    opacity: 1;
  }
}
</style>
