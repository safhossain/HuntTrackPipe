<script setup lang="ts">
import { api } from '../api/client'
import { useAppStore } from '../stores/app'
import { errorText } from '../utils'

const props = defineProps<{ folder: string; name: string; disabled?: boolean }>()
const app = useAppStore()

async function reveal() {
  try {
    await api.revealFile(props.folder, props.name)
  } catch (e) {
    app.toast(errorText(e), 'error')
  }
}
</script>

<template>
  <button
    type="button"
    class="btn-secondary px-2"
    :disabled="disabled"
    :title="`Show ${name} in its folder`"
    :aria-label="`Open ${name} in folder`"
    @click="reveal"
  >
    <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
      <path d="M12 11v5M9.5 13.5 12 11l2.5 2.5" />
    </svg>
  </button>
</template>
