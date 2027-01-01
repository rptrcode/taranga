/**
 * Shared domain TypeScript interfaces mirroring Taranga FastAPI Pydantic schemas.
 */

export type UiLang = "kn" | "en";

export type CanvasMode =
  | "schedule"
  | "on-now"
  | "search"
  | "regulars"
  | "tags"
  | "library"
  | "sync"
  | "admin-settings";

export type LibraryTab = "favorites" | "history" | "reminders";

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
  configured_program_tag?: string;
  unscheduled?: boolean;
  syndicated_id?: string | null;
  fallback_station?: string;
  syndicated_stations?: string[];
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
  ui_strings?: Record<string, Record<string, string> | { kn?: string; en?: string }>;
}

export interface SettingsMap {
  theme?: string;
  font_size?: string;
  station_name_language?: string;
  default_station?: string;
  carousel_theme?: string;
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
  heading?: LocalizedText;
  subheading?: LocalizedText;
  archive_files?: string[];
  seek_seconds?: number;
  is_live_bookmark?: boolean;
  resolved?: boolean;
  created_at?: string;
}

export interface OnNowSlot extends LocalizedText {
  time: string;
  subheading?: LocalizedText;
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
  current?: OnNowSlot | null;
  next?: OnNowSlot | null;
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
  weekdays?: string[];
  dates?: string[];
  recorded_dates?: string[];
  days_count?: number;
  recorded_days_count?: number;
  yaml_configured?: boolean;
  syndicated_id?: string | null;
  syndicated_stations?: string[];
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
  heading?: LocalizedText;
  subheading?: LocalizedText;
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
  station_name?: string;
  station_name_kn?: string;
  date?: string;
  time?: string;
  schedule_date?: string;
  slot_time?: string;
  snippet: string;
  lang?: string;
  filename?: string;
  line_no?: number;
  source?: string;
  program_kn?: string;
  program_en?: string;
  program_rom?: string;
  archive_files?: string[];
  has_recording?: boolean;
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

export interface SyncSubstageMetric {
  summary?: string | null;
  detail?: string | null;
  done?: number | null;
  total?: number | null;
  meta_files?: number | null;
  meta_size?: string | null;
  stations?: string[];
  current_item?: string | null;
}

export interface SyncStageMetric {
  duration_seconds?: number | null;
  summary?: string | null;
  detail?: string | null;
  stations?: string[];
  active_stations?: string[];
  dates?: string[];
  files_done?: number | null;
  files_total?: number | null;
  stations_done?: number | null;
  stations_total?: number | null;
  batch?: number | null;
  batch_total?: number | null;
  gpu?: string | null;
  session?: string | null;
  status_note?: string | null;
  substages?: Record<string, SyncSubstageMetric>;
}

export interface SyncJob {
  id: number;
  title?: string;
  status: string;
  triggered_by?: string;
  schedule_id?: number | null;
  params?: Record<string, unknown>;
  current_stage?: string | null;
  completed_stages?: string[];
  skipped_stages?: string[];
  current_substage?: string | null;
  completed_substages?: string[];
  substage_detail?: string | null;
  stage_metrics?: Record<string, SyncStageMetric>;
  log_path?: string;
  pid?: number | null;
  command?: string;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  exit_code?: number | null;
  summary_text?: string | null;
  log_text?: string;
}

export interface SyncSchedule {
  id: number;
  name?: string;
  enabled: boolean;
  cadence?: string;
  time_hhmm?: string;
  weekday?: number | null;
  interval_minutes?: number | null;
  window_start_hhmm?: string | null;
  window_end_hhmm?: string | null;
  rotate_stations?: boolean;
  rotation_index?: number;
  next_station?: string | null;
  params?: Record<string, unknown>;
  cron_or_time?: string;
  time_ist?: string;
  days?: string[];
  stages?: string;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_job_id?: number | null;
  [key: string]: unknown;
}

export interface ColabUsageResponse {
  available?: boolean;
  balance_cu?: number;
  usage_rate_text?: string | null;
  est_hours_remaining?: number | null;
  active_assignments?: number;
  cached?: boolean;
  error?: string;
  [key: string]: unknown;
}

export interface StationHealthRow {
  station_id: string;
  has_bulletins: boolean;
  recording: {
    last_chunk_at: string | null;
    last_chunk_age_min: number | null;
    today_chunks: number;
    expected_today_chunks: number;
    corrupt_chunks_today: number;
    status: "ok" | "warn" | "error";
  };
  transcription: {
    latest_date: string | null;
    untranscribed_days: number;
    status: "ok" | "warn" | "error" | "na";
  };
  schedule: {
    latest_date: string | null;
    latest_day_slots: number;
    playable_coverage_pct: number | null;
    placeholder_slots: number;
    status: "ok" | "warn" | "error";
  };
}

export interface HealthAlert {
  level: "error" | "warn" | "info";
  severity?: "major_error" | "major_warning" | "minor_warning" | "info";
  station_id: string;
  category: string;
  message: string;
}

export interface CaptureStationStatus {
  station_id: string;
  status: "capturing" | "stalled" | "offline";
  pid?: number | null;
  uptime_seconds?: number | null;
  latest_file?: string | null;
  latest_size_bytes?: number | null;
  age_seconds?: number | null;
}

export interface OciCaptureStatus {
  shravana_status?: string;
  shravana_active?: boolean;
  chromium_status?: string;
  chromium_active?: boolean;
  capturing_count: number;
  stalled_count?: number;
  offline_count?: number;
  total_stations: number;
  stations: CaptureStationStatus[];
}

export interface PublicCaptureSummary {
  available: boolean;
  shravana_active: boolean;
  capturing_count: number;
  total_stations: number;
  checked_at?: string | null;
}

export interface OciRunRecord {
  id: number;
  started_at?: string | null;
  finished_at?: string | null;
  status?: string;
  pending_wavs?: number | null;
  recombine_targets?: number | null;
  logs?: string[];
}

export interface OciStatusResponse {
  available?: boolean;
  ssh_host?: string;
  watcher_status?: string;
  watcher_active?: boolean;
  capture?: OciCaptureStatus;
  disk_total_gb?: number | null;
  disk_free_gb?: number | null;
  disk_used_pct?: number | null;
  pending_wavs?: {
    total?: number;
    by_station?: Array<{ station: string; count: number }>;
    by_date?: Array<{ date: string; count: number }>;
  };
  pending_wav_sample?: string[];
  colab_progress?: string | null;
  colab_live?: {
    gpu?: string | null;
    active_station?: string | null;
    stage?: string | null;
    batch?: number | null;
    batch_total?: number | null;
    batches_done?: number | null;
    batches_total?: number | null;
    progress_pct?: number | null;
    completed_files?: number;
    active_files?: number;
    pending_files?: number;
    observed_files?: number;
    sample_files?: number;
    current_batch_tokens_done?: number | null;
    current_batch_tokens_total?: number | null;
    current_batch_tokens_per_second?: number | null;
    current_batch_eta_seconds?: number | null;
    remaining_seconds?: number | null;
  } | null;
  colab_activity?: string[];
  oci_runs?: OciRunRecord[];
  colab_session?: {
    session_name?: string;
    started_at?: number;
    last_activity_at?: number;
    max_runtime_sec?: number;
  } | null;
  pipeline_config?: {
    watcher?: {
      debounce_sec?: number;
      retry_interval_sec?: number;
      reconcile_interval_sec?: number;
      reconcile_grace_min?: number;
    };
    pending_wavs_dir?: string;
    colab?: {
      default_gpu?: string;
      max_batch_wavs?: number;
      batch_days?: number;
      max_session_runtime_sec?: number;
    };
    today_live_sync?: {
      cadence?: string;
      interval_minutes?: number;
      window_start_hhmm?: string;
      window_end_hhmm?: string;
      stages?: string[];
    };
  } | null;
  checked_at?: string;
  cached?: boolean;
  error?: string;
}

export interface ServiceRestartStatus {
  pending?: boolean;
  started_at?: string;
  changed_count?: number;
  changed_files?: string[];
  active_job_blocking?: boolean;
  active_job_id?: number | null;
  restart_after_job_armed?: boolean;
  restart_supported?: boolean;
}

export interface SystemStatusResponse {
  archive?: {
    exists?: boolean;
    path?: string;
    day_count?: number;
    latest_day?: string | null;
    disk_free_gb?: number | null;
    disk_total_gb?: number | null;
    disk_used_pct?: number | null;
  };
  pending_wavs?: {
    total?: number;
    by_station?: Array<{ station: string; count: number }>;
  };
  extract_cache?: {
    all_up_to_date?: boolean;
    stations?: Array<{
      id: string;
      up_to_date: boolean;
      breakdown: string;
      cache_summary: string;
    }>;
  };
  station_health?: StationHealthRow[];
  health_alerts?: HealthAlert[];
  service_restart?: ServiceRestartStatus;
  remote_pull?: {
    ssh_host?: string;
  };
  colab?: {
    default_gpu?: string;
    supported_gpus?: string[];
  };
  scheduled_stations?: string[];
  today_live_sync?: Record<string, unknown>;
  active_job?: SyncJob | null;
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
