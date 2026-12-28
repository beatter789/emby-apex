<script setup lang="ts">
import { computed, ref, watch } from 'vue';

defineOptions({ inheritAttrs: false });

const props = withDefaults(defineProps<{
  src?: string | null;
  fallback?: string | null;
  alt?: string;
  decorative?: boolean;
  loading?: 'eager' | 'lazy';
  fetchpriority?: 'high' | 'low' | 'auto';
}>(), { alt: '' });

const failed = ref(new Set<string>());
const ready = ref(false);
const candidates = computed(() => [...new Set([
  props.src, props.fallback, props.decorative ? null : '/static/logoicon.png',
].filter((url): url is string => Boolean(url)))]);
const source = computed(() => candidates.value.find(url => !failed.value.has(url)));

watch(() => props.src, () => failed.value.clear());
watch(source, () => { ready.value = false; });

function settle(event: Event, loaded: boolean): void {
  const url = (event.currentTarget as HTMLImageElement).getAttribute('src');
  if (!url || url !== source.value) return;
  ready.value = loaded;
  if (!loaded) failed.value.add(url);
}
</script>

<template>
  <img v-if="source" :key="source" v-bind="$attrs" :src="source" :alt="decorative ? '' : alt"
    :loading="loading" :fetchpriority="fetchpriority" decoding="async" :class="{ 'media-pending': !ready }"
    @load="settle($event, true)" @error="settle($event, false)">
  <span v-else v-bind="$attrs" :role="!decorative && alt ? 'img' : undefined"
    :aria-label="!decorative && alt ? alt : undefined" :aria-hidden="decorative || !alt || undefined"
    class="media-unavailable"></span>
</template>

<style scoped>
.media-pending { opacity: 0; }
.media-unavailable { display: block; background: var(--surface-hover); }
@media (prefers-reduced-motion: no-preference) {
  img { transition: opacity .16s ease-out; }
}
</style>
