<template>
  <div
    class="relative w-full h-full overflow-hidden select-none"
    :class="viewMode === '4view' ? 'bg-[#E9EEF5]' : 'cad-stage-light'"
  >
    <!-- Mode A: Interactive <model-viewer> 3D Viewport (Single Calibrated Light Studio Stage) -->
    <div
      v-if="viewMode === '3d' && glbUrl"
      class="w-full h-full cad-viewer-surface"
    >
      <model-viewer
        ref="viewerRef"
        :src="glbUrl"
        :alt="modelAlt"
        camera-controls
        touch-action="none"
        shadow-intensity="0.72"
        shadow-softness="0.78"
        exposure="0.94"
        tone-mapping="neutral"
        environment-image="neutral"
        interaction-prompt="none"
        camera-orbit="38deg 66deg auto"
        camera-target="auto auto auto"
        min-camera-orbit="auto auto 115%"
        max-camera-orbit="auto auto 420%"
        class="w-full h-full block bg-transparent cad-viewer-surface"
        @load="handleModelLoad"
        @error="handleModelError"
        @camera-change="handleCameraChange"
      />
    </div>

    <!-- Mode B: 2×2 Engineering Four-View Render (Full-Fit Safe Area, Zero Clipping / Occlusion) -->
    <div
      v-else-if="viewMode === '4view' && preview4ViewUrl"
      class="w-full h-full min-w-0 min-h-0 pt-12 pb-3 pl-3 pr-[68px] flex items-center justify-center box-border"
    >
      <img
        :src="preview4ViewUrl"
        alt="工程四视图"
        title="点击放大查看四视图"
        class="min-w-0 min-h-0 max-w-full max-h-full w-auto h-auto object-contain rounded-xl border border-surface-border bg-white shadow-card contrast-[1.04] cursor-zoom-in block"
        @click="lightboxSrc = preview4ViewUrl"
      />
    </div>

    <!-- Fallback loading / missing state -->
    <div
      v-else
      class="w-full h-full flex flex-col items-center justify-center gap-2.5 text-xs px-6 text-center text-ink-500"
    >
      <AppIcon name="assets" class="w-8 h-8 opacity-60" />
      <span>{{ modelError ? '三维模型加载失败，可切换至四视图查看' : '正在准备三维视口…' }}</span>
    </div>

    <!-- Subtle loading pill while GLB loads -->
    <Transition name="fade">
      <div
        v-if="viewMode === '3d' && glbUrl && !modelLoaded && !modelError"
        class="pointer-events-none absolute inset-0 z-10 flex items-center justify-center"
      >
        <div
          class="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-white/90 backdrop-blur-md border border-black/[0.08] text-ink-700 text-xs font-medium shadow-float"
        >
          <Loader2 class="w-3.5 h-3.5 animate-spin text-brand-600" />
          <span>正在加载三维模型…</span>
        </div>
      </div>
    </Transition>

    <!-- Subtle first-visit gesture hint (fades out on first interaction) -->
    <Transition name="fade">
      <div
        v-if="viewMode === '3d' && glbUrl && modelLoaded && !hasInteracted"
        class="pointer-events-none absolute bottom-12 left-1/2 -translate-x-1/2 z-10 px-2.5 py-1 rounded-full text-[10px] font-medium bg-white/80 backdrop-blur-md border border-black/[0.07] text-ink-500 whitespace-nowrap"
      >
        单指自由旋转视角 · 双指缩放平移
      </div>
    </Transition>

    <!-- Top-Left: Single Clean Geometry & Scale Status Pill -->
    <div class="absolute top-3 left-3 z-10">
      <div
        class="inline-flex items-center gap-2 px-2.5 py-1.5 rounded-xl bg-white/90 backdrop-blur-md border border-black/[0.08] text-[11px] text-ink-900 shadow-float"
        :title="scaleTooltip"
      >
        <span class="inline-flex items-center gap-1.5 font-medium">
          <span
            class="w-1.5 h-1.5 rounded-full shrink-0"
            :class="isValidBrep ? 'bg-emerald-600' : 'bg-amber-500'"
          />
          <span>{{ isValidBrep ? '实体有效' : '几何待检' }}</span>
        </span>
        <span class="w-px h-3 bg-ink-900/12" aria-hidden="true" />
        <span
          v-if="scaleMode === 'hard' && meanErrorPct !== null"
          class="font-mono num-tabular text-ink-600"
        >
          误差 {{ meanErrorPct.toFixed(1) }}%
        </span>
        <span v-else class="text-ink-500">智能估算尺寸</span>
      </div>
    </div>

    <!-- Right-Edge Unified Vertical Control Rail (Never occludes bottom center or 4-view drawing) -->
    <div
      class="absolute top-2.5 right-2.5 z-10 flex flex-col items-center gap-1.5 w-[50px] max-h-[calc(100%-20px)] overflow-y-auto no-scrollbar"
    >
      <!-- Minimal Floating XYZ Orientation Cue (3D Mode only; 4-view has its own triad) -->
      <div
        v-if="viewMode === '3d'"
        class="w-8 h-8 flex items-center justify-center"
        title="三维坐标系（单位：mm）"
      >
        <svg viewBox="0 0 44 44" class="w-8 h-8" aria-hidden="true">
          <line x1="22" y1="24" x2="22" y2="8" stroke="#2555CE" stroke-width="1.8" stroke-linecap="round" />
          <text x="19.3" y="6.6" font-size="7.5" font-weight="700" fill="#2555CE">Z</text>
          <line x1="22" y1="24" x2="35.5" y2="31.5" stroke="#D14343" stroke-width="1.8" stroke-linecap="round" />
          <text x="36.2" y="35.8" font-size="7.5" font-weight="700" fill="#D14343">X</text>
          <line x1="22" y1="24" x2="8.5" y2="31.5" stroke="#268553" stroke-width="1.8" stroke-linecap="round" />
          <text x="3" y="35.8" font-size="7.5" font-weight="700" fill="#268553">Y</text>
          <circle cx="22" cy="24" r="2" fill="#334155" />
        </svg>
      </div>

      <!-- Camera Angle Presets Rail (3D Mode) -->
      <div
        v-if="viewMode === '3d' && glbUrl"
        class="w-full flex flex-col gap-0.5 rounded-xl p-1 bg-white/90 backdrop-blur-md border border-black/[0.08] shadow-float"
      >
        <button
          v-for="preset in viewPresets"
          :key="preset.orbit"
          type="button"
          class="w-full py-1 rounded-lg text-[10px] font-medium transition-all text-center active:scale-95"
          :class="
            activePreset === preset.orbit
              ? 'bg-ink-900 text-white font-semibold shadow-sm'
              : 'text-ink-600 hover:text-ink-900 hover:bg-black/[0.05]'
          "
          @click="setOrbit(preset.orbit)"
        >
          {{ preset.label }}
        </button>
      </div>

      <!-- Viewport Tool Actions Rail (Four-View / Original Photo / Reset or Zoom) -->
      <div
        v-if="hasRightActions"
        class="w-full flex flex-col gap-0.5 rounded-xl p-1 bg-white/90 backdrop-blur-md border border-black/[0.08] shadow-float"
      >
        <!-- 4-View / 3D Toggle -->
        <button
          v-if="preview4ViewUrl"
          type="button"
          class="w-full py-1.5 px-1 rounded-lg flex flex-col items-center justify-center gap-0.5 text-[10px] leading-none font-medium transition-all active:scale-95"
          :class="
            viewMode === '4view'
              ? 'bg-ink-900 text-white font-semibold shadow-sm'
              : 'text-ink-600 hover:text-ink-900 hover:bg-black/[0.05]'
          "
          :title="viewMode === '4view' ? '返回三维预览' : '切换工程四视图'"
          @click="toggleFourView"
        >
          <AppIcon name="ortho" class="w-3.5 h-3.5 shrink-0" />
          <span>{{ viewMode === '4view' ? '三维' : '四视图' }}</span>
        </button>

        <!-- Original Photo Compare Toggle -->
        <button
          v-if="inputUrls && inputUrls.length > 0"
          type="button"
          class="w-full py-1.5 px-1 rounded-lg flex flex-col items-center justify-center gap-0.5 text-[10px] leading-none font-medium transition-all active:scale-95"
          :class="
            showPip
              ? 'bg-ink-900 text-white font-semibold shadow-sm'
              : 'text-ink-600 hover:text-ink-900 hover:bg-black/[0.05]'
          "
          title="实拍原图对比"
          @click="showPip = !showPip"
        >
          <AppIcon name="compare" class="w-3.5 h-3.5 shrink-0" />
          <span>原图</span>
        </button>

        <!-- Divider -->
        <span
          v-if="(viewMode === '3d' && glbUrl) || (viewMode === '4view' && preview4ViewUrl)"
          class="h-px mx-1 my-0.5 bg-ink-900/10"
          aria-hidden="true"
        />

        <!-- Reset Camera (3D Mode) -->
        <button
          v-if="viewMode === '3d' && glbUrl"
          type="button"
          class="w-full py-1.5 px-1 rounded-lg flex flex-col items-center justify-center gap-0.5 text-[10px] leading-none font-medium text-ink-600 hover:text-ink-900 hover:bg-black/[0.05] transition-all active:scale-95"
          title="重置默认视角"
          @click="resetCamera"
        >
          <AppIcon name="orbit-reset" class="w-3.5 h-3.5 shrink-0" />
          <span>重置</span>
        </button>

        <!-- Fullscreen Zoom (4-View Mode) -->
        <button
          v-else-if="viewMode === '4view' && preview4ViewUrl"
          type="button"
          class="w-full py-1.5 px-1 rounded-lg flex flex-col items-center justify-center gap-0.5 text-[10px] leading-none font-medium text-ink-600 hover:text-ink-900 hover:bg-black/[0.05] transition-all active:scale-95"
          title="放大查看四视图"
          @click="lightboxSrc = preview4ViewUrl"
        >
          <Maximize2 class="w-3.5 h-3.5 shrink-0" />
          <span>放大</span>
        </button>
      </div>
    </div>

    <!-- Picture-in-Picture Original Photo Overlay -->
    <Transition name="popover">
      <div
        v-if="showPip && inputUrls && inputUrls.length > 0"
        class="absolute left-3 z-20 w-28 sm:w-32 rounded-xl overflow-hidden bg-white shadow-soft border border-white ring-1 ring-black/10"
        :class="viewMode === '3d' && bboxText ? 'bottom-12' : 'bottom-3'"
      >
        <div class="relative group cursor-zoom-in" @click="lightboxSrc = inputUrls[activePipIdx]">
          <img
            :src="inputUrls[activePipIdx]"
            alt="实拍原图"
            class="w-full h-24 sm:h-28 object-cover block bg-surface-muted"
          />
          <button
            type="button"
            class="absolute top-1.5 right-1.5 w-5 h-5 rounded-full bg-ink-900/65 hover:bg-ink-900/90 text-white flex items-center justify-center transition-colors"
            title="关闭原图对比"
            @click.stop="showPip = false"
          >
            <X class="w-3 h-3" />
          </button>
          <div
            class="absolute inset-x-0 bottom-0 bg-gradient-to-t from-ink-900/75 to-transparent px-2 py-1 flex items-center justify-between text-[10px] font-medium text-white"
          >
            <span>实拍原图</span>
            <Maximize2 class="w-3 h-3 opacity-90" />
          </div>
        </div>
        <div
          v-if="inputUrls.length > 1"
          class="flex items-center justify-center gap-1 py-1 bg-surface-base border-t border-surface-divider"
        >
          <button
            v-for="(u, i) in inputUrls"
            :key="u"
            type="button"
            class="w-5 h-4 rounded text-[10px] font-medium num-tabular transition-colors"
            :class="
              i === activePipIdx
                ? 'bg-ink-900 text-white'
                : 'bg-white text-ink-600 border border-surface-border hover:bg-surface-hover'
            "
            @click="activePipIdx = i"
          >
            {{ i + 1 }}
          </button>
        </div>
      </div>
    </Transition>

    <!-- Bottom-Left: Physical Bounding Box Capsule (3D Mode only; 4-view image already includes BBox readout) -->
    <div
      v-if="viewMode === '3d' && bboxText"
      class="absolute bottom-3 left-3 z-10 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-white/90 backdrop-blur-md border border-black/[0.08] shadow-float text-[11px] font-mono num-tabular font-medium text-ink-700"
      title="模型外包尺寸（宽 × 深 × 高）"
    >
      <AppIcon name="dimensions" class="w-3.5 h-3.5 opacity-65 shrink-0" />
      <span>{{ bboxText }}</span>
    </div>

    <!-- Fullscreen Lightbox for Original Photo / Four-View Zoom -->
    <Teleport to="body">
      <Transition name="fade">
        <div
          v-if="lightboxSrc"
          class="fixed inset-0 z-50 bg-ink-900/85 backdrop-blur-sm flex items-center justify-center p-4"
          @click="lightboxSrc = null"
        >
          <button
            type="button"
            class="absolute top-4 right-4 w-9 h-9 rounded-full bg-white/15 hover:bg-white/25 text-white flex items-center justify-center transition-colors"
            title="关闭大图"
            @click="lightboxSrc = null"
          >
            <X class="w-5 h-5" />
          </button>
          <img
            :src="lightboxSrc"
            alt="大图预览"
            class="max-w-full max-h-[88vh] object-contain rounded-xl shadow-2xl bg-white"
            @click.stop
          />
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Loader2, Maximize2, X } from 'lucide-vue-next'
import AppIcon from './icons/AppIcon.vue'

const DEFAULT_ORBIT = '38deg 66deg auto'

const props = defineProps({
  glbUrl: String,
  preview4ViewUrl: String,
  inputUrls: { type: Array, default: () => [] },
  validation: { type: Object, default: () => ({}) },
  modelAlt: { type: String, default: '三维参数化模型' },
})

const viewerRef = ref(null)
const viewMode = ref('3d')
const showPip = ref(false)
const activePipIdx = ref(0)
const lightboxSrc = ref(null)
const modelLoaded = ref(false)
const modelError = ref(false)
const hasInteracted = ref(false)
const activePreset = ref(DEFAULT_ORBIT)

const viewPresets = [
  { label: '等轴', orbit: DEFAULT_ORBIT },
  { label: '正视', orbit: '0deg 90deg auto' },
  { label: '右视', orbit: '90deg 90deg auto' },
  { label: '俯视', orbit: '0deg 5deg auto' },
]

const hasRightActions = computed(() =>
  Boolean(
    props.preview4ViewUrl ||
      (props.inputUrls && props.inputUrls.length > 0) ||
      (viewMode.value === '3d' && props.glbUrl)
  )
)

// Apply calibrated anodized titanium-slate PBR finish so the CAD model has crisp,
// effortless contrast against the light architectural studio backdrop.
function applyLightStageMaterial() {
  const viewer = viewerRef.value
  const materials = viewer?.model?.materials
  if (!materials || materials.length === 0) return
  try {
    for (const mat of materials) {
      const pbr = mat.pbrMetallicRoughness
      if (!pbr) continue
      pbr.setBaseColorFactor('#526075')
      pbr.setMetallicFactor(0.22)
      pbr.setRoughnessFactor(0.43)
    }
  } catch {
    // Gracefully fall back to embedded GLB material if runtime API is unavailable
  }
}

// Prevent WebKit / mobile WebView vertical scroll or rubber-banding from
// competing with direct vertical camera rotation inside the 3D viewport.
function preventViewerTouchScroll(ev) {
  if (ev.cancelable) {
    ev.preventDefault()
  }
}

watch(
  viewerRef,
  (el, prevEl) => {
    if (prevEl && prevEl !== el) {
      prevEl.removeEventListener('touchmove', preventViewerTouchScroll)
    }
    if (el) {
      el.addEventListener('touchmove', preventViewerTouchScroll, { passive: false })
    }
  },
  { immediate: true, flush: 'post' }
)

watch(
  () => props.glbUrl,
  () => {
    modelLoaded.value = false
    modelError.value = false
    activePreset.value = DEFAULT_ORBIT
  }
)

watch(
  () => props.inputUrls,
  (urls) => {
    if (!urls || activePipIdx.value >= urls.length) {
      activePipIdx.value = 0
    }
  }
)

function handleKeydown(ev) {
  if (ev.key === 'Escape' && lightboxSrc.value) {
    lightboxSrc.value = null
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
  if (viewerRef.value) {
    viewerRef.value.removeEventListener('touchmove', preventViewerTouchScroll)
  }
})

const isValidBrep = computed(
  () => props.validation?.is_valid_brep !== false && !props.validation?.disconnected_solids
)

const scaleMode = computed(() => props.validation?.scale_mode || 'soft')

const meanErrorPct = computed(() => {
  const v = props.validation?.mean_rel_error_pct
  return typeof v === 'number' ? v : null
})

const scaleTooltip = computed(() => {
  if (scaleMode.value === 'hard' && meanErrorPct.value !== null) {
    return '已按输入的实测尺寸进行约束与误差核验'
  }
  return '未填写实测尺寸时按常见物品比例智能估算，可在下方参数微调面板修改尺寸'
})

const bboxText = computed(() => {
  const b = props.validation?.bbox_mm
  if (!Array.isArray(b) || b.length !== 3) return ''
  return `${Number(b[0]).toFixed(1)} × ${Number(b[1]).toFixed(1)} × ${Number(b[2]).toFixed(1)} mm`
})

function handleModelLoad() {
  modelLoaded.value = true
  modelError.value = false
  applyLightStageMaterial()
}

function handleModelError() {
  modelLoaded.value = false
  modelError.value = true
}

function handleCameraChange(ev) {
  if (ev?.detail?.source === 'user-interaction') {
    hasInteracted.value = true
    activePreset.value = ''
  }
}

function toggleFourView() {
  if (viewMode.value === '4view') {
    modelLoaded.value = false
    modelError.value = false
    activePreset.value = DEFAULT_ORBIT
    viewMode.value = '3d'
  } else {
    viewMode.value = '4view'
  }
}

function setOrbit(orbit, resetTarget = false) {
  hasInteracted.value = true
  activePreset.value = orbit
  const viewer = viewerRef.value
  if (!viewer) return
  viewer.cameraOrbit = orbit
  viewer.fieldOfView = 'auto'
  if (resetTarget) {
    viewer.cameraTarget = 'auto auto auto'
  }
}

function resetCamera() {
  setOrbit(DEFAULT_ORBIT, true)
}
</script>
