<script setup lang="ts">
import { nextTick, ref } from 'vue'

defineProps<{ text: string }>()

const trigger = ref<HTMLElement | null>(null)
const bubble = ref<HTMLElement | null>(null)
const open = ref(false)
const pos = ref({ left: 0, top: 0 })

async function show() {
  const el = trigger.value
  if (!el) return
  open.value = true
  await nextTick()
  const rect = el.getBoundingClientRect()
  const tipRect = bubble.value?.getBoundingClientRect()
  const tipW = tipRect?.width ?? 240
  const tipH = tipRect?.height ?? 32
  const pad = 12
  const idealLeft = rect.left + rect.width / 2 - tipW / 2
  const left = Math.max(pad, Math.min(idealLeft, window.innerWidth - tipW - pad))
  const above = rect.top - tipH - 8
  const top = above >= pad ? above : rect.bottom + 8
  pos.value = { left, top }
}

function hide() {
  open.value = false
}
</script>

<template>
  <span
    ref="trigger"
    class="inline-flex cursor-default items-center text-slate-400 hover:text-slate-600"
    :aria-label="text"
    @mouseenter="show"
    @mouseleave="hide"
  >
    <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="10" />
      <path d="M12 16v-4" />
      <path d="M12 8h.01" />
    </svg>
    <Teleport to="body">
      <span
        v-if="open"
        ref="bubble"
        role="tooltip"
        class="pointer-events-none fixed z-50 w-max max-w-[min(20rem,calc(100vw-24px))] rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-normal text-slate-700 shadow-md"
        :style="{ left: `${pos.left}px`, top: `${pos.top}px` }"
      >
        {{ text }}
      </span>
    </Teleport>
  </span>
</template>
