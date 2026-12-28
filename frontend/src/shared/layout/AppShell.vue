<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue';

const viewport = window.visualViewport;
const root = document.documentElement;
let frame = 0;

function clearViewport() {
  root.removeAttribute('data-apex-keyboard');
  root.style.removeProperty('--apex-view-height');
  root.style.removeProperty('--apex-view-top');
}

function syncViewport() {
  frame = 0;
  const field = document.activeElement;
  if (!viewport || viewport.scale !== 1 || !(field instanceof HTMLElement) ||
      !field.matches('textarea, input:not([type=checkbox], [type=radio], [type=file], [type=button], [type=submit])')) {
    clearViewport();
    return;
  }
  if (window.innerHeight - viewport.height > 100) {
    root.setAttribute('data-apex-keyboard', '');
    root.style.setProperty('--apex-view-height', `${viewport.height}px`);
    root.style.setProperty('--apex-view-top', `${viewport.offsetTop}px`);
  } else clearViewport();

  revealFrame = requestAnimationFrame(() => {
    revealFrame = 0;
    if (document.activeElement === field) revealField(field, viewport);
  });
}

let revealFrame = 0;
function revealField(field: HTMLElement, view: VisualViewport) {
  const pane = field.closest('.apex-dialog-panel, .mp-detail-modal, .admin-main, .vue-request-app, .vue-account-app');
  if (!pane) return;
  const bounds = pane.getBoundingClientRect();
  const rect = field.getBoundingClientRect();
  const top = Math.max(bounds.top, view.offsetTop) + 8;
  const bottom = Math.min(bounds.bottom, view.offsetTop + view.height) - 8;
  if (rect.top < top || rect.bottom > bottom) {
    pane.scrollTop += rect.top - top - Math.max(0, (bottom - top - rect.height) / 2);
  }
}

function scheduleViewport() {
  cancelAnimationFrame(revealFrame);
  if (!frame) frame = requestAnimationFrame(syncViewport);
}

onMounted(() => {
  if (!viewport) return;
  viewport.addEventListener('resize', scheduleViewport);
  viewport.addEventListener('scroll', scheduleViewport);
  document.addEventListener('focusin', scheduleViewport);
  document.addEventListener('focusout', scheduleViewport);
  scheduleViewport();
});
onBeforeUnmount(() => {
  viewport?.removeEventListener('resize', scheduleViewport);
  viewport?.removeEventListener('scroll', scheduleViewport);
  document.removeEventListener('focusin', scheduleViewport);
  document.removeEventListener('focusout', scheduleViewport);
  cancelAnimationFrame(frame);
  cancelAnimationFrame(revealFrame);
  clearViewport();
});
</script>

<template>
  <v-app class="apex-vuetify-app">
    <Transition name="apex-fade" mode="out-in">
      <slot />
    </Transition>
  </v-app>
</template>
