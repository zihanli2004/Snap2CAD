import { createRouter, createWebHistory } from 'vue-router'
import CaptureView from './views/CaptureView.vue'
import WorkspaceView from './views/WorkspaceView.vue'
import HistoryView from './views/HistoryView.vue'

const routes = [
  { path: '/', redirect: '/capture' },
  { path: '/capture', name: 'capture', component: CaptureView },
  { path: '/workspace/:taskId', name: 'workspace', component: WorkspaceView, props: true },
  { path: '/history', name: 'history', component: HistoryView },
]

export const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router
