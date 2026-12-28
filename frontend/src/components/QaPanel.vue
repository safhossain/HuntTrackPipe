<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  api,
  type BankReviewResponse,
  type Limit,
  type QAView,
  type Question,
  type SalaryResearchResponse,
  type SimilarCheckResponse,
} from '../api/client'
import { useAppStore } from '../stores/app'
import { errorText } from '../utils'

const props = defineProps<{ folder: string }>()
const emit = defineEmits<{ changed: [view: QAView] }>()
const app = useAppStore()

const view = ref<QAView | null>(null)
const busy = ref<string | null>(null)
const fallbackNotices = ref<string[]>([])

// add form + live similarity scan
const newText = ref('')
const onePerLine = ref(false)
const newLimitUnit = ref<'chars' | 'words' | ''>('')
const newLimitValue = ref<number | null>(null)
const addSimilar = ref<SimilarCheckResponse | null>(null)
let addSimTimer: ReturnType<typeof setTimeout> | null = null

// per-question editing state
const editing = reactive<Record<string, { text: string; unit: 'chars' | 'words' | ''; value: number | null }>>({})
const drafts = reactive<Record<string, string>>({}) // answer textareas
const feedback = reactive<Record<string, string>>({})
const showFeedback = reactive<Record<string, boolean>>({})

// per-question similarity drawer
const similarResults = reactive<Record<string, SimilarCheckResponse | null>>({})

// per-question "Add to Q&A Bank" drawer
interface BankDraftState {
  review: BankReviewResponse | null
  loading: boolean
  question: string
  answer: string
  voice_sample: boolean
  tags: string
  mode: 'plan_b' | 'plan_c'
}
const bankPanels = reactive<Record<string, BankDraftState>>({})

// per-question Salary Expectation drawer
interface SalaryPanelState {
  data: SalaryResearchResponse | null
  loading: boolean
  applying: boolean
}
const salaryPanels = reactive<Record<string, SalaryPanelState>>({})

const SALARY_RE = /\b(?:salary|compensation|desired\s+pay|expected\s+pay|pay\s+expectation|pay\s+range|hourly\s+rate|total\s+comp)\b/i
const isSalaryQuestion = (text: string) => SALARY_RE.test(text)

const questions = computed(() => view.value?.qa.questions ?? [])
const pending = computed(() => questions.value.filter((q) => q.status === 'pending'))
const dirtyAnswers = computed(() => questions.value.filter((q) => (drafts[q.id] ?? q.answer ?? '') !== (q.answer ?? '')))
const bankedIds = computed(() => new Set(view.value?.banked_question_ids ?? []))

function recordFallback(note: string | null | undefined) {
  if (!note) return
  if (!fallbackNotices.value.includes(note)) fallbackNotices.value.push(note)
}

/** Merge server QA into local state. Only overwrite answer drafts listed in
 * ``overwriteDraftIds`` (or all on first load). Unsaved typing in other
 * question boxes is preserved across Save / Answer / Regenerate. */
function apply(v: QAView, overwriteDraftIds: string[] | 'all' = 'all') {
  const prevAnswers = Object.fromEntries((view.value?.qa.questions ?? []).map((q) => [q.id, q.answer ?? '']))
  view.value = v
  const keep = new Set(v.qa.questions.map((q) => q.id))
  for (const id of Object.keys(drafts)) {
    if (!keep.has(id)) delete drafts[id]
  }
  for (const q of v.qa.questions) {
    const server = q.answer ?? ''
    const prevServer = prevAnswers[q.id] ?? ''
    const force = overwriteDraftIds === 'all' || overwriteDraftIds.includes(q.id)
    const dirty = drafts[q.id] !== undefined && drafts[q.id] !== prevServer
    if (force || drafts[q.id] === undefined || !dirty) {
      drafts[q.id] = server
    }
  }
  emit('changed', v)
  for (const fb of v.fallback_notes ?? []) recordFallback(fb)
  for (const w of v.warnings) app.toast(w, 'info', 8000)
}

async function run(label: string, fn: () => Promise<QAView>, okMsg?: string, overwriteDraftIds: string[] | 'all' = []) {
  busy.value = label
  try {
    apply(await fn(), overwriteDraftIds)
    if (okMsg) app.toast(okMsg, 'success', 3000)
  } catch (e) {
    app.toast(errorText(e), 'error', 12000)
  } finally {
    busy.value = null
  }
}

onMounted(async () => {
  try {
    apply(await api.qa(props.folder), 'all')
  } catch (e) {
    app.toast(errorText(e), 'error')
  }
})

onBeforeUnmount(() => {
  if (addSimTimer) clearTimeout(addSimTimer)
})

watch(newText, (val) => {
  if (addSimTimer) clearTimeout(addSimTimer)
  const trimmed = val.trim()
  if (trimmed.length < 12) {
    addSimilar.value = null
    return
  }
  addSimTimer = setTimeout(async () => {
    try {
      const res = await api.qaBankSimilar({ text: trimmed, top_k: 3, min_score: 0.2 })
      recordFallback(res.fallback_reason)
      addSimilar.value = res.matches.length ? res : null
    } catch {
      /* ignore background scan errors */
    }
  }, 450)
})

function limitFrom(unit: 'chars' | 'words' | '', value: number | null): Limit | null {
  return unit && value && value > 0 ? { unit, value } : null
}

async function add() {
  const lines = onePerLine.value ? newText.value.split(/\r?\n/) : [newText.value]
  const items = lines.map((t) => t.trim()).filter(Boolean).map((text) => ({ text, limit: limitFrom(newLimitUnit.value, newLimitValue.value) }))
  if (!items.length) return
  await run('add', () => api.addQuestions(props.folder, items), `Added ${items.length} question(s)`, [])
  newText.value = ''
  addSimilar.value = null
}

function startEdit(q: Question) {
  editing[q.id] = { text: q.text, unit: q.limit?.unit ?? '', value: q.limit?.value ?? null }
}
async function saveEdit(q: Question) {
  const e = editing[q.id]
  if (!e) return
  const limit = limitFrom(e.unit, e.value)
  await run(`edit-${q.id}`, () => api.updateQuestion(props.folder, q.id, { text: e.text, limit, clear_limit: !limit }), undefined, [])
  delete editing[q.id]
}
const cancelEdit = (q: Question) => delete editing[q.id]

const saveAnswer = (q: Question) =>
  run(`answer-${q.id}`, () => api.updateQuestion(props.folder, q.id, { answer: drafts[q.id] ?? '' }), 'Answer saved', [q.id])
const remove = (q: Question) => {
  if (!confirm(`Delete this question?\n\n${q.text}`)) return
  return run(`del-${q.id}`, () => api.deleteQuestion(props.folder, q.id), undefined, [])
}
const answerPending = () => {
  const ids = pending.value.map((q) => q.id)
  return run('answer', () => api.answerQuestions(props.folder, null), `Answered ${ids.length} question(s)`, ids)
}
const answerOne = (q: Question) => run(`gen-${q.id}`, () => api.answerQuestions(props.folder, [q.id]), undefined, [q.id])
const regenerate = (q: Question) =>
  run(`gen-${q.id}`, () => api.regenerate(props.folder, q.id, (feedback[q.id] ?? '').trim() || null), 'Regenerated', [q.id]).then(() => {
    showFeedback[q.id] = false
  })

async function move(i: number, dir: -1 | 1) {
  const order = questions.value.map((q) => q.id)
  const j = i + dir
  if (j < 0 || j >= order.length) return
  ;[order[i], order[j]] = [order[j]!, order[i]!]
  await run('order', () => api.reorderQuestions(props.folder, order), undefined, [])
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    app.toast('Copied.', 'success', 1500)
  } catch {
    app.toast('Clipboard blocked; select the text and copy manually.', 'error')
  }
}

async function checkSimilar(q: Question) {
  if (similarResults[q.id]) {
    delete similarResults[q.id]
    return
  }
  busy.value = `sim-${q.id}`
  try {
    const res = await api.qaBankSimilar({ text: q.text, top_k: 4, min_score: 0.1 })
    recordFallback(res.fallback_reason)
    similarResults[q.id] = res
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    busy.value = null
  }
}

async function openBankPanel(q: Question, modeOverride?: 'plan_b' | 'plan_c') {
  const currentAnswer = (drafts[q.id] ?? q.answer ?? '').trim()
  if (!currentAnswer) {
    app.toast('Write or generate an answer before adding it to the Q&A Bank.', 'info')
    return
  }
  const mode: 'plan_b' | 'plan_c' = modeOverride ?? (view.value?.review_mode === 'plan_c' ? 'plan_c' : 'plan_b')
  bankPanels[q.id] = {
    review: null,
    loading: true,
    question: q.text,
    answer: currentAnswer,
    voice_sample: false,
    tags: '',
    mode,
  }
  try {
    const res = await api.qaBankReview({ question: q.text, answer: currentAnswer, mode })
    recordFallback(res.similarity_fallback_reason)
    recordFallback(res.review_fallback_reason)
    bankPanels[q.id] = {
      review: res,
      loading: false,
      question: q.text,
      answer: res.redacted_answer,
      voice_sample: bankPanels[q.id]?.voice_sample ?? false,
      tags: bankPanels[q.id]?.tags ?? '',
      mode,
    }
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
    delete bankPanels[q.id]
  }
}

function closeBankPanel(qid: string) {
  delete bankPanels[qid]
}

async function saveToBank(q: Question) {
  const panel = bankPanels[q.id]
  if (!panel || !panel.question.trim() || !panel.answer.trim()) return
  busy.value = `bank-${q.id}`
  try {
    const tags = panel.tags.split(',').map((t) => t.trim()).filter(Boolean)
    await api.upsertBankEntry({
      question: panel.question,
      answer: panel.answer,
      voice_sample: panel.voice_sample,
      tags,
      source_folder: props.folder,
      source_question_id: q.id,
    })
    delete bankPanels[q.id]
    apply(await api.qa(props.folder), [])
    app.toast('Saved to Q&A Bank.', 'success', 3000)
  } catch (e) {
    app.toast(errorText(e), 'error', 10000)
  } finally {
    busy.value = null
  }
}

async function openSalaryPanel(q: Question, research = false) {
  salaryPanels[q.id] = {
    data: salaryPanels[q.id]?.data ?? null,
    loading: true,
    applying: false,
  }
  try {
    const res = await api.salaryExpectation(props.folder, { question_id: q.id, research })
    recordFallback(res.fallback_reason)
    salaryPanels[q.id] = { data: res, loading: false, applying: false }
    for (const w of res.warnings) app.toast(w, 'info', 8000)
  } catch (e) {
    app.toast(errorText(e), 'error', 12000)
    if (!salaryPanels[q.id]?.data) delete salaryPanels[q.id]
    else salaryPanels[q.id]!.loading = false
  }
}

function closeSalaryPanel(qid: string) {
  delete salaryPanels[qid]
}

function useSalaryInDraft(q: Question, text: string) {
  drafts[q.id] = text
  app.toast('Copied salary answer into draft. Click Save answer to persist.', 'info', 4000)
}

async function applySalaryEstimate(q: Question) {
  const data = salaryPanels[q.id]?.data
  if (!data || data.min == null || data.max == null || !data.currency || !data.period) return
  salaryPanels[q.id]!.applying = true
  try {
    await api.applySalaryEstimate(props.folder, {
      min: data.min,
      max: data.max,
      currency: data.currency,
      period: data.period,
    })
    app.toast('Saved Estimated compensation to tracker and pay bands.', 'success', 4000)
  } catch (e) {
    app.toast(errorText(e), 'error', 12000)
  } finally {
    if (salaryPanels[q.id]) salaryPanels[q.id]!.applying = false
  }
}

function fmtMoney(n: number | null, cur: string | null, per: string | null) {
  if (n == null) return ''
  const s = Math.round(n).toLocaleString()
  return `${cur ? cur + ' ' : ''}$${s}${per === 'Hour' ? '/hr' : per === 'Year' ? '/yr' : ''}`
}

function measure(text: string, limit: Limit | null) {
  if (!limit) return `${text.length} chars · ${text.trim() ? text.trim().split(/\s+/).length : 0} words`
  const n = limit.unit === 'chars' ? text.length : text.trim() ? text.trim().split(/\s+/).length : 0
  return `${n} / ${limit.value} ${limit.unit}`
}
function over(text: string, limit: Limit | null) {
  if (!limit) return false
  const n = limit.unit === 'chars' ? text.length : text.trim() ? text.trim().split(/\s+/).length : 0
  return n > limit.value
}
const answersUrl = computed(() => (view.value?.answers_md ? api.downloadUrl(props.folder, view.value.answers_md, true) : null))
</script>

<template>
  <div v-if="view" class="space-y-4">
    <div v-if="!view.candidate_context_exists" class="rounded-md bg-amber-50 p-3 text-sm text-amber-900">
      <p class="font-medium">Candidate context missing.</p>
      <p>Answers are written only from facts you provide. Create <span class="font-mono">{{ view.candidate_context_path }}</span> as plain text (background, education, work and projects with concrete results, skills and tools, what you are looking for and why). It is read fresh on every call, so you can refine it any time. You can still add questions now.</p>
    </div>

    <!-- Visible fallback notice banner -->
    <div v-if="fallbackNotices.length" class="rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
      <div class="flex items-start justify-between gap-2">
        <div class="space-y-1">
          <p class="font-semibold">Fallback active</p>
          <p v-for="(note, idx) in fallbackNotices" :key="idx">• {{ note }}</p>
        </div>
        <button type="button" class="text-amber-700 hover:underline" @click="fallbackNotices = []">Dismiss</button>
      </div>
    </div>

    <!-- add -->
    <div class="card space-y-2">
      <h3 class="font-semibold">Add question<span v-if="onePerLine">s</span></h3>
      <textarea v-model="newText" class="input min-h-20 font-normal" :rows="onePerLine ? 4 : 2" :placeholder="onePerLine ? 'One question per line…' : 'Paste the question from the application form…'" />

      <!-- Live similarity preview while adding -->
      <div v-if="addSimilar && addSimilar.matches.length" class="rounded-md border border-indigo-200 bg-indigo-50/70 p-2.5 text-xs space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="font-medium text-indigo-900">
            Similar Q&amp;A found in bank ({{ addSimilar.matches.length }} · {{ addSimilar.backend_used }})
          </span>
          <span v-if="addSimilar.fallback_reason" class="rounded bg-amber-100 px-1.5 py-0.5 text-amber-900">TF-IDF fallback</span>
        </div>
        <div v-for="m in addSimilar.matches" :key="m.entry.id" class="rounded border border-indigo-100 bg-white p-2 space-y-1">
          <div class="flex items-center gap-1.5">
            <span class="font-mono text-indigo-700">{{ Math.round(m.score * 100) }}%</span>
            <span v-if="m.entry.voice_sample" class="rounded bg-amber-100 px-1.5 py-0.5 text-amber-900">Voice</span>
            <span class="font-medium text-slate-800 truncate flex-1">{{ m.entry.question }}</span>
            <button type="button" class="btn-secondary px-2 py-0.5 text-xs" @click="copy(m.entry.answer)">Copy</button>
          </div>
          <p class="line-clamp-2 whitespace-pre-wrap text-slate-600">{{ m.entry.answer }}</p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-3 text-sm">
        <label class="flex items-center gap-1"><input v-model="onePerLine" type="checkbox" /> one per line</label>
        <label class="flex items-center gap-1">
          limit
          <select v-model="newLimitUnit" class="input w-auto">
            <option value="chars">characters</option>
            <option value="">none</option>
            <option value="words">words</option>
          </select>
          <input v-model.number="newLimitValue" type="number" min="1" class="input w-24" :disabled="!newLimitUnit" placeholder="max" />
        </label>
        <button class="btn-primary ml-auto" :disabled="!!busy || !newText.trim()" @click="add">Add</button>
      </div>
    </div>

    <!-- toolbar -->
    <div class="flex flex-wrap items-center gap-2 text-sm">
      <button class="btn-primary" :disabled="!!busy || !pending.length || !view.candidate_context_exists" @click="answerPending" :title="view.candidate_context_exists ? `Answer every pending question with ${app.modelProviderLabel}` : 'Create the candidate context file first'">
        {{ busy === 'answer' ? 'Answering…' : `Answer pending (${pending.length})` }}
      </button>
      <a v-if="answersUrl" :href="answersUrl" target="_blank" class="btn-secondary">Open answers.md</a>
      <span class="ml-auto text-xs text-slate-500">
        <template v-if="view.organization || view.title">for {{ [view.organization, view.title].filter(Boolean).join(' · ') }} · </template>
        <template v-if="view.qa.usage.input_tokens">{{ view.qa.usage.input_tokens }} in / {{ view.qa.usage.output_tokens ?? 0 }} out tokens total</template>
        <template v-else>no model calls yet</template>
      </span>
    </div>

    <!-- list -->
    <p v-if="!questions.length" class="text-sm text-slate-500">No questions yet.</p>
    <div v-for="(q, i) in questions" :key="q.id" class="card space-y-2">
      <div class="flex items-start gap-2">
        <span class="mt-0.5 w-6 shrink-0 text-right text-xs text-slate-400">{{ i + 1 }}.</span>
        <div class="min-w-0 flex-1">
          <template v-if="editing[q.id]">
            <textarea v-model="editing[q.id]!.text" class="input" rows="2" />
            <div class="mt-1 flex flex-wrap items-center gap-2 text-xs">
              limit
              <select v-model="editing[q.id]!.unit" class="input w-auto">
                <option value="chars">characters</option>
                <option value="">none</option>
                <option value="words">words</option>
              </select>
              <input v-model.number="editing[q.id]!.value" type="number" min="1" class="input w-24" :disabled="!editing[q.id]!.unit" />
              <button class="btn-primary" :disabled="!!busy || !editing[q.id]!.text.trim()" @click="saveEdit(q)">Save</button>
              <button class="btn-secondary" @click="cancelEdit(q)">Cancel</button>
            </div>
          </template>
          <template v-else>
            <p class="text-sm font-medium">{{ q.text }}</p>
            <p class="text-xs text-slate-500">
              <span class="chip" :class="q.status === 'answered' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-600'">{{ q.status }}</span>
              <span v-if="bankedIds.has(q.id)" class="chip ml-1 bg-indigo-100 text-indigo-800">In Bank</span>
              <span v-if="q.limit" class="ml-1">max {{ q.limit.value }} {{ q.limit.unit }}</span>
              <span v-else class="ml-1">no limit</span>
              <span v-if="q.model" class="ml-1">· {{ q.model }}</span>
              <span v-if="q.answered_at" class="ml-1">· {{ q.answered_at.slice(0, 16).replace('T', ' ') }}</span>
            </p>
          </template>
        </div>
        <div class="flex shrink-0 items-center gap-1">
          <button class="btn-secondary px-2" :disabled="!!busy || i === 0" title="Move up" @click="move(i, -1)">▲</button>
          <button class="btn-secondary px-2" :disabled="!!busy || i === questions.length - 1" title="Move down" @click="move(i, 1)">▼</button>
          <button v-if="!editing[q.id]" class="btn-secondary" :disabled="!!busy" @click="startEdit(q)">Edit</button>
          <button class="btn-secondary px-2 text-red-600 hover:bg-red-50" :disabled="!!busy" title="Delete" @click="remove(q)">✕</button>
        </div>
      </div>

      <div v-if="q.note" class="rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">{{ q.note }}</div>

      <textarea v-model="drafts[q.id]" class="input min-h-24 font-normal" :class="over(drafts[q.id] ?? '', q.limit) && 'border-red-400'" rows="4" :placeholder="q.status === 'pending' ? 'No answer yet. Click Answer, or type your own.' : ''" />

      <div class="flex flex-wrap items-center gap-2 text-xs">
        <span :class="over(drafts[q.id] ?? '', q.limit) ? 'font-medium text-red-600' : 'text-slate-500'">{{ measure(drafts[q.id] ?? '', q.limit) }}</span>
        <span class="ml-auto" />
        <button type="button" class="btn-secondary" :disabled="!!busy" @click="checkSimilar(q)">
          {{ similarResults[q.id] ? 'Hide similar' : 'Similar' }}
        </button>
        <button
          type="button"
          class="btn-secondary"
          :class="isSalaryQuestion(q.text) ? 'border-indigo-300 bg-indigo-50 text-indigo-800' : undefined"
          :disabled="!!busy"
          @click="openSalaryPanel(q, false)"
        >
          {{ isSalaryQuestion(q.text) ? 'Salary range…' : 'Salary…' }}
        </button>
        <button
          v-if="(drafts[q.id] ?? '').trim()"
          type="button"
          class="btn-secondary"
          :disabled="!!busy"
          @click="openBankPanel(q)"
        >
          {{ bankedIds.has(q.id) ? 'Update Bank…' : 'Add to Bank…' }}
        </button>
        <button v-if="dirtyAnswers.some((d) => d.id === q.id)" class="btn-primary" :disabled="!!busy" @click="saveAnswer(q)">Save answer</button>
        <button class="btn-secondary" :disabled="!!busy || !(drafts[q.id] ?? '').trim()" @click="copy(drafts[q.id] ?? '')">Copy</button>
        <button v-if="q.status === 'pending'" class="btn-secondary" :disabled="!!busy || !view.candidate_context_exists" @click="answerOne(q)">{{ busy === `gen-${q.id}` ? 'Answering…' : 'Answer' }}</button>
        <template v-else>
          <button class="btn-secondary" :disabled="!!busy || !view.candidate_context_exists" @click="showFeedback[q.id] = !showFeedback[q.id]">Regenerate…</button>
        </template>
      </div>

      <div v-if="showFeedback[q.id]" class="flex gap-2">
        <input v-model="feedback[q.id]" class="input" placeholder="Optional feedback, e.g. 'mention the Kafka project, less formal'" @keydown.enter="regenerate(q)" />
        <button class="btn-primary" :disabled="!!busy" @click="regenerate(q)">{{ busy === `gen-${q.id}` ? 'Working…' : 'Go' }}</button>
      </div>

      <!-- Per-question similar bank matches -->
      <div v-if="similarResults[q.id]" class="rounded-md border border-slate-200 bg-slate-50 p-3 text-xs space-y-2">
        <div class="flex items-center justify-between gap-2">
          <span class="font-semibold text-slate-800">Similar Q&amp;A Bank entries ({{ similarResults[q.id]!.backend_used }})</span>
          <span v-if="similarResults[q.id]!.fallback_reason" class="rounded bg-amber-100 px-1.5 py-0.5 text-amber-900">{{ similarResults[q.id]!.fallback_reason }}</span>
        </div>
        <p v-if="!similarResults[q.id]!.matches.length" class="text-slate-500">No similar entries found in your Q&amp;A Bank.</p>
        <div v-for="m in similarResults[q.id]!.matches" :key="m.entry.id" class="rounded border border-slate-200 bg-white p-2 space-y-1">
          <div class="flex flex-wrap items-center gap-1.5">
            <span class="font-mono font-semibold text-indigo-700">{{ Math.round(m.score * 100) }}%</span>
            <span v-if="m.entry.voice_sample" class="rounded bg-amber-100 px-1.5 py-0.5 text-amber-900">Voice</span>
            <span class="font-medium text-slate-800 flex-1">{{ m.entry.question }}</span>
            <button type="button" class="btn-secondary px-2 py-0.5" @click="drafts[q.id] = m.entry.answer">Use in draft</button>
            <button type="button" class="btn-secondary px-2 py-0.5" @click="copy(m.entry.answer)">Copy</button>
          </div>
          <p class="whitespace-pre-wrap text-slate-600">{{ m.entry.answer }}</p>
        </div>
      </div>

      <!-- Dedicated Salary Expectation Panel -->
      <div v-if="salaryPanels[q.id]" class="rounded-md border border-indigo-200 bg-indigo-50/50 p-3 text-xs space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="font-semibold text-indigo-950">Salary expectation helper (zero candidate details sent)</span>
          <button type="button" class="text-slate-500 hover:underline" @click="closeSalaryPanel(q.id)">Close</button>
        </div>
        <p v-if="salaryPanels[q.id]!.loading" class="text-slate-600">Checking / researching market range…</p>
        <template v-else-if="salaryPanels[q.id]!.data">
          <div v-if="salaryPanels[q.id]!.data!.fallback_reason" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-900">
            Fallback: {{ salaryPanels[q.id]!.data!.fallback_reason }}
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <span class="chip" :class="salaryPanels[q.id]!.data!.source === 'posted' ? 'bg-emerald-100 text-emerald-900' : salaryPanels[q.id]!.data!.source === 'researched' ? 'bg-indigo-100 text-indigo-900' : 'bg-slate-200 text-slate-700'">
              {{ salaryPanels[q.id]!.data!.source === 'posted' ? 'Posted pay band (0 API calls)' : salaryPanels[q.id]!.data!.source === 'researched' ? (salaryPanels[q.id]!.data!.web_search_used ? 'Market research (web search)' : 'Market research (model knowledge)') : 'No posted band' }}
            </span>
            <span v-if="salaryPanels[q.id]!.data!.min != null" class="font-semibold text-slate-900">
              {{ fmtMoney(salaryPanels[q.id]!.data!.min, salaryPanels[q.id]!.data!.currency, salaryPanels[q.id]!.data!.period) }}
              <template v-if="salaryPanels[q.id]!.data!.max != null && salaryPanels[q.id]!.data!.max !== salaryPanels[q.id]!.data!.min">
                – {{ fmtMoney(salaryPanels[q.id]!.data!.max, salaryPanels[q.id]!.data!.currency, salaryPanels[q.id]!.data!.period) }}
              </template>
            </span>
          </div>
          <p v-if="salaryPanels[q.id]!.data!.rationale" class="text-slate-700">{{ salaryPanels[q.id]!.data!.rationale }}</p>
          <div v-if="salaryPanels[q.id]!.data!.suggested_answer" class="rounded border border-indigo-100 bg-white p-2 whitespace-pre-wrap text-slate-800">
            {{ salaryPanels[q.id]!.data!.suggested_answer }}
          </div>
          <div v-if="salaryPanels[q.id]!.data!.sources.length" class="flex flex-wrap gap-2">
            <span class="text-slate-500">Sources:</span>
            <a
              v-for="(src, idx) in salaryPanels[q.id]!.data!.sources"
              :key="idx"
              :href="src.url"
              target="_blank"
              rel="noopener noreferrer"
              class="text-indigo-700 underline"
            >{{ src.title }}</a>
          </div>
          <div class="flex flex-wrap items-center gap-2 pt-1">
            <button
              v-if="salaryPanels[q.id]!.data!.suggested_answer"
              type="button"
              class="btn-primary"
              @click="useSalaryInDraft(q, salaryPanels[q.id]!.data!.suggested_answer)"
            >
              Use in draft
            </button>
            <button
              type="button"
              class="btn-secondary"
              :disabled="salaryPanels[q.id]!.loading"
              @click="openSalaryPanel(q, true)"
            >
              {{ salaryPanels[q.id]!.data!.source === 'posted' ? 'Research market range independently' : salaryPanels[q.id]!.data!.source === 'researched' ? 'Re-research market range' : 'Research market range' }}
            </button>
            <button
              v-if="salaryPanels[q.id]!.data!.source === 'researched' && salaryPanels[q.id]!.data!.min != null"
              type="button"
              class="btn-secondary"
              :disabled="salaryPanels[q.id]!.applying"
              @click="applySalaryEstimate(q)"
            >
              {{ salaryPanels[q.id]!.applying ? 'Saving…' : 'Save as Estimated compensation' }}
            </button>
          </div>
        </template>
      </div>

      <!-- Opt-in Add to Q&A Bank Review Panel -->
      <div v-if="bankPanels[q.id]" class="rounded-md border border-emerald-200 bg-emerald-50/40 p-3 text-xs space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-semibold text-emerald-950">Add to Q&amp;A Bank (Sanitize &amp; Review)</span>
            <span v-if="bankPanels[q.id]!.review" class="chip bg-white border border-slate-200 text-slate-700">
              {{ bankPanels[q.id]!.review!.mode_used === 'plan_c' ? `Plan C (${bankPanels[q.id]!.review!.model ?? 'Ollama'})` : 'Plan B (local)' }}
            </span>
          </div>
          <div class="flex items-center gap-2">
            <button
              type="button"
              class="btn-secondary px-2 py-0.5"
              :disabled="bankPanels[q.id]!.loading"
              @click="openBankPanel(q, bankPanels[q.id]!.mode === 'plan_c' ? 'plan_b' : 'plan_c')"
            >
              {{ bankPanels[q.id]!.mode === 'plan_c' ? 'Run Plan B' : 'Run Plan C (Ollama)' }}
            </button>
            <button type="button" class="text-slate-500 hover:underline" @click="closeBankPanel(q.id)">Cancel</button>
          </div>
        </div>

        <p v-if="bankPanels[q.id]!.loading" class="text-slate-600">Scanning for PII &amp; similar bank entries…</p>
        <template v-else-if="bankPanels[q.id]!.review">
          <div v-if="bankPanels[q.id]!.review!.review_fallback_reason" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-900">
            Fallback: {{ bankPanels[q.id]!.review!.review_fallback_reason }}
          </div>
          <div v-if="bankPanels[q.id]!.review!.similarity_fallback_reason" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-900">
            Fallback: {{ bankPanels[q.id]!.review!.similarity_fallback_reason }}
          </div>
          <div v-if="bankPanels[q.id]!.review!.job_coupled" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-900">
            Job-coupled warning: {{ bankPanels[q.id]!.review!.job_coupled_reason }}
          </div>
          <div v-if="bankPanels[q.id]!.review!.contradictions.length" class="rounded border border-red-300 bg-red-50 px-2 py-1 text-red-900 space-y-0.5">
            <p class="font-semibold">Possible contradictions with your Q&amp;A Bank:</p>
            <p v-for="(c, idx) in bankPanels[q.id]!.review!.contradictions" :key="idx">• {{ c }}</p>
          </div>
          <div v-if="bankPanels[q.id]!.review!.pii_notes.length" class="flex flex-wrap gap-1.5">
            <span v-for="(n, idx) in bankPanels[q.id]!.review!.pii_notes" :key="idx" class="rounded bg-amber-100 px-1.5 py-0.5 text-amber-900">
              PII: {{ n }}
            </span>
          </div>
          <div v-if="bankPanels[q.id]!.review!.similar.length" class="rounded border border-slate-200 bg-white p-2 space-y-1">
            <p class="font-medium text-slate-700">Nearest existing bank entries ({{ bankPanels[q.id]!.review!.similarity_backend }}):</p>
            <div v-for="m in bankPanels[q.id]!.review!.similar" :key="m.entry.id" class="border-t border-slate-100 pt-1">
              <span class="font-mono text-indigo-700">{{ Math.round(m.score * 100) }}%</span>
              <span class="ml-1 font-medium">{{ m.entry.question }}</span>
              <p class="line-clamp-2 text-slate-600">{{ m.entry.answer }}</p>
            </div>
          </div>

          <label class="block">
            <span class="label">Bank question</span>
            <input v-model="bankPanels[q.id]!.question" class="input text-xs" />
          </label>
          <label class="block">
            <span class="label">Sanitized answer (edit any [PLACEHOLDERS] before saving)</span>
            <textarea v-model="bankPanels[q.id]!.answer" class="input min-h-24 text-xs font-normal" rows="4" />
          </label>
          <div class="flex flex-wrap items-center gap-3">
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input v-model="bankPanels[q.id]!.voice_sample" type="checkbox" class="accent-indigo-600" />
              <span>Pin as verified voice anchor</span>
            </label>
            <input v-model="bankPanels[q.id]!.tags" class="input w-48 text-xs" placeholder="Tags (comma-separated)" />
            <button type="button" class="btn-primary ml-auto" :disabled="!!busy || !bankPanels[q.id]!.answer.trim()" @click="saveToBank(q)">
              Save to Q&amp;A Bank
            </button>
          </div>
        </template>
      </div>
    </div>
  </div>
  <div v-else class="text-sm text-slate-500">Loading questions…</div>
</template>
