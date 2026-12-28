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
  episode?: number;
  number?: number;
  season_number?: number;
  season?: number;
  name?: string;
  title?: string;
  overview?: string;
  air_date?: string;
  library_state?: 'in_library' | 'not_in_library' | 'unknown' | 'not_aired';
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
  library_checked_at?: string | null;
  library_check_error?: 'disabled' | 'unavailable' | null;
  episode_group?: string;
  library_checked_date?: string;
  library_episode_numbers?: Record<string, number[]> | null;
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
