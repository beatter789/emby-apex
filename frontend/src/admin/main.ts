import { lazyView, mountApex } from '../shared/mount';

const root = document.getElementById('app');
if (root) mountApex(root, window.location.pathname === '/login'
  ? lazyView(() => import('./LoginApp.vue'))
  : lazyView(() => import('./AdminApp.vue')));
