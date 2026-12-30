<template>
  <div class="h-full flex flex-col bg-surface-base">
    <!-- Top Header, Search & Filters -->
    <header class="px-4 pt-3.5 pb-3 bg-white border-b border-surface-border space-y-2.5 shrink-0">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0">
          <h1 class="text-[16px] font-semibold tracking-tight text-ink-900">我的资产</h1>
          <span class="px-2 py-0.5 rounded-md bg-surface-muted text-[11px] font-mono num-tabular font-medium text-ink-500">
            {{ total }}
          </span>
        </div>
        <button
          type="button"
          class="w-8 h-8 rounded-xl btn-secondary flex items-center justify-center"
          title="刷新资产列表"
          @click="loadTasks"
        >
          <RefreshCw class="w-3.5 h-3.5 stroke-[1.9]" :class="loading ? 'animate-spin' : ''" />
        </button>
      </div>

      <!-- Search Input -->
      <div class="relative">
        <Search class="w-4 h-4 text-ink-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none stroke-[1.8]" />
        <input
          ref="searchInputRef"
          v-model="searchQuery"
          type="text"
          placeholder="搜索资产名称…"
          class="w-full h-9 rounded-xl bg-surface-base focus:bg-white border border-surface-border focus:border-brand-600 focus:ring-2 focus:ring-brand-50 pl-9 pr-8 text-[13px] text-ink-900 placeholder:text-ink-300 focus:outline-none transition-all"
          @input="debouncedLoad"
        />
        <button
          v-if="searchQuery"
          type="button"
          class="absolute right-2 top-1/2 -translate-y-1/2 w-5 h-5 rounded-full text-ink-400 hover:text-ink-700 hover:bg-surface-hover flex items-center justify-center transition-colors"
          title="清空搜索"
          @click="clearSearch"
        >
          <X class="w-3.5 h-3.5" />
        </button>
      </div>

      <!-- Segmented Status Filter -->
      <div class="flex items-center justify-between gap-2">
        <div class="inline-flex items-center p-0.5 rounded-xl seg-track">
          <button
            v-for="f in filters"
            :key="f.value"
            type="button"
            class="px-3 py-1 rounded-[9px] text-[11px] font-medium transition-all"
            :class="statusFilter === f.value ? 'seg-thumb font-semibold' : 'text-ink-500 hover:text-ink-700'"
            @click="setFilter(f.value)"
          >
            {{ f.label }}
          </button>
        </div>
        <span class="text-[11px] text-ink-400 num-tabular">共 {{ total }} 项</span>
      </div>
    </header>

    <!-- Asset Grid -->
    <div class="flex-1 overflow-y-auto thin-scroll px-4 py-3.5">
      <div
        v-if="loadError"
        class="mb-3 rounded-xl bg-rose-50/90 border border-rose-200/80 px-3.5 py-2.5 text-xs text-rose-700 flex items-center justify-between gap-2"
      >
        <span>{{ loadError }}</span>
        <button
          type="button"
          class="shrink-0 font-semibold text-rose-700 hover:underline"
          @click="loadTasks"
        >
          重试
        </button>
      </div>

      <div
        v-if="loading && items.length === 0"
        class="py-16 flex flex-col items-center justify-center text-ink-400 gap-2 text-xs"
      >
        <Loader2 class="w-5 h-5 animate-spin text-brand-600" />
        <span>正在加载资产列表…</span>
      </div>

      <!-- Empty State -->
      <div
        v-else-if="items.length === 0"
        class="my-4 rounded-2xl bg-white border border-surface-border shadow-card p-6 text-center space-y-3"
      >
        <div class="w-12 h-12 mx-auto rounded-2xl bg-surface-base border border-surface-border text-ink-500 flex items-center justify-center">
          <AppIcon name="assets" class="w-6 h-6" />
        </div>
        <div>
          <h2 class="text-[14px] font-semibold text-ink-900">
            {{ searchQuery ? '未找到匹配的模型资产' : '暂无三维模型资产' }}
          </h2>
          <p class="mt-1 text-xs text-ink-500 leading-relaxed">
            {{ searchQuery ? '请尝试更换关键词或清空搜索条件。' : '拍摄一张日常物品照片，或加载示例模型开始体验。' }}
          </p>
        </div>
        <div class="flex items-center justify-center gap-2 pt-1">
          <button
            type="button"
            class="h-9 px-4 rounded-xl btn-primary text-xs font-semibold"
            @click="router.push('/capture')"
          >
            前往随身智拍
          </button>
          <button
            v-if="!searchQuery"
            type="button"
            :disabled="seeding"
            class="h-9 px-3.5 rounded-xl btn-secondary text-xs font-medium disabled:opacity-50"
            @click="seedDemoAssets"
          >
            {{ seeding ? '加载中…' : '加载示例资产' }}
          </button>
        </div>
      </div>

      <!-- Responsive Asset Card Grid -->
      <div
        v-else
        class="grid gap-3"
        :class="wideMode ? 'grid-cols-2 md:grid-cols-3 lg:grid-cols-4' : 'grid-cols-2'"
      >
        <article
          v-for="item in items"
          :key="item.id"
          class="group relative rounded-2xl bg-white border border-surface-border shadow-card hover:border-[#C5CEDD] hover:shadow-soft hover:-translate-y-0.5 transition-all duration-200 overflow-hidden cursor-pointer flex flex-col"
          @click="router.push(`/workspace/${item.id}`)"
        >
          <!-- Preview Thumbnail with enhanced crisp contrast -->
          <div class="relative aspect-square bg-[#E8EDF4] overflow-hidden border-b border-surface-divider">
            <img
              v-if="cardPreview(item)"
              :src="cardPreview(item)"
              :alt="item.name"
              class="w-full h-full object-cover contrast-[1.07] saturate-[1.04] group-hover:scale-[1.03] transition-transform duration-300"
            />
            <div v-else class="w-full h-full flex items-center justify-center text-ink-300">
              <AppIcon name="assets" class="w-9 h-9 opacity-65" />
            </div>

            <!-- Subtle Version Pill on Completed Assets -->
            <span
              v-if="item.status === 'completed'"
              class="absolute top-2 left-2 px-1.5 py-0.5 rounded-md bg-ink-900/72 backdrop-blur-sm text-[10px] font-mono num-tabular font-semibold text-white"
            >
              v{{ item.latest_version || 1 }}
            </span>

            <!-- Delete Button -->
            <button
              type="button"
              class="absolute top-2 right-2 w-7 h-7 rounded-lg bg-white/92 hover:bg-rose-50 text-ink-400 hover:text-rose-600 border border-black/[0.06] shadow-control flex items-center justify-center opacity-85 sm:opacity-0 sm:group-hover:opacity-100 transition-all"
              title="删除资产"
              @click.stop="confirmDeleteTarget = item"
            >
              <Trash2 class="w-3.5 h-3.5 stroke-[1.8]" />
            </button>
          </div>

          <!-- Card Metadata -->
          <div class="p-3 flex-1 flex flex-col justify-between gap-2">
            <div class="space-y-1.5">
              <h3 class="text-[13px] font-semibold text-ink-900 truncate leading-snug">
                {{ item.name }}
              </h3>
              <div class="inline-flex items-center gap-1.5 text-[11px] font-medium" :class="statusTextClass(item.status)">
                <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="statusDotClass(item.status)" />
                <span>{{ statusLabel(item.status) }}</span>
              </div>
            </div>

            <div class="text-[11px] space-y-0.5 pt-1.5 border-t border-surface-divider">
              <div
                v-if="item.bbox_mm && item.bbox_mm.length === 3"
                class="font-mono num-tabular text-ink-600 truncate"
              >
                {{ formatBBox(item.bbox_mm) }}
              </div>
              <div class="text-ink-400 num-tabular">
                {{ formatRelativeTime(item.updated_at || item.created_at) }}
              </div>
            </div>
          </div>
        </article>
      </div>
    </div>

    <!-- Delete Confirmation Modal -->
    <Teleport to="body">
      <Transition name="sheet">
        <div
          v-if="confirmDeleteTarget"
          class="fixed inset-0 z-50 flex items-center justify-center bg-ink-900/45 backdrop-blur-[2px] p-4"
          @click.self="confirmDeleteTarget = null"
        >
          <div class="sheet-panel w-full max-w-[336px] rounded-2xl bg-white shadow-soft border border-surface-border p-5 space-y-4">
            <div>
              <h3 class="text-[15px] font-semibold text-ink-900">确认删除该资产？</h3>
              <p class="mt-2 text-xs text-ink-600 leading-relaxed">
                将永久删除「{{ confirmDeleteTarget.name }}」及其所有历史版本与导出文件，删除后无法恢复。
              </p>
            </div>
            <div class="flex items-center justify-end gap-2">
              <button
                type="button"
                class="h-9 px-3.5 rounded-xl btn-secondary text-xs font-medium"
                @click="confirmDeleteTarget = null"
              >
                取消
              </button>
              <button
                type="button"
                :disabled="deleting"
                class="h-9 px-3.5 rounded-xl text-xs font-semibold text-white bg-rose-600 hover:bg-rose-700 disabled:opacity-50 shadow-control transition-colors"
                @click="executeDelete"
              >
                {{ deleting ? '删除中…' : '确认删除' }}
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<script setup>
import { inject, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Loader2, RefreshCw, Search, Trash2, X } from 'lucide-vue-next'
import { createSampleTask, deleteTask, listTasks } from '../api/client'
import AppIcon from '../components/icons/AppIcon.vue'

const router = useRouter()
const wideMode = inject('wideMode', ref(false))

const searchInputRef = ref(null)
const items = ref([])
const total = ref(0)
const loading = ref(false)
const seeding = ref(false)
const searchQuery = ref('')
const statusFilter = ref('all')
const confirmDeleteTarget = ref(null)
const deleting = ref(false)
const loadError = ref('')

let debounceTimer = null

const filters = [
  { value: 'all', label: '全部' },
  { value: 'completed', label: '已完成' },
  { value: 'running', label: '进行中' },
]

async function loadTasks() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await listTasks({
      limit: 50,
      offset: 0,
      search: searchQuery.value.trim(),
      status: statusFilter.value,
    })
    items.value = res.items || []
    total.value = res.total || 0
  } catch (err) {
    loadError.value = err?.message || '资产列表加载失败，请稍后重试。'
  } finally {
    loading.value = false
  }
}

function debouncedLoad() {
  if (debounceTimer) clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => loadTasks(), 240)
}

function clearSearch() {
  searchQuery.value = ''
  loadTasks()
}

function setFilter(val) {
  statusFilter.value = val
  loadTasks()
}

function cardPreview(item) {
  if (item.status === 'completed') {
    return item.thumbnail_url || item.preview_4view_url || item.input_url
  }
  return item.input_url || item.thumbnail_url
}

function statusLabel(status) {
  if (status === 'completed') return '已完成'
  if (status === 'failed') return '重建失败'
  if (status === 'cancelled') return '已取消'
  return '重建中…'
}

function statusTextClass(status) {
  if (status === 'completed') return 'text-emerald-700'
  if (status === 'failed') return 'text-rose-600'
  if (status === 'cancelled') return 'text-ink-400'
  return 'text-brand-600'
}

function statusDotClass(status) {
  if (status === 'completed') return 'bg-emerald-600'
  if (status === 'failed') return 'bg-rose-600'
  if (status === 'cancelled') return 'bg-ink-400'
  return 'bg-brand-600'
}

function formatBBox(bbox) {
  return `${Math.round(bbox[0])} × ${Math.round(bbox[1])} × ${Math.round(bbox[2])} mm`
}

function formatRelativeTime(isoStr) {
  if (!isoStr) return ''
  const d = new Date(isoStr)
  if (Number.isNaN(d.getTime())) return isoStr.slice(0, 10)
  const now = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  const isSameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  if (isSameDay) return `今天 ${hm}`
  const yest = new Date(now)
  yest.setDate(now.getDate() - 1)
  if (
    d.getFullYear() === yest.getFullYear() &&
    d.getMonth() === yest.getMonth() &&
    d.getDate() === yest.getDate()
  ) {
    return `昨天 ${hm}`
  }
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

async function executeDelete() {
  if (!confirmDeleteTarget.value || deleting.value) return
  deleting.value = true
  try {
    await deleteTask(confirmDeleteTarget.value.id)
    confirmDeleteTarget.value = null
    await loadTasks()
  } finally {
    deleting.value = false
  }
}

async function seedDemoAssets() {
  seeding.value = true
  try {
    await createSampleTask('phone_stand')
    await createSampleTask('portable_cup')
    await loadTasks()
  } finally {
    seeding.value = false
  }
}

function handleKeydown(ev) {
  if (ev.key === 'Escape' && confirmDeleteTarget.value) {
    confirmDeleteTarget.value = null
  } else if (
    ev.key === '/' &&
    document.activeElement?.tagName !== 'INPUT' &&
    document.activeElement?.tagName !== 'TEXTAREA'
  ) {
    ev.preventDefault()
    searchInputRef.value?.focus()
  }
}

onMounted(() => {
  loadTasks()
  window.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
  if (debounceTimer) clearTimeout(debounceTimer)
  window.removeEventListener('keydown', handleKeydown)
})
</script>
