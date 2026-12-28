import type { ApexApp, ApexNavItem, SafeBackTarget } from '../types';
import { nextTick, onBeforeUnmount, onMounted, watch, type Ref } from 'vue';

export function useWorkspaceNavigation(items: readonly ApexNavItem[], sync: () => void) {
  const paths = new Set(items.map(item => item.path));
  function navigate(path: string, replace = false): void {
    const url = new URL(path, location.href);
    if (url.origin !== location.origin || !paths.has(url.pathname + url.hash)) return;
    if (url.href !== location.href) {
      if (replace) history.replaceState(history.state, '', url);
      else history.pushState({ apexNavigation: true }, '', url);
    }
    sync();
  }
  function follow(event: MouseEvent): void {
    if (event.defaultPrevented || event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>('a[href]') : null;
    if (!link || link.target || link.hasAttribute('download') || link.origin !== location.origin || !paths.has(link.pathname + link.hash)) return;
    event.preventDefault();
    navigate(link.href);
  }
  onMounted(() => {
    window.addEventListener('popstate', sync);
    window.addEventListener('hashchange', sync);
  });
  onBeforeUnmount(() => {
    window.removeEventListener('popstate', sync);
    window.removeEventListener('hashchange', sync);
  });
  return { follow, navigate };
}

export function usePaneScroll(key: () => string, pane: Readonly<Ref<HTMLElement | null>>, loading?: Readonly<Ref<boolean>>) {
  const offsets = new Map<string, number>();
  let animation: Animation | undefined;
  let pending = false;
  function restore() {
    const el = pane.value;
    if (!pending || loading?.value || !el) return;
    pending = false;
    el.scrollTop = offsets.get(key()) ?? 0;
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      animation = el.animate([{ opacity: .65, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], { duration: 180, easing: 'ease-out' });
    }
  }
  watch([key, pane], ([current], [previous, previousPane]) => {
    if (current === previous) return;
    animation?.cancel();
    if (!pending && previousPane) offsets.set(previous, previousPane.scrollTop);
    pending = true;
    void nextTick(restore);
  });
  if (loading) watch(loading, restore, { flush: 'post' });
}

export const adminFallback: SafeBackTarget = '/dashboard';
export const portalFallback: SafeBackTarget = '/account';

export function isAuthPath(pathname: string): boolean {
  return pathname === '/login' || pathname === '/register';
}

export function fallbackFor(app: ApexApp): SafeBackTarget {
  return app === 'admin' ? adminFallback : portalFallback;
}

export function canUseHistoryBack(referrer: string, pathname = window.location.pathname): boolean {
  if (window.history.length <= 1) return false;
  if (!referrer) return pathname !== '/login' && pathname !== '/register';
  try {
    return !isAuthPath(new URL(referrer, window.location.origin).pathname);
  } catch {
    return false;
  }
}

export function goBack(app: ApexApp, fallback?: (path: string) => void): void {
  if (history.state?.apexNavigation || canUseHistoryBack(document.referrer)) history.back();
  else if (fallback) fallback(fallbackFor(app));
  else window.location.assign(fallbackFor(app));
}

export function navItem(path: string, label: string, icon: ApexNavItem['icon']): ApexNavItem {
  return { path, label, icon };
}
