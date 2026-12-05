<script setup lang="ts">
// Read-only compilation of every application's questions. Editing, answering and
// regenerating stay in each application's Questions tab; reload to see new edits.
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, type Limit, type QuestionIndexResponse } from '../api/client'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { errorText, fmtDate } from '../utils'

const app = useAppStore()
const route = useRoute()
const router = useRouter()

const data = ref<QuestionIndexResponse | null>(null)
const loading = ref(false)

// Filters live in the URL query so Back returns to the same filtered list.
const queryText = (key: string) => {
  const v = route.query[key]
  return typeof v === 'string' ? v : ''
}
const search = ref(queryText('q'))
const organization = ref(queryText('org'))
const status = ref(queryText('status'))

watch([search, organization, status], ([q, org, st]) => {
  const query: Record<string, string> = {}
  for (const [key, value] of Object.entries({ q, org, status: st })) if (value) query[key] = value
  if (JSON.stringify(query) !== JSON.stringify(route.query)) void router.replace({ query })
})
watch(() => route.query, () => {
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

function clearFilters() {
  search.value = ''
  organization.value = ''
  status.value = ''
}

async function load() {
  loading.value = true
  try {
    data.value = await api.questionIndex()
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    loading.value = false
  }
}
onMounted(load)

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
          Every application's questions, read-only. Edit and answer them in each application's Questions tab.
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
  </div>
</template>
