<template>
  <div class="flex flex-col h-full bg-surface-base/60">
    <div
      v-if="fields.length === 0"
      class="flex-1 flex flex-col items-center justify-center p-6 text-center text-ink-400 text-xs"
    >
      <div class="w-11 h-11 rounded-2xl bg-white border border-surface-border shadow-card flex items-center justify-center text-ink-400 mb-3">
        <AppIcon name="sliders" class="w-5 h-5" />
      </div>
      <p class="text-ink-700 font-medium">当前版本暂无可调节的数值参数</p>
      <p class="mt-1 text-[11px] text-ink-400">可在「自然语言修改」中输入指令调整结构与尺寸。</p>
    </div>

    <template v-else>
      <div class="flex-1 overflow-y-auto thin-scroll px-3.5 py-3 space-y-2.5">
        <div
          v-for="item in fields"
          :key="item.key"
          class="rounded-2xl border p-3.5 transition-all"
          :class="
            isChanged(item.key)
              ? 'bg-white border-brand-600/45 shadow-card ring-1 ring-brand-50'
              : 'bg-white border-surface-border'
          "
        >
          <div class="flex items-center justify-between gap-2 mb-3">
            <div class="flex items-center gap-1.5 min-w-0" :title="item.key">
              <span class="text-xs font-semibold text-ink-900 truncate">{{ item.label }}</span>
              <button
                v-if="isChanged(item.key)"
                type="button"
                class="w-5 h-5 rounded-md text-ink-400 hover:text-brand-600 hover:bg-brand-50 flex items-center justify-center transition-colors shrink-0"
                title="还原该参数"
                @click="resetSingle(item.key)"
              >
                <RotateCcw class="w-3 h-3" />
              </button>
            </div>

            <!-- Unified Precision Stepper Control -->
            <div
              class="inline-flex items-center rounded-xl border border-surface-border bg-surface-base p-0.5 focus-within:border-brand-600 focus-within:bg-white focus-within:ring-2 focus-within:ring-brand-50 transition-all shrink-0"
            >
              <button
                type="button"
                class="w-6 h-6 rounded-lg text-ink-600 hover:text-ink-900 hover:bg-white flex items-center justify-center transition-colors active:scale-95"
                :aria-label="`减小${item.label}`"
                @click="stepValue(item, -1)"
              >
                <Minus class="w-3.5 h-3.5 stroke-[2]" />
              </button>

              <div class="flex items-center px-1.5">
                <input
                  v-model.number="draft[item.key]"
                  type="number"
                  :step="item.step"
                  class="w-12 text-right bg-transparent text-xs font-mono num-tabular font-semibold text-ink-900 focus:outline-none"
                />
                <span v-if="item.unit" class="ml-0.5 text-[10px] text-ink-400 shrink-0">{{ item.unit }}</span>
              </div>

              <button
                type="button"
                class="w-6 h-6 rounded-lg text-ink-600 hover:text-ink-900 hover:bg-white flex items-center justify-center transition-colors active:scale-95"
                :aria-label="`增大${item.label}`"
                @click="stepValue(item, 1)"
              >
                <Plus class="w-3.5 h-3.5 stroke-[2]" />
              </button>
            </div>
          </div>

          <!-- Progress-Filled Precision Slider -->
          <div class="flex items-center gap-2.5">
            <span class="text-[10px] font-mono num-tabular text-ink-400 w-9">{{ item.min }}</span>
            <input
              v-model.number="draft[item.key]"
              type="range"
              :min="item.min"
              :max="item.max"
              :step="item.step"
              :style="{ '--pct': sliderPct(item) }"
              class="cad-slider flex-1"
            />
            <span class="text-[10px] font-mono num-tabular text-ink-400 w-9 text-right">{{ item.max }}</span>
          </div>

          <div
            v-if="isChanged(item.key)"
            class="mt-2.5 pt-2 border-t border-surface-divider flex items-center justify-between text-[11px] font-mono num-tabular"
          >
            <span class="font-sans text-ink-400">待应用变更</span>
            <span class="font-semibold text-brand-700">
              {{ formatWithUnit(params[item.key], item.unit) }} → {{ formatWithUnit(draft[item.key], item.unit) }}
            </span>
          </div>
        </div>
      </div>

      <!-- Sticky Apply Footer -->
      <div class="px-3.5 py-2.5 bg-white border-t border-surface-border space-y-2 shrink-0 safe-bottom">
        <div
          v-if="errorMsg"
          class="text-xs text-rose-700 bg-rose-50/90 border border-rose-200/80 px-3 py-2 rounded-xl"
        >
          {{ errorMsg }}
        </div>
        <div class="flex items-center gap-2">
          <button
            v-if="changedCount > 0"
            type="button"
            :disabled="submitting"
            class="h-9 px-3.5 rounded-xl btn-secondary text-xs font-medium disabled:opacity-50"
            @click="resetDraft"
          >
            全部还原
          </button>
          <button
            type="button"
            :disabled="submitting || changedCount === 0"
            class="flex-1 h-9 px-4 rounded-xl text-xs font-semibold btn-primary flex items-center justify-center gap-1.5"
            @click="submitChanges"
          >
            <Loader2 v-if="submitting" class="w-3.5 h-3.5 animate-spin" />
            <span>
              {{
                submitting
                  ? '正在重新生成模型…'
                  : changedCount > 0
                    ? `应用 ${changedCount} 项参数修改`
                    : '拖动滑块或修改数值后应用'
              }}
            </span>
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, reactive, watch } from 'vue'
import { Loader2, Minus, Plus, RotateCcw } from 'lucide-vue-next'
import AppIcon from './icons/AppIcon.vue'

const props = defineProps({
  params: { type: Object, default: () => ({}) },
  paramsMeta: { type: Array, default: () => [] },
  submitting: { type: Boolean, default: false },
  errorMsg: { type: String, default: '' },
})

const emit = defineEmits(['apply'])

const draft = reactive({})

const fields = computed(() => {
  if (props.paramsMeta && props.paramsMeta.length > 0) {
    return props.paramsMeta
  }
  return Object.entries(props.params || {}).map(([key, value]) => {
    const v = Number(value) || 0
    return {
      key,
      value: v,
      label: key.replace(/_/g, ' '),
      unit: 'mm',
      is_int: Number.isInteger(v),
      min: Math.max(0.5, Number((v * 0.4).toFixed(1))),
      max: Number(Math.max(v * 2.2, v + 20).toFixed(1)),
      step: v < 20 ? 0.5 : 1,
    }
  })
})

function syncDraft() {
  Object.keys(draft).forEach((k) => delete draft[k])
  for (const f of fields.value) {
    draft[f.key] = Number(props.params?.[f.key] ?? f.value)
  }
}

watch(
  () => [props.params, props.paramsMeta],
  () => syncDraft(),
  { immediate: true, deep: true }
)

function isChanged(key) {
  const orig = Number(props.params?.[key])
  const cur = Number(draft[key])
  return Number.isFinite(cur) && Math.abs(cur - orig) > 1e-4
}

const changedCount = computed(() => fields.value.filter((f) => isChanged(f.key)).length)

function sliderPct(item) {
  const val = Number(draft[item.key] ?? item.value)
  const span = Number(item.max) - Number(item.min)
  if (!Number.isFinite(val) || span <= 0) return '0%'
  const pct = Math.max(0, Math.min(100, ((val - Number(item.min)) / span) * 100))
  return `${pct.toFixed(1)}%`
}

function formatWithUnit(val, unit) {
  if (val === undefined || val === null || val === '') return '-'
  if (!unit) return `${val}`
  if (unit === '°' || unit === '%') return `${val}${unit}`
  return `${val} ${unit}`
}

function stepValue(item, dir) {
  const cur = Number(draft[item.key] ?? item.value)
  const next = Number((cur + dir * item.step).toFixed(2))
  draft[item.key] = Math.max(item.min, next)
}

function resetSingle(key) {
  const f = fields.value.find((x) => x.key === key)
  if (f) {
    draft[key] = Number(props.params?.[key] ?? f.value)
  }
}

function resetDraft() {
  syncDraft()
}

function submitChanges() {
  const updates = {}
  for (const f of fields.value) {
    if (isChanged(f.key)) {
      updates[f.key] = f.is_int ? Math.round(Number(draft[f.key])) : Number(draft[f.key])
    }
  }
  if (Object.keys(updates).length > 0) {
    emit('apply', updates)
  }
}
</script>
