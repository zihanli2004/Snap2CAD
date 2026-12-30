<template>
  <Teleport to="body">
    <Transition name="sheet">
      <div
        v-if="open"
        class="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-ink-900/45 backdrop-blur-[2px] p-0 sm:p-4"
        @click.self="$emit('close')"
      >
        <div
          class="sheet-panel w-full sm:max-w-[388px] rounded-t-3xl sm:rounded-2xl bg-white shadow-soft border border-surface-border overflow-hidden safe-bottom"
        >
          <!-- Mobile Grab Indicator -->
          <div class="sm:hidden flex justify-center pt-2.5 pb-0.5">
            <span class="w-9 h-1 rounded-full bg-surface-border" />
          </div>

          <div class="flex items-center justify-between px-5 py-4 border-b border-surface-divider">
            <div class="flex items-center gap-2.5 min-w-0">
              <div class="w-8 h-8 rounded-xl bg-surface-base border border-surface-border text-ink-700 flex items-center justify-center shrink-0">
                <AppIcon name="settings" class="w-4 h-4" />
              </div>
              <div class="min-w-0">
                <h3 class="text-[15px] font-semibold text-ink-900">服务运行状态</h3>
                <p class="text-[11px] text-ink-500 mt-0.5 truncate">实时查看三维重建与建模服务健康状况</p>
              </div>
            </div>
            <button
              type="button"
              class="w-8 h-8 rounded-xl text-ink-400 hover:text-ink-700 hover:bg-surface-muted flex items-center justify-center shrink-0 transition-colors"
              title="关闭"
              @click="$emit('close')"
            >
              <X class="w-4 h-4" />
            </button>
          </div>

          <div class="p-5 space-y-4">
            <!-- Core Service Health Cards -->
            <div class="grid grid-cols-2 gap-2.5">
              <div class="rounded-xl bg-surface-base border border-surface-border p-3.5">
                <div class="text-[11px] text-ink-500">三维建模引擎</div>
                <div class="mt-1.5 flex items-center gap-1.5 text-xs font-semibold">
                  <span
                    class="w-1.5 h-1.5 rounded-full shrink-0"
                    :class="health?.cadquery_ready ? 'bg-emerald-600' : 'bg-rose-600'"
                  />
                  <span :class="health?.cadquery_ready ? 'text-emerald-700' : 'text-rose-700'">
                    {{ health?.cadquery_ready ? '运行正常' : '暂不可用' }}
                  </span>
                </div>
              </div>

              <div class="rounded-xl bg-surface-base border border-surface-border p-3.5">
                <div class="text-[11px] text-ink-500">智能重建服务</div>
                <div class="mt-1.5 flex items-center gap-1.5 text-xs font-semibold">
                  <span
                    class="w-1.5 h-1.5 rounded-full shrink-0"
                    :class="health?.vlm_configured ? 'bg-emerald-600' : 'bg-amber-500'"
                  />
                  <span :class="health?.vlm_configured ? 'text-emerald-700' : 'text-amber-700'">
                    {{ health?.vlm_configured ? '运行正常' : '暂未就绪' }}
                  </span>
                </div>
              </div>
            </div>

            <!-- Active Queue Summary -->
            <div class="rounded-xl bg-surface-base border border-surface-border px-3.5 py-2.5 flex items-center justify-between text-xs">
              <span class="text-ink-500">当前运行中任务</span>
              <span class="font-mono num-tabular font-semibold text-ink-900">
                {{ health?.active_tasks ?? 0 }} 项
              </span>
            </div>

            <!-- User-Facing Status Note -->
            <p class="text-[11px] leading-relaxed text-ink-500">
              <template v-if="allReady">
                所有核心服务均运行正常，您可以直接拍摄实物照片或使用示例模型体验参数化三维重建。
              </template>
              <template v-else-if="health === null">
                暂时无法连接到后端服务，请稍后点击刷新重试。
              </template>
              <template v-else>
                部分重建服务暂未就绪，您仍可在首页使用「示例模型快速体验」预览三维模型、微调参数与导出文件。
              </template>
            </p>

            <!-- Footer Actions -->
            <div class="pt-1 flex items-center justify-end gap-2">
              <button
                type="button"
                :disabled="refreshing"
                class="h-9 px-3.5 rounded-xl btn-secondary text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
                @click="$emit('refresh')"
              >
                <RefreshCw class="w-3.5 h-3.5" :class="refreshing ? 'animate-spin' : ''" />
                <span>{{ refreshing ? '刷新中…' : '刷新状态' }}</span>
              </button>
              <button
                type="button"
                class="h-9 px-4 rounded-xl btn-ink text-xs font-medium"
                @click="$emit('close')"
              >
                关闭
              </button>
            </div>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { RefreshCw, X } from 'lucide-vue-next'
import AppIcon from './icons/AppIcon.vue'

const props = defineProps({
  open: Boolean,
  health: Object,
  refreshing: Boolean,
})

const emit = defineEmits(['close', 'refresh'])

const allReady = computed(() => Boolean(props.health?.cadquery_ready && props.health?.vlm_configured))

function handleKeydown(ev) {
  if (ev.key === 'Escape' && props.open) {
    emit('close')
  }
}

onMounted(() => window.addEventListener('keydown', handleKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', handleKeydown))
</script>
