<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { useAppStore, type Toast } from '../stores/app'

const app = useAppStore()
const cls: Record<string, string> = {
  info: 'bg-slate-800 text-white',
  success: 'bg-emerald-600 text-white',
  error: 'bg-red-600 text-white',
}

const toastEls = new Map<number, HTMLElement>()
const copiedId = ref<number | null>(null)
let copiedTimer: ReturnType<typeof setTimeout> | null = null

function setToastRef(id: number, el: unknown) {
  if (el instanceof HTMLElement) toastEls.set(id, el)
  else toastEls.delete(id)
}

function hasTextSelectionIn(el: HTMLElement): boolean {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || !sel.toString().length) return false
  for (let i = 0; i < sel.rangeCount; i++) {
    if (sel.getRangeAt(i).intersectsNode(el)) return true
  }
  return false
}

function onSelectionChange() {
  for (const [id, el] of toastEls.entries()) {
    app.setToastSelected(id, hasTextSelectionIn(el))
  }
}

function onToastClick(t: Toast) {
  const sel = window.getSelection()
  if (sel && !sel.isCollapsed && sel.toString().length > 0) return
  app.dismiss(t.id)
}

async function copyToast(t: Toast) {
  try {
    await navigator.clipboard.writeText(t.text)
    copiedId.value = t.id
    if (copiedTimer) clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => {
      if (copiedId.value === t.id) copiedId.value = null
    }, 1500)
  } catch {
    /* ignore clipboard permission errors */
  }
}

onMounted(() => {
  document.addEventListener('selectionchange', onSelectionChange)
})

onUnmounted(() => {
  document.removeEventListener('selectionchange', onSelectionChange)
  if (copiedTimer) clearTimeout(copiedTimer)
})
</script>

<template>
  <div class="pointer-events-none fixed right-4 bottom-4 z-50 flex w-96 flex-col gap-2">
    <div
      v-for="t in app.toasts"
      :key="t.id"
      :ref="(el) => setToastRef(t.id, el)"
      role="status"
      class="pointer-events-auto flex items-start justify-between gap-2 rounded-md px-3 py-2 text-sm shadow-lg transition-opacity duration-200"
      :class="[cls[t.kind], t.fading ? 'opacity-0' : 'opacity-100']"
      @click="onToastClick(t)"
    >
      <span class="min-w-0 flex-1 select-text break-words">{{ t.text }}</span>
      <button
        v-if="t.kind === 'error'"
        type="button"
        class="shrink-0 rounded p-1 text-white/90 hover:bg-white/20 hover:text-white focus-visible:outline-2 focus-visible:outline-white"
        :title="copiedId === t.id ? 'Copied' : 'Copy error message'"
        :aria-label="copiedId === t.id ? 'Copied error message' : 'Copy error message'"
        @mousedown.stop
        @click.stop="copyToast(t)"
      >
        <svg v-if="copiedId === t.id" class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M20 6 9 17l-5-5" />
        </svg>
        <svg v-else class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
          <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
        </svg>
      </button>
    </div>
  </div>
</template>
