<template>
  <Teleport to="body">
    <Transition name="sheet">
      <div
        v-if="open"
        class="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-ink-900/45 backdrop-blur-[2px] p-0 sm:p-4"
        @click.self="$emit('close')"
      >
        <div
          class="sheet-panel w-full sm:max-w-[408px] rounded-t-3xl sm:rounded-2xl bg-white shadow-soft border border-surface-border overflow-hidden safe-bottom"
        >
          <!-- Mobile Grab Indicator -->
          <div class="sm:hidden flex justify-center pt-2.5 pb-0.5">
            <span class="w-9 h-1 rounded-full bg-surface-border" />
          </div>

          <div class="flex items-center justify-between px-5 py-4 border-b border-surface-divider">
            <div class="flex items-center gap-2.5 min-w-0">
              <div class="w-8 h-8 rounded-xl bg-surface-base border border-surface-border text-ink-700 flex items-center justify-center shrink-0">
                <AppIcon name="export" class="w-4 h-4" />
              </div>
              <div class="min-w-0">
                <h3 class="text-[15px] font-semibold text-ink-900">导出三维资产</h3>
                <p class="text-[11px] text-ink-500 mt-0.5 truncate num-tabular">
                  {{ taskName }} · 版本 v{{ version }}
                </p>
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

          <div class="p-4 space-y-2">
            <a
              v-for="item in formats"
              :key="item.fmt"
              :href="getExportDownloadUrl(taskId, item.fmt, version)"
              :download="`snap2cad_v${version}.${item.ext}`"
              class="flex items-center gap-3 p-3 rounded-xl border border-surface-border bg-white hover:bg-surface-base hover:border-[#C5CEDD] active:scale-[0.99] transition-all group"
            >
              <div
                class="w-12 h-9 rounded-lg border flex items-center justify-center font-mono text-[11px] font-semibold shrink-0"
                :class="
                  item.primary
                    ? 'bg-brand-50 text-brand-700 border-brand-200/80'
                    : 'bg-surface-base text-ink-700 border-surface-border'
                "
              >
                .{{ item.ext.toUpperCase() }}
              </div>
              <div class="flex-1 min-w-0">
                <div class="flex items-center gap-1.5">
                  <span class="text-[13px] font-semibold text-ink-900 group-hover:text-brand-700 transition-colors truncate">
                    {{ item.title }}
                  </span>
                  <span
                    v-if="item.primary"
                    class="px-1.5 py-0.5 rounded bg-brand-50 text-brand-700 text-[9px] font-semibold shrink-0"
                  >
                    工程推荐
                  </span>
                </div>
                <div class="text-[11px] text-ink-500 truncate mt-0.5">{{ item.desc }}</div>
              </div>
              <Download class="w-4 h-4 text-ink-400 group-hover:text-brand-600 shrink-0 transition-colors" />
            </a>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { onBeforeUnmount, onMounted } from 'vue'
import { Download, X } from 'lucide-vue-next'
import { getExportDownloadUrl } from '../api/client'
import AppIcon from './icons/AppIcon.vue'

const props = defineProps({
  open: Boolean,
  taskId: { type: String, required: true },
  version: { type: Number, default: 1 },
  taskName: { type: String, default: '三维模型' },
})

const emit = defineEmits(['close'])

const formats = [
  {
    fmt: 'step',
    ext: 'step',
    title: 'STEP 工业实体模型',
    desc: '适用于 SolidWorks、Fusion 360、FreeCAD 等软件二次编辑',
    primary: true,
  },
  {
    fmt: 'stl',
    ext: 'stl',
    title: 'STL 三角网格模型',
    desc: '适用于 Bambu Studio、Cura、PrusaSlicer 等 3D 打印切片',
    primary: false,
  },
  {
    fmt: 'glb',
    ext: 'glb',
    title: 'GLB 轻量展示模型',
    desc: '适用于网页三维展示、演示文稿嵌入与移动端预览',
    primary: false,
  },
  {
    fmt: 'py',
    ext: 'py',
    title: 'CadQuery 参数化脚本',
    desc: '包含完整参数定义与可复用的三维建模代码',
    primary: false,
  },
  {
    fmt: 'preview',
    ext: 'png',
    title: '工程四视图高清图',
    desc: '包含等轴测、正视、右视与俯视四视角对比图',
    primary: false,
  },
]

function handleKeydown(ev) {
  if (ev.key === 'Escape' && props.open) {
    emit('close')
  }
}

onMounted(() => window.addEventListener('keydown', handleKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', handleKeydown))
</script>
