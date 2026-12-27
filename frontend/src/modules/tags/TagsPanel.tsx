import React, { useEffect, useState } from "react";
import { AppDialog } from "../../core/AppDialog";
import { formatShortDate } from "../../core/dateFormat";
import { ChevronDownIcon, StarIcon } from "../../core/Icons";
import { pickStrictLocalizedText, resolveStrictTagLabel } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { resolveCarouselTopic, translateUi } from "../../core/uiHelpers";
import { useAuthStore } from "../auth/authStore";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { ClipDots } from "../player/ClipDots";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { tagsApi, useTagsStore } from "./tagsStore";

export const TagsPanel: React.FC = () => {
  const tags = useTagsStore((s) => s.tags);
  const activeTag = useTagsStore((s) => s.activeTag);
  const programs = useTagsStore((s) => s.programs);
  const rules = useTagsStore((s) => s.rules);
  const exclusions = useTagsStore((s) => s.exclusions);
  const loading = useTagsStore((s) => s.loading);
  const statusText = useTagsStore((s) => s.statusText);
  const loadTags = useTagsStore((s) => s.loadTags);
  const selectTag = useTagsStore((s) => s.selectTag);
  const loadAdminData = useTagsStore((s) => s.loadAdminData);
  const createRule = useTagsStore((s) => s.createRule);
  const deleteRule = useTagsStore((s) => s.deleteRule);
  const deleteExclusion = useTagsStore((s) => s.deleteExclusion);
  const cleanupExclusions = useTagsStore((s) => s.cleanupExclusions);

  const isAdmin = useAuthStore((s) => s.authenticated);
  const stations = useSchedulesStore((s) => s.stations);
  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const tagTranslations = useSchedulesStore((s) => s.tagTranslations);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerBuffering = usePlayerStore((s) => s.isBuffering);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playerCurrentIndex = usePlayerStore((s) => s.currentIndex);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);
  const isFavorite = useFavoritesStore((s) => s.isFavorite);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const showToast = useToastStore((s) => s.showToast);

  const [tagsExpanded, setTagsExpanded] = useState(true);
  const [ruleTag, setRuleTag] = useState("");
  const [ruleKeywords, setRuleKeywords] = useState("");
  const [ruleStation, setRuleStation] = useState("");
  const [ruleTime, setRuleTime] = useState("");

  useEffect(() => {
    void loadTags();
    if (isAdmin) void loadAdminData();
  }, [loadTags, loadAdminData, isAdmin]);

  const activeTagEntry = tags.find((t) => t.tag === activeTag);
  const activeTagLabel = activeTag
    ? resolveStrictTagLabel(activeTag, lang, tagTranslations) || activeTag
    : "";
  const showAllTagPills = !activeTag || tagsExpanded;

  return (
    <section id="tags-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          {translateUi(uiStrings, "topic_tags", lang, "Topic Tags")} ({tags.length})
        </h2>
        {activeTag && (
          <button
            type="button"
            className="btn btn-sm"
            aria-expanded={tagsExpanded}
            onClick={() => setTagsExpanded((v) => !v)}
          >
            <span>{activeTagLabel}{activeTagEntry ? ` (${activeTagEntry.count})` : ""}</span>
            <ChevronDownIcon className={`ui-icon chevron-icon${tagsExpanded ? " is-rotated" : ""}`} />
          </button>
        )}
      </div>
      {loading && <p className="status-inline">Loading…</p>}
      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}

      {showAllTagPills && (
        <div id="tags-pills" className="tags-pills" role="group" aria-label="Topic tags">
          {tags.map((t) => {
            const label = resolveStrictTagLabel(t.tag, lang, tagTranslations);
            if (!label && !isAdmin) return null;
            const active = t.tag === activeTag;
            return (
              <button
                key={t.tag}
                type="button"
                className={`btn btn-sm tag-pill${active ? " is-active" : ""}`}
                onClick={() => {
                  setTagsExpanded(false);
                  void selectTag(t.tag);
                }}
              >
                {label || t.tag} ({t.count})
              </button>
            );
          })}
        </div>
      )}

      <div id="tags-programs" className="program-grid">
        {programs.map((prog, idx) => {
          const title =
            pickStrictLocalizedText(prog.program, lang) ||
            (lang === "kn" ? prog.program_kn || prog.program_en : prog.program_en || prog.program_kn) ||
            prog.slot_time;
          const recs = prog.archive_files || [];
          const hasRec = recs.length > 0;
          const fav = isFavorite(prog.station_id, prog.schedule_date, prog.slot_time);
          const isCurrent =
            playerMode === "archive" &&
            playerStationId === prog.station_id &&
            playerDate === prog.schedule_date &&
            playerTime === prog.slot_time;
          const topic = resolveCarouselTopic(
            { heading: title, program: prog.program, tags: prog.tags || (activeTag ? [activeTag] : []) },
            carouselTopics,
            lang,
          );
          const cardStyle: React.CSSProperties = {};
          if (topic?.accent) (cardStyle as Record<string, string>)["--topic-accent"] = topic.accent;
          if (topic?.icon_svg) (cardStyle as Record<string, string>)["--topic-icon"] = `url("${topic.icon_svg}")`;

          const handleProgClick = () => {
            if (!hasRec) return;
            if (isCurrent) {
              void togglePlayPause();
            } else {
              void playArchive(
                {
                  stationId: prog.station_id,
                  stationLabel: getStationLabel(prog.station_id, lang),
                  date: prog.schedule_date,
                  time: prog.slot_time,
                  titleKn: prog.program_kn || title,
                  titleEn: prog.program_en || title,
                  recordings: recs,
                },
                settings,
              );
            }
          };

          return (
            <article
              key={`${prog.station_id}-${prog.schedule_date}-${prog.slot_time}-${idx}`}
              className={`program-card${isCurrent ? " is-playing" : ""}${!hasRec ? " is-unrecorded" : ""}`}
              data-topic={topic?.id || "default"}
              style={cardStyle}
              role={hasRec ? "button" : undefined}
              tabIndex={hasRec ? 0 : undefined}
              onClick={handleProgClick}
              onKeyDown={(e) => {
                if (!hasRec) return;
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  handleProgClick();
                }
              }}
            >
              <div className="program-card-top">
                <div className="program-card-meta">
                  <span className="slot-time-badge">
                    {formatShortDate(prog.schedule_date, lang)} · {prog.slot_time}
                  </span>
                  <span className="clips-badge">{getStationLabel(prog.station_id, lang)}</span>
                  <ClipDots
                    count={recs.length}
                    activeIndex={playerCurrentIndex}
                    isCurrentTile={isCurrent}
                    onSelectClip={(clipIdx) =>
                      void playArchive(
                        {
                          stationId: prog.station_id,
                          stationLabel: getStationLabel(prog.station_id, lang),
                          date: prog.schedule_date,
                          time: prog.slot_time,
                          titleKn: prog.program_kn || title,
                          titleEn: prog.program_en || title,
                          recordings: recs,
                          startIndex: clipIdx,
                        },
                        settings,
                      )
                    }
                  />
                  {!hasRec && <span className="no-audio-badge">No audio</span>}
                  <button
                    type="button"
                    className={`card-action-btn${fav ? " is-active" : ""}`}
                    aria-pressed={fav}
                    aria-label={fav ? "Remove favorite" : "Add favorite"}
                    title={fav ? "Remove favorite" : "Add favorite"}
                    onClick={async (e) => {
                      e.stopPropagation();
                      const added = await toggleFavorite({
                        station_id: prog.station_id,
                        station_name: getStationLabel(prog.station_id, lang),
                        schedule_date: prog.schedule_date,
                        slot_time: prog.slot_time,
                        program_kn: prog.program_kn || title,
                        program_en: prog.program_en || title,
                        archive_files: recs,
                      });
                      showToast(added ? "Added to favorites" : "Removed from favorites");
                    }}
                  >
                    <StarIcon filled={fav} />
                  </button>
                </div>
              </div>

              <div className="program-card-body">
                <div
                  className={`card-topic-tile${isCurrent && (playerPlaying || playerBuffering) ? " is-playing" : ""}`}
                  aria-hidden="true"
                >
                  {isCurrent && playerBuffering ? (
                    <span className="tile-spinner" />
                  ) : isCurrent && playerPlaying ? (
                    <span className="eq-bars">
                      <span />
                      <span />
                      <span />
                    </span>
                  ) : (
                    <span className="card-topic-glyph" />
                  )}
                </div>

                <div className="program-card-content">
                  {topic?.displayLabel && <span className="card-topic-eyebrow">{topic.displayLabel}</span>}
                  <h3 className="program-card-title">{title}</h3>
                </div>
              </div>

              {isCurrent && <InlineTilePlayer />}
            </article>
          );
        })}
      </div>

      {isAdmin && (
        <section className="tags-admin-section">
          <div className="admin-settings-section">
            <div className="sync-section-head">
              <div>
                <h3>Auto-Tag Rules ({rules.length})</h3>
                <p className="sync-section-sub">
                  Automatically apply topic tags when a program title matches keywords, station, or slot time.
                </p>
              </div>
            </div>

            <form
              className="sync-launch-form"
              onSubmit={async (e) => {
                e.preventDefault();
                if (!ruleTag.trim()) return;
                await createRule({
                  tag: ruleTag.trim(),
                  keywords: ruleKeywords.trim(),
                  station_id: ruleStation.trim() || undefined,
                  slot_time: ruleTime.trim() || undefined,
                });
                setRuleTag("");
                setRuleKeywords("");
                setRuleStation("");
                setRuleTime("");
                showToast("Auto-tag rule added");
              }}
            >
              <div className="admin-settings-grid">
                <label className="admin-setting-field">
                  <span>Tag Name</span>
                  <input
                    type="text"
                    className="control"
                    placeholder="e.g. Bhakti"
                    value={ruleTag}
                    onChange={(e) => setRuleTag(e.target.value)}
                    required
                  />
                </label>
                <label className="admin-setting-field">
                  <span>Keywords (CSV)</span>
                  <input
                    type="text"
                    className="control"
                    placeholder="bhakti, suprabhata, stotra"
                    value={ruleKeywords}
                    onChange={(e) => setRuleKeywords(e.target.value)}
                  />
                </label>
                <label className="admin-setting-field">
                  <span>Station (optional)</span>
                  <select className="control" value={ruleStation} onChange={(e) => setRuleStation(e.target.value)}>
                    <option value="">All stations</option>
                    {stations.map((st) => (
                      <option key={st.id} value={st.id}>
                        {st.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="admin-setting-field">
                  <span>Slot Time (optional)</span>
                  <input
                    type="text"
                    className="control"
                    placeholder="HH:MM"
                    value={ruleTime}
                    onChange={(e) => setRuleTime(e.target.value)}
                  />
                </label>
              </div>
              <div className="dialog-actions">
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!ruleTag.trim() && !ruleKeywords.trim()}
                  onClick={async () => {
                    const res = await tagsApi.previewRule({
                      tag: ruleTag.trim(),
                      keywords: ruleKeywords.trim(),
                      station_id: ruleStation.trim() || undefined,
                      slot_time: ruleTime.trim() || undefined,
                    });
                    showToast(`Rule matches ${res.count ?? res.matches?.length ?? 0} slots`);
                  }}
                >
                  Preview Matches
                </button>
                <button type="submit" className="btn btn-sm btn-primary">
                  + Add Rule
                </button>
              </div>
            </form>

            {!rules.length ? (
              <p className="sync-empty-state">No auto-tag rules defined yet.</p>
            ) : (
              <div className="tags-rules-list">
                {rules.map((r) => (
                  <div key={r.id} className="sync-schedule-item">
                    <div className="sync-job-main">
                      <div className="sync-job-title-row">
                        <strong>{r.tag}</strong>
                        {r.station_id && <span className="sync-mini-chip">{getStationLabel(r.station_id, lang)}</span>}
                        {r.slot_time && <span className="slot-time-badge">{r.slot_time}</span>}
                      </div>
                      {r.keywords && <div className="sync-job-meta">Keywords: {r.keywords}</div>}
                    </div>
                    <button type="button" className="btn btn-sm btn-danger" onClick={() => void deleteRule(r.id)}>
                      Delete
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="admin-settings-section">
            <div className="sync-section-head">
              <div>
                <h3>Single-Date Exclusions ({exclusions.length})</h3>
                <p className="sync-section-sub">Slots manually excluded from auto-tag rules on specific dates.</p>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={!exclusions.length}
                onClick={() => void cleanupExclusions()}
              >
                🧹 Clean Stale
              </button>
            </div>
            {!exclusions.length ? (
              <p className="sync-empty-state">No single-date tag exclusions.</p>
            ) : (
              <div className="tags-rules-list">
                {exclusions.map((ex) => (
                  <div key={ex.id} className="sync-schedule-item">
                    <div className="sync-job-main">
                      <div className="sync-job-title-row">
                        <strong>{ex.tag}</strong>
                        <span className="slot-time-badge">
                          {formatShortDate(ex.schedule_date, lang)} · {ex.slot_time}
                        </span>
                        <span className="sync-mini-chip">{getStationLabel(ex.station_id, lang)}</span>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      onClick={() => void deleteExclusion(ex.id)}
                    >
                      Remove
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      )}
    </section>
  );
};

interface RowTagDialogProps {
  slot: { stationId: string; date: string; time: string; title: string } | null;
  onClose: () => void;
}

export const RowTagDialog: React.FC<RowTagDialogProps> = ({ slot, onClose }) => {
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const addTagsToSlot = useTagsStore((s) => s.addTagsToSlot);
  const showToast = useToastStore((s) => s.showToast);

  return (
    <AppDialog id="row-tag-dialog" open={Boolean(slot)} onClose={onClose}>
      {slot && (
        <form
          className="dialog-form"
          onSubmit={async (e) => {
            e.preventDefault();
            const parsed = input
              .split(",")
              .map((t) => t.trim())
              .filter(Boolean);
            if (!parsed.length) return;
            try {
              await addTagsToSlot({
                station_id: slot.stationId,
                schedule_date: slot.date,
                slot_time: slot.time,
                tags: parsed,
              });
              setInput("");
              setError("");
              showToast("Tags saved");
              onClose();
            } catch (err) {
              setError(err instanceof Error ? err.message : "Failed to add tags");
            }
          }}
        >
          <h2>Add Tag(s)</h2>
          <p className="status-inline">
            {slot.title} ({slot.date} {slot.time})
          </p>
          <label htmlFor="row-tag-input">Tag(s) — comma-separated</label>
          <input
            id="row-tag-input"
            type="text"
            className="control"
            placeholder="e.g. Bhakti, Music"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            required
          />
          {error && <p className="error-text">{error}</p>}
          <div className="dialog-actions">
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary">
              Save
            </button>
          </div>
        </form>
      )}
    </AppDialog>
  );
};
