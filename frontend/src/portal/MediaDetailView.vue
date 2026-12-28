<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  Calendar,
  ChevronDown,
  ChevronUp,
  Heart,
  LoaderCircle,
  Star,
  X,
} from 'lucide-vue-next';

import { ApiError, getApi } from '../shared/api';
import MediaImage from './MediaImage.vue';
import type { Episode, MediaItem } from './requestTypes';

const props = defineProps<{
  mediaItem: MediaItem;
  requestId?: number;
  requestedSeasons?: number[];
  requestState: string;
  requestLabel: string;
  libraryLabel: string;
  libraryChecking: boolean;
  libraryRevision: number;
  libraryMessage: string;
  libraryExpired: boolean;
  online: boolean;
  subscriptionLabel: string;
  loading: boolean;
  loadError: string;
  submitting: boolean;
  disabled: boolean;
  error: string;
  notice: string;
  loginExpired: boolean;
}>();
const note = defineModel<string>('note');
const emit = defineEmits<{
  close: [];
  retry: [];
  recheck: [];
  subscribe: [seasons: number[]];
}>();

const expandedSeasons = ref(new Set<number>());
const seasonRequests = ref(new Map<number, AbortController>());
const seasonErrors = ref<Record<number, string>>({});
const loadedEpisodes = ref<Record<number, Episode[]>>({});
const selectedSeasons = ref(new Set<number>());
const selectableSeasons = computed(() => seasonsList.value.filter(s => {
  const state = availability.value[s.number];
  return !subscribedSeasons.value.has(s.number) && !state.complete && !state.upcomingOnly && !state.caughtUp
    && (!inLibrary.value || state.missing > 0);
}).map(s => s.number));
const seasonsToSubmit = computed(() => props.mediaItem.media_type === 'tv'
  ? selectableSeasons.value.filter(n => selectedSeasons.value.has(n)) : []);
const selectedSeasonCount = computed(() => seasonsToSubmit.value.length);
const allSeasonsSelected = computed(() => selectedSeasonCount.value > 0 && selectedSeasonCount.value === selectableSeasons.value.length);

function toggleSelectedSeason(season: number): void {
  if (!canSelect.value || props.submitting || !selectableSeasons.value.includes(season)) return;
  const next = new Set(selectedSeasons.value);
  if (next.has(season)) next.delete(season);
  else next.add(season);
  selectedSeasons.value = next;
}

function toggleAllSeasons(): void {
  selectedSeasons.value = new Set(allSeasonsSelected.value ? [] : selectableSeasons.value);
}

function submitSelectedSeasons(): void {
  if (!canSubmit.value || props.disabled || props.submitting) return;
  emit('subscribe', [...seasonsToSubmit.value].sort((a, b) => a - b));
}

const seasonUpdatedAt = ref<Record<number, number>>({});
const seasonLoginExpired = ref(new Set<number>());
const seasonFreshMs = 30_000;
const liveSeasonStates = ref(new Set<number>());
const checkedAt = computed(() => {
  const value = props.mediaItem.library_checked_at;
  return value && Number.isFinite(Date.parse(value)) ? new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium', timeStyle: 'medium',
  }).format(new Date(value)) : '';
});
const libraryFeedback = computed(() => props.libraryMessage || (
  props.mediaItem.library_check_error === 'disabled' ? '未启用 MoviePilot，无法检测媒体库。' :
    props.mediaItem.library_check_error === 'unavailable' ? '暂时无法确认媒体库状态，请重试。' : ''
));

watch(() => props.libraryChecking, checking => {
  if (!checking) return;
  for (const controller of seasonRequests.value.values()) controller.abort();
  seasonRequests.value.clear();
});

watch(() => props.libraryRevision, () => {
  seasonUpdatedAt.value = {};
  seasonErrors.value = {};
  seasonLoginExpired.value.clear();
  liveSeasonStates.value.clear();
});

// Snapshot fields are preserved verbatim when available so the detail page
// reflects the data captured at request time (including language and studios).
const snapshot = computed(() => props.mediaItem.detail_snapshot || props.mediaItem);
const originalLanguage = computed(() => String((snapshot.value as any).original_language || (snapshot.value as any).originalLanguage || '—'));
const originCountries = computed(() => {
  const value = (snapshot.value as any).origin_country || (snapshot.value as any).origin_countries || (snapshot.value as any).production_countries;
  if (Array.isArray(value)) return value.map((v: any) => typeof v === 'string' ? v : (v?.name || v?.iso_3166_1)).filter(Boolean).join('、') || '—';
  return value ? String(value) : '—';
});
const productionCompanies = computed(() => {
  const value = (snapshot.value as any).production_companies || (snapshot.value as any).networks;
  if (Array.isArray(value)) return value.map((v: any) => typeof v === 'string' ? v : v?.name).filter(Boolean);
  return value ? [String(value)] : [];
});

const mediaTypeLabel = computed(() => props.mediaItem.media_type === 'movie' ? '电影' : '电视剧');

const ratingValue = computed(() => {
  const rating = props.mediaItem.rating;
  return rating ? (rating * 5 / 10).toFixed(1) : null;
});

const ratingStars = computed(() => {
  const rating = props.mediaItem.rating;
  if (!rating) return 0;
  return Math.round((rating / 10) * 5);
});

const formatRuntime = computed(() => {
  const minutes = props.mediaItem.runtime_minutes;
  if (!minutes) return null;
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return hours > 0 ? `${hours} 小时 ${mins} 分钟` : `${mins} 分钟`;
});

const cachedEpisodes = computed(() => {
  const info = props.mediaItem.episodes_info;
  if (!Array.isArray(info)) return info || {};
  const groups: Record<number, Episode[]> = {};
  for (const episode of info) {
    const season = Number(episode?.season_number ?? episode?.season ?? 1);
    (groups[season] ??= []).push(episode);
  }
  return groups;
});

const seasonsList = computed(() => {
  const info = props.mediaItem.season_info;
  if (Array.isArray(info) && info.length) {
    const seen = new Set<number>();
    return info.map(s => ({
      number: /^\d+$/.test(String(s.season_number)) ? Number(s.season_number) : NaN,
      name: s.name || `第 ${s.season_number} 季`,
      episodeCount: s.episode_count || 0,
      overview: s.overview,
      airDate: s.air_date,
    })).filter(s => {
      if (!Number.isSafeInteger(s.number) || seen.has(s.number)) return false;
      seen.add(s.number);
      return true;
    }).sort((a, b) => a.number - b.number);
  }
  // Legacy snapshots sometimes have only a count or an episode mapping.
  const numbers = new Set(Object.keys(cachedEpisodes.value).map(Number));
  const count = Math.min(Number(props.mediaItem.seasons) || 0, 500);
  for (let n = 1; n <= count; n++) numbers.add(n);
  return [...numbers].filter(n => Number.isInteger(n) && n >= 0).sort((a, b) => a - b).map(number => ({
    number, name: `第 ${number} 季`, episodeCount: 0,
    overview: undefined, airDate: undefined,
  }));
});

const inLibrary = computed(() => props.requestState === 'library');
const isSubscribed = computed(() => props.requestState === 'pending' || (!inLibrary.value && props.mediaItem.moviepilot_subscribe_state === 'R'));
const canAppendSeasons = computed(() => props.mediaItem.media_type === 'tv' && props.requestState === 'pending' && (props.requestId ?? 0) > 0);
const subscribedSeasons = computed(() => new Set((props.requestedSeasons || []).map(Number)));
const isTv = computed(() => props.mediaItem.media_type === 'tv');
const canSelect = computed(() => (isTv.value || !inLibrary.value) && (!isSubscribed.value || canAppendSeasons.value));
const canSubmit = computed(() => !props.libraryChecking && canSelect.value && (!isTv.value || (!props.loading && selectedSeasonCount.value > 0
  && !seasonsToSubmit.value.some(n => seasonRequests.value.has(n)))));
const submitLabel = computed(() => {
  if (props.submitting) return '提交中…';
  if (!isTv.value) return inLibrary.value ? props.requestLabel : isSubscribed.value ? '已求片' : '订阅';
  if (props.loading) return '正在加载季集…';
  if (selectedSeasonCount.value) return `${canAppendSeasons.value ? '追加' : '订阅'} ${selectedSeasonCount.value} 季`;
  if (isSubscribed.value && (!canAppendSeasons.value || !selectableSeasons.value.length)) return '已求片';
  if (!seasonsList.value.length) return '暂无可选季';
  if (seasonsList.value.every(s => availability.value[s.number].complete)) return '已全部入库';
  return selectableSeasons.value.length ? '请选择季' : '暂无可选季';
});

function toggleSeason(season: number): void {
  if (expandedSeasons.value.delete(season)) {
    seasonRequests.value.get(season)?.abort();
    seasonRequests.value.delete(season);
    return;
  }
  expandedSeasons.value.add(season);
  const refreshedAt = seasonUpdatedAt.value[season];
  if (!refreshedAt || Date.now() - refreshedAt >= seasonFreshMs) void loadSeason(season);
}

function episodeNumber(row: Episode, season: number): number | undefined {
  const raw = row?.episode_number ?? row?.episode ?? row?.number;
  const group = row?.season_number ?? row?.season ?? season;
  return /^\d+$/.test(String(group)) && Number(group) === season && /^\d+$/.test(String(raw))
    && Number.isSafeInteger(Number(raw)) && Number(raw) > 0 ? Number(raw) : undefined;
}

function airDay(value?: string): string | undefined {
  const day = value?.slice(0, 10);
  if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return;
  const date = new Date(day);
  return Number.isFinite(date.getTime()) && date.toISOString().startsWith(day) ? day : undefined;
}

function seasonAvailability(season: (typeof seasonsList.value)[number]) {
  const n = season.number;
  const today = props.mediaItem.library_checked_date || new Date().toLocaleDateString('sv-SE');
  const cache = cachedEpisodes.value[n];
  const refreshed = liveSeasonStates.value.has(n);
  const rows = loadedEpisodes.value[n] ?? (Array.isArray(cache) ? cache : []);
  const index = props.mediaItem.library_episode_numbers;
  const indexed = index == null ? undefined : index[String(n)] ?? [];
  const present = !refreshed && Array.isArray(indexed) ? new Set(indexed.filter(v => Number.isSafeInteger(v) && v > 0)) : undefined;
  const byNumber = new Map<number, Episode>();
  const episodes = rows.map((row): Episode => {
    const number = episodeNumber(row, n);
    const day = airDay(row.air_date);
    let state: Episode['library_state'] = 'unknown';
    if (number !== undefined) {
      if (refreshed) state = row.library_state ?? 'unknown';
      else if (present?.has(number)) state = 'in_library';
      else if (day && day > today) state = 'not_aired';
      else if (present) state = 'not_in_library';
    }
    const episode = { ...row, library_state: state };
    if (number !== undefined) byNumber.set(number, episode);
    return episode;
  });
  const catalog = [...byNumber.values()];
  const total = Number(season.episodeCount);
  const reliable = total > 0 && catalog.length === total && rows.length === total;
  const stored = catalog.filter(e => e.library_state === 'in_library').length;
  const count = present?.size ?? stored;
  const missing = catalog.filter(e => {
    const day = airDay(e.air_date);
    return e.library_state === 'not_in_library' && day && day <= today;
  }).length;
  const upcoming = catalog.filter(e => e.library_state === 'not_aired').length;
  const future = (airDay(season.airDate) ?? '') > today && !count && !missing;
  const complete = reliable ? stored === total : !rows.length && n > 0 && !props.mediaItem.episode_group
    && total > 0 && present?.size === total && [...present].every(v => v <= total);
  const upcomingOnly = future || (reliable && upcoming === total);
  const caughtUp = reliable && upcoming > 0 && stored > 0 && stored + upcoming === total;
  const known = present != null || catalog.some(e => e.library_state === 'in_library' || e.library_state === 'not_in_library');
  const label = complete ? `已全部入库 ${total}/${total}` : upcomingOnly ? '尚未播出'
    : caughtUp ? `已播集已齐 · ${upcoming} 集未播` : !known ? '媒体库状态未知'
    : [count ? `已入库 ${count} 集` : '未入库', missing ? `缺 ${missing} 集` : '', upcoming ? `${upcoming} 集未播` : ''].filter(Boolean).join(' · ');
  const tone = complete ? 'complete' : upcomingOnly || caughtUp ? 'upcoming' : !known ? 'unknown' : count ? 'partial' : 'empty';
  return { episodes, label, tone, complete, upcomingOnly, caughtUp, missing };
}

const availability = computed(() => Object.fromEntries(seasonsList.value.map(s => [s.number, seasonAvailability(s)])));
watch(selectableSeasons, allowed => {
  for (const season of selectedSeasons.value) if (!allowed.includes(season)) selectedSeasons.value.delete(season);
});

async function loadSeason(season: number): Promise<void> {
  if (props.libraryChecking || seasonRequests.value.has(season)) return;
  delete seasonErrors.value[season];
  delete seasonUpdatedAt.value[season];
  seasonLoginExpired.value.delete(season);
  const tmdbId = Number(props.mediaItem.tmdb_id || props.mediaItem.media_id);
  if (!props.requestId && !(tmdbId > 0)) {
    seasonErrors.value[season] = '缺少作品编号，无法读取剧集。';
    return;
  }
  const path = props.requestId ? `/requests/${props.requestId}` : `/requests/tmdb/tv/${tmdbId}`;
  const query = new URLSearchParams();
  if (!props.requestId) {
    query.set('media_source', props.mediaItem.media_source || 'themoviedb');
    query.set('media_id', props.mediaItem.media_id || String(tmdbId));
    query.set('title', props.mediaItem.title || '');
    if (props.mediaItem.episode_group) query.set('episode_group', props.mediaItem.episode_group);
    if (props.mediaItem.year) query.set('year', String(props.mediaItem.year));
  }
  const suffix = query.size ? `?${query.toString()}` : '';
  const controller = new AbortController();
  seasonRequests.value.set(season, controller);
  try {
    const { data } = await getApi<Episode[]>(`${path}/season/${season}${suffix}`, controller.signal);
    if (controller.signal.aborted) return;
    if (!Array.isArray(data)) throw new Error();
    const numbers = new Set<number>();
    for (const row of data) {
      const n = row && typeof row === 'object' ? episodeNumber(row, season) : undefined;
      if (n === undefined || numbers.has(n) || (row.air_date != null && typeof row.air_date !== 'string')) throw new Error();
      numbers.add(n);
    }
    const previous = loadedEpisodes.value[season] ?? cachedEpisodes.value[season] ?? [];
    const knownCount = seasonsList.value.find(s => s.number === season)?.episodeCount ?? 0;
    const indexedCount = props.mediaItem.library_episode_numbers?.[String(season)]?.length ?? 0;
    if ((!data.length && (previous.length || knownCount > 0 || indexedCount > 0)) || previous.some(row => {
      const n = episodeNumber(row, season);
      return n !== undefined && !numbers.has(n);
    })) throw new Error();
    if (data.length) {
      loadedEpisodes.value[season] = data;
      liveSeasonStates.value.add(season);
    }
    seasonUpdatedAt.value[season] = Date.now();
  } catch (error) {
    if (controller.signal.aborted) return;
    const loginExpired = error instanceof ApiError && error.status === 401;
    if (loginExpired) seasonLoginExpired.value.add(season);
    seasonErrors.value[season] = loginExpired ? '登录已失效，请重新登录。' : '剧集加载失败，请重试。';
  } finally {
    if (seasonRequests.value.get(season) === controller) seasonRequests.value.delete(season);
  }
}

onBeforeUnmount(() => {
  for (const controller of seasonRequests.value.values()) controller.abort();
});

function episodeStatusText(episode: Episode): string {
  if (episode.library_state === 'in_library') return '已入库';
  if (episode.library_state === 'not_in_library') return airDay(episode.air_date) ? '已播缺失' : '未入库';
  if (episode.library_state === 'not_aired') return '未播出';
  return '未知';
}

</script>

<template>
  <div class="mp-detail-modal">
    <!-- Backdrop Background -->
    <div v-if="mediaItem.backdrop_url" class="mp-detail-backdrop">
      <MediaImage :src="mediaItem.backdrop_url" decorative fetchpriority="low" class="mp-detail-backdrop-image" />
      <div class="mp-detail-backdrop-overlay"></div>
    </div>

    <div class="mp-detail-container">
      <!-- Header -->
      <header class="mp-detail-header">
        <span class="mp-sheet-grip" aria-hidden="true"></span>
        <button class="mp-icon-btn" type="button" autofocus @click="emit('close')" aria-label="关闭">
          <X :size="20" />
        </button>
      </header>

      <!-- Hero Section -->
      <section class="mp-detail-hero">
        <!-- Poster -->
        <div class="mp-detail-poster-wrap">
          <MediaImage :src="mediaItem.poster_local_url" :fallback="mediaItem.poster_url" :alt="mediaItem.title"
            fetchpriority="high" class="mp-detail-poster" />
          <span class="mp-detail-type-badge">{{ mediaTypeLabel }}</span>
        </div>

        <!-- Title and Info -->
        <div class="mp-detail-title-section">
          <div class="mp-detail-title-row">
            <h1 class="mp-detail-title">
              {{ mediaItem.title }}
            </h1>
          </div>

          <p v-if="mediaItem.original_title && mediaItem.original_title !== mediaItem.title" class="mp-detail-original">
            {{ mediaItem.original_title }}
          </p>

          <div class="mp-detail-meta">
            <span v-if="mediaItem.year">{{ mediaItem.year }}</span>
            <span v-if="formatRuntime" class="mp-detail-meta-sep">·</span>
            <span v-if="formatRuntime">{{ formatRuntime }}</span>
            <span v-if="mediaItem.genres && mediaItem.genres.length" class="mp-detail-meta-sep">·</span>
            <span v-if="mediaItem.genres && mediaItem.genres.length">{{ mediaItem.genres.slice(0, 3).join('、') }}</span>
          </div>

          <div v-if="loading" role="status" class="mp-feedback"><LoaderCircle class="spin" :size="16" />正在加载详情…</div>
          <div v-else-if="loadError" role="alert" class="mp-feedback mp-warning">
            {{ loadError }}
            <button v-if="!loginExpired" type="button" class="secondary sm" @click="emit('retry')">重试</button>
          </div>
        </div>

        <!-- Info Panel -->
        <aside class="mp-detail-info-panel">
          <div v-if="ratingValue" class="mp-info-rating">
            <div class="mp-rating-stars">
              <Star v-for="i in 5" :key="i" :size="16" :fill="i <= ratingStars ? '#facc15' : 'none'" :stroke="i <= ratingStars ? '#facc15' : '#6b7280'" />
            </div>
            <span class="mp-rating-text">{{ ratingValue }}</span>
          </div>

          <div class="mp-info-row">
            <span class="mp-info-label">ID</span>
            <span class="mp-info-value">{{ mediaItem.tmdb_id }}</span>
          </div>

          <div class="mp-info-row">
            <span class="mp-info-label">Apex 求片</span>
            <span class="mp-info-value">{{ requestLabel }}</span>
          </div>
          <div v-if="subscriptionLabel" class="mp-info-row">
            <span class="mp-info-label">MP 订阅</span>
            <span class="mp-info-value">{{ subscriptionLabel }}</span>
          </div>
          <div class="mp-info-row mp-library-summary">
            <span class="mp-info-label">MoviePilot 媒体库</span>
            <span class="mp-info-value" role="status">{{ libraryChecking ? '正在检测…' : libraryLabel }}</span>
          </div>
          <div class="mp-library-check">
            <time v-if="checkedAt" :datetime="mediaItem.library_checked_at ?? undefined">检测时间：{{ checkedAt }}</time>
            <span v-else class="mp-info-label">暂无已确认的检测时间</span>
            <p v-if="libraryFeedback && !libraryChecking" class="mp-warning" role="alert">{{ libraryFeedback }}</p>
            <a v-if="libraryExpired" href="/login" class="button-link">重新登录</a>
            <button v-else type="button" class="secondary sm" :disabled="loading || libraryChecking || !online || submitting" @click="emit('recheck')">重新检测</button>
            <span v-if="!online" class="mp-info-label">离线时无法检测</span>
          </div>

          <div v-if="mediaItem.release_date" class="mp-info-row">
            <span class="mp-info-label">上映日期</span>
            <span class="mp-info-value">
              <Calendar :size="14" style="display: inline; vertical-align: text-bottom;" />
              {{ mediaItem.release_date }}
            </span>
          </div>

          <div v-if="mediaItem.media_type === 'tv' && originalLanguage !== '—'" class="mp-info-row">
            <span class="mp-info-label">原始语言</span>
            <span class="mp-info-value">{{ originalLanguage }}</span>
          </div>

          <div v-if="mediaItem.media_type === 'tv' && originCountries !== '—'" class="mp-info-row">
            <span class="mp-info-label">出品国家</span>
            <span class="mp-info-value">{{ originCountries }}</span>
          </div>

          <div v-if="mediaItem.media_type === 'tv' && productionCompanies.length" class="mp-info-row">
            <span class="mp-info-label">制作公司</span>
            <span class="mp-info-value">
              <span v-for="company in productionCompanies" :key="company">{{ company }}<br></span>
            </span>
          </div>
        </aside>
      </section>

      <!-- Content Section -->
      <div class="mp-detail-content">
        <!-- Overview -->
        <section class="mp-detail-section">
          <h2 v-if="mediaItem.tagline" class="mp-section-title">{{ mediaItem.tagline }}</h2>
          <h3 class="mp-section-heading">简介</h3>
          <p class="mp-detail-overview">
            {{ mediaItem.overview || '暂无简介' }}
          </p>
        </section>

        <!-- Producer -->
        <section v-if="mediaItem.producers && mediaItem.producers.length" class="mp-detail-section">
          <h3 class="mp-section-heading">制片人</h3>
          <div class="mp-producer-list">
            <span v-for="producer in mediaItem.producers.slice(0, 2)" :key="producer.id || producer.name">
              {{ producer.name }}
            </span>
          </div>
        </section>

        <!-- External Links -->
        <div class="mp-external-links">
          <a v-if="mediaItem.tmdb_id" :href="`https://www.themoviedb.org/${mediaItem.media_type}/${mediaItem.tmdb_id}`" target="_blank" class="mp-external-link">
            <span class="mp-link-icon">🔗</span>
            TheMovieDb
          </a>
          <a v-if="mediaItem.imdb_id" :href="`https://www.imdb.com/title/${mediaItem.imdb_id}`" target="_blank" class="mp-external-link">
            <span class="mp-link-icon">🔗</span>
            IMDb
          </a>
          <a v-if="mediaItem.tvdb_id" :href="`https://thetvdb.com/dereferrer/series/${mediaItem.tvdb_id}`" target="_blank" class="mp-external-link">
            <span class="mp-link-icon">🔗</span>
            TheTvDb
          </a>
        </div>

        <!-- Seasons (TV only) -->
        <section v-if="mediaItem.media_type === 'tv' && seasonsList.length" class="mp-detail-section mp-seasons-section">
          <div class="mp-season-toolbar">
            <div><h3 class="mp-section-heading">季集选择</h3><span v-if="canSelect && selectableSeasons.length" class="mp-season-selection">已选 {{ selectedSeasonCount }} / {{ selectableSeasons.length }} 季</span></div>
            <button v-if="canSelect && selectableSeasons.length" type="button" class="secondary sm" :disabled="submitting" @click="toggleAllSeasons">{{ allSeasonsSelected ? '取消全选' : '全选可选季' }}</button>
          </div>
          <p v-if="inLibrary && !loading" class="mp-season-selection">已有入库记录，展开季可核对已播缺集并补求。</p>
          <div class="mp-seasons-list">
            <article v-for="season in seasonsList" :key="season.number" class="mp-season-card">
              <div class="mp-season-header">
                <label class="mp-season-check" :aria-label="`${season.name}选择`">
                  <input type="checkbox" :checked="selectedSeasons.has(season.number)" :disabled="!canSelect || submitting || !selectableSeasons.includes(season.number)" @change="toggleSelectedSeason(season.number)">
                  <span aria-hidden="true"></span>
                </label>
                <div class="mp-season-poster">
                  <span class="mp-season-poster-text">S{{ season.number }}</span>
                </div>
                <div class="mp-season-info">
                  <h4 class="mp-season-title">{{ season.name }}</h4>
                  <p class="mp-season-episodes">{{ season.episodeCount || availability[season.number].episodes.length || '—' }} 集
                    <span v-if="subscribedSeasons.has(season.number)" class="mp-season-selection"> · 已求片</span>
                  </p>
                </div>
                <span class="mp-season-status" :data-state="availability[season.number].tone">{{ availability[season.number].label }}</span>
                <button class="mp-season-toggle" type="button" :aria-expanded="expandedSeasons.has(season.number)" :aria-label="`${season.name}剧集`" @click="toggleSeason(season.number)">
                  <ChevronDown v-if="!expandedSeasons.has(season.number)" :size="20" />
                  <ChevronUp v-else :size="20" />
                </button>
              </div>

              <div v-if="expandedSeasons.has(season.number)" class="mp-season-body">
                <p v-if="season.overview" class="mp-season-overview">{{ season.overview }}</p>
                <div class="mp-feedback mp-season-refresh">
                  <span v-if="seasonRequests.has(season.number)" role="status">
                    <LoaderCircle class="spin" :size="16" />
                    {{ availability[season.number].episodes.length ? '正在刷新状态…' : '正在加载剧集…' }}
                  </span>
                  <span v-else-if="seasonErrors[season.number]" class="mp-warning" role="alert">
                    {{ seasonErrors[season.number] }}{{ availability[season.number].episodes.length ? '仍显示上次结果。' : '' }}
                  </span>
                  <a v-if="seasonLoginExpired.has(season.number)" href="/login" class="button-link">重新登录</a>
                  <button v-else-if="!seasonRequests.has(season.number)" class="secondary sm" type="button" :disabled="libraryChecking || !online || libraryExpired" @click="loadSeason(season.number)">
                    {{ seasonErrors[season.number] ? '重试' : '刷新状态' }}
                  </button>
                </div>
                <div v-if="availability[season.number].episodes.length" class="mp-episodes-list">
                  <div v-for="(episode, idx) in availability[season.number].episodes" :key="idx" class="mp-episode-item">
                    <div class="mp-episode-heading">
                      <strong>{{ episodeNumber(episode, season.number) ?? '—' }} - {{ episode?.name || episode?.title || '未命名' }}</strong>
                      <span class="mp-episode-status" :data-state="episode.library_state || 'unknown'">{{ episodeStatusText(episode) }}</span>
                    </div>
                    <time v-if="episode?.air_date">{{ episode.air_date }}</time>
                    <p v-if="episode?.overview">{{ episode.overview }}</p>
                  </div>
                </div>
                <p v-else-if="!seasonRequests.has(season.number) && !seasonErrors[season.number]" class="mp-no-episodes">暂无集信息</p>
              </div>
            </article>
          </div>
        </section>

        <!-- Cast -->
        <section v-if="mediaItem.cast && mediaItem.cast.length" class="mp-detail-section">
          <h3 class="mp-section-heading">
            演员阵容
          </h3>
          <div class="mp-cast-grid" role="region" aria-label="演员阵容" tabindex="0">
            <div v-for="(person, index) in mediaItem.cast" :key="`${person.id || person.name}-${index}`" class="mp-cast-person">
              <MediaImage :src="person.profile_url" alt="" loading="lazy" class="mp-cast-avatar" />
              <div class="mp-cast-info">
                <p class="mp-cast-name">{{ person.name }}</p>
                <p class="mp-cast-character">{{ person.character || '角色未知' }}</p>
              </div>
            </div>
          </div>
        </section>
      </div>

      <footer class="mp-detail-footer">
        <div class="mp-detail-feedback">
          <div v-if="error" role="alert" class="mp-feedback mp-warning">{{ error }}</div>
          <a v-if="loginExpired" href="/login" class="button-link">重新登录</a>
          <div v-if="notice" role="status" class="mp-feedback">{{ notice }}</div>
        </div>
        <label v-if="!isSubscribed && (!inLibrary || selectableSeasons.length)" class="mp-note">
          备注（可选）
          <input v-model="note" maxlength="1000" :disabled="submitting" placeholder="填写版本或其他需求">
        </label>
        <button class="mp-action-btn mp-action-btn-warning" type="button"
          :disabled="disabled || submitting || !canSubmit"
          @click="submitSelectedSeasons">
          <LoaderCircle v-if="submitting" class="spin" :size="18" />
          <Heart v-else :size="18" :fill="isSubscribed ? 'currentColor' : 'none'" />
          {{ submitLabel }}
        </button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.mp-note {
  display: grid;
  gap: 0.4rem;
  font-size: 0.875rem;
}

.mp-feedback {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin: 0.5rem 0;
  font-size: 0.9rem;
}

.mp-warning { color: #fbbf24; }
.mp-season-refresh { min-height: 40px; justify-content: flex-end; }
.mp-season-refresh > span { display: flex; align-items: center; gap: 6px; margin-right: auto; min-width: 0; overflow-wrap: anywhere; }
.mp-season-refresh > :is(button, a) { flex: none; }
.mp-episode-heading strong { overflow-wrap: anywhere; }
.mp-action-btn:disabled, .mp-season-fav:disabled { cursor: default; opacity: .7; }
.mp-sheet-grip { display: none; width: 42px; height: 4px; border-radius: 99px; background: #ffffff55; }
.mp-season-toolbar { display: flex; align-items: end; justify-content: space-between; gap: 12px; margin-bottom: 13px; }
.mp-season-toolbar .mp-section-heading { margin: 0 0 3px; }
.mp-season-selection { color: #9da6b4; font-size: 12px; }
.mp-season-check { position: relative; display: grid; flex: none; width: 36px; height: 44px; place-items: center; cursor: pointer; }
.mp-season-check input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: inherit; }
.mp-season-check span { width: 18px; height: 18px; border: 1px solid #626d7e; border-radius: 6px; background: #0e131b; }
.mp-season-check input:checked + span { border-color: #9b7cff; background: linear-gradient(135deg, #9b7cff, #6953da); box-shadow: inset 0 0 0 3px #16131f; }
.mp-season-check input:disabled + span { opacity: .45; }


.mp-detail-modal {
  position: absolute;
  inset: 0;
  z-index: 9999;
  overflow-y: auto;
  overscroll-behavior: contain;
  background: #0f1117;
  color: #e5e7eb;
}

.mp-detail-backdrop {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 500px;
  z-index: 0;
  overflow: hidden;
}

.mp-detail-backdrop img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: blur(20px);
  transform: scale(1.1);
}

.mp-detail-backdrop-overlay {
  position: absolute;
  inset: 0;
  background: linear-gradient(to bottom, rgba(15, 17, 23, 0.3) 0%, rgba(15, 17, 23, 0.9) 60%, #0f1117 100%);
}

.mp-detail-container {
  position: relative;
  z-index: 1;
  max-width: 1400px;
  margin: 0 auto;
  padding: 0 2rem 4rem;
}

.mp-detail-header {
  display: flex;
  justify-content: flex-end;
  padding: max(1.5rem, env(safe-area-inset-top)) 0;
}

.mp-icon-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border: none;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.1);
  color: #e5e7eb;
  cursor: pointer;
  transition: background 0.2s;
}

.mp-icon-btn:hover {
  background: rgba(255, 255, 255, 0.15);
}

.mp-detail-hero {
  display: grid;
  grid-template-columns: auto 1fr auto;
  gap: 2rem;
  margin-bottom: 3rem;
}

.mp-detail-poster-wrap {
  position: relative;
  width: 220px;
}

.mp-detail-poster {
  display: block;
  width: 100%;
  aspect-ratio: 2 / 3;
  object-fit: cover;
  background: var(--surface-hover);
  border-radius: 8px;
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);
}

.mp-detail-type-badge {
  position: absolute;
  top: 8px;
  left: 8px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 600;
  background: rgba(15, 17, 23, 0.8);
  border-radius: 4px;
}

.mp-detail-title-section {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

.mp-detail-title {
  font-size: 2rem;
  font-weight: 700;
  line-height: 1.2;
  margin: 0;
  color: #fff;
}

.mp-detail-year {
  font-size: 1.5rem;
  font-weight: 400;
  color: #9ca3af;
  margin-left: 0.5rem;
}

.mp-detail-original {
  font-size: 1rem;
  color: #9ca3af;
  margin: 0;
}

.mp-detail-meta {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.95rem;
  color: #d1d5db;
}

.mp-detail-meta-sep {
  color: #6b7280;
}

.mp-detail-actions {
  display: flex;
  gap: 0.75rem;
  flex-wrap: wrap;
  margin-top: 1rem;
}

.mp-action-btn {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.625rem 1.25rem;
  border: none;
  border-radius: 6px;
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}

.mp-action-btn-primary {
  background: #5b8cff;
  color: #fff;
}

.mp-action-btn-primary:hover {
  background: #4a7ae8;
}

.mp-action-btn-secondary {
  background: #22d3ee;
  color: #0f1117;
}

.mp-action-btn-secondary:hover {
  background: #06b6d4;
}

.mp-action-btn-warning {
  background: rgba(251, 191, 36, 0.15);
  color: #fbbf24;
  border: 1px solid rgba(251, 191, 36, 0.3);
}

.mp-action-btn-warning:hover {
  background: rgba(251, 191, 36, 0.25);
}

.mp-action-btn-success {
  background: rgba(34, 197, 94, 0.15);
  color: #22c55e;
  border: 1px solid rgba(34, 197, 94, 0.3);
}

.mp-action-btn-success:hover {
  background: rgba(34, 197, 94, 0.25);
}

.mp-detail-info-panel {
  width: 280px;
  background: rgba(23, 26, 35, 0.8);
  border-radius: 8px;
  padding: 1.5rem;
  backdrop-filter: blur(10px);
  border: 1px solid rgba(255, 255, 255, 0.05);
}

.mp-info-rating {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.5rem;
  padding-bottom: 1rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
  margin-bottom: 1rem;
}

.mp-rating-stars {
  display: flex;
  gap: 4px;
}

.mp-rating-text {
  font-size: 1.5rem;
  font-weight: 700;
  color: #facc15;
}

.mp-info-row {
  display: flex;
  justify-content: space-between;
  padding: 0.75rem 0;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
  font-size: 0.875rem;
}

.mp-info-row:last-child {
  border-bottom: none;
}

.mp-info-label {
  color: #9ca3af;
  font-weight: 500;
}

.mp-info-value {
  color: #e5e7eb;
  text-align: right;
  flex: 1;
  margin-left: 1rem;
}

.mp-detail-content {
  max-width: 900px;
}

.mp-detail-section {
  margin-bottom: 2.5rem;
}

.mp-section-title {
  font-size: 1.5rem;
  font-weight: 700;
  margin-bottom: 0.5rem;
  color: #fff;
}

.mp-section-heading {
  font-size: 1.25rem;
  font-weight: 700;
  margin-bottom: 1rem;
  color: #fff;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.mp-section-more {
  font-size: 0.9rem;
  font-weight: 500;
  color: #5b8cff;
  text-decoration: none;
}

.mp-section-more:hover {
  color: #4a7ae8;
}

.mp-detail-overview {
  line-height: 1.7;
  color: #d1d5db;
  margin: 0;
}

.mp-producer-list {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  font-size: 0.95rem;
  color: #d1d5db;
}

.mp-external-links {
  display: flex;
  gap: 0.75rem;
  flex-wrap: wrap;
  margin: 2rem 0;
}

.mp-external-link {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 1rem;
  background: rgba(107, 114, 128, 0.3);
  border: 1px solid rgba(107, 114, 128, 0.5);
  border-radius: 20px;
  color: #e5e7eb;
  text-decoration: none;
  font-size: 0.875rem;
  transition: background 0.2s;
}

.mp-external-link:hover {
  background: rgba(107, 114, 128, 0.4);
}

.mp-link-icon {
  font-size: 1rem;
}

.mp-seasons-section {
  margin-top: 3rem;
}

.mp-seasons-list {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

.mp-season-card {
  background: rgba(23, 26, 35, 0.6);
  border: 1px solid rgba(255, 255, 255, 0.05);
  border-radius: 8px;
  overflow: hidden;
}

.mp-season-header {
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 1rem;
}

.mp-season-checkbox input {
  width: 18px;
  height: 18px;
  cursor: pointer;
}

.mp-season-poster {
  width: 50px;
  height: 50px;
  background: rgba(91, 140, 255, 0.15);
  border: 1px solid rgba(91, 140, 255, 0.3);
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  color: #5b8cff;
}

.mp-season-info {
  flex: 1;
}

.mp-season-title {
  font-size: 1rem;
  font-weight: 600;
  margin: 0 0 0.25rem;
  color: #fff;
}

.mp-season-episodes {
  font-size: 0.875rem;
  color: #9ca3af;
  margin: 0;
}

.mp-season-status {
  max-width: 48%;
  padding: 4px 9px;
  border-radius: 10px;
  font-size: 0.75rem;
  font-weight: 600;
  text-align: center;
  text-wrap: balance;
  background: rgba(148, 163, 184, .14);
  color: #cbd5e1;
}
.mp-season-status[data-state="complete"] { background: #22c55e24; color: #86efac; }
.mp-season-status[data-state="partial"] { background: #f59e0b24; color: #fcd38b; }
.mp-season-status[data-state="empty"] { background: #ef444424; color: #fca5a5; }
.mp-season-status[data-state="upcoming"], .mp-episode-status[data-state="not_aired"] { background: #60a5fa24; color: #93c5fd; }

.mp-season-check input:focus-visible + span { outline: 2px solid #c2b5ff; outline-offset: 3px; }
.mp-season-header .mp-season-selection { white-space: nowrap; color: #b8abff; }

.mp-season-toggle {
  background: none;
  border: none;
  color: #9ca3af;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0.25rem;
}

.mp-season-body {
  padding: 0 1rem 1rem;
  border-top: 1px solid rgba(255, 255, 255, 0.05);
}

.mp-season-overview {
  padding: 1rem 0;
  line-height: 1.6;
  color: #d1d5db;
  font-size: 0.9rem;
}

.mp-episodes-list {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

.mp-episode-item {
  padding: 0.75rem 0;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
}

.mp-episode-item:last-child {
  border-bottom: none;
}

.mp-episode-heading { display: flex; align-items: center; justify-content: space-between; gap: .75rem; }
.mp-episode-heading strong { min-width: 0; }
.mp-episode-status { flex: none; padding: 3px 9px; border-radius: 999px; background: rgba(107, 114, 128, .24); color: #cbd5e1; font-size: .72rem; font-weight: 600; }
.mp-episode-status[data-state="in_library"] { background: rgba(34, 197, 94, .14); color: #86efac; }
.mp-episode-status[data-state="not_in_library"] { background: rgba(239, 68, 68, .14); color: #fca5a5; }

.mp-episode-item strong {
  display: block;
  color: #fff;
  margin-bottom: 0.25rem;
}

.mp-episode-item time {
  display: inline-block;
  padding: 2px 8px;
  background: rgba(107, 114, 128, 0.3);
  border-radius: 10px;
  font-size: 0.75rem;
  color: #9ca3af;
  margin-bottom: 0.5rem;
}

.mp-episode-item p {
  margin: 0.5rem 0 0;
  color: #d1d5db;
  font-size: 0.875rem;
  line-height: 1.5;
}

.mp-no-episodes {
  padding: 1rem 0;
  color: #6b7280;
  font-size: 0.875rem;
}

.mp-cast-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(100px, 1fr));
  gap: 1rem 0.75rem;
}

.mp-cast-person {
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 0;
  gap: 0.5rem;
}

.mp-cast-avatar {
  width: min(100%, 80px);
  aspect-ratio: 1;
  object-fit: cover;
  object-position: center 30%;
  border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.1);
}

.mp-cast-info {
  width: 100%;
  text-align: center;
}

.mp-cast-name,
.mp-cast-character {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

@media (max-width: 680px) {
  .mp-cast-grid {
    grid-template-columns: none;
    grid-auto-flow: column;
    grid-auto-columns: calc((100% - 1rem) / 3);
    gap: 0.5rem;
    overflow-x: auto;
    overscroll-behavior-x: contain;
    scroll-snap-type: x mandatory;
    scrollbar-width: none;
  }
  .mp-cast-grid::-webkit-scrollbar { display: none; }
  .mp-cast-person { scroll-snap-align: start; }
  .mp-cast-avatar { width: min(100%, 64px); }
}

.mp-cast-name {
  font-weight: 600;
  font-size: 0.875rem;
  color: #fff;
  margin: 0 0 0.25rem;
}

.mp-cast-character {
  font-size: 0.8rem;
  color: #9ca3af;
  margin: 0;
}

@media (max-width: 600px) {
  .mp-detail-container { padding: 0 1rem 2rem; }
  .mp-season-header { padding: .75rem; gap: .4rem; }
  .mp-season-poster { display: none; }
  .mp-season-info { min-width: 0; overflow-wrap: anywhere; }
  .mp-detail-meta { flex-wrap: wrap; }
}

@media (max-width: 1024px) {
  .mp-detail-hero {
    grid-template-columns: 1fr;
  }

  .mp-detail-poster-wrap {
    width: 180px;
    margin: 0 auto;
  }

  .mp-detail-info-panel {
    width: 100%;
  }
}
</style>
