<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, onUpdated, ref } from 'vue'

withDefaults(
  defineProps<{
    /** Tailwind max-height class for the scrollport. */
    maxHeightClass?: string
  }>(),
  { maxHeightClass: 'max-h-36' },
)

const pane = ref<HTMLElement | null>(null)
const canUp = ref(false)
const canDown = ref(false)
let ro: ResizeObserver | undefined

function update() {
  const el = pane.value
  if (!el) {
    canUp.value = false
    canDown.value = false
    return
  }
  const max = el.scrollHeight - el.clientHeight
  if (max <= 1) {
    canUp.value = false
    canDown.value = false
    return
  }
  canUp.value = el.scrollTop > 1
  canDown.value = el.scrollTop < max - 1
}

function scrollToEnd(which: 'top' | 'bottom') {
  const el = pane.value
  if (!el) return
  el.scrollTo({
    top: which === 'top' ? 0 : el.scrollHeight,
    behavior: 'smooth',
  })
}

onMounted(() => {
  const el = pane.value
  if (!el) return
  el.addEventListener('scroll', update, { passive: true })
  ro = new ResizeObserver(() => update())
  ro.observe(el)
  for (const child of el.children) ro.observe(child)
  void nextTick(update)
})

onUpdated(() => {
  void nextTick(update)
})

onBeforeUnmount(() => {
  pane.value?.removeEventListener('scroll', update)
  ro?.disconnect()
})
</script>

<template>
  <div class="relative min-w-0 flex-1">
    <div ref="pane" class="scroll-pane min-h-0 min-w-0" :class="maxHeightClass">
      <slot />
    </div>
    <!--
      Fade stops short of the scrollbar strip (matches .scroll-pane end padding)
      so classic top/bottom arrows stay solid/visible.
    -->
    <div
      v-show="canUp"
      class="pointer-events-none absolute top-0 left-0 right-[1.125rem] flex h-7 flex-col items-center justify-start bg-gradient-to-b from-white via-white/90 to-transparent"
    >
      <button
        type="button"
        class="pointer-events-auto mt-0.5 flex h-4 w-6 cursor-pointer items-center justify-center text-slate-400 focus-visible:outline-2 focus-visible:outline-indigo-600"
        title="Scroll to top"
        aria-label="Scroll list to top"
        @click="scrollToEnd('top')"
      >
        <svg class="h-3 w-3" viewBox="0 0 12 12" fill="none" aria-hidden="true">
          <path d="M2.5 7.5 6 4l3.5 3.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
      </button>
    </div>
    <div
      v-show="canDown"
      class="pointer-events-none absolute bottom-0 left-0 right-[1.125rem] flex h-7 flex-col items-center justify-end bg-gradient-to-t from-white via-white/90 to-transparent"
    >
      <button
        type="button"
        class="pointer-events-auto mb-0.5 flex h-4 w-6 cursor-pointer items-center justify-center text-slate-400 focus-visible:outline-2 focus-visible:outline-indigo-600"
        title="Scroll to bottom"
        aria-label="Scroll list to bottom"
        @click="scrollToEnd('bottom')"
      >
        <svg class="h-3 w-3" viewBox="0 0 12 12" fill="none" aria-hidden="true">
          <path d="M2.5 4.5 6 8l3.5-3.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
      </button>
    </div>
  </div>
</template>
