<template>
  <div class="min-h-full h-[100dvh] w-full flex flex-col items-center justify-center studio-desk-bg sm:p-4">
    <!-- Desktop Companion Bar (hidden on mobile) -->
    <div
      class="hidden lg:flex items-center justify-between w-full mb-3 px-0.5 transition-all duration-300"
      :class="wideMode ? 'max-w-[1160px]' : 'max-w-[436px]'"
    >
      <div class="flex items-center gap-2 text-xs text-ink-500">
        <span class="inline-flex items-center justify-center w-5 h-5 rounded-md bg-ink-900 text-white">
          <AppIcon name="brand" class="w-3.5 h-3.5" />
        </span>
        <span class="font-semibold text-ink-900 tracking-tight">Snap2CAD</span>
        <span class="text-ink-300">/</span>
        <span class="text-ink-500">参数化三维建模工作台</span>
      </div>

      <!-- Segmented Layout Switcher -->
      <div class="inline-flex items-center p-0.5 rounded-xl seg-track text-[11px] font-medium">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[9px] transition-all"
          :class="!wideMode ? 'seg-thumb font-semibold' : 'text-ink-500 hover:text-ink-700'"
          @click="wideMode = false"
        >
          <Smartphone class="w-3.5 h-3.5 stroke-[1.8]" />
          <span>紧凑视图</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[9px] transition-all"
          :class="wideMode ? 'seg-thumb font-semibold' : 'text-ink-500 hover:text-ink-700'"
          @click="wideMode = true"
        >
          <Monitor class="w-3.5 h-3.5 stroke-[1.8]" />
          <span>宽屏工作台</span>
        </button>
      </div>
    </div>

    <!-- Main Application Shell -->
    <div
      class="w-full h-full sm:h-[min(92vh,880px)] bg-surface-base flex flex-col overflow-hidden sm:rounded-[24px] sm:shadow-shell sm:ring-1 sm:ring-black/[0.06] transition-all duration-300"
      :class="wideMode ? 'sm:max-w-[1160px]' : 'sm:max-w-[436px]'"
    >
      <!-- Active Routed View -->
      <main class="flex-1 min-h-0 overflow-hidden">
        <RouterView />
      </main>

      <!-- Bottom 2-Tab Navigation Bar -->
      <nav
        v-if="showTabBar"
        class="bg-white/95 backdrop-blur-md border-t border-surface-border grid grid-cols-2 px-3 pt-1.5 pb-1 shrink-0 safe-bottom"
        aria-label="主导航"
      >
        <RouterLink
          to="/capture"
          class="group py-1 flex flex-col items-center justify-center gap-1 text-[11px] font-medium transition-colors"
          :class="route.name === 'capture' ? 'text-brand-600' : 'text-ink-400 hover:text-ink-700'"
        >
          <span
            class="px-5 py-1 rounded-full transition-colors flex items-center justify-center"
            :class="route.name === 'capture' ? 'bg-brand-50 text-brand-600' : 'group-hover:bg-surface-muted'"
          >
            <AppIcon name="viewfinder" class="w-[19px] h-[19px]" />
          </span>
          <span :class="route.name === 'capture' ? 'font-semibold' : ''">随身智拍</span>
        </RouterLink>

        <RouterLink
          to="/history"
          class="group py-1 flex flex-col items-center justify-center gap-1 text-[11px] font-medium transition-colors"
          :class="route.name === 'history' ? 'text-brand-600' : 'text-ink-400 hover:text-ink-700'"
        >
          <span
            class="px-5 py-1 rounded-full transition-colors flex items-center justify-center"
            :class="route.name === 'history' ? 'bg-brand-50 text-brand-600' : 'group-hover:bg-surface-muted'"
          >
            <AppIcon name="assets" class="w-[19px] h-[19px]" />
          </span>
          <span :class="route.name === 'history' ? 'font-semibold' : ''">我的资产</span>
        </RouterLink>
      </nav>
    </div>

    <!-- Global System Status Modal -->
    <SettingsModal
      :open="settingsOpen"
      :health="systemHealth"
      :refreshing="refreshingHealth"
      @close="settingsOpen = false"
      @refresh="refreshHealth"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, provide, ref } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { Monitor, Smartphone } from 'lucide-vue-next'
import { getSystemHealth } from './api/client'
import AppIcon from './components/icons/AppIcon.vue'
import SettingsModal from './components/SettingsModal.vue'

const route = useRoute()
const wideMode = ref(false)
const settingsOpen = ref(false)
const systemHealth = ref(null)
const refreshingHealth = ref(false)

const showTabBar = computed(() => route.name !== 'workspace')

provide('wideMode', wideMode)
provide('systemHealth', systemHealth)
provide('openSettings', () => {
  refreshHealth()
  settingsOpen.value = true
})

async function refreshHealth() {
  refreshingHealth.value = true
  try {
    systemHealth.value = await getSystemHealth()
  } catch {
    systemHealth.value = null
  } finally {
    refreshingHealth.value = false
  }
}

onMounted(() => refreshHealth())
</script>
