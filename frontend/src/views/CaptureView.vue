<template>
  <div class="h-full flex flex-col bg-surface-base">
    <!-- Top Brand Header -->
    <header class="h-[58px] px-4 bg-white border-b border-surface-border flex items-center justify-between gap-2 shrink-0">
      <div class="flex items-center gap-2.5 min-w-0">
        <div
          class="w-9 h-9 rounded-[11px] btn-ink flex items-center justify-center shrink-0 pointer-events-none"
          aria-hidden="true"
        >
          <AppIcon name="brand" class="w-5 h-5" />
        </div>
        <div class="min-w-0">
          <h1 class="text-[15px] font-semibold tracking-tight text-ink-900 leading-tight">Snap2CAD</h1>
          <p class="text-[11px] text-ink-400 truncate mt-0.5">随身智拍参数化三维重建</p>
        </div>
      </div>

      <button
        type="button"
        class="inline-flex items-center gap-1.5 h-8 px-2.5 rounded-xl btn-secondary text-[11px] font-medium shrink-0"
        @click="openSettings"
      >
        <span
          class="w-1.5 h-1.5 rounded-full shrink-0"
          :class="health?.vlm_configured && health?.cadquery_ready ? 'bg-emerald-600' : 'bg-amber-500'"
        />
        <span>{{ health?.vlm_configured && health?.cadquery_ready ? '服务正常' : '服务状态' }}</span>
      </button>
    </header>

    <!-- Scrollable Main Content -->
    <div class="flex-1 overflow-y-auto thin-scroll px-4 py-3.5 space-y-3">
      <!-- Card 1: Optical Viewfinder Capture & Multi-Angle Upload -->
      <section
        class="rounded-2xl bg-white border border-surface-border shadow-card p-3.5 transition-all"
        :class="isDragging ? 'border-brand-600 ring-2 ring-brand-50' : ''"
        @dragover.prevent="isDragging = true"
        @dragleave.prevent="isDragging = false"
        @drop.prevent="handleDrop"
      >
        <!-- Hidden native camera + gallery inputs -->
        <input
          ref="primaryInputRef"
          type="file"
          accept="image/*"
          capture="environment"
          class="hidden"
          @change="handlePrimarySelected"
        />
        <input
          ref="galleryInputRef"
          type="file"
          accept="image/*"
          class="hidden"
          @change="handlePrimarySelected"
        />
        <input
          ref="extraInputRef"
          type="file"
          accept="image/*"
          multiple
          class="hidden"
          @change="handleExtraSelected"
        />

        <!-- Empty Optical Viewfinder Stage -->
        <div
          v-if="photos.length === 0"
          class="relative rounded-xl border border-dashed px-4 py-7 text-center cursor-pointer transition-all group"
          :class="
            isDragging
              ? 'border-brand-600 bg-brand-50/40'
              : 'border-[#D2D8E2] hover:border-[#AEBACB] bg-[#F8F9FB] hover:bg-[#F4F6FA]'
          "
          @click="triggerGallery"
        >
          <!-- Delicate Viewfinder Corner Reticles -->
          <span
            class="pointer-events-none absolute top-2.5 left-2.5 w-3 h-3 border-t-[1.5px] border-l-[1.5px] rounded-tl-[3px] transition-colors"
            :class="isDragging ? 'border-brand-600' : 'border-ink-300/80 group-hover:border-ink-400'"
          />
          <span
            class="pointer-events-none absolute top-2.5 right-2.5 w-3 h-3 border-t-[1.5px] border-r-[1.5px] rounded-tr-[3px] transition-colors"
            :class="isDragging ? 'border-brand-600' : 'border-ink-300/80 group-hover:border-ink-400'"
          />
          <span
            class="pointer-events-none absolute bottom-2.5 left-2.5 w-3 h-3 border-b-[1.5px] border-l-[1.5px] rounded-bl-[3px] transition-colors"
            :class="isDragging ? 'border-brand-600' : 'border-ink-300/80 group-hover:border-ink-400'"
          />
          <span
            class="pointer-events-none absolute bottom-2.5 right-2.5 w-3 h-3 border-b-[1.5px] border-r-[1.5px] rounded-br-[3px] transition-colors"
            :class="isDragging ? 'border-brand-600' : 'border-ink-300/80 group-hover:border-ink-400'"
          />

          <div
            class="w-12 h-12 mx-auto rounded-2xl bg-white border border-surface-border shadow-control text-ink-700 group-hover:text-brand-600 flex items-center justify-center mb-3 transition-colors"
          >
            <AppIcon name="viewfinder" class="w-6 h-6" />
          </div>

          <div class="text-[14px] font-semibold text-ink-900">拍摄或上传实物照片</div>
          <p class="mt-1 text-[11px] text-ink-500">
            单张照片即可生成，支持补充多视角以提升结构还原度
          </p>

          <div class="mt-4 flex items-center justify-center gap-2">
            <button
              type="button"
              class="inline-flex items-center gap-1.5 h-9 px-4 rounded-xl btn-ink text-xs font-medium"
              @click.stop="triggerCamera"
            >
              <AppIcon name="shutter" class="w-4 h-4" />
              <span>立即拍照</span>
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1.5 h-9 px-4 rounded-xl btn-secondary text-xs font-medium"
              @click.stop="triggerGallery"
            >
              <AppIcon name="gallery" class="w-4 h-4" />
              <span>相册选图</span>
            </button>
          </div>
        </div>

        <!-- Photo Attached Preview -->
        <div v-else class="space-y-2.5">
          <div class="relative rounded-xl overflow-hidden bg-surface-muted aspect-[16/10] border border-surface-divider">
            <img
              :src="photos[activePhotoIdx]?.previewUrl"
              alt="实物照片预览"
              class="w-full h-full object-cover block"
            />
            <div
              class="absolute top-2.5 left-2.5 px-2.5 py-1 rounded-lg bg-ink-900/72 backdrop-blur-md text-[11px] font-medium text-white num-tabular flex items-center gap-1.5"
            >
              <span>{{ activePhotoIdx === 0 ? '主视角' : `补充视角 ${activePhotoIdx}` }}</span>
              <span class="opacity-65">{{ activePhotoIdx + 1 }}/{{ photos.length }}</span>
            </div>
            <button
              type="button"
              class="absolute top-2.5 right-2.5 w-7 h-7 rounded-full bg-ink-900/70 backdrop-blur-md text-white hover:bg-rose-600 flex items-center justify-center transition-colors"
              title="移除当前照片"
              @click="removePhoto(activePhotoIdx)"
            >
              <X class="w-3.5 h-3.5" />
            </button>
          </div>

          <!-- Multi-angle thumbnail strip (shown as soon as >=1 photo exists for effortless adding) -->
          <div class="flex items-center gap-2">
            <button
              v-for="(p, idx) in photos"
              :key="p.previewUrl"
              type="button"
              class="relative w-12 h-12 rounded-xl overflow-hidden border transition-all shrink-0"
              :class="
                idx === activePhotoIdx
                  ? 'border-brand-600 ring-2 ring-brand-50 opacity-100'
                  : 'border-surface-border opacity-70 hover:opacity-100'
              "
              @click="activePhotoIdx = idx"
            >
              <img :src="p.previewUrl" alt="视角缩略图" class="w-full h-full object-cover" />
              <span
                class="absolute bottom-0 inset-x-0 py-0.5 text-[9px] font-medium text-center bg-ink-900/65 text-white"
              >
                {{ idx === 0 ? '主图' : `视角 ${idx + 1}` }}
              </span>
            </button>

            <button
              v-if="photos.length < 3"
              type="button"
              class="h-12 px-3 rounded-xl border border-dashed border-[#CFD6E2] hover:border-brand-500 bg-surface-base hover:bg-brand-50/30 text-ink-500 hover:text-brand-700 text-[11px] font-medium inline-flex items-center gap-1.5 transition-colors shrink-0"
              @click="triggerExtra"
            >
              <Plus class="w-3.5 h-3.5 stroke-[2]" />
              <span>补拍视角（{{ photos.length }}/3）</span>
            </button>

            <button
              type="button"
              class="ml-auto h-9 px-3 rounded-xl btn-secondary text-[11px] font-medium inline-flex items-center gap-1.5 shrink-0"
              @click="triggerGallery"
            >
              <AppIcon name="gallery" class="w-3.5 h-3.5" />
              <span>更换主图</span>
            </button>
          </div>
        </div>

        <div
          v-if="compressing"
          class="mt-2.5 text-center text-[11px] text-brand-600 flex items-center justify-center gap-1.5"
        >
          <Loader2 class="w-3.5 h-3.5 animate-spin" />
          <span>正在优化图片方向与大小…</span>
        </div>
      </section>

      <!-- Card 2: Feature Description, Real Dimensions & Modeling Options -->
      <section class="rounded-2xl bg-white border border-surface-border shadow-card p-3.5 space-y-3.5">
        <!-- Feature Description -->
        <div>
          <div class="flex items-center justify-between mb-1.5">
            <label for="feature-desc" class="inline-flex items-center gap-1.5 text-xs font-semibold text-ink-900">
              <span>特征描述</span>
              <span class="px-1.5 py-0.5 rounded-md bg-surface-muted text-[10px] font-medium text-ink-400">选填</span>
            </label>
            <span class="text-[11px] text-ink-400">可补充背面或隐蔽特征</span>
          </div>
          <textarea
            id="feature-desc"
            v-model="description"
            rows="2"
            placeholder="例如：桌面 L 型手机支架，带底部挡边和背板中央充电线槽"
            class="w-full rounded-xl border border-surface-border bg-surface-base px-3 py-2 text-[13px] text-ink-900 placeholder:text-ink-300 focus:bg-white focus:border-brand-600 focus:ring-2 focus:ring-brand-50 focus:outline-none resize-none leading-relaxed transition-all"
          />
        </div>

        <!-- 4-column Key Measured Dimensions (mm) -->
        <div>
          <div class="flex items-center justify-between mb-1.5">
            <div class="inline-flex items-center gap-1.5 text-xs font-semibold text-ink-900">
              <span>关键实测尺寸</span>
              <span class="px-1.5 py-0.5 rounded-md bg-surface-muted text-[10px] font-medium text-ink-400">选填</span>
            </div>
            <div class="flex items-center gap-2 text-[11px]">
              <span class="text-ink-400">单位：mm</span>
              <button
                v-if="hasAnyDimension"
                type="button"
                class="text-brand-600 hover:text-brand-700 font-medium transition-colors"
                @click="clearDimensions"
              >
                清空
              </button>
            </div>
          </div>

          <div class="grid grid-cols-4 gap-1.5 sm:gap-2">
            <label
              v-for="field in dimensionFields"
              :key="field.key"
              class="rounded-xl border border-surface-border bg-surface-base px-2.5 py-1.5 focus-within:border-brand-600 focus-within:bg-white focus-within:ring-2 focus-within:ring-brand-50 transition-all cursor-text"
            >
              <span class="block text-[10px] font-medium text-ink-400 whitespace-nowrap truncate">
                {{ field.label }}
              </span>
              <input
                v-model="dims[field.key]"
                type="number"
                inputmode="decimal"
                placeholder="自动"
                class="w-full mt-0.5 bg-transparent text-[13px] font-mono num-tabular font-semibold text-ink-900 placeholder:text-ink-300 placeholder:font-sans placeholder:font-normal focus:outline-none"
              />
            </label>
          </div>
        </div>

        <!-- Collapsible Modeling Options -->
        <div class="pt-2.5 border-t border-surface-divider">
          <button
            type="button"
            class="w-full flex items-center justify-between text-xs text-ink-600 hover:text-ink-900 transition-colors"
            @click="showAdvanced = !showAdvanced"
          >
            <span class="font-medium">建模选项</span>
            <span class="inline-flex items-center gap-1.5 text-[11px] text-ink-500">
              <span class="px-1.5 py-0.5 rounded-md bg-surface-muted text-ink-600 font-medium">{{ modeLabel }}</span>
              <ChevronDown
                class="w-3.5 h-3.5 text-ink-400 transition-transform duration-200"
                :class="showAdvanced ? 'rotate-180' : ''"
              />
            </span>
          </button>

          <div v-if="showAdvanced" class="mt-3 space-y-3">
            <div class="grid grid-cols-3 gap-1 p-1 rounded-xl seg-track">
              <button
                v-for="m in modes"
                :key="m.value"
                type="button"
                class="py-1.5 px-2 rounded-[9px] text-[11px] font-medium transition-all"
                :class="mode === m.value ? 'seg-thumb font-semibold' : 'text-ink-500 hover:text-ink-700'"
                @click="mode = m.value"
              >
                {{ m.label }}
              </button>
            </div>

            <p class="text-[11px] text-ink-500 leading-relaxed">
              {{ modeDescription }}
            </p>

            <!-- Refined Switch Toggle -->
            <div class="flex items-center justify-between gap-3 pt-1">
              <div class="min-w-0">
                <div class="text-xs font-medium text-ink-700">自动移除复杂背景</div>
                <div class="text-[10px] text-ink-400 mt-0.5">减少桌面杂物对主体轮廓的干扰</div>
              </div>
              <button
                type="button"
                role="switch"
                :aria-checked="enableFgCleanup"
                class="relative inline-flex h-5 w-9 shrink-0 rounded-full border-2 border-transparent transition-colors duration-200 cursor-pointer focus:outline-none"
                :class="enableFgCleanup ? 'bg-brand-600' : 'bg-[#D5DAE3]'"
                @click="enableFgCleanup = !enableFgCleanup"
              >
                <span
                  class="pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow-sm transform transition-transform duration-200"
                  :class="enableFgCleanup ? 'translate-x-4' : 'translate-x-0'"
                />
              </button>
            </div>
          </div>
        </div>
      </section>

      <!-- Error Feedback Banner -->
      <Transition name="fade">
        <div
          v-if="submitError"
          class="rounded-xl bg-rose-50/90 border border-rose-200/80 px-3.5 py-2.5 text-xs text-rose-700 flex items-start gap-2"
        >
          <AlertCircle class="w-4 h-4 shrink-0 mt-0.5" />
          <span class="leading-relaxed">{{ submitError }}</span>
        </div>
      </Transition>

      <!-- Primary Submit CTA Button -->
      <button
        type="button"
        :disabled="photos.length === 0 || submitting"
        class="w-full h-11 px-5 rounded-xl text-[13px] font-semibold btn-primary flex items-center justify-center gap-2"
        @click="handleSubmit"
      >
        <Loader2 v-if="submitting" class="w-4 h-4 animate-spin" />
        <AppIcon v-else name="synthesize" class="w-[18px] h-[18px]" />
        <span>{{ submitting ? '正在上传并启动重建…' : '一键重建参数化 CAD 模型' }}</span>
      </button>

      <!-- Quick Sample Parametric Models with Isometric Line-Art Illustrations -->
      <div class="pt-1 pb-1">
        <div class="flex items-center justify-between mb-2 px-0.5">
          <span class="text-[11px] font-medium text-ink-500">示例模型快速体验</span>
          <span class="text-[10px] text-ink-400">无需拍照，即刻预览</span>
        </div>
        <div class="grid grid-cols-3 gap-2">
          <button
            v-for="s in sampleList"
            :key="s.key"
            type="button"
            :disabled="Boolean(loadingSample)"
            class="group rounded-xl bg-white border border-surface-border shadow-card hover:border-[#C5CEDD] hover:shadow-float active:scale-[0.985] p-2.5 text-center transition-all flex flex-col items-center gap-1 disabled:opacity-50"
            @click="handleTrySample(s.key)"
          >
            <div
              class="w-10 h-10 rounded-xl bg-[#F4F6FA] group-hover:bg-brand-50/70 text-ink-600 group-hover:text-brand-600 flex items-center justify-center transition-colors"
            >
              <Loader2 v-if="loadingSample === s.key" class="w-4 h-4 animate-spin text-brand-600" />
              <AppIcon v-else :name="s.icon" class="w-9 h-9" />
            </div>
            <div class="text-xs font-semibold text-ink-900 leading-tight mt-0.5">{{ s.label }}</div>
            <div class="text-[10px] font-mono num-tabular text-ink-400 leading-none">{{ s.spec }}</div>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { AlertCircle, ChevronDown, Loader2, Plus, X } from 'lucide-vue-next'
import { createReconstructionTask, createSampleTask } from '../api/client'
import AppIcon from '../components/icons/AppIcon.vue'
import { compressCaptureImage } from '../utils/imageCompress'

const router = useRouter()
const health = inject('systemHealth', ref(null))
const openSettings = inject('openSettings', () => {})

const primaryInputRef = ref(null)
const galleryInputRef = ref(null)
const extraInputRef = ref(null)

const photos = ref([])
const activePhotoIdx = ref(0)
const isDragging = ref(false)
const compressing = ref(false)
const submitting = ref(false)
const loadingSample = ref('')
const submitError = ref('')

const description = ref('')
const dims = reactive({
  width: '',
  height: '',
  depth: '',
  wall_thickness: '',
})
const showAdvanced = ref(false)
const mode = ref('full')
const enableFgCleanup = ref(false)

const dimensionFields = [
  { key: 'width', label: '宽 / 径' },
  { key: 'height', label: '高' },
  { key: 'depth', label: '深 / 长' },
  { key: 'wall_thickness', label: '壁厚' },
]

const modes = [
  {
    value: 'full',
    label: '标准精度',
    desc: '包含结构解析、几何校验与多视角外观核查，适合大多数日常物品。',
  },
  {
    value: 'ssr',
    label: '快速重建',
    desc: '完成结构解析后单次生成模型，耗时更短，适合结构简单的规则物体。',
  },
  {
    value: 'zeroshot',
    label: '基础模式',
    desc: '跳过分步解析流程直接生成模型，用于快速测试。',
  },
]

const sampleList = [
  { key: 'phone_stand', label: '手机支架', spec: '75×84×110', icon: 'sample-stand' },
  { key: 'portable_cup', label: '便携水杯', spec: 'Ø83×160', icon: 'sample-cup' },
  { key: 'l_bracket', label: 'L 型角码', spec: '50×50×44', icon: 'sample-bracket' },
]

const currentMode = computed(() => modes.find((m) => m.value === mode.value) || modes[0])
const modeLabel = computed(() => currentMode.value.label)
const modeDescription = computed(() => currentMode.value.desc)

const hasAnyDimension = computed(
  () => Boolean(dims.width || dims.height || dims.depth || dims.wall_thickness)
)

function clearDimensions() {
  dims.width = ''
  dims.height = ''
  dims.depth = ''
  dims.wall_thickness = ''
}

function triggerCamera() {
  primaryInputRef.value?.click()
}

function triggerGallery() {
  galleryInputRef.value?.click()
}

function triggerExtra() {
  extraInputRef.value?.click()
}

async function addFiles(fileList, replacePrimary = false) {
  const validFiles = Array.from(fileList || []).filter((f) => f.type.startsWith('image/'))
  if (validFiles.length === 0) return
  compressing.value = true
  submitError.value = ''
  try {
    if (replacePrimary) {
      const processed = await compressCaptureImage(validFiles[0], 1280, 0.86)
      if (photos.value.length > 0) {
        URL.revokeObjectURL(photos.value[0].previewUrl)
        photos.value[0] = processed
      } else {
        photos.value.push(processed)
      }
      activePhotoIdx.value = 0
    } else {
      for (const f of validFiles) {
        if (photos.value.length >= 3) break
        const processed = await compressCaptureImage(f, 1280, 0.86)
        photos.value.push(processed)
        activePhotoIdx.value = photos.value.length - 1
      }
    }
  } catch (err) {
    submitError.value = err?.message || '图片处理失败，请重新选择图片。'
  } finally {
    compressing.value = false
  }
}

async function handlePrimarySelected(ev) {
  await addFiles(ev.target.files, true)
  ev.target.value = ''
}

async function handleExtraSelected(ev) {
  await addFiles(ev.target.files, false)
  ev.target.value = ''
}

async function handleDrop(ev) {
  isDragging.value = false
  await addFiles(ev.dataTransfer?.files, photos.value.length === 0)
}

function removePhoto(idx) {
  const item = photos.value[idx]
  if (item?.previewUrl) URL.revokeObjectURL(item.previewUrl)
  photos.value.splice(idx, 1)
  activePhotoIdx.value = Math.max(0, Math.min(activePhotoIdx.value, photos.value.length - 1))
}

async function handleSubmit() {
  if (photos.value.length === 0 || submitting.value) return
  submitting.value = true
  submitError.value = ''
  try {
    const cleanDims = {}
    for (const [k, raw] of Object.entries(dims)) {
      if (raw !== '' && raw !== null && Number(raw) > 0) {
        cleanDims[k] = Number(raw)
      }
    }
    const res = await createReconstructionTask({
      files: photos.value,
      description: description.value.trim(),
      dimensions: cleanDims,
      mode: mode.value,
      enableForegroundCleanup: enableFgCleanup.value,
    })
    router.push(`/workspace/${res.task_id}`)
  } catch (err) {
    submitError.value = err?.message || '提交重建任务失败，请稍后重试。'
  } finally {
    submitting.value = false
  }
}

async function handleTrySample(sampleKey) {
  if (loadingSample.value) return
  loadingSample.value = sampleKey
  submitError.value = ''
  try {
    const res = await createSampleTask(sampleKey)
    router.push(`/workspace/${res.task_id}`)
  } catch (err) {
    submitError.value = err?.message || '示例模型加载失败，请稍后重试。'
  } finally {
    loadingSample.value = ''
  }
}

onBeforeUnmount(() => {
  photos.value.forEach((p) => {
    if (p.previewUrl) URL.revokeObjectURL(p.previewUrl)
  })
})
</script>
