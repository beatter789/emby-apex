<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Film,
  KeyRound,
  LayoutDashboard,
  LoaderCircle,
  LogOut,
  RefreshCw,
  Search,
  ScanLine,
  Settings,
  WifiOff,
} from 'lucide-vue-next';
import { ApiError, getApi, postApi } from '../shared/api';
import { AppNav, MobileBottomNav } from '../shared/components';
import { goBack as navigateBack } from '../shared/router';
import MediaDetailView from './MediaDetailView.vue';

export type MediaType = 'movie' | 'tv';
export type SearchMode = 'multi' | MediaType | 'movie_id' | 'tv_id';
export type RequestTab = 'search' | 'pending' | 'library' | 'rejected';

export type CreditPerson = {
  id?: number | null;
  name: string;
  character?: string | null;
  profile_url?: string | null;
};

export type Episode = {
  episode_number?: number;
  season_number?: number;
  season?: number;
  name?: string;
  title?: string;
  overview?: string;
  air_date?: string;
};

export type MediaItem = {
  id?: number;
  tmdb_id: number;
  media_source?: string;
  media_id?: string;
  media_type: MediaType;
  title: string;
  original_title?: string | null;
  year?: number | null;
  overview?: string | null;
  poster_url?: string | null;
  poster_local_url?: string | null;
  status?: string | null;
  note?: string | null;
  created_at?: string | null;
  rejection_reason?: string | null;
  release_date?: string | null;
  tagline?: string | null;
  rating?: number | null;
  runtime_minutes?: number | null;
  genres?: string[];
  directors?: CreditPerson[];
  producers?: CreditPerson[];
  cast?: CreditPerson[];
  seasons?: number | null;
  episodes?: number | null;
  backdrop_url?: string | null;
  imdb_id?: string | null;
  tvdb_id?: string | number | null;
  library_state?: string;
  moviepilot_subscribe_state?: string;
  season_numbers?: number[];
  season_info?: Array<{ season_number?: number; name?: string; episode_count?: number; overview?: string; air_date?: string; poster_path?: string; status?: string }>;
  episodes_info?: Record<string, Episode[]> | Episode[];
  detail_snapshot?: Record<string, any>;
};

export type RequestLists = {
  pending: MediaItem[];
  in_library: MediaItem[];
  rejected: MediaItem[];
};

export type RequestBootstrap = {
  csrfToken?: string;
  tab: RequestTab;
  mode: SearchMode;
  query: string;
  year: string;
  results: MediaItem[];
  selected: MediaItem | null;
  pendingCount: number;
  libraryCount: number;
  rejectedCount: number;
  error: string;
  notice: string;
};

type Props = { bootstrap: RequestBootstrap; standalone?: boolean };

const portalNav = [
  { path: '/account', label: '账户概览', icon: LayoutDashboard },
  { path: '/requests', label: '求片', icon: Search },
  { path: '/account#activation', label: '激活', icon: KeyRound },
  { path: '/account#scan', label: '扫码', icon: ScanLine },
  { path: '/account#settings', label: '账户设置', icon: Settings },
];
const isFriend = ref(false);
const visiblePortalNav = computed(() => isFriend.value ? portalNav.filter(item => !item.path.includes('#activation') && !item.path.includes('#scan')) : portalNav);

const props = defineProps<Props>();
const standalone = props.standalone !== false;
const csrfToken = ref(props.bootstrap.csrfToken || '');
const tab = ref<RequestTab>(props.bootstrap.tab === 'rejected' ? 'search' : (props.bootstrap.tab || 'search'));
const mode = ref<SearchMode>(props.bootstrap.mode || 'multi');
const query = ref(props.bootstrap.query || '');
const year = ref(props.bootstrap.year || '');
const results = shallowRef<MediaItem[]>(props.bootstrap.results || []);
const selected = ref<MediaItem | null>(props.bootstrap.selected || null);
const lists = shallowRef<RequestLists>({ pending: [], in_library: [], rejected: [] });
const note = ref('');
const loading = ref(false);
const listsLoading = ref(false);
const detailLoading = ref(false);
const submittingKeys = ref(new Set<string>());
const searched = ref(Boolean(props.bootstrap.query));
const errorMessage = ref(props.bootstrap.error || '');
const successMessage = ref(props.bootstrap.notice || '');
const loginExpired = ref(false);
const detailError = ref('');
const detailNotice = ref('');
const detailLoginExpired = ref(false);
const loadDetailError = ref('');
const listsLoginExpired = ref(false);
const listsError = ref('');
const online = ref(typeof navigator === 'undefined' ? true : navigator.onLine);
const listsRequestSucceeded = ref(false);
const lifetime = new AbortController();
let searchController: AbortController | undefined;
let listsController: AbortController | undefined;
let detailController: AbortController | undefined;
let listsUpdatedAt = 0;
const PAGE_SIZE = 24;
const resultLimit = ref(PAGE_SIZE);
const listLimit = ref(PAGE_SIZE);
const visibleResults = computed(() => results.value.slice(0, resultLimit.value));
const detailVersion = ref(0);
const detailDialog = ref<HTMLDialogElement | null>(null);
const logoutBusy = ref(false);
const isIdMode = computed(() => mode.value === 'movie_id' || mode.value === 'tv_id');
const pending = computed(() => lists.value.pending);
const inLibrary = computed(() => lists.value.in_library);
const rejected = computed(() => lists.value.rejected);
const pendingCount = computed(() => listsRequestSucceeded.value ? pending.value.length : props.bootstrap.pendingCount || 0);
const libraryCount = computed(() => listsRequestSucceeded.value ? inLibrary.value.length : props.bootstrap.libraryCount || 0);
const activeList = computed(() => ({ pending: pending.value, library: inLibrary.value, rejected: rejected.value } as Record<string, MediaItem[]>)[tab.value] || []);
const visibleList = computed(() => activeList.value.slice(0, listLimit.value));
const listTitle = computed(() => ({ pending: '进行中的求片', library: '已入库', rejected: '已拒绝' } as Record<string, string>)[tab.value] || '');
const listEmpty = computed(() => ({ pending: '还没有进行中的求片。', library: '当前还没有已入库的求片。', rejected: '还没有被拒绝的求片。' } as Record<string, string>)[tab.value] || '');
const requestStateByKey = computed(() => {
  const state: Record<string, 'pending' | 'library' | 'rejected'> = {};
  for (const item of pending.value) state[recordKey(item)] = 'pending';
  for (const item of inLibrary.value) state[recordKey(item)] = 'library';
  for (const item of rejected.value) if (!state[recordKey(item)]) state[recordKey(item)] = 'rejected';
  return state;
});
const selectedState = computed(() => selected.value ? itemRequestState(selected.value) : '');
const selectedRequest = computed(() => {
  if (!selected.value) return;
  const key = recordKey(selected.value);
  if (selectedState.value === 'pending') return pending.value.find(item => recordKey(item) === key);
  if (selectedState.value === 'library') return inLibrary.value.find(item => recordKey(item) === key);
});
const submitting = computed(() => Boolean(selected.value && submittingKeys.value.has(recordKey(selected.value))));

function recordKey(item: Pick<MediaItem, 'media_type' | 'tmdb_id'> & Partial<MediaItem>): string {
  const source = !item.media_source || item.media_source === 'tmdb' ? 'themoviedb' : item.media_source;
  return `${item.media_type}:${source}:${item.media_id || item.tmdb_id}`;
}

function itemRequestState(item: MediaItem): 'pending' | 'library' | 'rejected' | '' {
  const fromList = requestStateByKey.value[recordKey(item)];
  if (fromList === 'library' || item.status === 'in_library' || item.library_state === 'in_library') return 'library';
  if (item.status === 'pending') return 'pending';
  return fromList || (item.status === 'rejected' ? 'rejected' : '');
}

function statusLabel(state: string): string {
  return ({ pending: '已求片', library: '已入库' } as Record<string, string>)[state] || '';
}

function statusClass(state: string): string {
  return state === 'library' ? 'ok' : state === 'rejected' ? 'bad' : 'pending';
}

function mediaLabel(item: MediaItem): string {
  return item.media_type === 'movie' ? '电影' : '电视剧';
}

function poster(item: MediaItem): string {
  return item.poster_local_url || item.poster_url || '/static/logoicon.png';
}

function clearMessages(): void {
  errorMessage.value = '';
  successMessage.value = '';
  loginExpired.value = false;
}

function handleError(error: unknown, fallback: string): void {
  if (error instanceof ApiError && error.status === 401) {
    loginExpired.value = true;
    errorMessage.value = '登录已失效，请重新登录后继续。';
    return;
  }
  if (!online.value) {
    errorMessage.value = '网络不可用，请恢复联网后重试。';
    return;
  }
  errorMessage.value = error instanceof Error ? error.message : fallback;
}

function detailErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.status === 401) {
      detailLoginExpired.value = true;
      return '登录已失效，请重新登录。';
    }
    if (error.status === 400) return '作品详情请求无效。';
    if (error.status >= 500) return '服务暂时不可用，请稍后重试。';
  }
  if (!online.value) return '当前离线，无法加载作品详情。';
  return error instanceof Error ? error.message : fallback;
}

async function loadLists(): Promise<void> {
  listsController?.abort();
  listsController = new AbortController();
  const { signal } = listsController;
  listsLoading.value = true;
  listsError.value = '';
  try {
    const response = await getApi<RequestLists>('/requests?compact=true', signal);
    if (signal.aborted) return;
    lists.value = {
      pending: response.data?.pending || [],
      in_library: response.data?.in_library || [],
      rejected: response.data?.rejected || [],
    };
    listsRequestSucceeded.value = true;
    listsUpdatedAt = Date.now();
  } catch (error) {
    if (signal.aborted) return;
    listsLoginExpired.value = error instanceof ApiError && error.status === 401;
    listsError.value = listsLoginExpired.value ? '登录已失效。' : '求片列表加载失败。';
  } finally {
    if (!signal.aborted) listsLoading.value = false;
  }
}

function resetSearch(): void {
  searchController?.abort();
  loading.value = false;
  searched.value = false;
  results.value = [];
  resultLimit.value = PAGE_SIZE;
}

watch([mode, query, year], resetSearch, { flush: 'sync' });

async function search(): Promise<void> {
  clearMessages();
  closeDetailDialog();
  resetSearch();
  if (!query.value.trim()) {
    errorMessage.value = '请输入名称或 TMDB ID。';
    return;
  }
  searchController = new AbortController();
  const { signal } = searchController;
  loading.value = true;
  try {
    const params = new URLSearchParams({ mode: mode.value, query: query.value.trim(), year: isIdMode.value ? '' : year.value.trim() });
    const response = await getApi<{ results: MediaItem[] }>(`/requests/search?${params}`, signal);
    if (signal.aborted) return;
    results.value = response.data?.results || [];
    searched.value = true;
  } catch (error) {
    if (!signal.aborted) handleError(error, '搜索失败，请检查网络后重试。');
  } finally {
    if (!signal.aborted) loading.value = false;
  }
}

function closeDetailDialog(): void {
  detailController?.abort();
  if (detailDialog.value?.open) detailDialog.value.close?.();
  selected.value = null;
  detailLoading.value = false;
  if (location.hash.startsWith('#media=')) history.replaceState(null, '', location.pathname + location.search);
}

function select(item: MediaItem): void {
  clearMessages();
  detailController?.abort();
  detailLoading.value = false;
  detailController = new AbortController();
  detailVersion.value += 1;
  detailError.value = '';
  detailNotice.value = '';
  detailLoginExpired.value = false;
  selected.value = { ...item };
  note.value = item.note || '';
  history.pushState(null, '', `#media=${encodeURIComponent(item.media_source || 'themoviedb')}:${encodeURIComponent(item.media_id || String(item.tmdb_id))}`);
  void nextTick(() => {
    const dialog = detailDialog.value;
    if (!dialog || dialog.open || !selected.value) return;
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
  });
  void loadDetail();
}

async function loadDetail(): Promise<void> {
  const item = selected.value;
  const signal = detailController?.signal;
  if (!item || !signal || signal.aborted || detailLoading.value) return;
  loadDetailError.value = '';
  // Negative ids identify historic library snapshots, not TMDB titles.
  const local = tab.value !== 'search';
  if (local && !item.id) return;
  detailLoading.value = true;
  try {
    const path = local
      ? `/requests/${item.id}`
      : `/requests/tmdb/${encodeURIComponent(item.media_type)}/${encodeURIComponent(String(item.media_id || item.tmdb_id))}?media_source=${encodeURIComponent(item.media_source || 'themoviedb')}`;
    const { data } = await getApi<MediaItem>(path, signal);
    if (signal.aborted || !data) return;
    if (local && selected.value !== item) return;
    // Some MoviePilot versions echo only media_id/title; retain card metadata.
    selected.value = {
      ...item,
      ...data,
      // A subscription can complete while the slower metadata request runs.
      ...(selected.value?.id && selected.value.status === 'pending' && !local ? {
        id: selected.value.id, status: selected.value.status, season_numbers: selected.value.season_numbers,
      } : {}),
      title: data.title && data.title !== String(item.media_id || item.tmdb_id) ? data.title : item.title,
      original_title: data.original_title || item.original_title,
      poster_url: data.poster_url || item.poster_url,
      backdrop_url: data.backdrop_url || item.backdrop_url,
      overview: data.overview || item.overview,
      season_info: data.season_info?.length ? data.season_info : item.season_info,
      episodes_info: data.episodes_info && Object.keys(data.episodes_info).length ? data.episodes_info : item.episodes_info,
    };
  } catch (error) {
    if (!signal.aborted) loadDetailError.value = detailErrorMessage(error, '详情加载失败。');
  } finally {
    if (!signal.aborted) detailLoading.value = false;
  }
}

function changeTab(nextTab: RequestTab): void {
  if (tab.value === nextTab) return;
  clearMessages();
  closeDetailDialog();
  if (loading.value) resetSearch();
  tab.value = nextTab;
  listLimit.value = PAGE_SIZE;
  // All tabs and search badges use the same response. Share in-flight reads.
  if (nextTab !== 'search' && !listsLoading.value && (listsError.value || Date.now() - listsUpdatedAt > 30_000)) {
    void loadLists();
  }
}

function seasonLabel(item: MediaItem): string {
  const values = item.season_numbers || [];
  return values.map((s: unknown) => `第 ${s} 季`).join('、');
}

async function submitRequest(seasons: number[] = []): Promise<void> {
  const item = selected.value;
  const signal = detailController?.signal;
  if (!item || !signal || submitting.value || signal.aborted || !online.value || !csrfToken.value) return;
  const existingId = item.id ?? selectedRequest.value?.id;
  const addSeason = selectedState.value === 'pending' && existingId && seasons.length === 1;
  if (selectedState.value === 'library' || (selectedState.value === 'pending' && !addSeason)) return;
  detailError.value = '';
  detailNotice.value = '';
  const key = recordKey(item);
  submittingKeys.value.add(key);
  try {
    const response = addSeason
      ? await postApi<MediaItem>(`/requests/${existingId}/season/${seasons[0]}`, {}, csrfToken.value)
      : await postApi<MediaItem>('/requests', {
          tmdb_id: item.tmdb_id, media_id: item.media_id || String(item.tmdb_id),
          media_source: item.media_source || 'themoviedb', media_type: item.media_type,
          seasons, note: note.value, detail: item,
        }, csrfToken.value);
    // Writes may finish after the dialog closes. Refresh the shared list,
    // but never show the previous item's response in a new dialog.
    if (!signal.aborted && selected.value) {
      selected.value = { ...selected.value, ...response.data };
      detailNotice.value = addSeason ? `第 ${seasons[0]} 季已订阅。` : '求片已提交。';
    }
    if (!lifetime.signal.aborted) await loadLists();
  } catch (error) {
    if (signal.aborted) return;
    if (error instanceof ApiError && error.status === 401) {
      detailLoginExpired.value = true;
      detailError.value = '登录已失效，请重新登录。';
    } else {
      detailError.value = error instanceof Error ? error.message : '提交失败，请稍后重试。';
    }
  } finally {
    submittingKeys.value.delete(key);
  }
}

function updateOnlineState(): void {
  online.value = navigator.onLine;
}

function goBack(): void {
  navigateBack('portal');
}

async function logout(): Promise<void> {
  if (logoutBusy.value || !online.value) return;
  logoutBusy.value = true;
  try {
    await postApi('/auth/logout', {}, csrfToken.value);
    window.location.assign('/login');
  } catch (error) {
    handleError(error, '退出登录失败，请稍后重试。');
  } finally {
    logoutBusy.value = false;
  }
}

onMounted(async () => {
  document.title = '求片 · Emby Apex';
  window.addEventListener('online', updateOnlineState);
  window.addEventListener('offline', updateOnlineState);
  window.addEventListener('popstate', closeDetailDialog);
  if (props.bootstrap.selected) select(props.bootstrap.selected);
  const { signal } = lifetime;
  try {
    const account = await getApi<{ is_friend?: boolean; csrf_token: string }>('/account', signal);
    if (signal.aborted) return;
    isFriend.value = Boolean(account.data?.is_friend);
    csrfToken.value = account.data?.csrf_token || csrfToken.value;
  } catch (error) {
    if (signal.aborted) return;
    if (error instanceof ApiError && error.status === 401) {
      handleError(error, '登录已失效。');
      return;
    }
  }
  if (!csrfToken.value) {
    try {
      const csrf = await getApi<{ csrf_token: string }>('/auth/csrf', signal);
      if (signal.aborted) return;
      csrfToken.value = csrf.data?.csrf_token || '';
    } catch (error) {
      if (signal.aborted) return;
      handleError(error, '无法建立安全会话，请刷新页面重试。');
    }
  }
  if (!listsLoading.value && !listsRequestSucceeded.value) void loadLists();
});

onBeforeUnmount(() => {
  lifetime.abort();
  listsController?.abort();
  searchController?.abort();
  window.removeEventListener('online', updateOnlineState);
  window.removeEventListener('offline', updateOnlineState);
  window.removeEventListener('popstate', closeDetailDialog);
  closeDetailDialog();
});
</script>

<template>
  <div class="portal-workspace portal-request-workspace">
    <aside class="portal-sidebar" aria-label="用户中心导航">
      <div class="brand-block"><img :src="'/static/brand-logo.png'" alt=""><div class="brand-copy"><strong>Emby Apex</strong><span>用户中心</span></div></div>
      <AppNav class="portal-sidebar-nav" :items="visiblePortalNav" active-path="/requests" aria-label="用户中心导航" />
    </aside>

    <section class="vue-request-app" aria-label="Vue 求片中心">
      <header v-if="standalone" class="portal-header bar">
        <button class="back-button" type="button" aria-label="返回上一页" title="返回上一页" @click="goBack"><ArrowLeft :size="20" /></button>
        <h1 class="portal-brand"><img :src="'/static/brand-logo.png'" alt=""><span>求片中心</span></h1>
        <div class="actions"><button class="link" type="button" :disabled="listsLoading || !online" @click="loadLists"><LoaderCircle v-if="listsLoading" class="spin" :size="15" /><RefreshCw v-else :size="15" />{{ listsLoading ? '刷新中' : '刷新' }}</button><button class="link" type="button" :disabled="logoutBusy || !online || !csrfToken" @click="logout"><LogOut :size="15" />退出登录</button></div>
      </header>

      <div v-if="errorMessage" class="msg error vue-feedback" role="alert"><AlertCircle :size="18" aria-hidden="true" /><span>{{ errorMessage }}</span><a v-if="loginExpired" href="/login" class="button-link">重新登录</a></div>
      <div v-if="listsError" class="msg error vue-feedback" role="alert">
        <AlertCircle :size="18" aria-hidden="true" /><span>{{ listsError }}</span>
        <a v-if="listsLoginExpired" href="/login" class="button-link">重新登录</a>
        <button v-else class="secondary sm" type="button" :disabled="!online" @click="loadLists">重试</button>
      </div>
      <div v-if="successMessage" class="msg notice vue-feedback" role="status"><CheckCircle2 :size="18" aria-hidden="true" /><span>{{ successMessage }}</span></div>
      <p v-if="!online" class="msg notice vue-feedback" role="status"><WifiOff :size="18" aria-hidden="true" /><span>当前离线，仅显示已加载数据；写入操作已禁用。</span></p>

      <nav class="tabs vue-request-tabs" aria-label="求片分类">
        <button type="button" :class="['tab', { on: tab === 'search' }]" @click="changeTab('search')"><Search :size="15" />求片</button>
        <button type="button" :class="['tab', { on: tab === 'pending' }]" @click="changeTab('pending')">已求片 <span>{{ pendingCount }}</span></button>
        <button type="button" :class="['tab', { on: tab === 'library' }]" @click="changeTab('library')">已入库 <span>{{ libraryCount }}</span></button>
      </nav>

      <template v-if="tab === 'search'">
        <section class="card vue-request-search">
          <div class="vue-section-heading"><div><h2>搜索电影或电视剧</h2><p class="hint">选择作品后填写备注并提交求片。</p></div><Search :size="22" aria-hidden="true" /></div>
          <form class="search-form" @submit.prevent="search">
            <label><span>搜索模式</span><select v-model="mode"><option value="multi">聚合（电影 + 电视剧）</option><option value="movie">电影</option><option value="tv">电视剧</option><option value="movie_id">电影 TMDB ID</option><option value="tv_id">剧集 TMDB ID</option></select></label>
            <label><span>{{ isIdMode ? 'TMDB ID' : '名称' }}</span><input v-model="query" type="search" required autocomplete="off" :placeholder="isIdMode ? '输入 TMDB ID' : '输入名称'"></label>
            <label v-if="!isIdMode"><span>年份（可选）</span><input v-model="year" type="text" inputmode="numeric" maxlength="4" placeholder="例如 2024"></label>
            <button class="primary" type="submit" :disabled="loading"><LoaderCircle v-if="loading" class="spin" :size="17" /><Search v-else :size="17" />{{ loading ? '搜索中' : '搜索' }}</button>
          </form>
        </section>

        <section v-if="loading" class="card vue-state" role="status"><LoaderCircle class="spin" :size="22" /><span>正在搜索…</span></section>
        <section v-else-if="searched && !results.length" class="card vue-state"><Film :size="24" /><strong>没有找到匹配作品</strong><span class="hint">请尝试更短的名称、其他年份或 TMDB ID。</span></section>
        <section v-else-if="results.length" class="vue-request-results">
          <div class="vue-section-heading"><h2>搜索结果</h2><span class="muted small">{{ results.length }} 个结果</span></div>
          <div class="result-grid portal-poster-grid">
            <article v-for="item in visibleResults" :key="recordKey(item)" class="result-card vue-result-card portal-poster-card" role="button" tabindex="0" @click="select(item)" @keydown.enter.self.prevent="select(item)">
              <img class="poster" :src="poster(item)" :alt="item.title" loading="lazy" decoding="async">
              <span class="mp-type-chip">{{ mediaLabel(item) }}</span>
              <span v-if="statusLabel(itemRequestState(item))" :class="['mp-status-chip', statusClass(itemRequestState(item))]">{{ statusLabel(itemRequestState(item)) }}</span>
              <span v-if="item.rating" class="mp-rating-chip">{{ Number(item.rating).toFixed(1) }}</span>
              <div class="media-card-overlay">
                <span class="media-card-year">{{ item.year || '' }}</span>
                <h3 class="media-card-title">{{ item.title }}</h3>
                <p class="media-card-overview">{{ item.overview || '暂无简介' }}</p>
                <div class="media-card-actions"><button type="button" aria-label="查看详情" @click.stop="select(item)"><Search :size="17" /></button><span aria-hidden="true">♡</span></div>
              </div>
            </article>
          </div>
          <button v-if="resultLimit < results.length" type="button" class="secondary request-more" @click="resultLimit += PAGE_SIZE">
            加载更多（{{ resultLimit }} / {{ results.length }}）
          </button>
        </section>
      </template>

      <template v-else>
        <section class="card vue-request-list-panel">
          <div class="vue-section-heading"><div><h2>{{ listTitle }}</h2><p class="hint">仅显示当前账户可见的求片记录。</p></div><button class="secondary sm" type="button" :disabled="listsLoading || !online" @click="loadLists"><LoaderCircle v-if="listsLoading" class="spin" :size="15" /><RefreshCw v-else :size="15" />刷新</button></div>
          <div v-if="listsLoading && !activeList.length" class="vue-state compact" role="status"><LoaderCircle class="spin" :size="21" /><span>正在加载列表…</span></div>
          <div v-else-if="!activeList.length && !listsError" class="vue-state compact"><Film :size="24" /><span>{{ listEmpty }}</span></div>
          <div v-else-if="activeList.length" class="request-list mp-subscribe-grid">
            <article v-for="item in visibleList" :key="item.id || recordKey(item)" class="request-item portal-request-item" role="button" tabindex="0" @click="select(item)" @keydown.enter.self.prevent="select(item)">
              <div class="subscribe-card-image"><img class="poster" :src="poster(item)" :alt="item.title" loading="lazy" decoding="async"><span class="mp-type-chip">{{ mediaLabel(item) }}</span></div><div class="subscribe-card-content"><h3>{{ item.title || '未命名媒体' }}</h3><p class="subscribe-card-meta">{{ item.year || '年份未知' }}<span v-if="item.media_type === 'tv' && seasonLabel(item)"> · {{ seasonLabel(item) }}</span></p><span :class="['subscribe-state-pill', statusClass(itemRequestState(item))]">{{ item.moviepilot_subscribe_state === 'S' ? '已暂停' : statusLabel(itemRequestState(item)) || '已提交' }}</span><p v-if="item.note" class="hint">{{ item.note }}</p><p v-if="tab === 'rejected' && item.rejection_reason" class="hint">{{ item.rejection_reason }}</p><a v-if="tab === 'rejected'" class="button-link" :href="`/requests?tab=search&mode=${item.media_type}&query=${encodeURIComponent(item.title)}`" @click.stop>重新搜索</a></div>
            </article>
          </div>
          <button v-if="listLimit < activeList.length" type="button" class="secondary request-more" @click="listLimit += PAGE_SIZE">
            加载更多（{{ listLimit }} / {{ activeList.length }}）
          </button>
        </section>
      </template>

      <dialog v-if="selected" ref="detailDialog" class="portal-media-dialog" :aria-label="selected.title" @cancel.prevent="closeDetailDialog">
        <MediaDetailView
          :key="detailVersion"
          v-model:note="note"
          :media-item="selected"
          :request-id="selected.id ?? selectedRequest?.id"
          :requested-seasons="selected.season_numbers ?? selectedRequest?.season_numbers"
          :request-state="selectedState"
          :loading="detailLoading"
          :load-error="loadDetailError"
          :submitting="submitting"
          :disabled="!online || !csrfToken || detailLoginExpired"
          :error="detailError"
          :notice="detailNotice"
          :login-expired="detailLoginExpired"
          @close="closeDetailDialog"
          @retry="loadDetail"
          @subscribe="submitRequest"
        />
      </dialog>
    </section>
    <MobileBottomNav :items="visiblePortalNav" active-path="/requests" aria-label="用户中心导航" />
  </div>
</template>

<style scoped>
.request-more {
  display: block;
  margin: 1rem auto 0;
}
</style>
