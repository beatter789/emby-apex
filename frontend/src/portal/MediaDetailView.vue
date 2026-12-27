<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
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
import type { Episode, MediaItem } from './RequestApp.vue';

const props = defineProps<{
  mediaItem: MediaItem;
  requestId?: number;
  requestedSeasons?: number[];
  requestState: string;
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
  subscribe: [seasons: number[]];
}>();

const expandedSeasons = ref(new Set<number>());
const seasonRequests = ref(new Map<number, AbortController>());
const seasonErrors = ref<Record<number, string>>({});
const loadedEpisodes = ref<Record<number, Episode[]>>({});

// Computed
const posterUrl = computed(() => props.mediaItem.poster_local_url || props.mediaItem.poster_url || '/static/logoicon.png');
const backdropUrl = computed(() => props.mediaItem.backdrop_url);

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
    return info.map((s, i) => ({
      number: Number(s.season_number ?? i + 1),
      name: s.name || `第 ${s.season_number ?? i + 1} 季`,
      episodeCount: s.episode_count || 0,
      overview: s.overview,
      status: s.status,
    })).filter(s => Number.isInteger(s.number) && s.number >= 0).sort((a, b) => a.number - b.number);
  }
  // Legacy snapshots sometimes have only a count or an episode mapping.
  const numbers = new Set(Object.keys(cachedEpisodes.value).map(Number));
  const count = Math.min(Number(props.mediaItem.seasons) || 0, 500);
  for (let n = 1; n <= count; n++) numbers.add(n);
  return [...numbers].filter(n => Number.isInteger(n) && n >= 0).sort((a, b) => a - b).map(number => ({
    number, name: `第 ${number} 季`, episodeCount: cachedEpisodes.value[number]?.length || 0,
    overview: undefined, status: undefined,
  }));
});

const inLibrary = computed(() => props.requestState === 'library');
const isSubscribed = computed(() => props.requestState === 'pending' || props.mediaItem.moviepilot_subscribe_state === 'R');
const subscribedSeasons = computed(() => new Set((props.requestedSeasons || []).map(Number)));

function toggleSeason(season: number): void {
  if (expandedSeasons.value.delete(season)) {
    seasonRequests.value.get(season)?.abort();
    seasonRequests.value.delete(season);
    return;
  }
  expandedSeasons.value.add(season);
  void loadSeason(season);
}

function getEpisodes(season: number): Episode[] {
  const cached = cachedEpisodes.value[season];
  return loadedEpisodes.value[season] ?? (Array.isArray(cached) ? cached : []);
}

async function loadSeason(season: number): Promise<void> {
  if (seasonRequests.value.has(season) || loadedEpisodes.value[season]) return;
  delete seasonErrors.value[season];
  const cached = getEpisodes(season);
  if (cached.length && cached.every(row => String(row?.name || row?.title || '').trim())) return;
  const tmdbId = Number(props.mediaItem.tmdb_id);
  if (!props.requestId && !(tmdbId > 0)) return;
  const path = props.requestId ? `/requests/${props.requestId}` : `/requests/tmdb/tv/${tmdbId}`;
  const controller = new AbortController();
  seasonRequests.value.set(season, controller);
  try {
    const { data } = await getApi<Episode[]>(`${path}/season/${season}`, controller.signal);
    if (!controller.signal.aborted) loadedEpisodes.value[season] = data?.length ? data : cached;
  } catch (error) {
    if (controller.signal.aborted) return;
    seasonErrors.value[season] = error instanceof ApiError && error.status === 401
      ? '登录已失效，请重新登录。' : '剧集加载失败。';
  } finally {
    if (!controller.signal.aborted) seasonRequests.value.delete(season);
  }
}

onBeforeUnmount(() => {
  for (const controller of seasonRequests.value.values()) controller.abort();
});

function getSeasonStatusColor(status?: string) {
  if (status === 'in_library') return '#22c55e';
  if (status === 'partial') return '#f59e0b';
  return status === 'missing' ? '#ef4444' : '#6b7280';
}

function getSeasonStatusText(status?: string) {
  if (status === 'in_library') return '已入库';
  if (status === 'partial') return '部分缺失';
  return status === 'missing' ? '缺失' : '未知';
}

</script>

<template>
  <div class="mp-detail-modal">
    <!-- Backdrop Background -->
    <div v-if="backdropUrl" class="mp-detail-backdrop">
      <img :src="backdropUrl" :alt="mediaItem.title">
      <div class="mp-detail-backdrop-overlay"></div>
    </div>

    <div class="mp-detail-container">
      <!-- Header -->
      <header class="mp-detail-header">
        <button class="mp-icon-btn" type="button" autofocus @click="emit('close')" aria-label="关闭">
          <X :size="20" />
        </button>
      </header>

      <!-- Hero Section -->
      <section class="mp-detail-hero">
        <!-- Poster -->
        <div class="mp-detail-poster-wrap">
          <img :src="posterUrl" :alt="mediaItem.title" class="mp-detail-poster">
          <span class="mp-detail-type-badge">{{ mediaTypeLabel }}</span>
        </div>

        <!-- Title and Info -->
        <div class="mp-detail-title-section">
          <div class="mp-detail-title-row">
            <h1 class="mp-detail-title">
              {{ mediaItem.title }}
              <span v-if="mediaItem.year" class="mp-detail-year">({{ mediaItem.year }})</span>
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

          <label v-if="!inLibrary && !isSubscribed" class="mp-note">
            备注（可选）
            <input v-model="note" maxlength="1000" :disabled="submitting" placeholder="填写版本或其他需求">
          </label>
          <div class="mp-detail-actions">
            <button
              class="mp-action-btn mp-action-btn-warning" type="button"
              :disabled="disabled || submitting || isSubscribed || inLibrary"
              @click="emit('subscribe', mediaItem.media_type === 'tv' ? seasonsList.map(s => s.number) : [])"
            >
              <LoaderCircle v-if="submitting" class="spin" :size="18" />
              <Heart v-else :size="18" :fill="isSubscribed ? 'currentColor' : 'none'" />
              {{ submitting ? '提交中…' : inLibrary ? '已入库' : isSubscribed ? '已求片' : '订阅' }}
            </button>
          </div>
          <div v-if="loading" role="status" class="mp-feedback"><LoaderCircle class="spin" :size="16" />正在加载详情…</div>
          <div v-else-if="loadError" role="alert" class="mp-feedback mp-warning">
            {{ loadError }}
            <button v-if="!loginExpired" type="button" class="secondary sm" @click="emit('retry')">重试</button>
          </div>
          <div v-if="error" role="alert" class="mp-feedback mp-warning">{{ error }}</div>
          <a v-if="loginExpired" href="/login" class="button-link">重新登录</a>
          <div v-if="notice" role="status" class="mp-feedback">{{ notice }}</div>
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
            <span class="mp-info-label">原始标题</span>
            <span class="mp-info-value">{{ mediaItem.original_title || '—' }}</span>
          </div>

          <div class="mp-info-row">
            <span class="mp-info-label">状态</span>
            <span class="mp-info-value">{{ inLibrary ? '已入库' : isSubscribed ? '已求片' : mediaItem.status || '—' }}</span>
          </div>

          <div class="mp-info-row">
            <span class="mp-info-label">上映日期</span>
            <span class="mp-info-value">
              <Calendar :size="14" style="display: inline; vertical-align: text-bottom;" />
              {{ mediaItem.release_date || mediaItem.year || '—' }}
            </span>
          </div>

          <div v-if="mediaItem.media_type === 'tv'" class="mp-info-row">
            <span class="mp-info-label">原始语言</span>
            <span class="mp-info-value">{{ originalLanguage }}</span>
          </div>

          <div v-if="mediaItem.media_type === 'tv'" class="mp-info-row">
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
          <h3 class="mp-section-heading">季</h3>
          <div class="mp-seasons-list">
            <article v-for="season in seasonsList" :key="season.number" class="mp-season-card">
              <div class="mp-season-header">
                <div class="mp-season-poster">
                  <span class="mp-season-poster-text">S{{ season.number }}</span>
                </div>
                <div class="mp-season-info">
                  <h4 class="mp-season-title">{{ season.name }}</h4>
                  <p class="mp-season-episodes">{{ season.episodeCount || getEpisodes(season.number).length || '—' }} 集</p>
                </div>
                <span v-if="season.status" class="mp-season-status" :style="{ backgroundColor: getSeasonStatusColor(season.status) }">
                  {{ getSeasonStatusText(season.status) }}
                </span>
                <button
                  class="mp-season-fav"
                  type="button"
                  :aria-label="`${season.name}订阅`"
                  :title="`${season.name}订阅`"
                  :disabled="disabled || submitting || inLibrary || subscribedSeasons.has(season.number)"
                  @click.stop="emit('subscribe', [season.number])"
                >
                  <Heart :size="20" :fill="subscribedSeasons.has(season.number) ? 'currentColor' : 'none'" />
                </button>
                <button class="mp-season-toggle" type="button" :aria-expanded="expandedSeasons.has(season.number)" :aria-label="`${season.name}剧集`" @click="toggleSeason(season.number)">
                  <ChevronDown v-if="!expandedSeasons.has(season.number)" :size="20" />
                  <ChevronUp v-else :size="20" />
                </button>
              </div>

              <div v-if="expandedSeasons.has(season.number)" class="mp-season-body">
                <p v-if="season.overview" class="mp-season-overview">{{ season.overview }}</p>
                <div v-if="seasonRequests.has(season.number)" class="mp-feedback" role="status">
                  <LoaderCircle class="spin" :size="16" />正在加载剧集…
                </div>
                <div v-else-if="seasonErrors[season.number]" class="mp-feedback mp-warning" role="alert">
                  {{ seasonErrors[season.number] }}
                  <button class="secondary sm" type="button" @click="loadSeason(season.number)">重试</button>
                </div>
                <div v-if="getEpisodes(season.number).length" class="mp-episodes-list">
                  <div v-for="(episode, idx) in getEpisodes(season.number)" :key="idx" class="mp-episode-item">
                    <strong>{{ episode?.episode_number || idx + 1 }} - {{ episode?.name || episode?.title || '未命名' }}</strong>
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
          <div class="mp-cast-grid">
            <div v-for="person in mediaItem.cast.slice(0, 12)" :key="person.id || person.name" class="mp-cast-person">
              <img
                :src="person.profile_url || '/static/logoicon.png'"
                :alt="person.name"
                class="mp-cast-avatar" loading="lazy" decoding="async"
              >
              <div class="mp-cast-info">
                <p class="mp-cast-name">{{ person.name }}</p>
                <p class="mp-cast-character">{{ person.character || '角色未知' }}</p>
              </div>
            </div>
          </div>
        </section>
      </div>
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
.mp-action-btn:disabled, .mp-season-fav:disabled { cursor: default; opacity: .7; }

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
  width: 100%;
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
  padding: 4px 12px;
  border-radius: 12px;
  font-size: 0.75rem;
  font-weight: 600;
  color: #fff;
}

.mp-season-fav {
  font-size: 1.5rem;
  background: none;
  border: none;
  color: #9ca3af;
  cursor: pointer;
  transition: color 0.2s;
}

.mp-season-fav:hover {
  color: #fbbf24;
}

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
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 1.5rem;
}

.mp-cast-person {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.mp-cast-avatar {
  width: 100%;
  aspect-ratio: 1;
  object-fit: cover;
  border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.1);
}

.mp-cast-info {
  text-align: center;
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
