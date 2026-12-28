<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { lazyView } from '../shared/mount';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Film,
  LoaderCircle,
  LogOut,
  RefreshCw,
  Search,
  WifiOff,
} from 'lucide-vue-next';
import { ApiError, getApi, postApi } from '../shared/api';
import { UiLoading } from '../shared/components';
import MediaImage from './MediaImage.vue';
import type { MediaItem, MediaType, RequestBootstrap, RequestLists, RequestTab, SearchMode } from './requestTypes';

const MediaDetailView = lazyView(() => import('./MediaDetailView.vue'));

type Props = { bootstrap: RequestBootstrap; standalone?: boolean; token?: string; tokenPending: boolean; active: boolean };
const emit = defineEmits<{ back: [] }>();

const props = defineProps<Props>();
const standalone = props.standalone !== false;
const fallbackToken = ref(props.bootstrap.csrfToken || '');
const csrfToken = computed(() => props.token || fallbackToken.value);
function urlTab(): RequestTab {
  const value = new URLSearchParams(location.search).get('tab');
  return value === 'pending' || value === 'library' || value === 'search' ? value : 'search';
}
const tab = ref<RequestTab>(location.search ? urlTab() : props.bootstrap.tab === 'rejected' ? 'search' : props.bootstrap.tab);
const mode = ref<SearchMode>(props.bootstrap.mode || 'multi');
const showSearchFilters = ref(false);
const query = ref(props.bootstrap.query || '');
const year = ref(props.bootstrap.year || '');
const results = shallowRef<MediaItem[]>(props.bootstrap.results || []);
const selected = ref<MediaItem | null>(props.bootstrap.selected || null);
const displayDetail = computed(() => {
  const item = selected.value;
  if (!item || !detailLoading.value) return item;
  const preview = detailPreviews.get(detailKey(item));
  if (!preview || preview.expiresAt <= Date.now()) return item;
  const fields = preview.fields;
  return {
    ...item,
    overview: item.overview || fields.overview,
    original_title: item.original_title || fields.original_title,
    poster_url: item.poster_url || fields.poster_url,
    backdrop_url: item.backdrop_url || fields.backdrop_url,
    cast: item.cast?.length ? item.cast : fields.cast,
  };
});
const lists = shallowRef<RequestLists>({ pending: [], in_library: [], rejected: [] });
const note = ref('');
const loading = ref(false);
const listsLoading = ref(false);
const detailLoading = ref(false);
const libraryChecking = ref(false);
const libraryCheckMessage = ref('');
const libraryCheckLoginExpired = ref(false);
const libraryRevision = ref(0);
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
let detailTrigger: HTMLElement | null = null;
let listsUpdatedAt = 0;
const PAGE_SIZE = 24;
const resultLimit = ref(PAGE_SIZE);
const listLimit = ref(PAGE_SIZE);
const visibleResults = computed(() => results.value.slice(0, resultLimit.value));
const detailVersion = ref(0);
const scroller = ref<HTMLElement | null>(null);
const detailDialog = ref<HTMLDialogElement | null>(null);
const logoutBusy = ref(false);
const detailOpen = computed(() => !!selected.value);
defineExpose({ scroller, detailOpen, logout, tab });
const isIdMode = computed(() => mode.value === 'movie_id' || mode.value === 'tv_id');
const pending = computed(() => lists.value.pending);
const inLibrary = computed(() => lists.value.in_library);
const rejected = computed(() => lists.value.rejected);
const unknownCount = computed(() => listsError.value ? '—' : '…');
const pendingCount = computed(() => listsRequestSucceeded.value ? pending.value.length : props.bootstrap.pendingCount || unknownCount.value);
const libraryCount = computed(() => listsRequestSucceeded.value ? inLibrary.value.length : props.bootstrap.libraryCount || unknownCount.value);
const activeList = computed(() => ({ pending: pending.value, library: inLibrary.value, rejected: rejected.value } as Record<string, MediaItem[]>)[tab.value] || []);
const visibleList = computed(() => activeList.value.slice(0, listLimit.value));
const listTitle = computed(() => ({ pending: '进行中的求片', library: '已入库', rejected: '已拒绝' } as Record<string, string>)[tab.value] || '');
const listEmpty = computed(() => ({ pending: '还没有进行中的求片。', library: '当前还没有已入库的求片。', rejected: '还没有被拒绝的求片。' } as Record<string, string>)[tab.value] || '');
const requestStateByKey = computed(() => {
  const state: Record<string, 'pending' | 'library' | 'rejected'> = {};
  for (const item of pending.value) state[recordKey(item)] = 'pending';
  for (const item of inLibrary.value) {
    const key = recordKey(item);
    if (item.media_type !== 'tv' || !state[key]) state[key] = 'library';
  }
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
const pendingId = computed(() => selectedState.value === 'pending'
  ? selectedRequest.value?.id ?? (selected.value?.status === 'pending' ? selected.value.id : undefined) : undefined);
const requestedSeasons = computed(() => [...new Set([
  ...(selected.value?.status === 'pending' ? selected.value.season_numbers ?? [] : []),
  ...(selectedRequest.value?.status === 'pending' ? selectedRequest.value.season_numbers ?? [] : []),
].map(Number))]);
const submitting = computed(() => Boolean(selected.value && submittingKeys.value.has(recordKey(selected.value))));

function recordKey(item: Pick<MediaItem, 'media_type' | 'tmdb_id'> & Partial<MediaItem>): string {
  const source = !item.media_source || item.media_source === 'tmdb' ? 'themoviedb' : item.media_source;
  return `${item.media_type}:${source}:${item.media_id || item.tmdb_id}`;
}

function itemRequestState(item: MediaItem): 'pending' | 'library' | 'rejected' | '' {
  const fromList = requestStateByKey.value[recordKey(item)];
  // Search results carry MoviePilot's media-server existence hint in
  // library_state. It is not a persisted portal request state, so it must not
  // label or lock a search result as an already processed request.
  if (item.media_type === 'tv' && (fromList === 'pending' || item.status === 'pending')) return 'pending';
  if (fromList === 'library' || item.status === 'in_library') return 'library';
  if (item.status === 'pending') return 'pending';
  return fromList || (item.status === 'rejected' ? 'rejected' : '');
}

function requestLabel(state: string): string {
  if (state === 'pending') return '已求片';
  if (state === 'library') return '有入库记录';
  if (state === 'rejected') return '已拒绝';
  return '';
}

function libraryLabel(item: MediaItem, historical = false): string {
  if (item.library_state !== 'in_library' && item.library_state !== 'not_in_library') return '状态未知';
  if (historical) return item.library_state === 'in_library' ? '历史检测：已入库' : '历史检测：未入库';
  if (item.media_type === 'tv' && !item.library_checked_at) {
    return item.library_state === 'in_library' ? '找到剧名，集数待核实' : '未发现剧名';
  }
  if (item.library_state === 'in_library') return item.media_type === 'tv' ? '发现已入库剧集' : '已入库';
  if (item.library_state === 'not_in_library') return item.media_type === 'tv' ? '未发现已入库剧集' : '未入库';
  return '状态未知';
}

function subscriptionLabel(item: MediaItem): string {
  if (item.moviepilot_subscribe_state === 'S') return '已暂停';
  if (item.moviepilot_subscribe_state === 'R') return '进行中';
  return '';
}

function listState(item: MediaItem): string {
  return item.status === 'in_library' ? 'library' : item.status || '';
}

const selectedSubscription = computed(() => {
  const item = selectedRequest.value ?? selected.value;
  return selectedState.value === 'pending' && item ? subscriptionLabel(item) : '';
});

function statusClass(state: string): string {
  return state === 'library' ? 'ok' : state === 'rejected' ? 'bad' : 'pending';
}

function mediaLabel(item: MediaItem): string {
  return item.media_type === 'movie' ? '电影' : '电视剧';
}

const detailPreviews = new Map<string, { fields: Partial<MediaItem>; expiresAt: number }>();

function detailKey(item: MediaItem): string {
  return tab.value === 'search' ? `search:${recordKey(item)}` : `request:${item.id}`;
}

function rememberDetailPreview(key: string, item: MediaItem): void {
  const { original_title, overview, backdrop_url, poster_url, cast } = item;
  // Reuse only presentation fields while the next live detail read runs.
  detailPreviews.delete(key);
  detailPreviews.set(key, { fields: { original_title, overview, backdrop_url, poster_url, cast }, expiresAt: Date.now() + 30_000 });
  if (detailPreviews.size > 12) detailPreviews.delete(detailPreviews.keys().next().value!);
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
  listsLoginExpired.value = false;
  listsError.value = '';
  try {
    const response = await getApi<RequestLists>('/requests?compact=true', signal);
    if (signal.aborted) return;
    const data = response.data;
    if (!data || ![data.pending, data.in_library, data.rejected].every(Array.isArray)) {
      throw new Error('求片列表数据不完整。');
    }
    lists.value = data;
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

const searchError = ref('');
const searchLoginExpired = ref(false);
function cancelSearch(): void {
  searchController?.abort();
  loading.value = false;
  searchError.value = '';
  searchLoginExpired.value = false;
}

watch([mode, query, year], () => {
  cancelSearch();
  searched.value = false;
  results.value = [];
  resultLimit.value = PAGE_SIZE;
}, { flush: 'sync' });

async function search(): Promise<void> {
  if (!online.value) return;
  clearMessages();
  closeDetailDialog();
  cancelSearch();
  if (!query.value.trim()) {
    searchError.value = '请输入名称或 TMDB ID。';
    return;
  }
  searchController = new AbortController();
  const { signal } = searchController;
  loading.value = true;
  try {
    const params = new URLSearchParams({ mode: mode.value, query: query.value.trim(), year: isIdMode.value ? '' : year.value.trim() });
    const { data } = await getApi<{ results: MediaItem[] }>(`/requests/search?${params}`, signal);
    if (signal.aborted) return;
    if (!Array.isArray(data?.results)) throw new Error('搜索结果不完整，请重试。');
    results.value = data.results;
    searched.value = true;
  } catch (error) {
    if (signal.aborted) return;
    searchLoginExpired.value = error instanceof ApiError && error.status === 401;
    searchError.value = searchLoginExpired.value ? '登录已失效。' : error instanceof Error ? error.message : '搜索失败，请检查网络后重试。';
  } finally {
    if (!signal.aborted) loading.value = false;
  }
}

function resetLibraryCheck(): void {
  libraryChecking.value = false;
  libraryCheckMessage.value = '';
  libraryCheckLoginExpired.value = false;
  libraryRevision.value = 0;
}

async function recheckLibrary(): Promise<void> {
  const item = selected.value;
  const signal = detailController?.signal;
  if (!item || !signal || signal.aborted || detailLoading.value || libraryChecking.value || submitting.value || !online.value) return;
  libraryChecking.value = true;
  libraryCheckMessage.value = '';
  libraryCheckLoginExpired.value = false;
  try {
    const query = new URLSearchParams({ media_source: item.media_source || 'themoviedb', title: item.title });
    if (item.year) query.set('year', String(item.year));
    const path = tab.value !== 'search' && item.id ? `/requests/${item.id}/library`
      : `/requests/tmdb/${item.media_type}/${encodeURIComponent(item.media_id || String(item.tmdb_id))}/library?${query}`;
    const { data } = await getApi<MediaItem>(path, signal);
    if (signal.aborted || !selected.value) return;
    if (data?.library_state === 'unknown') {
      libraryCheckMessage.value = data.library_check_error === 'disabled' ? '未启用 MoviePilot，无法检测媒体库。' : '暂时无法确认媒体库状态，请重试。';
    } else if (!data || !['in_library', 'not_in_library'].includes(data.library_state || '') ||
      !data.library_checked_at || !Number.isFinite(Date.parse(data.library_checked_at)) ||
      (item.media_type === 'tv' && (!data.library_episode_numbers || typeof data.library_episode_numbers !== 'object' || Array.isArray(data.library_episode_numbers)))) {
      throw new Error('媒体库响应不完整');
    }
    selected.value = { ...selected.value,
      library_state: data.library_state, library_check_error: data.library_check_error,
      library_checked_at: data.library_state === 'unknown' ? null : data.library_checked_at,
      library_checked_date: data.library_checked_date,
      library_episode_numbers: data.library_state === 'unknown' ? null : data.library_episode_numbers,
    };
    libraryRevision.value++;
  } catch (error) {
    if (signal.aborted || !selected.value) return;
    libraryCheckLoginExpired.value = error instanceof ApiError && error.status === 401;
    libraryCheckMessage.value = libraryCheckLoginExpired.value ? '登录已失效，请重新登录。' : '媒体库检测失败，请重试。';
    selected.value = { ...selected.value, library_state: 'unknown', library_check_error: null, library_checked_at: null,
      library_checked_date: undefined, library_episode_numbers: null };
    libraryRevision.value++;
  } finally {
    if (!signal.aborted) libraryChecking.value = false;
  }
}

function closeDetailDialog(fromHistory = false): void {
  resetLibraryCheck();
  detailController?.abort();
  if (detailDialog.value?.open) detailDialog.value.close?.();
  selected.value = null;
  detailLoading.value = false;
  if (!fromHistory && location.hash.startsWith('#media=')) {
    if (history.state?.apexDetail) history.back();
    else history.replaceState(history.state, '', location.pathname + location.search);
  }
  const trigger = detailTrigger;
  detailTrigger = null;
  void nextTick(() => trigger?.isConnected && trigger.focus({ preventScroll: true }));
}

function select(item: MediaItem, event?: Event, fromHistory = false): void {
  const key = detailKey(item);
  if (selected.value && detailLoading.value && detailKey(selected.value) === key) return;
  if (event?.currentTarget instanceof HTMLElement) detailTrigger = event.currentTarget;
  clearMessages();
  resetLibraryCheck();
  detailController?.abort();
  detailLoading.value = false;
  detailController = new AbortController();
  detailVersion.value += 1;
  detailError.value = '';
  detailNotice.value = '';
  detailLoginExpired.value = false;
  selected.value = { ...item };
  note.value = item.note || '';
  if (!fromHistory) {
    const source = encodeURIComponent(item.media_source || 'themoviedb');
    const id = encodeURIComponent(item.media_id || String(item.tmdb_id));
    const record = tab.value !== 'search' && item.id ? `:${item.id}` : '';
    history.pushState({ apexDetail: true }, '', `#media=${item.media_type}:${source}:${id}${record}`);
  }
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
  if (!item || !signal || signal.aborted || detailLoading.value || libraryChecking.value) return;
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
    if (signal.aborted || (local && selected.value !== item)) return;
    if (!data || !(data.title || data.media_id || data.tmdb_id)) throw new Error('作品详情不完整，请重试。');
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
    rememberDetailPreview(detailKey(item), selected.value);
  } catch (error) {
    if (!signal.aborted) loadDetailError.value = detailErrorMessage(error, '详情加载失败。');
  } finally {
    if (!signal.aborted) detailLoading.value = false;
  }
}

const limits = new Map<RequestTab, number>();
function changeTab(nextTab: RequestTab, fromHistory = false): void {
  if (tab.value === nextTab) return;
  clearMessages();
  closeDetailDialog(true);
  if (!fromHistory) {
    if (location.hash.startsWith('#media=')) history.replaceState({ apexNavigation: true }, '', location.pathname + location.search);
    const url = new URL(location.href);
    url.hash = '';
    url.searchParams.set('tab', nextTab);
    history.pushState({ apexNavigation: true }, '', url);
  }
  limits.set(tab.value, listLimit.value);
  tab.value = nextTab;
  listLimit.value = limits.get(nextTab) ?? PAGE_SIZE;
  // All tabs and search badges use the same response. Share in-flight reads.
  if (nextTab !== 'search' && !listsLoading.value && (listsError.value || Date.now() - listsUpdatedAt > 30_000)) {
    void loadLists();
  }
}

function repeatSearch(item: MediaItem): void {
  changeTab('search');
  mode.value = item.media_type;
  query.value = item.title;
  year.value = '';
  void search();
}

function seasonLabel(item: MediaItem): string {
  const values = item.season_numbers || [];
  return values.map((s: unknown) => `第 ${s} 季`).join('、');
}

async function submitRequest(seasons: number[] = []): Promise<void> {
  const item = selected.value;
  const signal = detailController?.signal;
  if (!item || !signal || submitting.value || libraryChecking.value || libraryCheckLoginExpired.value || signal.aborted || !online.value || !csrfToken.value) return;
  const existingId = pendingId.value;
  const isExisting = selectedState.value === 'pending';
  if (item.media_type === 'tv') {
    seasons = [...new Set(seasons)].filter(n => Number.isSafeInteger(n) && n >= 0 && !requestedSeasons.value.includes(n));
    if (!seasons.length || (isExisting && (!existingId || existingId < 1))) return;
  } else if (isExisting || selectedState.value === 'library') return;
  detailError.value = '';
  detailNotice.value = '';
  const key = recordKey(item);
  submittingKeys.value.add(key);
  const completed: number[] = [];
  try {
    if (isExisting && existingId) {
      for (const season of seasons.sort((a, b) => a - b)) {
        if (lifetime.signal.aborted) return;
        const { data } = await postApi<MediaItem>(`/requests/${existingId}/season/${season}`, {}, csrfToken.value);
        completed.push(season);
        if (!signal.aborted && data && selected.value) {
          selected.value = { ...selected.value, ...data, library_state: selected.value.library_state };
        }
      }
      if (!signal.aborted && selected.value) detailNotice.value = `已追加 ${completed.map(season => `第 ${season} 季`).join('、')}。`;
    } else {
      const response = await postApi<MediaItem>('/requests', {
        tmdb_id: item.tmdb_id, media_id: item.media_id || String(item.tmdb_id),
        media_source: item.media_source || 'themoviedb', media_type: item.media_type,
        seasons, note: note.value, detail: item,
      }, csrfToken.value);
      if (!signal.aborted && selected.value) {
        selected.value = { ...selected.value, ...response.data, library_state: selected.value.library_state };
        detailNotice.value = '求片已提交。';
      }
    }
    if (!lifetime.signal.aborted) await loadLists();
  } catch (error) {
    if (signal.aborted) {
      if (completed.length && !lifetime.signal.aborted) await loadLists();
      return;
    }
    const reason = error instanceof Error ? error.message : '提交失败，请稍后重试。';
    if (error instanceof ApiError && error.status === 401) {
      detailLoginExpired.value = true;
      detailError.value = completed.length
        ? `已成功追加 ${completed.map(season => `第 ${season} 季`).join('、')}；登录失效，剩余季数未提交。`
        : '登录已失效，请重新登录。';
    } else {
      detailError.value = completed.length
        ? `已成功追加 ${completed.map(season => `第 ${season} 季`).join('、')}；后续提交失败：${reason}`
        : reason;
    }
    if (completed.length && !lifetime.signal.aborted) await loadLists();
  } finally {
    submittingKeys.value.delete(key);
  }
}

function updateOnlineState(): void {
  online.value = navigator.onLine;
}

function handlePopState(): void {
  if (selected.value) closeDetailDialog(true);
  if (location.pathname !== '/requests') return;
  changeTab(urlTab(), true);
  const match = /^#media=(movie|tv):([^:]+):([^:]+)(?::(-?\d+))?$/.exec(location.hash);
  if (!match) return;
  const [, type, source, id, record] = match;
  let mediaId: string, mediaSource: string;
  try { mediaId = decodeURIComponent(id); mediaSource = decodeURIComponent(source); } catch { return; }
  const item = (tab.value === 'search' ? results.value : activeList.value).find(entry =>
    entry.media_type === type && (entry.media_source || 'themoviedb') === mediaSource &&
    String(entry.media_id || entry.tmdb_id) === mediaId && (!record || entry.id === Number(record)));
  select(item ?? { media_type: type as MediaType, media_id: mediaId, media_source: mediaSource,
    tmdb_id: Number(mediaId) || 0, id: record ? Number(record) : undefined, title: mediaId }, undefined, true);
}

watch(tab, cancelSearch, { flush: 'sync' });
watch(() => props.active, active => {
  if (!active) {
    cancelSearch();
    if (selected.value) closeDetailDialog(true);
    return;
  }
  if (!listsLoading.value && online.value && Date.now() - listsUpdatedAt > 30_000) void loadLists();
});

function handleDialogCancel(event: Event): void {
  event.preventDefault();
  closeDetailDialog();
}

function handleDialogBackdropClick(): void {
  closeDetailDialog();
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
  window.addEventListener('online', updateOnlineState);
  window.addEventListener('offline', updateOnlineState);
  window.addEventListener('popstate', handlePopState);
  if (location.hash.startsWith('#media=')) handlePopState();
  else if (props.bootstrap.selected) select(props.bootstrap.selected);
  if (!listsLoading.value && !listsRequestSucceeded.value) void loadLists();
  if (props.tokenPending) {
    watch(() => props.tokenPending, () => void loadFallbackToken(), { once: true });
  } else {
    await loadFallbackToken();
  }
});

async function loadFallbackToken(): Promise<void> {
  const { signal } = lifetime;
  if (signal.aborted || csrfToken.value) return;
  try {
    const csrf = await getApi<{ csrf_token: string }>('/auth/csrf', signal);
    if (signal.aborted || csrfToken.value) return;
    if (!csrf.data?.csrf_token) throw new Error('无法建立安全会话，请刷新页面重试。');
    fallbackToken.value = csrf.data.csrf_token;
  } catch (error) {
    if (signal.aborted || csrfToken.value) return;
    handleError(error, '无法建立安全会话，请刷新页面重试。');
  }
}

onBeforeUnmount(() => {
  lifetime.abort();
  listsController?.abort();
  searchController?.abort();
  window.removeEventListener('online', updateOnlineState);
  window.removeEventListener('offline', updateOnlineState);
  window.removeEventListener('popstate', handlePopState);
  closeDetailDialog(true);
});
</script>

<template>
    <section ref="scroller" class="vue-request-app" aria-label="求片中心">
      <div class="request-toolbar">
        <header v-if="standalone" class="portal-header bar">
          <button class="back-button" type="button" aria-label="返回上一页" title="返回上一页" @click="emit('back')"><ArrowLeft :size="20" /></button>
          <h1 class="portal-brand"><img :src="'/static/brand-logo.png'" alt=""><span>求片中心</span></h1>
          <div class="actions"><button class="link" type="button" :disabled="listsLoading || !online" @click="loadLists"><LoaderCircle v-if="listsLoading" class="spin" :size="15" /><RefreshCw v-else :size="15" />{{ listsLoading ? '刷新中' : '刷新' }}</button><button class="link" type="button" :disabled="logoutBusy || !online || !csrfToken" @click="logout"><LogOut :size="15" />退出登录</button></div>
        </header>
        <nav class="tabs vue-request-tabs" aria-label="求片分类">
          <button type="button" :class="['tab', { on: tab === 'search' }]" :aria-pressed="tab === 'search'" @click="changeTab('search')"><Search :size="15" />求片</button>
          <button type="button" :class="['tab', { on: tab === 'pending' }]" :aria-pressed="tab === 'pending'" @click="changeTab('pending')">已求片 <span>{{ pendingCount }}</span></button>
          <button type="button" :class="['tab', { on: tab === 'library' }]" :aria-pressed="tab === 'library'" @click="changeTab('library')">已入库 <span>{{ libraryCount }}</span></button>
        </nav>
      </div>

      <div v-if="errorMessage" class="msg error vue-feedback" role="alert"><AlertCircle :size="18" aria-hidden="true" /><span>{{ errorMessage }}</span><a v-if="loginExpired" href="/login" class="button-link">重新登录</a></div>
      <div v-if="searchError" class="msg error vue-feedback" role="alert"><AlertCircle :size="18" aria-hidden="true" /><span>{{ searchError }}</span><a v-if="searchLoginExpired" href="/login" class="button-link">重新登录</a><button v-else class="secondary sm" type="button" :disabled="!online" @click="search">重试</button></div>
      <div v-if="listsError" class="msg error vue-feedback" role="alert">
        <AlertCircle :size="18" aria-hidden="true" /><span>{{ listsError }}</span>
        <a v-if="listsLoginExpired" href="/login" class="button-link">重新登录</a>
        <button v-else class="secondary sm" type="button" :disabled="!online" @click="loadLists">重试</button>
      </div>
      <div v-if="successMessage" class="msg notice vue-feedback" role="status"><CheckCircle2 :size="18" aria-hidden="true" /><span>{{ successMessage }}</span></div>
      <p v-if="!online" class="msg notice vue-feedback" role="status"><WifiOff :size="18" aria-hidden="true" /><span>当前离线，仅显示已加载数据；写入操作已禁用。</span></p>

      <template v-if="tab === 'search'">
        <section class="card vue-request-search">
          <div class="vue-section-heading">
            <h2>搜索电影或电视剧</h2>
            <button class="secondary sm" type="button" aria-controls="request-filters" :aria-expanded="showSearchFilters" @click="showSearchFilters = !showSearchFilters">
              {{ showSearchFilters ? '收起筛选' : mode !== 'multi' || year ? '已筛选' : '筛选' }}
            </button>
          </div>
          <form class="search-form" @submit.prevent="search">
            <input v-model="query" type="search" required autocomplete="off" :aria-label="isIdMode ? 'TMDB ID' : '名称'" :placeholder="isIdMode ? '输入 TMDB ID' : '输入名称'">
            <button class="primary" type="submit" :disabled="loading"><LoaderCircle v-if="loading" class="spin" :size="17" /><Search v-else :size="17" />{{ loading ? '搜索中' : '搜索' }}</button>
            <div v-show="showSearchFilters" id="request-filters" class="request-filters">
              <label><span>搜索模式</span><select v-model="mode"><option value="multi">全部类型</option><option value="movie">电影</option><option value="tv">电视剧</option><option value="movie_id">电影 TMDB ID</option><option value="tv_id">剧集 TMDB ID</option></select></label>
              <label v-if="!isIdMode"><span>年份（可选）</span><input v-model="year" type="text" inputmode="numeric" maxlength="4" placeholder="例如 2024"></label>
            </div>
          </form>
        </section>

        <UiLoading v-if="loading && !results.length" class="card" label="正在搜索…" />
        <section v-else-if="searched && !results.length && !searchError" class="card vue-state"><Film :size="24" /><strong>没有找到匹配作品</strong><span class="hint">请尝试更短的名称、其他年份或 TMDB ID。</span></section>
        <section v-else-if="results.length" class="card vue-request-results">
          <div class="vue-section-heading"><h2>搜索结果</h2><span class="muted small">{{ results.length }} 个结果</span></div>
          <div class="media-shelf">
            <article v-for="item in visibleResults" :key="recordKey(item)" class="media-tile" role="button" tabindex="0" @click="select(item, $event)" @keydown.enter.self.prevent="select(item, $event)" @keydown.space.self.prevent="select(item, $event)">
              <div class="tile-art">
                <MediaImage :src="item.poster_local_url" :fallback="item.poster_url" alt="" loading="lazy" class="tile-poster" />
                <span v-if="requestLabel(itemRequestState(item))" :class="['tile-status', statusClass(itemRequestState(item))]">{{ requestLabel(itemRequestState(item)) }}</span>
              </div>
              <div class="tile-copy">
                <h3 :title="item.title">{{ item.title || '未命名媒体' }}</h3>
                <p class="tile-meta">{{ mediaLabel(item) }} · {{ item.year || '年份未知' }}<strong v-if="item.rating">★ {{ Number(item.rating).toFixed(1) }}</strong></p>
                <p v-if="item.library_state" class="tile-library-state" :data-state="item.library_state">媒体库：{{ libraryLabel(item) }}</p>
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
          <UiLoading v-if="!listsRequestSucceeded && !listsError" compact label="正在加载列表…" />
          <div v-else-if="listsRequestSucceeded && !activeList.length && !listsError" class="vue-state compact"><Film :size="24" /><span>{{ listEmpty }}</span></div>
          <div v-else-if="activeList.length" class="media-shelf">
            <article v-for="item in visibleList" :key="item.id || recordKey(item)" class="media-tile" role="button" tabindex="0" @click="select(item, $event)" @keydown.enter.self.prevent="select(item, $event)" @keydown.space.self.prevent="select(item, $event)">
              <div class="tile-art">
                <MediaImage :src="item.poster_local_url" :fallback="item.poster_url" alt="" loading="lazy" class="tile-poster" />
                <span :class="['tile-status', statusClass(listState(item))]">{{ requestLabel(listState(item)) || '已提交' }}</span>
              </div>
              <div class="tile-copy">
                <h3 :title="item.title">{{ item.title || '未命名媒体' }}</h3>
                <p class="tile-meta">{{ mediaLabel(item) }} · {{ item.year || '年份未知' }}<span v-if="item.media_type === 'tv' && seasonLabel(item)" :title="seasonLabel(item)"> · {{ seasonLabel(item) }}</span></p>
                <p v-if="item.status === 'pending' && subscriptionLabel(item)" class="tile-library-state">MP 订阅：{{ subscriptionLabel(item) }}</p>
                <p v-if="item.library_state && item.library_state !== 'unknown'" class="tile-library-state" :data-state="item.library_state">{{ libraryLabel(item, true) }}</p>
                <p class="tile-description" :title="item.note || ''">{{ item.note || '无备注' }}</p>
                <p v-if="tab === 'rejected' && item.rejection_reason" class="hint">{{ item.rejection_reason }}</p>
                <a v-if="tab === 'rejected'" class="button-link" :href="`/requests?tab=search&mode=${item.media_type}&query=${encodeURIComponent(item.title)}`" @click.stop.prevent="repeatSearch(item)">重新搜索</a>
              </div>
            </article>
          </div>
          <button v-if="listLimit < activeList.length" type="button" class="secondary request-more" @click="listLimit += PAGE_SIZE">
            加载更多（{{ listLimit }} / {{ activeList.length }}）
          </button>
        </section>
      </template>

      <dialog v-if="selected" ref="detailDialog" class="portal-media-dialog" :aria-label="selected.title" @cancel="handleDialogCancel" @click.self="handleDialogBackdropClick">
        <MediaDetailView
          :key="detailVersion"
          v-model:note="note"
          :media-item="displayDetail ?? selected"
          :request-id="pendingId ?? selected.id"
          :requested-seasons="requestedSeasons"
          :request-state="selectedState"
          :request-label="requestLabel(selectedState) || (listsError ? '状态未知' : listsLoading ? '查询中…' : '未求片')"
          :library-label="libraryLabel(selected, tab !== 'search' && !selected.library_checked_at)"
          :library-checking="libraryChecking"
          :library-revision="libraryRevision"
          :library-message="libraryCheckMessage"
          :online="online"
          :library-expired="libraryCheckLoginExpired"
          @recheck="recheckLibrary"
          :subscription-label="selectedSubscription"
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
</template>

<style scoped>
.request-more {
  display: block;
  margin: 1rem auto 0;
}
</style>
