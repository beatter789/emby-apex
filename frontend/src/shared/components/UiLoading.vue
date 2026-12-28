<script setup lang="ts">
withDefaults(defineProps<{ label?: string; compact?: boolean }>(), { label: '正在加载…', compact: false });
</script>

<template>
  <div class="apex-ui-loading" :class="{ compact }" role="status" aria-live="polite">
    <span>{{ label }}</span>
    <div class="placeholder-lines" aria-hidden="true"><i /><i /><i /></div>
  </div>
</template>

<style scoped>
.apex-ui-loading { display: grid; grid-template-columns: minmax(0, 1fr); align-content: center; gap: 18px; min-height: 184px; color: var(--muted); }
.apex-ui-loading.compact { min-height: 150px; }
.placeholder-lines { display: grid; gap: 12px; }
.placeholder-lines i { height: 10px; border-radius: 6px; background: var(--surface-hover); }
.placeholder-lines i:first-child { width: 64%; }
.placeholder-lines i:last-child { width: 82%; }
@media (prefers-reduced-motion: no-preference) {
  .apex-ui-loading > * { animation: show-loading .16s .12s backwards; }
  .placeholder-lines i { animation: loading-pulse 1.2s ease-in-out infinite alternate; }
}
@keyframes show-loading { from { opacity: 0; } }
@keyframes loading-pulse { from { opacity: .45; } to { opacity: 1; } }
</style>
