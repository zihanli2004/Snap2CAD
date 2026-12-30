<template>
  <div class="w-full h-full cad-grid-bg flex flex-col justify-between p-4 overflow-y-auto thin-scroll">
    <!-- Failed / Cancelled State -->
    <div
      v-if="status === 'failed' || status === 'cancelled'"
      class="my-auto mx-auto w-full max-w-[344px] rounded-2xl bg-white border border-surface-border shadow-soft p-5 text-center space-y-3.5"
    >
      <div
        class="w-11 h-11 mx-auto rounded-2xl flex items-center justify-center border"
        :class="
          status === 'cancelled'
            ? 'bg-surface-base border-surface-border text-ink-500'
            : 'bg-rose-50 border-rose-200/80 text-rose-600'
        "
      >
        <Ban v-if="status === 'cancelled'" class="w-5 h-5 stroke-[1.8]" />
        <AlertCircle v-else class="w-5 h-5 stroke-[1.8]" />
      </div>
      <div>
        <h3 class="text-[14px] font-semibold text-ink-900">
          {{ status === 'cancelled' ? '重建任务已取消' : '三维重建未能完成' }}
        </h3>
        <p class="mt-1.5 text-xs text-ink-600 leading-relaxed break-words">
          {{ displayErrorMessage }}
        </p>
      </div>
      <div class="pt-1 flex items-center justify-center gap-2">
        <button
          type="button"
          class="h-9 px-4 rounded-xl btn-primary text-xs font-semibold"
          @click="$emit('retry')"
        >
          返回重新拍摄
        </button>
        <button
          v-if="showConfigHint"
          type="button"
          class="h-9 px-3.5 rounded-xl btn-secondary text-xs font-medium"
          @click="$emit('open-settings')"
        >
          查看服务状态
        </button>
      </div>
    </div>

    <!-- Active Reconstruction Running State -->
    <div v-else class="space-y-3">
      <!-- Top Agentic Status Card -->
      <div class="rounded-2xl bg-white/95 backdrop-blur-md border border-surface-border shadow-card p-4">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <Loader2 class="w-4 h-4 animate-spin text-brand-600 shrink-0" />
            <span class="text-xs font-semibold text-ink-900 truncate">
              {{ progress.message || currentStepMsg || '正在执行参数化三维重建…' }}
            </span>
          </div>
          <span class="text-[11px] font-mono num-tabular font-medium text-ink-400 shrink-0">
            {{ formattedElapsed }}
          </span>
        </div>

        <!-- Progress bar -->
        <div class="mt-3 h-1.5 w-full rounded-full bg-surface-muted overflow-hidden">
          <div
            class="h-full rounded-full bg-brand-600 transition-all duration-500"
            :style="{ width: `${Math.max(8, progress.progress_pct || 10)}%` }"
          />
        </div>

        <!-- 4-Stage Pipeline Indicator -->
        <div class="mt-3 grid grid-cols-4 gap-1.5">
          <div
            v-for="step in stages"
            :key="step.idx"
            class="flex items-center justify-center gap-1 text-center rounded-xl py-1.5 px-1 text-[11px] font-medium border transition-colors"
            :class="stageBoxClass(step.idx)"
          >
            <Check v-if="currentStageIndex > step.idx" class="w-3 h-3 shrink-0 stroke-[2.4]" />
            <span class="truncate">{{ step.label }}</span>
          </div>
        </div>

        <!-- Iteration counters & Cancel -->
        <div class="mt-3 pt-2.5 border-t border-surface-divider flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 text-[11px] text-ink-500 num-tabular">
            <span
              v-if="progress.outer_round > 0"
              class="px-2 py-0.5 rounded-md bg-brand-50 text-brand-700 font-medium"
            >
              外观核查 {{ progress.outer_round }}/{{ progress.max_visual_rounds || 3 }}
            </span>
            <span
              v-if="progress.inner_attempt > 0"
              class="px-2 py-0.5 rounded-md bg-surface-muted text-ink-600 font-medium"
            >
              校验 {{ progress.inner_attempt }}/{{ progress.max_compile_retries || 4 }}
            </span>
          </div>
          <button
            type="button"
            :disabled="cancelling"
            class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium text-ink-500 hover:text-rose-600 hover:bg-rose-50 disabled:opacity-50 transition-colors"
            @click="$emit('cancel')"
          >
            <Square class="w-2.5 h-2.5 fill-current" />
            <span>{{ cancelling ? '取消中…' : '取消任务' }}</span>
          </button>
        </div>
      </div>

      <!-- Intermediate Preview + Progress Log -->
      <div class="grid grid-cols-1 gap-2.5">
        <div
          v-if="progress.latest_preview_url"
          class="rounded-2xl bg-white border border-surface-border shadow-card p-3 flex items-center gap-3 cursor-zoom-in hover:border-[#C5CEDD] transition-colors"
          @click="previewZoom = true"
        >
          <img
            :src="progress.latest_preview_url"
            alt="当前四视图预览"
            class="w-[72px] h-[72px] rounded-xl object-cover border border-surface-divider bg-[#E8EDF4] contrast-[1.06] shrink-0"
          />
          <div class="min-w-0">
            <div class="text-xs font-semibold text-ink-900">当前阶段四视图预览</div>
            <p class="text-[11px] text-ink-500 mt-1 leading-relaxed">
              系统正在对照实拍原图核查模型外观，并持续优化局部细节。
            </p>
          </div>
        </div>

        <div class="rounded-2xl bg-white/95 border border-surface-border shadow-card p-3.5">
          <div class="text-[11px] font-semibold text-ink-500 mb-2">重建进度记录</div>
          <div class="space-y-1.5 max-h-28 overflow-y-auto thin-scroll">
            <div
              v-for="(ev, idx) in recentEvents"
              :key="idx"
              class="flex items-start gap-2 text-[11px] leading-snug"
            >
              <span
                class="w-1.5 h-1.5 rounded-full mt-1.5 shrink-0"
                :class="{
                  'bg-emerald-600': ev.level === 'success',
                  'bg-amber-500': ev.level === 'warning',
                  'bg-rose-600': ev.level === 'error',
                  'bg-brand-600': !ev.level || ev.level === 'info',
                }"
              />
              <span class="text-ink-700">{{ ev.message }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Lightbox for Intermediate Preview -->
    <Teleport to="body">
      <Transition name="fade">
        <div
          v-if="previewZoom && progress.latest_preview_url"
          class="fixed inset-0 z-50 bg-ink-900/85 backdrop-blur-sm flex items-center justify-center p-4"
          @click="previewZoom = false"
        >
          <button
            type="button"
            class="absolute top-4 right-4 w-9 h-9 rounded-full bg-white/15 hover:bg-white/25 text-white flex items-center justify-center transition-colors"
            title="关闭大图"
            @click="previewZoom = false"
          >
            <X class="w-5 h-5" />
          </button>
          <img
            :src="progress.latest_preview_url"
            alt="中间阶段四视图"
            class="max-w-full max-h-[88vh] object-contain rounded-xl shadow-2xl bg-white"
            @click.stop
          />
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertCircle, Ban, Check, Loader2, Square, X } from 'lucide-vue-next'

const props = defineProps({
  status: { type: String, default: 'queued' },
  currentStepMsg: { type: String, default: '' },
  errorMsg: { type: String, default: '' },
  progress: { type: Object, default: () => ({}) },
  cancelling: { type: Boolean, default: false },
})

defineEmits(['cancel', 'retry', 'open-settings'])

const previewZoom = ref(false)

const stages = [
  { idx: 1, label: '结构解析' },
  { idx: 2, label: '模型构建' },
  { idx: 3, label: '几何校验' },
  { idx: 4, label: '外观核查' },
]

const localTick = ref(0)
let timer = null

function handleKeydown(ev) {
  if (ev.key === 'Escape' && previewZoom.value) {
    previewZoom.value = false
  }
}

onMounted(() => {
  timer = setInterval(() => {
    localTick.value += 1
  }, 1000)
  window.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  window.removeEventListener('keydown', handleKeydown)
})

const currentStageIndex = computed(() => props.progress?.stage_index || 0)

const displayErrorMessage = computed(() => {
  const raw = props.errorMsg || props.currentStepMsg
  if (!raw) return '处理过程中出现异常，请检查服务状态或更换清晰照片后重试。'
  return raw.replace(/^[A-Za-z]+Error:\s*/i, '')
})

const showConfigHint = computed(() => {
  const msg = props.errorMsg || ''
  return /api|key|配置|鉴权|auth/i.test(msg)
})

const formattedElapsed = computed(() => {
  const sec = Math.max(Math.round(props.progress?.elapsed_s || 0), localTick.value)
  const mins = Math.floor(sec / 60)
  const rem = sec % 60
  if (mins === 0) return `${rem} 秒`
  return `${mins} 分 ${String(rem).padStart(2, '0')} 秒`
})

const recentEvents = computed(() => {
  const list = props.progress?.events || []
  return [...list].reverse().slice(0, 12)
})

function stageBoxClass(idx) {
  const cur = currentStageIndex.value
  if (cur > idx) return 'bg-emerald-50/80 text-emerald-700 border-emerald-200/70'
  if (cur === idx) return 'bg-brand-50 text-brand-700 border-brand-200 font-semibold'
  return 'bg-surface-base text-ink-400 border-surface-divider'
}
</script>
