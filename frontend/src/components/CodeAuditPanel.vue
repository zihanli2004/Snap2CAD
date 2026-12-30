<template>
  <div class="h-full overflow-y-auto thin-scroll px-3.5 py-3 space-y-3 bg-surface-base/60 text-xs">
    <!-- 1. Compact Engineering Metrics Strip -->
    <section v-if="validation" class="grid grid-cols-2 sm:grid-cols-4 gap-2">
      <div class="rounded-xl bg-white border border-surface-border px-3 py-2.5">
        <div class="text-[10px] font-medium text-ink-400">实体数量</div>
        <div class="mt-1 text-xs font-mono num-tabular font-semibold text-ink-900">
          {{ validation.solid_count ?? 1 }} 个
        </div>
      </div>
      <div class="rounded-xl bg-white border border-surface-border px-3 py-2.5">
        <div class="text-[10px] font-medium text-ink-400">模型体积</div>
        <div class="mt-1 text-xs font-mono num-tabular font-semibold text-ink-900">
          {{ formatVolume(validation.volume_mm3) }}
        </div>
      </div>
      <div class="rounded-xl bg-white border border-surface-border px-3 py-2.5">
        <div class="text-[10px] font-medium text-ink-400">尺寸基准</div>
        <div class="mt-1 text-xs font-semibold text-ink-900 truncate">
          {{ validation.scale_mode === 'hard' ? '实测约束' : '智能估算' }}
        </div>
      </div>
      <div class="rounded-xl bg-white border border-surface-border px-3 py-2.5">
        <div class="text-[10px] font-medium text-ink-400">外观核查</div>
        <div class="mt-1 text-xs font-mono num-tabular font-semibold text-ink-900">
          <template v-if="vqgaReport?.total_count">
            {{ vqgaReport.yes_count }}/{{ vqgaReport.total_count }} 项通过
          </template>
          <template v-else>已通过</template>
        </div>
      </div>
    </section>

    <!-- 2. Geometry Inference Assumptions -->
    <section
      v-if="assumptions.length > 0"
      class="rounded-2xl bg-white border border-surface-border p-3.5"
    >
      <div class="flex items-center gap-1.5 font-semibold text-ink-900 mb-2">
        <Compass class="w-3.5 h-3.5 text-ink-500 stroke-[1.9]" />
        <span>结构推断说明</span>
      </div>
      <ul class="space-y-1.5 text-[11px] text-ink-600 leading-relaxed list-disc pl-4 marker:text-ink-300">
        <li v-for="(item, idx) in assumptions" :key="idx">{{ item }}</li>
      </ul>
    </section>

    <!-- 3. Multi-View Visual Inspection Checklist -->
    <section
      v-if="vqgaReport && vqgaReport.items?.length"
      class="rounded-2xl bg-white border border-surface-border p-3.5"
    >
      <div class="flex items-center justify-between gap-2 mb-2.5">
        <div class="flex items-center gap-1.5 font-semibold text-ink-900">
          <Eye class="w-3.5 h-3.5 text-ink-500 stroke-[1.9]" />
          <span>多视角外观核查</span>
        </div>
        <span class="px-2 py-0.5 rounded-md text-[10px] font-mono num-tabular font-medium bg-surface-muted text-ink-600">
          评分 {{ vqgaReport.visual_score }}
        </span>
      </div>
      <div class="space-y-2">
        <div
          v-for="item in vqgaReport.items"
          :key="item.id || item.question"
          class="rounded-xl bg-surface-base border border-surface-divider p-2.5"
        >
          <div class="flex items-start justify-between gap-2">
            <span class="font-medium text-ink-900 leading-snug">{{ item.question }}</span>
            <span
              class="shrink-0 px-1.5 py-0.5 rounded-md text-[10px] font-medium border"
              :class="answerBadgeClass(item.answer)"
            >
              {{ formatAnswerLabel(item.answer) }}
            </span>
          </div>
          <p v-if="item.reason" class="mt-1 text-[11px] text-ink-500 leading-relaxed">{{ item.reason }}</p>
        </div>
      </div>
    </section>

    <!-- 4. Dimension Comparison Table -->
    <section
      v-if="validation"
      class="rounded-2xl bg-white border border-surface-border p-3.5"
    >
      <div class="flex items-center justify-between gap-2 mb-2.5">
        <div class="flex items-center gap-1.5 font-semibold text-ink-900">
          <AppIcon name="dimensions" class="w-3.5 h-3.5 text-ink-500" />
          <span>尺寸校验明细</span>
        </div>
        <span class="text-[11px] font-mono num-tabular text-ink-400">
          {{ formattedBbox }}
        </span>
      </div>

      <div
        v-if="dimensionChecks.length > 0"
        class="overflow-hidden rounded-xl border border-surface-border bg-white"
      >
        <table class="w-full text-[11px]">
          <thead class="bg-surface-muted text-ink-500 border-b border-surface-border">
            <tr>
              <th class="text-left px-2.5 py-1.5 font-medium">维度</th>
              <th class="text-right px-2 py-1.5 font-medium">目标（mm）</th>
              <th class="text-right px-2 py-1.5 font-medium">实际（mm）</th>
              <th class="text-right px-2.5 py-1.5 font-medium">误差</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-surface-divider font-mono num-tabular">
            <tr v-for="c in dimensionChecks" :key="c.name">
              <td class="px-2.5 py-1.5 font-sans text-ink-700">{{ c.name }}</td>
              <td class="px-2 py-1.5 text-right text-ink-500">{{ c.target_mm }}</td>
              <td class="px-2 py-1.5 text-right text-ink-900 font-semibold">{{ c.actual_mm }}</td>
              <td
                class="px-2.5 py-1.5 text-right font-semibold"
                :class="c.passed ? 'text-emerald-700' : 'text-rose-600'"
              >
                {{ c.rel_error_pct }}%
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="text-[11px] text-ink-500">
        当前未指定实测硬约束，模型尺寸按常见日常物体比例自动估算。
      </div>
    </section>

    <!-- 5. Line-Numbered Parametric Source Code Viewer -->
    <section class="rounded-2xl border border-surface-border overflow-hidden bg-white">
      <div class="flex items-center justify-between px-3.5 py-2 bg-surface-muted/80 border-b border-surface-border">
        <div class="flex items-center gap-1.5 text-[11px] font-mono font-semibold text-ink-700">
          <AppIcon name="code" class="w-3.5 h-3.5 text-ink-500" />
          <span>model.py</span>
          <span class="font-sans font-normal text-[10px] text-ink-400">CadQuery 参数化脚本</span>
        </div>
        <button
          type="button"
          class="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg btn-secondary text-[11px] font-medium"
          @click="copyCode"
        >
          <Check v-if="copied" class="w-3 h-3 text-emerald-600" />
          <Copy v-else class="w-3 h-3 text-ink-500" />
          <span>{{ copied ? '已复制' : '复制代码' }}</span>
        </button>
      </div>
      <div class="bg-[#FAFBFD] overflow-x-auto thin-scroll max-h-72 py-2.5">
        <table class="w-full border-collapse font-mono text-[11px] leading-relaxed">
          <tbody>
            <tr v-for="(line, idx) in codeLines" :key="idx" class="hover:bg-brand-50/40">
              <td class="select-none text-right pr-3 pl-3 text-ink-300 num-tabular w-9 align-top">
                {{ idx + 1 }}
              </td>
              <td class="pr-4 text-ink-700 whitespace-pre">{{ line || ' ' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Check, Compass, Copy, Eye } from 'lucide-vue-next'
import AppIcon from './icons/AppIcon.vue'

const props = defineProps({
  code: { type: String, default: '' },
  objectPlan: { type: Object, default: null },
  validation: { type: Object, default: null },
  vqgaReport: { type: Object, default: null },
  iterations: { type: Array, default: () => [] },
})

const copied = ref(false)

const assumptions = computed(() => props.objectPlan?.assumptions || [])
const dimensionChecks = computed(() => props.validation?.dimension_checks || [])
const codeLines = computed(() => (props.code || '# 暂无建模代码').split('\n'))

const formattedBbox = computed(() => {
  const b = props.validation?.bbox_mm
  if (!Array.isArray(b) || b.length !== 3) return '-'
  return `${b.map((v) => Number(v).toFixed(1)).join(' × ')} mm`
})

function formatAnswerLabel(answer) {
  if (answer === 'Yes') return '符合'
  if (answer === 'No') return '待优化'
  if (answer === 'Unclear') return '待确认'
  return answer || '-'
}

function answerBadgeClass(answer) {
  if (answer === 'Yes') return 'bg-emerald-50 text-emerald-700 border-emerald-200/70'
  if (answer === 'No') return 'bg-rose-50 text-rose-700 border-rose-200/70'
  return 'bg-amber-50 text-amber-700 border-amber-200/70'
}

function formatVolume(v) {
  if (!v) return '-'
  if (v > 1000) return `${(v / 1000).toFixed(1)} cm³`
  return `${Number(v).toFixed(0)} mm³`
}

async function copyCode() {
  if (!props.code) return
  try {
    await navigator.clipboard.writeText(props.code)
    copied.value = true
    setTimeout(() => {
      copied.value = false
    }, 1800)
  } catch {
    copied.value = false
  }
}
</script>
