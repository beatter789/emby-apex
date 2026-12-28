import { createApp, defineAsyncComponent, h, type Component } from 'vue';
import { UiLoading } from './components';
import { AppShell } from './layout';
import apexVuetify from './vuetify';

const ChunkLoading = () => h(UiLoading, { label: '正在加载界面…' });
const ChunkError = () => h('div', { class: 'card', role: 'alert' }, [
  h('p', '界面资源加载失败，请刷新后重试。'),
  h('button', { class: 'secondary', type: 'button', onClick: () => location.reload() }, '刷新页面'),
]);

export function lazyView<T extends Component>(loader: () => Promise<{ default: T }>): T {
  return defineAsyncComponent({ loader, loadingComponent: ChunkLoading, errorComponent: ChunkError, timeout: 15000 });
}

export function mountApex(root: Element, component: Component, props?: Record<string, unknown>): void {
  createApp({
    render: () => h(AppShell, null, { default: () => h(component, props) }),
  }).use(apexVuetify).mount(root);
}
