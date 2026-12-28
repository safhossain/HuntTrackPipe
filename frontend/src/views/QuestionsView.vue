<script setup lang="ts">
// Cross-application Questions index + Curated Q&A Bank manager.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, type Limit, type QABankEntry, type QABankResponse, type QuestionIndexResponse } from '../api/client'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { errorText, fmtDate } from '../utils'

const app = useAppStore()
const route = useRoute()
const router = useRouter()

const data = ref<QuestionIndexResponse | null>(null)
const bank = ref<QABankResponse | null>(null)
const loading = ref(false)
const bankBusy = ref<string | null>(null)

// Filters & active tab live in the URL query so Back returns to the same view.
const queryText = (key: string) => {
  const v = route.query[key]
  return typeof v === 'string' ? v : ''
}
const activeTab = ref<'applications' | 'bank'>(queryText('view') === 'bank' ? 'bank' : 'applications')
const search = ref(queryText('q'))
const organization = ref(queryText('org'))
const status = ref(queryText('status'))
const bankKind = ref<'all' | 'voice' | 'factual'>('all')

// New bank entry form
const showAddBank = ref(false)
const newEntry = reactive({ question: '', answer: '', voice_sample: false, tags: '' })
const editingBank = reactive<Record<string, { question: string; answer: string; voice_sample: boolean; tags: string }>>({})
const piiTermsText = ref('')
const showPiiTerms = ref(false)

watch([activeTab, search, organization, status], ([tab, q, org, st]) => {
  const query: Record<string, string> = {}
  if (tab === 'bank') query.view = 'bank'
  for (const [key, value] of Object.entries({ q, org, status: st })) if (value) query[key] = value
  if (JSON.stringify(query) !== JSON.stringify(route.query)) void router.replace({ query })
})
watch(() => route.query, () => {
  activeTab.value = queryText('view') === 'bank' ? 'bank' : 'applications'
  search.value = queryText('q')
  organization.value = queryText('org')
  status.value = queryText('status')
})

const items = computed(() => data.value?.items ?? [])
const filtersActive = computed(() => Boolean(search.value.trim() || organization.value.trim() || status.value))
const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  const org = organization.value.trim().toLowerCase()
  return items.value.filter(({ organization: o, title, question }) => {
    if (status.value && question.status !== status.value) return false
    if (org && !(o ?? '').toLowerCase().includes(org)) return false
    if (q && ![question.text, question.answer, o, title].some((v) => (v ?? '').toLowerCase().includes(q))) return false
    return true
  })
})
const pendingCount = computed(() => items.value.filter((i) => i.question.status === 'pending').length)

const bankEntries = computed(() => bank.value?.entries ?? [])
const voiceCount = computed(() => bankEntries.value.filter((e) => e.voice_sample).length)
const filteredBank = computed(() => {
  const q = search.value.trim().toLowerCase()
  return bankEntries.value.filter((e) => {
    if (bankKind.value === 'voice' && !e.voice_sample) return false
    if (bankKind.value === 'factual' && e.voice_sample) return false
    if (q && ![e.question, e.answer, e.tags.join(' ')].some((v) => v.toLowerCase().includes(q))) return false
    return true
  })
})

function clearFilters() {
  search.value = ''
  organization.value = ''
  status.value = ''
}

async function load() {
  loading.value = true
  try {
    const [qRes, bRes] = await Promise.all([api.questionIndex(), api.qaBank()])
    data.value = qRes
    bank.value = bRes
    piiTermsText.value = bRes.pii_terms.join('\n')
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function addBankEntry() {
  if (!newEntry.question.trim() || !newEntry.answer.trim()) return
  bankBusy.value = 'add'
  try {
    await api.upsertBankEntry({
      question: newEntry.question,
      answer: newEntry.answer,
      voice_sample: newEntry.voice_sample,
      tags: newEntry.tags.split(',').map((t) => t.trim()).filter(Boolean),
    })
    newEntry.question = ''
    newEntry.answer = ''
    newEntry.voice_sample = false
    newEntry.tags = ''
    showAddBank.value = false
    bank.value = await api.qaBank()
    app.toast('Added to Q&A Bank.', 'success', 2500)
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    bankBusy.value = null
  }
}

function startBankEdit(entry: QABankEntry) {
  editingBank[entry.id] = {
    question: entry.question,
    answer: entry.answer,
    voice_sample: entry.voice_sample,
    tags: entry.tags.join(', '),
  }
}

async function saveBankEdit(entry: QABankEntry) {
  const draft = editingBank[entry.id]
  if (!draft) return
  bankBusy.value = `edit-${entry.id}`
  try {
    await api.updateBankEntry(entry.id, {
      question: draft.question,
      answer: draft.answer,
      voice_sample: draft.voice_sample,
      tags: draft.tags.split(',').map((t) => t.trim()).filter(Boolean),
    })
    delete editingBank[entry.id]
    bank.value = await api.qaBank()
    app.toast('Bank entry updated.', 'success', 2500)
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    bankBusy.value = null
  }
}

async function toggleVoice(entry: QABankEntry) {
  bankBusy.value = `voice-${entry.id}`
  try {
    await api.updateBankEntry(entry.id, { voice_sample: !entry.voice_sample })
    bank.value = await api.qaBank()
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    bankBusy.value = null
  }
}

async function deleteBankEntry(entry: QABankEntry) {
  if (!confirm(`Remove this entry from your Q&A Bank?\n\n${entry.question}`)) return
  bankBusy.value = `del-${entry.id}`
  try {
    bank.value = await api.deleteBankEntry(entry.id)
    app.toast('Removed from Q&A Bank.', 'success', 2500)
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    bankBusy.value = null
  }
}

async function savePiiTerms() {
  bankBusy.value = 'pii'
  try {
    const terms = piiTermsText.value.split(/\r?\n/).map((t) => t.trim()).filter(Boolean)
    bank.value = await api.setPiiTerms(terms)
    piiTermsText.value = bank.value.pii_terms.join('\n')
    app.toast('Custom PII terms saved.', 'success', 2500)
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    bankBusy.value = null
  }
}

function measure(text: string, limit: Limit | null): string {
  const chars = text.length
  const words = text.trim() ? text.trim().split(/\s+/).length : 0
  if (!limit) return `${chars} chars · ${words} words`
  const n = limit.unit === 'chars' ? chars : words
  return `${n} / ${limit.value} ${limit.unit}`
}

function overLimit(text: string, limit: Limit | null): boolean {
  if (!limit) return false
  const n = limit.unit === 'chars' ? text.length : (text.trim() ? text.trim().split(/\s+/).length : 0)
  return n > limit.value
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    app.toast('Answer copied.', 'success', 2000)
  } catch {
    app.toast('Could not copy the answer.', 'error')
  }
}
</script>

<template>
  <div class="space-y-4">
    <PageHeader back>
      <template #default>
        <h1 class="text-xl font-semibold">Questions</h1>
        <p class="text-xs text-slate-500">
          Browse every application's questions or curate your redacted Q&amp;A Bank &amp; voice anchors.
        </p>
      </template>
      <template #actions>
        <button
          type="button"
          class="btn-secondary toolbar-control w-8 px-0"
          :disabled="loading"
          title="Reload questions"
          aria-label="Reload questions"
          @click="load"
        >
          <svg class="h-4 w-4" :class="loading ? 'animate-spin' : undefined" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M21 12a9 9 0 0 0-14.5-7.1L4 7" />
            <path d="M4 3v4h4" />
            <path d="M3 12a9 9 0 0 0 14.5 7.1L20 17" />
            <path d="M20 21v-4h-4" />
          </svg>
        </button>
      </template>
    </PageHeader>

    <!-- View switch -->
    <div class="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2 text-sm">
      <button
        type="button"
        class="rounded-md px-3 py-1.5 font-medium"
        :class="activeTab === 'applications' ? 'bg-indigo-600 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'"
        @click="activeTab = 'applications'"
      >
        Application Questions ({{ items.length }})
      </button>
      <button
        type="button"
        class="rounded-md px-3 py-1.5 font-medium"
        :class="activeTab === 'bank' ? 'bg-indigo-600 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'"
        @click="activeTab = 'bank'"
      >
        Q&amp;A Bank ({{ bankEntries.length }} · {{ voiceCount }} voice)
      </button>
    </div>

    <!-- Tab 1: Application Questions (read-only) -->
    <template v-if="activeTab === 'applications'">
      <div class="flex flex-wrap items-end gap-2" role="search" aria-label="Filter questions">
        <label class="min-w-[14rem] flex-1">
          <span class="label">Search</span>
          <input v-model="search" type="search" class="input toolbar-control" placeholder="Question, answer, organization, title…" autocomplete="off">
        </label>
        <label class="min-w-[9rem] flex-1 sm:flex-none">
          <span class="label">Organization</span>
          <input v-model="organization" type="search" class="input toolbar-control" placeholder="Contains…" autocomplete="off">
        </label>
        <label class="min-w-[9rem] flex-1 sm:flex-none">
          <span class="label">Status</span>
          <select v-model="status" class="input toolbar-control">
            <option value="">All</option>
            <option value="answered">Answered</option>
            <option value="pending">Pending</option>
          </select>
        </label>
        <button v-if="filtersActive" type="button" class="btn-secondary toolbar-control" @click="clearFilters">Clear</button>
        <span class="ml-auto self-center text-xs text-slate-500">
          <template v-if="filtersActive">Showing {{ filtered.length }} of </template>{{ items.length }} question{{ items.length === 1 ? '' : 's' }}<template v-if="pendingCount"> · {{ pendingCount }} pending</template>
        </span>
      </div>

      <div v-if="data?.tracker_error" class="rounded-md bg-amber-50 p-3 text-sm text-amber-900">
        Tracker could not be read; organization and title come from each application's last saved values. ({{ data.tracker_error }})
      </div>

      <p v-if="!data" class="text-sm text-slate-500">{{ loading ? 'Loading…' : 'Could not load questions.' }}</p>
      <p v-else-if="!items.length" class="text-sm text-slate-500">No questions yet. Add them in an application's Questions tab.</p>
      <p v-else-if="!filtered.length" class="text-sm text-slate-500">No questions match these filters.</p>

      <article v-for="item in filtered" :key="`${item.folder}/${item.question.id}`" class="card space-y-2">
        <RouterLink
          :to="{ name: 'session', params: { folder: item.folder }, query: { tab: 'questions' } }"
          class="block text-xs text-indigo-600 hover:underline"
          :title="`Open ${item.folder}`"
        >
          <span class="font-medium">{{ [item.organization, item.title].filter(Boolean).join(' · ') || item.folder }}</span>
          <span class="ml-1 font-mono text-slate-400">{{ item.folder }}</span>
        </RouterLink>
        <p class="text-sm font-medium">{{ item.question.text }}</p>
        <p class="text-xs text-slate-500">
          <span class="chip" :class="item.question.status === 'answered' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-600'">{{ item.question.status }}</span>
          <span v-if="item.question.limit" class="ml-1">max {{ item.question.limit.value }} {{ item.question.limit.unit }}</span>
          <span v-else class="ml-1">no limit</span>
          <span v-if="item.question.answered_at" class="ml-1">· answered {{ fmtDate(item.question.answered_at) }}</span>
        </p>
        <div v-if="item.question.note" class="rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">{{ item.question.note }}</div>
        <template v-if="item.question.answer">
          <p class="whitespace-pre-wrap rounded bg-slate-50 p-3 text-sm">{{ item.question.answer }}</p>
          <div class="flex items-center gap-2 text-xs">
            <span :class="overLimit(item.question.answer, item.question.limit) ? 'font-medium text-red-600' : 'text-slate-500'">{{ measure(item.question.answer, item.question.limit) }}</span>
            <button type="button" class="btn-secondary ml-auto" @click="copy(item.question.answer)">Copy</button>
          </div>
        </template>
        <p v-else class="text-sm italic text-slate-400">No answer yet.</p>
      </article>
    </template>

    <!-- Tab 2: Curated Q&A Bank -->
    <template v-else>
      <div class="flex flex-wrap items-end gap-2">
        <label class="min-w-[14rem] flex-1">
          <span class="label">Search bank</span>
          <input v-model="search" type="search" class="input toolbar-control" placeholder="Question, answer, or tag…" autocomplete="off">
        </label>
        <div class="flex items-center gap-1.5 text-xs">
          <button type="button" class="btn-secondary toolbar-control" :class="bankKind === 'all' ? 'border-indigo-400 bg-indigo-50 text-indigo-800' : undefined" @click="bankKind = 'all'">All ({{ bankEntries.length }})</button>
          <button type="button" class="btn-secondary toolbar-control" :class="bankKind === 'voice' ? 'border-amber-400 bg-amber-50 text-amber-900' : undefined" @click="bankKind = 'voice'">Voice ({{ voiceCount }})</button>
          <button type="button" class="btn-secondary toolbar-control" :class="bankKind === 'factual' ? 'border-emerald-400 bg-emerald-50 text-emerald-900' : undefined" @click="bankKind = 'factual'">Factual ({{ bankEntries.length - voiceCount }})</button>
        </div>
        <button type="button" class="btn-secondary toolbar-control" @click="showPiiTerms = !showPiiTerms">Custom PII terms ({{ bank?.pii_terms.length ?? 0 }})</button>
        <button type="button" class="btn-primary toolbar-control" @click="showAddBank = !showAddBank">+ New entry</button>
      </div>

      <!-- Custom PII terms drawer -->
      <div v-if="showPiiTerms" class="card space-y-2 text-xs">
        <div class="flex items-center justify-between">
          <span class="font-semibold">Custom PII terms (<span class="font-mono font-normal text-slate-500">{{ bank?.pii_terms_path }}</span>)</span>
          <button type="button" class="text-slate-500 hover:underline" @click="showPiiTerms = false">Close</button>
        </div>
        <p class="text-slate-500">One sensitive term per line. Matched case-insensitively and replaced with <code class="font-mono">[REDACTED]</code> during Plan B/C review.</p>
        <textarea v-model="piiTermsText" rows="4" class="input font-mono text-xs" placeholder="One term per line…" />
        <div class="flex justify-end">
          <button type="button" class="btn-primary" :disabled="bankBusy === 'pii'" @click="savePiiTerms">Save PII terms</button>
        </div>
      </div>

      <!-- Add new bank entry -->
      <div v-if="showAddBank" class="card space-y-2 text-sm">
        <h3 class="font-semibold">Add curated Q&amp;A Bank entry</h3>
        <input v-model="newEntry.question" class="input" placeholder="Question…" />
        <textarea v-model="newEntry.answer" rows="4" class="input font-normal" placeholder="Sanitized, canonical answer (use [PLACEHOLDERS] for PII)…" />
        <div class="flex flex-wrap items-center gap-3 text-xs">
          <label class="flex items-center gap-1.5 cursor-pointer">
            <input v-model="newEntry.voice_sample" type="checkbox" class="accent-indigo-600" />
            <span>Pin as verified voice anchor</span>
          </label>
          <input v-model="newEntry.tags" class="input w-48" placeholder="Tags (comma-separated)" />
          <div class="ml-auto flex gap-2">
            <button type="button" class="btn-secondary" @click="showAddBank = false">Cancel</button>
            <button type="button" class="btn-primary" :disabled="bankBusy === 'add' || !newEntry.question.trim() || !newEntry.answer.trim()" @click="addBankEntry">Save</button>
          </div>
        </div>
      </div>

      <p v-if="!filteredBank.length" class="text-sm text-slate-500">No Q&amp;A Bank entries match.</p>

      <article v-for="entry in filteredBank" :key="entry.id" class="card space-y-2">
        <template v-if="editingBank[entry.id]">
          <input v-model="editingBank[entry.id]!.question" class="input text-sm font-medium" />
          <textarea v-model="editingBank[entry.id]!.answer" rows="5" class="input text-sm font-normal" />
          <div class="flex flex-wrap items-center gap-3 text-xs">
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input v-model="editingBank[entry.id]!.voice_sample" type="checkbox" class="accent-indigo-600" />
              <span>Voice anchor</span>
            </label>
            <input v-model="editingBank[entry.id]!.tags" class="input w-48" placeholder="Tags (comma-separated)" />
            <div class="ml-auto flex gap-2">
              <button type="button" class="btn-secondary" @click="delete editingBank[entry.id]">Cancel</button>
              <button type="button" class="btn-primary" :disabled="!!bankBusy" @click="saveBankEdit(entry)">Save</button>
            </div>
          </div>
        </template>
        <template v-else>
          <div class="flex flex-wrap items-start justify-between gap-2">
            <div class="min-w-0 flex-1">
              <p class="text-sm font-medium">{{ entry.question }}</p>
              <p class="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                <span class="chip" :class="entry.voice_sample ? 'bg-amber-100 text-amber-900' : 'bg-emerald-100 text-emerald-800'">
                  {{ entry.voice_sample ? 'Voice anchor' : 'Factual' }}
                </span>
                <span v-for="t in entry.tags" :key="t" class="chip bg-slate-100 text-slate-600">{{ t }}</span>
                <span v-if="entry.source_folder" class="font-mono text-slate-400">· {{ entry.source_folder }}</span>
              </p>
            </div>
            <div class="flex shrink-0 items-center gap-1 text-xs">
              <button type="button" class="btn-secondary" :disabled="!!bankBusy" @click="toggleVoice(entry)">
                {{ entry.voice_sample ? 'Unpin voice' : 'Pin voice' }}
              </button>
              <button type="button" class="btn-secondary" :disabled="!!bankBusy" @click="startBankEdit(entry)">Edit</button>
              <button type="button" class="btn-secondary text-red-600 hover:bg-red-50" :disabled="!!bankBusy" @click="deleteBankEntry(entry)">Delete</button>
            </div>
          </div>
          <p class="whitespace-pre-wrap rounded bg-slate-50 p-3 text-sm">{{ entry.answer }}</p>
          <div class="flex items-center gap-2 text-xs">
            <span class="text-slate-400">Updated {{ fmtDate(entry.updated_at) }}</span>
            <button type="button" class="btn-secondary ml-auto" @click="copy(entry.answer)">Copy</button>
          </div>
        </template>
      </article>
    </template>
  </div>
</template>
