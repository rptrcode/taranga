/**
 * Shared domain TypeScript interfaces mirroring Taranga FastAPI Pydantic schemas.
 */

export type UiLang = "kn" | "en";

export type CanvasMode =
  | "schedule"
  | "on-now"
  | "favorites"
  | "regulars"
  | "tags"
  | "history"
  | "reminders"
  | "transcript-search"
  | "sync"
  | "admin-settings";

export interface LocalizedText {
  kn?: string;
  en?: string;
  rom?: string;
}

export interface StationMeta {
  id: string;
  name: string;
  name_kn?: string;
  city?: string;
  city_kn?: string;
  icon_svg?: string;
  live_stream_url?: string;
  fallback_live_stream_url?: string;
  dates?: string[];
  latest_date?: string;
}

export interface ArchiveFileRef {
  path: string;
  name?: string;
  duration_seconds?: number;
  seek_seconds?: number;
  start_time?: string;
}

export interface ScheduleSlot {
  time: string;
  end_time?: string;
  program?: LocalizedText | string;
  heading?: LocalizedText | string;
  subheading?: LocalizedText | string;
  program_kn?: string;
  program_en?: string;
  program_rom?: string;
  tags?: string[];
  archive_files?: Array<string | ArchiveFileRef>;
  audio_files?: Array<string | ArchiveFileRef>;
  recordings?: Array<string | ArchiveFileRef>;
  is_regular?: boolean;
  regular_id?: string;
  source?: string;
  [key: string]: unknown;
}

export interface StationScheduleData {
  station_id?: string;
  station?: StationMeta;
  days?: Record<string, ScheduleSlot[] | { date?: string; slots?: ScheduleSlot[]; programs?: ScheduleSlot[] }>;
  dates?: Record<string, ScheduleSlot[] | { slots?: ScheduleSlot[]; programs?: ScheduleSlot[]; recordings?: Record<string, string[]> }>;
  schedules?: Record<string, ScheduleSlot[]>;
  recordings?: Record<string, Record<string, string[]>>;
  [key: string]: unknown;
}

export interface CarouselTopic {
  id: string;
  label?: string;
  label_kn?: string;
  accent?: string;
  icon_svg?: string;
  keywords?: string[];
}

export interface ProgramCatalogResponse {
  headings?: unknown[];
  carousel_topics?: CarouselTopic[];
  tag_translations?: Record<string, { kn?: string; en?: string }>;
  ui_strings?: Record<string, { kn?: string; en?: string }>;
}

export interface SettingsMap {
  theme?: string;
  font_color?: string;
  font_size?: string;
  ui_font_family?: string;
  station_name_language?: string;
  default_station?: string;
  carousel_theme?: string;
  carousel_height_preset?: string;
  card_title_max_chars?: number | string;
  card_subheading_max_chars?: number | string;
  card_title_max_lines?: number | string;
  card_subheading_max_lines?: number | string;
  player_seek_step_seconds?: number | string;
  sleep_timer_presets_minutes?: string;
  playback_speed_presets?: string;
  default_playback_speed?: number | string;
  recently_played_max_items?: number | string;
  catchup_autoplay_default?: boolean | string;
  live_switch_tone_tune?: string;
  live_switch_tone_style?: string;
  live_switch_tone_duration?: number | string;
  live_switch_tone_volume?: number | string;
  ui_transition_style?: string;
  ui_transition_seconds?: number | string;
  hidden_tags?: string[];
  [key: string]: unknown;
}

export interface FavoriteItem {
  id?: number;
  station_id: string;
  station_name?: string;
  schedule_date: string;
  slot_time: string;
  program_kn?: string;
  program_en?: string;
  program_rom?: string;
  archive_files?: string[];
  seek_seconds?: number;
  is_live_bookmark?: boolean;
  resolved?: boolean;
  created_at?: string;
}

export interface OnNowEntry {
  station_id: string;
  name?: string;
  name_kn?: string;
  station_name?: string;
  station_name_kn?: string;
  icon_svg?: string;
  has_live_stream?: boolean;
  live_stream_url?: string;
  current?: ScheduleSlot | null;
  next?: ScheduleSlot | null;
  schedule_date?: string;
}

export interface RegularProgramEpisode {
  date: string;
  time: string;
  program?: LocalizedText | string;
  subheading?: LocalizedText | string;
  archive_files?: string[];
}

export interface RegularProgramGroup {
  id?: string;
  station_id: string;
  station_name?: string;
  time?: string;
  slot_time?: string;
  program?: LocalizedText | string;
  title?: LocalizedText | string;
  title_kn?: string;
  title_en?: string;
  days?: string[];
  dates?: string[];
  recorded_dates?: string[];
  days_count?: number;
  recorded_days_count?: number;
  tags?: string[];
  episodes?: RegularProgramEpisode[];
  episode_count?: number;
}

export interface TagSummary {
  tag: string;
  count: number;
  hidden?: boolean;
}

export interface TaggedProgram {
  station_id: string;
  schedule_date: string;
  slot_time: string;
  program?: LocalizedText | string;
  program_kn?: string;
  program_en?: string;
  program_rom?: string;
  tags?: string[];
  archive_files?: string[];
}

export interface TagRule {
  id: number;
  tag: string;
  keywords: string;
  station_id?: string | null;
  slot_time?: string | null;
  enabled?: boolean;
}

export interface TagExclusion {
  id: number;
  station_id: string;
  schedule_date: string;
  slot_time: string;
  tag: string;
}

export interface ReminderItem {
  id: number;
  station_id: string;
  station_name?: string;
  title?: string;
  program_kn?: string;
  program_en?: string;
  program_rom?: string;
  schedule_date: string;
  slot_time: string;
  duration_minutes: number;
  repeat_type: string;
  repeat_days?: string[];
  repeat_weekdays?: string[];
  repeat_until?: string | null;
  lead_minutes: number;
  notes?: string;
  ics_url?: string;
  google_calendar_url?: string;
}

export interface TranscriptSearchHit {
  station_id: string;
  schedule_date: string;
  slot_time?: string;
  snippet: string;
  lang?: string;
  source?: string;
  archive_files?: string[];
  program?: LocalizedText | string;
  seek_seconds?: number;
}

export interface HistoryItem {
  key: string;
  stationId: string;
  stationLabel: string;
  date: string;
  time: string;
  titleKn: string;
  titleEn: string;
  recordings: string[];
  currentIndex: number;
  currentTime: number;
  playedAt: number;
}

export interface SyncJob {
  id: number;
  title?: string;
  status: string;
  command?: string;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
  exit_code?: number | null;
  summary_text?: string;
  log_text?: string;
}

export interface SyncSchedule {
  id: number;
  name?: string;
  enabled: boolean;
  cron_or_time?: string;
  time_ist?: string;
  days?: string[];
  stages?: string;
  next_run_at?: string;
  last_run_at?: string;
  [key: string]: unknown;
}

export interface AdminSessionStatus {
  configured: boolean;
  authenticated: boolean;
}

export interface PresenceCounts {
  active_listeners?: number;
  live_listeners?: number;
  archive_listeners?: number;
  total?: number;
}
