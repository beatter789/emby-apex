<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { ApexNavItem } from '../types';

const props = withDefaults(defineProps<{
  items: readonly ApexNavItem[];
  activePath: string;
  ariaLabel?: string;
  scroller?: HTMLElement | null;
  suspended?: boolean;
}>(), { ariaLabel: '移动端导航' });

const active = computed(() => props.items.findIndex(item => item.path === props.activePath));
const compact = ref(false);
watch(() => props.activePath, () => { compact.value = false; });
watch([() => props.scroller, () => props.suspended], ([el, suspended], _, cleanup) => {
  if (!el || suspended) return;
  let anchor = el.scrollTop;
  let frame = 0;
  let idle = 0;
  function update() {
    frame = 0;
    if (!el) return;
    const y = Math.max(0, Math.min(el.scrollTop, el.scrollHeight - el.clientHeight));
    if (y < 40 || y < anchor - 10) compact.value = false;
    else if (y > anchor + 22) compact.value = true;
    anchor = compact.value ? Math.max(anchor, y) : Math.min(anchor, y);
    window.clearTimeout(idle);
    if (compact.value) idle = window.setTimeout(() => { compact.value = false; anchor = y; }, 1100);
  }
  function scroll() {
    if (!frame) frame = requestAnimationFrame(update);
  }
  el.addEventListener('scroll', scroll, { passive: true });
  if (compact.value) scroll();
  cleanup(() => {
    el.removeEventListener('scroll', scroll);
    cancelAnimationFrame(frame);
    window.clearTimeout(idle);
  });
});
</script>

<template>
  <nav class="apex-mobile-dock" :class="{ compact, suspended }" :inert="suspended" :aria-label="props.ariaLabel" @focusin="compact = false">
    <div class="apex-mobile-dock-card">
      <div class="apex-mobile-dock-toggle" :style="{ '--count': items.length, '--active': active }">
        <span v-if="active >= 0" class="dock-indicator" aria-hidden="true"></span>
        <a v-for="item in props.items" :key="item.path" class="apex-mobile-dock-btn"
          :class="{ on: props.activePath === item.path }" :href="item.path" :aria-label="item.label"
          :aria-current="props.activePath === item.path ? 'page' : undefined">
          <span class="apex-mobile-dock-btn-content">
            <component :is="item.icon" :size="24" :stroke-width="1.8" aria-hidden="true" />
            <span>{{ item.label }}</span>
          </span>
        </a>
      </div>
    </div>
  </nav>
</template>

<style scoped>
.apex-mobile-dock { transition: opacity .18s, transform .22s; }
.apex-mobile-dock.suspended { opacity: 0; transform: translateY(14px); }
.apex-mobile-dock .apex-mobile-dock-card { height: 66px; transition: height .22s; }
.apex-mobile-dock.compact .apex-mobile-dock-card { height: 48px; }
.apex-mobile-dock .apex-mobile-dock-toggle { position: relative; height: 100%; padding: 1px 6px; }
.apex-mobile-dock .apex-mobile-dock-btn { position: relative; min-height: 44px; padding-block: 0; }
.apex-mobile-dock .apex-mobile-dock-btn.on { background: transparent; box-shadow: none; }
.dock-indicator {
  position: absolute; inset: 3px auto 3px 6px; border-radius: 999px;
  width: calc((100% - 12px) / var(--count)); background: var(--nav-active);
  box-shadow: inset 0 1px 1px #ffffff35, inset 0 0 0 1px #c3baff26;
  transform: translateX(calc(var(--active) * 100%)); transition: transform .25s ease;
}
.apex-mobile-dock-btn-content > span { height: 12px; transition: opacity .15s, height .22s; }
.compact .apex-mobile-dock-btn-content > span { height: 0; opacity: 0; }
@media (prefers-reduced-motion: reduce) {
  .apex-mobile-dock, .apex-mobile-dock .apex-mobile-dock-card, .dock-indicator, .apex-mobile-dock-btn-content > span { transition: none; }
}
</style>
