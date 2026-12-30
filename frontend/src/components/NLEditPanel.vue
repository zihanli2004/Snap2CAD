<template>
  <div class="flex flex-col h-full bg-surface-base/60">
    <!-- Version & Agent Execution Stream -->
    <div ref="streamRef" class="flex-1 overflow-y-auto thin-scroll px-3.5 py-3 space-y-2.5">
      <!-- Live Agent Thinking Card when Submitting -->
      <Transition name="fade">
        <div
          v-if="submitting"
          class="rounded-2xl p-3.5 bg-white border border-brand-200 shadow-card space-y-2"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="inline-flex items-center gap-1.5 text-xs font-semibold text-brand-700">
              <Loader2 class="w-3.5 h-3.5 animate-spin text-brand-600" />
              <span>正在执行自然语言修改…</span>
            </div>
            <span class="text-[10px] font-medium text-ink-400">基于 v{{ activeVersionNum }}</span>
          </div>
          <p
            v-if="pendingInstruction"
            class="text-xs text-ink-700 bg-brand-50/60 border-l-2 border-brand-500 rounded-r-lg px-2.5 py-1.5 leading-relaxed"
          >
            “{{ pendingInstruction }}”
          </p>
          <p class="text-[11px] text-ink-500">正在解析几何意图、更新参数化脚本并重新校验实体结构…</p>
        </div>
      </Transition>

      <!-- Error Feedback -->
      <Transition name="fade">
        <div
          v-if="errorMsg"
          class="rounded-xl bg-rose-50/90 border border-rose-200/80 px-3 py-2.5 text-xs text-rose-700 flex items-start gap-2 leading-relaxed"
        >
          <AlertCircle class="w-4 h-4 shrink-0 mt-0.5" />
          <span>{{ errorMsg }}</span>
        </div>
      </Transition>

      <!-- Version Cards -->
      <div
        v-for="ver in reversedVersions"
        :key="ver.version"
        class="rounded-2xl p-3.5 border transition-all cursor-pointer"
        :class="
          ver.version === activeVersionNum
            ? 'bg-white border-brand-600/45 shadow-card ring-1 ring-brand-50'
            : 'bg-white/80 border-surface-border hover:bg-white hover:border-[#CFD6E2]'
        "
        @click="$emit('select-version', ver.version)"
      >
        <div class="flex items-center justify-between gap-2 mb-2">
          <div class="flex items-center gap-2 min-w-0">
            <span
              class="px-1.5 py-0.5 rounded-md text-[10px] font-mono num-tabular font-semibold shrink-0"
              :class="
                ver.version === activeVersionNum
                  ? 'bg-brand-600 text-white'
                  : 'bg-surface-muted text-ink-600'
              "
            >
              v{{ ver.version }}
            </span>
            <span class="text-xs font-semibold text-ink-900 truncate">
              {{ editTypeLabel(ver.edit_type) }}
            </span>
            <span
              v-if="ver.version === activeVersionNum"
              class="px-1.5 py-0.5 rounded-md bg-brand-50 text-brand-700 text-[10px] font-medium shrink-0"
            >
              当前预览
            </span>
          </div>

          <span
            class="inline-flex items-center gap-1 text-[11px] font-medium shrink-0 num-tabular"
            :class="ver.is_valid_brep ? 'text-emerald-700' : 'text-amber-700'"
          >
            <span
              class="w-1.5 h-1.5 rounded-full"
              :class="ver.is_valid_brep ? 'bg-emerald-600' : 'bg-amber-500'"
            />
            <span>{{ ver.is_valid_brep ? '实体有效' : '几何待检' }}</span>
          </span>
        </div>

        <!-- User Natural Language Instruction Quote -->
        <div
          v-if="ver.instruction && ver.edit_type === 'nl_edit'"
          class="flex items-start gap-2 text-xs text-ink-900 bg-surface-base border border-surface-divider rounded-xl px-2.5 py-2 mb-2 leading-relaxed"
        >
          <AppIcon name="prompt" class="w-3.5 h-3.5 text-brand-600 shrink-0 mt-0.5" />
          <span class="break-words">{{ ver.instruction }}</span>
        </div>

        <p class="text-xs text-ink-600 leading-relaxed whitespace-pre-line break-words">
          {{ ver.change_summary || '已完成三维建模与几何校验。' }}
        </p>

        <div
          v-if="ver.bbox_mm && ver.bbox_mm.length === 3"
          class="mt-2.5 pt-2 border-t border-surface-divider flex items-center justify-between gap-2 text-[11px] font-mono num-tabular text-ink-400"
        >
          <span>尺寸：{{ ver.bbox_mm.map((v) => Number(v).toFixed(1)).join(' × ') }} mm</span>
          <span
            v-if="
              ver.mean_rel_error_pct !== null &&
              ver.mean_rel_error_pct !== undefined &&
              ver.version === 1
            "
            class="text-ink-500"
          >
            误差 {{ Number(ver.mean_rel_error_pct).toFixed(1) }}%
          </span>
        </div>
      </div>
    </div>

    <!-- Elevated Agentic Composer Dock -->
    <div class="bg-white border-t border-surface-border px-3.5 pt-2 pb-2.5 space-y-2 shrink-0 safe-bottom">
      <!-- Quick Suggestion Chips -->
      <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
        <button
          v-for="chip in quickSuggestions"
          :key="chip"
          type="button"
          :disabled="submitting"
          class="shrink-0 px-2.5 py-1 rounded-full text-[11px] font-medium bg-surface-base hover:bg-brand-50 text-ink-600 hover:text-brand-700 border border-surface-border hover:border-brand-200 transition-colors disabled:opacity-50"
          @click="useQuickChip(chip)"
        >
          {{ chip }}
        </button>
      </div>

      <!-- Unified Composer Pill -->
      <form
        class="flex items-center gap-1.5 rounded-2xl border border-surface-border bg-surface-base pl-3 pr-1.5 py-1.5 focus-within:bg-white focus-within:border-brand-600 focus-within:ring-2 focus-within:ring-brand-50 transition-all"
        @submit.prevent="handleSend"
      >
        <input
          ref="inputRef"
          v-model="instruction"
          type="text"
          :disabled="submitting"
          placeholder="描述想调整的结构或尺寸，例如：底座加厚、边缘加圆角…"
          class="flex-1 bg-transparent text-[13px] text-ink-900 placeholder:text-ink-400 focus:outline-none disabled:opacity-60 min-w-0"
        />
        <button
          type="submit"
          :disabled="submitting || !instruction.trim()"
          class="w-8 h-8 rounded-xl btn-primary flex items-center justify-center shrink-0"
          title="发送修改指令"
        >
          <Loader2 v-if="submitting" class="w-4 h-4 animate-spin" />
          <ArrowUp v-else class="w-4 h-4 stroke-[2.2]" />
        </button>
      </form>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { AlertCircle, ArrowUp, Loader2 } from 'lucide-vue-next'
import AppIcon from './icons/AppIcon.vue'

const props = defineProps({
  versions: { type: Array, default: () => [] },
  activeVersionNum: { type: Number, default: 1 },
  params: { type: Object, default: () => ({}) },
  submitting: { type: Boolean, default: false },
  pendingInstruction: { type: String, default: '' },
  errorMsg: { type: String, default: '' },
})

const emit = defineEmits(['submit-nl', 'select-version'])

const instruction = ref('')
const inputRef = ref(null)
const streamRef = ref(null)

const reversedVersions = computed(() => [...(props.versions || [])].reverse())

const quickSuggestions = computed(() => {
  const keys = Object.keys(props.params || {})
  const chips = []
  if (keys.some((k) => k.includes('wall') || k.includes('thick'))) {
    chips.push('壁厚改为 4 mm')
  }
  chips.push('边缘增加倒角')
  if (keys.some((k) => k.includes('angle') || k.includes('tilt'))) {
    chips.push('倾角改为 65°')
  }
  if (keys.some((k) => k.includes('slot'))) {
    chips.push('线槽加宽至 24 mm')
  }
  chips.push('整体放大 1.2 倍')
  chips.push('底部增加防滑凹槽')
  return chips.slice(0, 5)
})

function editTypeLabel(t) {
  if (t === 'initial') return '初始重建'
  if (t === 'param_edit') return '参数微调'
  if (t === 'nl_edit') return '自然语言修改'
  return '版本更新'
}

function useQuickChip(text) {
  instruction.value = text
  inputRef.value?.focus()
}

function handleSend() {
  const text = instruction.value.trim()
  if (!text || props.submitting) return
  emit('submit-nl', text)
  instruction.value = ''
  streamRef.value?.scrollTo({ top: 0, behavior: 'smooth' })
}
</script>
