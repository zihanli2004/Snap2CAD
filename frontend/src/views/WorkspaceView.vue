<template>
  <div class="h-full flex flex-col bg-surface-base overflow-hidden">
    <!-- Top Workspace App Bar -->
    <header
      class="h-[54px] px-3 bg-white border-b border-surface-border flex items-center justify-between gap-2 shrink-0 z-20"
    >
      <div class="flex items-center gap-1.5 min-w-0">
        <button
          type="button"
          class="w-8 h-8 rounded-xl text-ink-600 hover:text-ink-900 hover:bg-surface-muted flex items-center justify-center shrink-0 transition-colors active:scale-95"
          title="返回资产列表"
          @click="goBack"
        >
          <ArrowLeft class="w-4 h-4 stroke-[2]" />
        </button>
        <h1 class="text-[15px] font-semibold tracking-tight text-ink-900 truncate">
          {{ task?.name || '正在加载模型…' }}
        </h1>
      </div>

      <div class="flex items-center gap-1.5 shrink-0">
        <!-- Custom Version Popover Selector -->
        <div v-if="task?.versions?.length" ref="versionMenuRef" class="relative">
          <button
            type="button"
            class="inline-flex items-center gap-1 h-8 px-2.5 rounded-xl btn-secondary text-xs font-mono num-tabular font-semibold"
            :aria-expanded="versionMenuOpen"
            aria-haspopup="listbox"
            @click="versionMenuOpen = !versionMenuOpen"
          >
            <span>v{{ selectedVersion }}</span>
            <ChevronDown
              class="w-3.5 h-3.5 text-ink-400 transition-transform duration-150"
              :class="versionMenuOpen ? 'rotate-180' : ''"
            />
          </button>

          <Transition name="popover">
            <div
              v-if="versionMenuOpen"
              class="absolute right-0 mt-1.5 w-52 rounded-xl bg-white border border-surface-border shadow-soft p-1 z-30"
              role="listbox"
            >
              <button
                v-for="v in reversedVersions"
                :key="v.version"
                type="button"
                class="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg text-left transition-colors"
                :class="
                  v.version === selectedVersion
                    ? 'bg-brand-50/80 text-brand-700'
                    : 'text-ink-700 hover:bg-surface-base'
                "
                @click="selectVersionFromMenu(v.version)"
              >
                <div class="min-w-0">
                  <div class="flex items-center gap-1.5">
                    <span class="font-mono num-tabular text-xs font-semibold">v{{ v.version }}</span>
                    <span class="text-[11px] truncate opacity-80">{{ versionTypeLabel(v.edit_type) }}</span>
                  </div>
                  <div
                    v-if="v.bbox_mm && v.bbox_mm.length === 3"
                    class="text-[10px] font-mono num-tabular text-ink-400 mt-0.5"
                  >
                    {{ v.bbox_mm.map((n) => Math.round(n)).join('×') }} mm
                  </div>
                </div>
                <Check v-if="v.version === selectedVersion" class="w-3.5 h-3.5 text-brand-600 shrink-0" />
              </button>
            </div>
          </Transition>
        </div>

        <!-- Export Button -->
        <button
          v-if="isCompleted && activeVersion"
          type="button"
          class="inline-flex items-center gap-1.5 h-8 px-3 rounded-xl btn-secondary text-xs font-medium"
          @click="exportOpen = true"
        >
          <AppIcon name="export" class="w-3.5 h-3.5" />
          <span>导出</span>
        </button>
      </div>
    </header>

    <!-- Main Body: stacked on compact view, side-by-side on wide desktop -->
    <div
      class="relative flex-1 min-h-0 flex flex-col"
      :class="wideMode ? 'lg:flex-row' : ''"
    >
      <!-- Transient Version Feedback Toast -->
      <Transition name="popover">
        <div
          v-if="toastMsg"
          class="pointer-events-none absolute top-3 left-1/2 -translate-x-1/2 z-30 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-ink-900/90 backdrop-blur-md text-white text-xs font-medium shadow-soft"
        >
          <Check class="w-3.5 h-3.5 text-emerald-400" />
          <span>{{ toastMsg }}</span>
        </div>
      </Transition>

      <!-- Viewport Region -->
      <div
        class="relative shrink-0 border-b border-surface-border"
        :class="wideMode ? 'h-[50%] lg:h-full lg:w-[58%] lg:border-b-0 lg:border-r' : 'h-[52%]'"
      >
        <div
          v-if="initialLoading"
          class="w-full h-full cad-stage-light flex flex-col items-center justify-center text-ink-500 gap-2 text-xs"
        >
          <Loader2 class="w-5 h-5 animate-spin text-brand-600" />
          <span>正在加载工作台…</span>
        </div>

        <ModelViewer3D
          v-else-if="isCompleted && activeVersion"
          :glb-url="activeVersion.glb_url"
          :preview4-view-url="activeVersion.preview_4view_url"
          :input-urls="task?.input_urls || []"
          :validation="activeVersion.validation"
          :model-alt="task?.name"
        />

        <StepTracker
          v-else
          :status="task?.status || 'queued'"
          :current-step-msg="task?.current_step_msg || ''"
          :error-msg="task?.error_msg || ''"
          :progress="task?.live_progress || {}"
          :cancelling="cancelling"
          @cancel="handleCancel"
          @retry="router.push('/capture')"
          @open-settings="openSettings"
        />
      </div>

      <!-- Interactive Editing Panel -->
      <div class="flex-1 min-h-0 flex flex-col bg-white">
        <!-- 3-Tab Header with Bespoke Icons & Parameter Count -->
        <div class="grid grid-cols-3 border-b border-surface-border px-2 shrink-0 bg-white">
          <button
            v-for="tab in tabs"
            :key="tab.id"
            type="button"
            class="relative py-2.5 px-2 text-xs font-medium flex items-center justify-center gap-1.5 transition-colors whitespace-nowrap"
            :class="
              activeTab === tab.id
                ? 'text-brand-600 font-semibold'
                : 'text-ink-500 hover:text-ink-900'
            "
            @click="activeTab = tab.id"
          >
            <AppIcon :name="tab.icon" class="w-4 h-4 shrink-0" />
            <span>{{ tab.label }}</span>
            <span
              v-if="tab.id === 'params' && paramCount > 0"
              class="px-1.5 py-[1px] rounded-full text-[10px] font-mono num-tabular"
              :class="activeTab === 'params' ? 'bg-brand-50 text-brand-700' : 'bg-surface-muted text-ink-500'"
            >
              {{ paramCount }}
            </span>
            <span
              v-if="activeTab === tab.id"
              class="absolute bottom-0 inset-x-3 h-[2px] rounded-full bg-brand-600"
            />
          </button>
        </div>

        <!-- Tab Body -->
        <div class="flex-1 min-h-0 overflow-hidden">
          <div
            v-if="!isCompleted || !activeVersion"
            class="h-full flex flex-col items-center justify-center p-6 text-center text-ink-400 text-xs bg-surface-base/50"
          >
            <div class="w-11 h-11 rounded-2xl bg-white border border-surface-border shadow-card flex items-center justify-center text-ink-400 mb-3">
              <AppIcon name="sliders" class="w-5 h-5" />
            </div>
            <p v-if="isRunning" class="max-w-[260px] leading-relaxed text-ink-500">
              三维模型生成完成后，将自动开启自然语言修改、参数微调与源码查看。
            </p>
            <p v-else class="text-ink-500">当前任务尚未生成可用模型版本。</p>
          </div>

          <NLEditPanel
            v-else-if="activeTab === 'nl'"
            :versions="task.versions"
            :active-version-num="selectedVersion"
            :params="activeVersion.params"
            :submitting="editingNL"
            :pending-instruction="pendingNLInstruction"
            :error-msg="nlError"
            @submit-nl="handleNLEdit"
            @select-version="switchVersion"
          />

          <ParamFormPanel
            v-else-if="activeTab === 'params'"
            :params="activeVersion.params"
            :params-meta="activeVersion.params_meta"
            :submitting="editingParams"
            :error-msg="paramError"
            @apply="handleParamEdit"
          />

          <CodeAuditPanel
            v-else
            :code="activeVersion.code"
            :object-plan="task.object_plan"
            :validation="activeVersion.validation"
            :vqga-report="activeVersion.vqga_report"
            :iterations="activeVersion.iterations"
          />
        </div>
      </div>
    </div>

    <!-- Bottom Slide-Up Export Drawer -->
    <ExportSheet
      :open="exportOpen"
      :task-id="taskId"
      :version="selectedVersion"
      :task-name="task?.name || '三维模型'"
      @close="exportOpen = false"
    />
  </div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, Check, ChevronDown, Loader2 } from 'lucide-vue-next'
import {
  cancelTask,
  editTaskNL,
  editTaskParams,
  getTaskDetail,
} from '../api/client'
import CodeAuditPanel from '../components/CodeAuditPanel.vue'
import ExportSheet from '../components/ExportSheet.vue'
import AppIcon from '../components/icons/AppIcon.vue'
import ModelViewer3D from '../components/ModelViewer3D.vue'
import NLEditPanel from '../components/NLEditPanel.vue'
import ParamFormPanel from '../components/ParamFormPanel.vue'
import StepTracker from '../components/StepTracker.vue'

const route = useRoute()
const router = useRouter()
const wideMode = inject('wideMode', ref(false))
const openSettings = inject('openSettings', () => {})

const taskId = computed(() => String(route.params.taskId || ''))
const task = ref(null)
const selectedVersion = ref(1)
const initialLoading = ref(true)
const activeTab = ref('nl')
const exportOpen = ref(false)
const versionMenuOpen = ref(false)
const versionMenuRef = ref(null)

const cancelling = ref(false)
const editingParams = ref(false)
const editingNL = ref(false)
const pendingNLInstruction = ref('')
const paramError = ref('')
const nlError = ref('')
const toastMsg = ref('')

let pollTimer = null
let toastTimer = null

const tabs = [
  { id: 'nl', label: '自然语言修改', icon: 'prompt' },
  { id: 'params', label: '参数微调', icon: 'sliders' },
  { id: 'code', label: '源码与校验', icon: 'code' },
]

const RUNNING_STATES = new Set(['queued', 'preprocessing', 'parsing', 'synthesizing', 'verifying'])

const isRunning = computed(() => RUNNING_STATES.has(task.value?.status))
const isCompleted = computed(() => task.value?.status === 'completed')
const activeVersion = computed(() => task.value?.active_version || null)
const reversedVersions = computed(() => [...(task.value?.versions || [])].reverse())
const paramCount = computed(() => {
  if (activeVersion.value?.params_meta?.length) return activeVersion.value.params_meta.length
  return Object.keys(activeVersion.value?.params || {}).length
})

function showToast(msg) {
  toastMsg.value = msg
  if (toastTimer) clearTimeout(toastTimer)
  toastTimer = setTimeout(() => {
    toastMsg.value = ''
  }, 2400)
}

function versionTypeLabel(t) {
  if (t === 'initial') return '初始重建'
  if (t === 'param_edit') return '参数微调'
  if (t === 'nl_edit') return '自然语言修改'
  return '版本更新'
}

async function fetchTask(versionNum = null) {
  if (!taskId.value) return
  try {
    const data = await getTaskDetail(taskId.value, versionNum)
    task.value = data
    if (data.active_version?.version) {
      selectedVersion.value = data.active_version.version
    } else if (data.latest_version > 0) {
      selectedVersion.value = data.latest_version
    }
    if (!RUNNING_STATES.has(data.status)) {
      stopPolling()
    }
  } catch {
    stopPolling()
  } finally {
    initialLoading.value = false
  }
}

function startPolling() {
  stopPolling()
  pollTimer = setInterval(() => {
    if (isRunning.value) {
      fetchTask(null)
    } else {
      stopPolling()
    }
  }, 1200)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

async function switchVersion(ver) {
  if (!ver || ver === selectedVersion.value) return
  paramError.value = ''
  nlError.value = ''
  await fetchTask(ver)
}

function selectVersionFromMenu(ver) {
  versionMenuOpen.value = false
  switchVersion(ver)
}

async function handleCancel() {
  if (cancelling.value) return
  cancelling.value = true
  try {
    await cancelTask(taskId.value)
    await fetchTask(null)
  } finally {
    cancelling.value = false
  }
}

async function handleParamEdit(updates) {
  editingParams.value = true
  paramError.value = ''
  try {
    const res = await editTaskParams(taskId.value, selectedVersion.value, updates)
    await fetchTask(res.version)
    showToast(`已生成版本 v${res.version}`)
  } catch (err) {
    paramError.value = err?.message || '参数更新失败，请检查数值范围后重试。'
  } finally {
    editingParams.value = false
  }
}

async function handleNLEdit(instruction) {
  editingNL.value = true
  pendingNLInstruction.value = instruction
  nlError.value = ''
  try {
    const res = await editTaskNL(taskId.value, selectedVersion.value, instruction)
    await fetchTask(res.version)
    showToast(`已生成版本 v${res.version}`)
  } catch (err) {
    nlError.value = err?.message || '指令执行失败，请调整描述后重试。'
  } finally {
    editingNL.value = false
    pendingNLInstruction.value = ''
  }
}

function goBack() {
  if (window.history.length > 1) {
    router.push('/history')
  } else {
    router.push('/capture')
  }
}

function handleDocumentClick(ev) {
  if (versionMenuOpen.value && versionMenuRef.value && !versionMenuRef.value.contains(ev.target)) {
    versionMenuOpen.value = false
  }
}

function handleKeydown(ev) {
  if (ev.key === 'Escape' && versionMenuOpen.value) {
    versionMenuOpen.value = false
  }
}

watch(
  taskId,
  async () => {
    initialLoading.value = true
    versionMenuOpen.value = false
    await fetchTask(null)
    if (isRunning.value) {
      startPolling()
    }
  },
  { immediate: true }
)

onMounted(() => {
  document.addEventListener('click', handleDocumentClick)
  window.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
  stopPolling()
  if (toastTimer) clearTimeout(toastTimer)
  document.removeEventListener('click', handleDocumentClick)
  window.removeEventListener('keydown', handleKeydown)
})
</script>
