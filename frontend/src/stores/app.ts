import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, waitForApi, type Meta, type SettingsView, type TrackerStatus } from '../api/client'

export type ToastKind = 'info' | 'success' | 'error'
export interface Toast { id: number; kind: ToastKind; text: string; fading?: boolean }

let toastSeq = 0
const TOAST_FADE_MS = 220
const STATUS_POLL_MS = 2000
const STATUS_POLL_MAX_MS = 15000

export const useAppStore = defineStore('app', () => {
  const apiReady = ref(false)
  const apiError = ref<string | null>(null)
  const meta = ref<Meta | null>(null)
  const settings = ref<SettingsView | null>(null)
  const trackerStatus = ref<TrackerStatus | null>(null)
  const toasts = ref<Toast[]>([])
  const toastTimers = new Map<number, ReturnType<typeof setTimeout>>()
  const toastFadeTimers = new Map<number, ReturnType<typeof setTimeout>>()
  const toastSelected = new Set<number>()
  const toastExpired = new Set<number>()
  let pollTimer: ReturnType<typeof setTimeout> | null = null
  let polling = false
  let pollInFlight = false
  let pollDelayMs = STATUS_POLL_MS
  let visibilityBound = false
  let lastLocked: boolean | null = null
  let lastSuggestKey = ''

  const trackerLocked = computed(() => Boolean(trackerStatus.value?.locked))
  const suggestSync = computed(() => Boolean(trackerStatus.value?.suggest_sync))
  const modelProvider = computed(() => settings.value?.config.llm?.extract_provider ?? 'anthropic')
  const modelProviderLabel = computed(() =>
    modelProvider.value === 'openai' ? 'OpenAI' : modelProvider.value === 'ollama' ? 'Ollama' : 'Claude',
  )

  async function refreshTrackerStatus(force = false): Promise<boolean> {
    try {
      const st = await api.trackerStatus(force)
      const wasLocked = lastLocked
      trackerStatus.value = st
      lastLocked = st.locked
      // Toast once when Excel closes and dropdowns still differ.
      if (wasLocked === true && !st.locked && st.suggest_sync) {
        const key = `${st.dropdown_sync.checked_at}|${st.dropdown_sync.status}`
        if (key !== lastSuggestKey) {
          lastSuggestKey = key
          toast('Tracker closed. Dropdown lists differ from Excel — use Sync on the right when ready.', 'info', 10000)
        }
      }
      return true
    } catch {
      /* keep last known status */
      return false
    }
  }

  function scheduleNextPoll() {
    if (!polling) return
    if (typeof document !== 'undefined' && document.hidden) return
    if (pollTimer != null) clearTimeout(pollTimer)
    pollTimer = setTimeout(() => void runPollTick(false), pollDelayMs)
  }

  async function runPollTick(force: boolean) {
    if (!polling) return
    if (pollInFlight) {
      scheduleNextPoll()
      return
    }
    if (typeof document !== 'undefined' && document.hidden && !force) return
    pollInFlight = true
    try {
      const ok = await refreshTrackerStatus(force)
      pollDelayMs = ok ? STATUS_POLL_MS : Math.min(pollDelayMs * 2, STATUS_POLL_MAX_MS)
    } finally {
      pollInFlight = false
      scheduleNextPoll()
    }
  }

  function onVisibilityOrFocus() {
    if (!polling) return
    if (typeof document !== 'undefined' && document.hidden) {
      if (pollTimer != null) {
        clearTimeout(pollTimer)
        pollTimer = null
      }
      return
    }
    pollDelayMs = STATUS_POLL_MS
    if (pollTimer != null) {
      clearTimeout(pollTimer)
      pollTimer = null
    }
    void runPollTick(false)
  }

  function startStatusPoll() {
    stopStatusPoll()
    polling = true
    pollDelayMs = STATUS_POLL_MS
    if (!visibilityBound && typeof document !== 'undefined' && typeof window !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibilityOrFocus)
      window.addEventListener('focus', onVisibilityOrFocus)
      visibilityBound = true
    }
    void runPollTick(true)
  }

  function stopStatusPoll() {
    polling = false
    if (pollTimer != null) {
      clearTimeout(pollTimer)
      pollTimer = null
    }
  }

  async function bootstrap() {
    try {
      await waitForApi()
      apiReady.value = true
      ;[meta.value, settings.value] = await Promise.all([api.meta(), api.settings()])
      if (settings.value?.tracker_status) trackerStatus.value = settings.value.tracker_status
      startStatusPoll()
    } catch (e) {
      apiError.value = e instanceof Error ? e.message : String(e)
    }
  }

  function fadeOutToast(id: number) {
    const t = toasts.value.find((item) => item.id === id)
    if (!t) return
    t.fading = true
    const existing = toastFadeTimers.get(id)
    if (existing) clearTimeout(existing)
    toastFadeTimers.set(id, setTimeout(() => {
      toastFadeTimers.delete(id)
      if (toastSelected.has(id)) {
        t.fading = false
        toastExpired.add(id)
        return
      }
      dismiss(id)
    }, TOAST_FADE_MS))
  }

  function toast(text: string, kind: ToastKind = 'info', ms = 5000) {
    const id = ++toastSeq
    toasts.value.push({ id, kind, text, fading: false })
    toastTimers.set(id, setTimeout(() => {
      toastTimers.delete(id)
      if (toastSelected.has(id)) {
        toastExpired.add(id)
      } else {
        fadeOutToast(id)
      }
    }, ms))
  }

  function setToastSelected(id: number, selected: boolean) {
    if (selected) {
      toastSelected.add(id)
      const fade = toastFadeTimers.get(id)
      if (fade) {
        clearTimeout(fade)
        toastFadeTimers.delete(id)
        toastExpired.add(id)
      }
      const t = toasts.value.find((item) => item.id === id)
      if (t) t.fading = false
      return
    }
    toastSelected.delete(id)
    if (toastExpired.has(id)) {
      // Unselected after its timer elapsed: disappear immediately (no fade).
      dismiss(id)
    }
  }

  function dismiss(id: number) {
    const timer = toastTimers.get(id)
    if (timer) {
      clearTimeout(timer)
      toastTimers.delete(id)
    }
    const fade = toastFadeTimers.get(id)
    if (fade) {
      clearTimeout(fade)
      toastFadeTimers.delete(id)
    }
    toastSelected.delete(id)
    toastExpired.delete(id)
    toasts.value = toasts.value.filter((t) => t.id !== id)
  }

  return {
    apiReady,
    apiError,
    meta,
    settings,
    trackerStatus,
    trackerLocked,
    suggestSync,
    modelProvider,
    modelProviderLabel,
    toasts,
    bootstrap,
    refreshTrackerStatus,
    toast,
    setToastSelected,
    dismiss,
  }
})
