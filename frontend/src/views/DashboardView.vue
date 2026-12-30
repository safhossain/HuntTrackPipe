<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, type SessionListResponse } from '../api/client'
import DashboardMetrics from '../components/DashboardMetrics.vue'
import PageHeader from '../components/PageHeader.vue'
import {
  blankStatusNonblankOutcome,
  outcomeIllogicalNotApplied,
  rowColorStyle,
} from '../applicationColors'
import { stageStatusMismatch } from '../stageChecks'
import { useAppStore } from '../stores/app'
import { daysSince, errorText, fmtDate, outcomeLabel, postingUrlHref } from '../utils'

const app = useAppStore()
const data = ref<SessionListResponse | null>(null)
const loading = ref(false)
const sessions = computed(() => (data.value?.sessions ?? []).map((session) => ({
  ...session,
  postingHref: postingUrlHref(session.row?.Posting_URL),
  // Days count from the re-apply when there is one (same rule as the Excel formula).
  daysSince: session.row?.Applied_Date ? daysSince(session.row.Reapplied_Date || session.row.Applied_Date) : null,
})))

// Filters live in the URL query so Back (in-app or browser) returns to the same filtered list.
const route = useRoute()
const router = useRouter()
const queryText = (key: string) => {
  const v = route.query[key]
  return typeof v === 'string' ? v : ''
}
const filterStatus = ref(queryText('status'))
const filterOutcome = ref(queryText('outcome'))
const filterWorkMode = ref(queryText('mode'))
const filterRoleCategory = ref(queryText('role'))
const filterOrganization = ref(queryText('org'))
const filterPosition = ref(queryText('position'))
const metricsAnchor = ref<HTMLElement | null>(null)

async function openFolder(folder: string) {
  try {
    await api.openFolder(folder)
  } catch (e) {
    app.toast(errorText(e), 'error')
  }
}

watch(
  [filterOrganization, filterPosition, filterStatus, filterOutcome, filterWorkMode, filterRoleCategory],
  ([org, position, status, outcome, mode, role]) => {
    const query: Record<string, string> = {}
    for (const [key, value] of Object.entries({ org, position, status, outcome, mode, role })) if (value) query[key] = value
    if (JSON.stringify(query) !== JSON.stringify(route.query)) void router.replace({ query })
  },
)

// The header logo links to a bare "/", which clears the filters.
watch(() => route.query, () => {
  filterOrganization.value = queryText('org')
  filterPosition.value = queryText('position')
  filterStatus.value = queryText('status')
  filterOutcome.value = queryText('outcome')
  filterWorkMode.value = queryText('mode')
  filterRoleCategory.value = queryText('role')
})

const statusOptions = computed(() => app.meta?.options.Application_Status ?? [])
const outcomeOptions = computed(() => app.meta?.options.Outcome ?? [])
const workModeOptions = computed(() => app.meta?.options.Work_Mode ?? [])
const roleCategoryOptions = computed(() => app.meta?.options.Role_Category ?? [])

const filtersActive = computed(() => Boolean(
  filterStatus.value
  || filterOutcome.value
  || filterWorkMode.value
  || filterRoleCategory.value
  || filterOrganization.value.trim()
  || filterPosition.value.trim(),
))

const filteredSessions = computed(() => {
  const orgQ = filterOrganization.value.trim().toLowerCase()
  const posQ = filterPosition.value.trim().toLowerCase()
  return sessions.value.filter((s) => {
    const row = s.row
    if (filterStatus.value) {
      if (String(row?.Application_Status ?? '') !== filterStatus.value) return false
    }
    if (filterOutcome.value) {
      if (outcomeLabel(row?.Outcome) !== filterOutcome.value) return false
    }
    if (filterWorkMode.value) {
      if (String(row?.Work_Mode ?? '') !== filterWorkMode.value) return false
    }
    if (filterRoleCategory.value) {
      if (String(row?.Role_Category ?? '') !== filterRoleCategory.value) return false
    }
    if (orgQ) {
      const org = String(row?.Organization ?? '').toLowerCase()
      if (!org.includes(orgQ)) return false
    }
    if (posQ) {
      const pos = String(row?.Position_Title ?? '').toLowerCase()
      if (!pos.includes(posQ)) return false
    }
    return true
  })
})

function clearFilters() {
  filterStatus.value = ''
  filterOutcome.value = ''
  filterWorkMode.value = ''
  filterRoleCategory.value = ''
  filterOrganization.value = ''
  filterPosition.value = ''
}

function scrollToMetrics() {
  const el = metricsAnchor.value
  if (!el) return
  const instant = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  el.scrollIntoView({ behavior: instant ? 'instant' : 'smooth', block: 'start' })
}

async function load() {
  loading.value = true
  try {
    data.value = await api.sessions()
  } catch (e) {
    app.toast(errorText(e), 'error')
  } finally {
    loading.value = false
  }
}
onMounted(load)

const statusCls: Record<string, string> = {
  'Not Applied': 'bg-slate-100 text-slate-700',
  Applied: 'bg-blue-100 text-blue-800',
  'Initial Contact': 'bg-[#E8EEF6] text-[#52647A]',
  'AI Interview': 'bg-[#E8EEF6] text-[#52647A]',
  'Video Upload Request': 'bg-[#E8EEF6] text-[#52647A]',
  'Recruiter-Screening': 'bg-indigo-100 text-indigo-800',
  'Technical Interview': 'bg-violet-100 text-violet-800',
  'Final Round': 'bg-fuchsia-100 text-fuchsia-800',
}
const outcomeCls: Record<string, string> = {
  Pending: 'bg-slate-100 text-slate-700',
  'Early interest': 'bg-[#E8EEF6] text-[#52647A]',
  Withdrawn: 'bg-slate-700 text-slate-50',
  'Role Closed': 'bg-slate-700 text-slate-50',
  Ghosted: 'bg-stone-300 text-stone-800',
  Rejected: 'bg-red-100 text-red-800',
  Offer: 'bg-emerald-100 text-emerald-800',
  Accepted: 'bg-emerald-600 text-white',
}

</script>

<template>
  <div class="space-y-4">
    <PageHeader title="Applications">
      <template #actions>
        <button
          type="button"
          class="btn-secondary toolbar-control w-8 px-0"
          :disabled="loading"
          title="Reload application list from Excel"
          aria-label="Refresh application list"
          @click="load"
        >
          <svg
            class="h-4 w-4"
            :class="loading ? 'animate-spin' : undefined"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M21 12a9 9 0 0 0-14.5-7.1L4 7" />
            <path d="M4 3v4h4" />
            <path d="M3 12a9 9 0 0 0 14.5 7.1L20 17" />
            <path d="M20 21v-4h-4" />
          </svg>
        </button>
        <RouterLink to="/new" class="btn-primary toolbar-control">New application</RouterLink>
      </template>
    </PageHeader>

    <div class="flex flex-wrap items-end gap-2" role="search" aria-label="Filter applications">
      <label class="min-w-[9rem] flex-1 sm:flex-none">
        <span class="label">Organization</span>
        <input
          v-model="filterOrganization"
          type="search"
          class="input toolbar-control"
          placeholder="Contains…"
          autocomplete="off"
        >
      </label>
      <label class="min-w-[9rem] flex-1 sm:flex-none">
        <span class="label">Position</span>
        <input
          v-model="filterPosition"
          type="search"
          class="input toolbar-control"
          placeholder="Contains…"
          autocomplete="off"
        >
      </label>
      <label class="min-w-[9rem] flex-1 sm:flex-none">
        <span class="label">Status</span>
        <select v-model="filterStatus" class="input toolbar-control">
          <option value="">All</option>
          <option v-for="opt in statusOptions" :key="opt" :value="opt">{{ opt }}</option>
        </select>
      </label>
      <label class="min-w-[9rem] flex-1 sm:flex-none">
        <span class="label">Outcome</span>
        <select v-model="filterOutcome" class="input toolbar-control">
          <option value="">All</option>
          <option v-for="opt in outcomeOptions" :key="opt" :value="opt">{{ opt }}</option>
        </select>
      </label>
      <label class="min-w-[9rem] flex-1 sm:flex-none">
        <span class="label">Work mode</span>
        <select v-model="filterWorkMode" class="input toolbar-control">
          <option value="">All</option>
          <option v-for="opt in workModeOptions" :key="opt" :value="opt">{{ opt }}</option>
        </select>
      </label>
      <label class="min-w-[10rem] flex-1 sm:flex-none">
        <span class="label">Role category</span>
        <select v-model="filterRoleCategory" class="input toolbar-control">
          <option value="">All</option>
          <option v-for="opt in roleCategoryOptions" :key="opt" :value="opt">{{ opt }}</option>
        </select>
      </label>
      <button
        type="button"
        class="inline-flex items-center justify-center rounded-md border toolbar-control w-9 px-0 transition disabled:cursor-default"
        :class="filtersActive
          ? 'border-indigo-300 bg-indigo-50 text-indigo-700 hover:bg-indigo-100'
          : 'border-slate-200 bg-slate-50 text-slate-400'"
        :disabled="!filtersActive"
        :title="filtersActive ? 'Clear filters' : 'No active filters'"
        :aria-label="filtersActive ? 'Clear filters' : 'No active filters'"
        @click="clearFilters"
      >
        <svg v-if="filtersActive" class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 5h14l-5.5 6.5V17l-3 2v-7.5L3 5Z" />
          <path d="m16 14 5 5M21 14l-5 5" />
        </svg>
        <svg v-else class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" />
        </svg>
      </button>
      <p
        v-if="filtersActive && data"
        class="ml-auto self-center text-xs text-slate-500"
      >
        Showing {{ filteredSessions.length }} of {{ sessions.length }}
      </p>
    </div>

    <div v-if="data?.tracker_error" class="rounded-md bg-red-50 p-3 text-sm text-red-800">
      Tracker could not be read: {{ data.tracker_error }}
    </div>

    <div class="card overflow-x-auto p-0">
      <table class="w-full text-sm">
        <thead class="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th class="px-3 py-2">Organization</th>
            <th class="px-3 py-2">Position</th>
            <th class="px-3 py-2 text-center align-middle">Status</th>
            <th class="px-3 py-2 text-center align-middle">Outcome</th>
            <th class="px-3 py-2 text-center align-middle">Applied</th>
            <th class="px-3 py-2 text-center align-middle">Days</th>
            <th class="px-3 py-2">Folder</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!filteredSessions.length">
            <td colspan="7" class="px-3 py-6 text-center text-slate-500">
              {{ loading ? 'Loading…' : (sessions.length && filtersActive ? 'No applications match these filters.' : 'No applications yet.') }}
            </td>
          </tr>
          <tr v-for="s in filteredSessions" :key="s.folder" class="application-row border-t border-slate-200" :style="rowColorStyle(s.row)">
            <td class="px-3 py-2 font-medium">{{ s.row?.Organization ?? '—' }}</td>
            <td class="px-3 py-2">
              {{ s.row?.Position_Title ?? '—' }}
              <span
                v-if="String(s.row?.Referred ?? '') === 'Yes' || String(s.row?.Referrer_Name ?? '').trim()"
                class="chip ml-1.5 bg-indigo-100 text-indigo-800 align-middle"
                :title="String(s.row?.Referrer_Name ?? '').trim() ? `Referred by ${String(s.row?.Referrer_Name).trim()}` : 'Referred application'"
              >Referred</span>
              <a
                v-if="s.postingHref"
                :href="s.postingHref"
                target="_blank"
                rel="noopener noreferrer"
                class="application-row-link ml-1 inline-flex size-6 items-center justify-center rounded align-middle hover:bg-black/10 focus-visible:outline-2"
                title="Open posting in a new tab"
                aria-label="Open posting in a new tab"
              >
                <svg
                  class="size-4"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <path d="M15 3h6v6" />
                  <path d="m12 12 9-9" />
                  <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                </svg>
              </a>
            </td>
            <td class="px-3 py-2 text-center align-middle">
              <span
                v-if="s.row && (s.row.Application_Status || blankStatusNonblankOutcome(s.row))"
                class="chip gap-1 justify-center text-center"
                :class="s.row.Application_Status ? (statusCls[String(s.row.Application_Status)] ?? 'bg-slate-100') : 'bg-slate-100 text-slate-700'"
                :title="blankStatusNonblankOutcome(s.row)
                  ? 'Application_Status is blank while Outcome is set'
                  : (stageStatusMismatch(s.stages, s.row.Application_Status) ?? undefined)"
              >
                <svg
                  v-if="String(s.row.Application_Status ?? '') === 'Not Applied'"
                  class="size-3.5 shrink-0"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />
                  <path d="M12 9v4" />
                  <path d="M12 17h.01" />
                </svg>
                <svg
                  v-else-if="blankStatusNonblankOutcome(s.row) || stageStatusMismatch(s.stages, s.row.Application_Status)"
                  class="size-3.5 shrink-0 text-yellow-500"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />
                  <path d="M12 9v4" />
                  <path d="M12 17h.01" />
                </svg>
                {{ s.row.Application_Status || '—' }}
              </span>
              <span v-else-if="!s.row" class="chip justify-center text-center bg-amber-100 text-amber-800" title="No row in the tracker for this folder">no row</span>
            </td>
            <td class="px-3 py-2 text-center align-middle">
              <span
                v-if="s.row?.Outcome"
                class="chip gap-1 justify-center text-center"
                :class="outcomeCls[outcomeLabel(s.row.Outcome)] ?? 'bg-slate-100'"
                :title="outcomeIllogicalNotApplied(s.row)
                  ? 'Not Applied with this Outcome is unusual'
                  : blankStatusNonblankOutcome(s.row)
                    ? 'Outcome is set while Application_Status is blank'
                    : undefined"
              >
                <svg
                  v-if="outcomeIllogicalNotApplied(s.row) || blankStatusNonblankOutcome(s.row)"
                  class="size-3.5 shrink-0 text-yellow-500"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />
                  <path d="M12 9v4" />
                  <path d="M12 17h.01" />
                </svg>
                {{ outcomeLabel(s.row.Outcome) }}
                <svg
                  v-if="outcomeIllogicalNotApplied(s.row)"
                  class="size-3.5 shrink-0 text-yellow-500"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />
                  <path d="M12 9v4" />
                  <path d="M12 17h.01" />
                </svg>
              </span>
            </td>
            <td class="px-3 py-2 text-center align-middle tabular-nums">
              {{ fmtDate(s.row?.Applied_Date) }}
              <span
                v-if="s.row?.Reapplied_Date"
                class="block whitespace-nowrap text-xs opacity-75"
                :title="`Re-applied ${fmtDate(s.row.Reapplied_Date)}`"
              >↻ {{ fmtDate(s.row.Reapplied_Date) }}</span>
            </td>
            <td class="px-3 py-2 text-center align-middle tabular-nums">{{ s.daysSince ?? '' }}</td>
            <td class="px-3 py-2 align-middle">
              <div class="flex items-center justify-between gap-2">
                <div class="min-w-0 flex-1 break-words">
                  <RouterLink :to="{ name: 'session', params: { folder: s.folder } }" class="application-row-link font-mono text-xs hover:underline">{{ s.folder }}</RouterLink>
                  <span v-if="s.pending_write" class="chip ml-1 bg-amber-100 text-amber-800" title="Excel write pending">pending</span>
                </div>
                <button
                  type="button"
                  class="application-row-link inline-flex size-6 shrink-0 cursor-pointer items-center justify-center rounded hover:bg-black/10 focus-visible:outline-2"
                  title="Open application folder in File Explorer"
                  aria-label="Open application folder in File Explorer"
                  @click="openFolder(s.folder)"
                >
                  <svg
                    class="size-4"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
                  </svg>
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div
      v-if="data"
      ref="metricsAnchor"
      class="scroll-mt-[calc(var(--navbar-offset,0px)+1rem)]"
    >
      <DashboardMetrics :sessions="data.sessions" />
    </div>

    <button
      v-if="data"
      type="button"
      class="fixed bottom-4 left-4 z-30 inline-flex h-10 items-center gap-1.5 rounded-full border border-slate-300 bg-white px-3.5 text-sm font-medium text-slate-700 shadow-md transition hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-indigo-600"
      title="Scroll to metrics"
      aria-label="Scroll to metrics"
      @click="scrollToMetrics"
    >
      <svg class="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M3 3v18h18" />
        <path d="M18 17V9" />
        <path d="M13 17V5" />
        <path d="M8 17v-3" />
      </svg>
      <span>Metrics</span>
    </button>
  </div>
</template>

<style scoped>
.application-row {
  background-color: var(--application-row-bg);
  color: var(--application-row-text);
}
.application-row:hover {
  background-color: var(--application-row-hover);
}
.application-row-link {
  color: var(--application-row-link);
}
</style>
