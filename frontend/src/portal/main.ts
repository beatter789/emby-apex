import type { RequestBootstrap } from './requestTypes';
import './portal.css';
import { lazyView, mountApex } from '../shared/mount';

function readJson<T>(id: string): T | null {
  const element = document.getElementById(id);
  if (!element?.textContent) return null;
  try { return JSON.parse(element.textContent) as T; } catch { return null; }
}

function markReady(root: HTMLElement): void {
  root.closest('#account-page, #request-page')?.classList.add('vue-ready');
}

const AccountApp = lazyView(() => import('./AccountApp.vue'));
const AuthApp = lazyView(() => import('./AuthApp.vue'));
const path = window.location.pathname;
if (path === '/login' || path === '/register') document.body.classList.add('portal-auth');
const root = document.getElementById('app');
const accountRoot = root || document.getElementById('account-vue');
const requestRoot = root || document.getElementById('request-vue');

const workspace = path === '/requests' ? requestRoot : path === '/account' ? accountRoot : null;
if (workspace) {
  const bootstrap = readJson<Partial<RequestBootstrap>>('request-bootstrap') || {};
  const defaults: RequestBootstrap = { csrfToken: '', tab: 'search', mode: 'multi', query: '', year: '', results: [], selected: null, pendingCount: 0, libraryCount: 0, rejectedCount: 0, error: '', notice: '' };
  mountApex(workspace, AccountApp, { bootstrap: { ...defaults, ...bootstrap }, standalone: workspace.id === 'app' });
  markReady(workspace);
} else if (root && path === '/register') {
  mountApex(root, AuthApp, { mode: 'register' });
} else if (root) {
  mountApex(root, AuthApp, { mode: 'login' });
}
