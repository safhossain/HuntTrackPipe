import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from './views/DashboardView.vue'
import NewApplicationView from './views/NewApplicationView.vue'
import SessionView from './views/SessionView.vue'
import ConvertView from './views/ConvertView.vue'
import SettingsView from './views/SettingsView.vue'
import QuestionsView from './views/QuestionsView.vue'

const RESTORE_TIMEOUT_MS = 5000

/**
 * Resolve once the page is tall enough to scroll to ``top``. Views such as the
 * dashboard fetch their content after mounting, so restoring immediately would
 * clamp to the short loading page. Gives up after a timeout or when the user
 * starts scrolling themselves.
 */
function whenScrollable(top: number): Promise<void> {
  return new Promise((resolve) => {
    const started = performance.now()
    const userEvents = ['wheel', 'touchstart', 'keydown', 'mousedown'] as const
    let done = false
    const finish = () => {
      if (done) return
      done = true
      for (const name of userEvents) window.removeEventListener(name, finish)
      resolve()
    }
    for (const name of userEvents) window.addEventListener(name, finish, { passive: true, once: true })
    const check = () => {
      if (done) return
      const maxScroll = document.documentElement.scrollHeight - window.innerHeight
      if (maxScroll >= top || performance.now() - started > RESTORE_TIMEOUT_MS) finish()
      else setTimeout(check, 50) // not rAF: it pauses in background tabs and would stall navigation
    }
    check()
  })
}

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'dashboard', component: DashboardView },
    { path: '/new', name: 'new', component: NewApplicationView },
    { path: '/questions', name: 'questions', component: QuestionsView },
    { path: '/convert', name: 'convert', component: ConvertView },
    { path: '/settings', name: 'settings', component: SettingsView },
    { path: '/sessions/:folder', name: 'session', component: SessionView, props: true },
  ],
  async scrollBehavior(to, from, savedPosition) {
    // Back/forward (in-app Back button or the browser's): return to where the page was left.
    if (savedPosition) {
      await whenScrollable(savedPosition.top)
      return savedPosition
    }
    // Same view with new query/params (dashboard filters, session folder rename): stay put.
    if (to.name === from.name) return false
    return { top: 0 }
  },
})
