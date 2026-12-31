import React, { useEffect, useMemo, useRef, useState } from "react";
import { AppDialog } from "../../core/AppDialog";
import { formatShortDate } from "../../core/dateFormat";
import { ChevronDownIcon, StarIcon } from "../../core/Icons";
import { pickStrictLocalizedText, resolveStrictTagLabel } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { buildTopicBuckets } from "../../core/TopicFilterBar";
import { InlinePicker, TopicTreeBranch } from "../../core/TopicTree";
import {
  parseCardTextLimits,
  resolveCarouselTopic,
  resolveProgramCardTextParts,
  translateUi,
  truncateText,
} from "../../core/uiHelpers";
import { useAuthStore } from "../auth/authStore";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { ClipDots } from "../player/ClipDots";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { tagsApi, useTagsStore } from "./tagsStore";

const TAGS_PAGE_SIZE = 24;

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
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const stations = useSchedulesStore((s) => s.stations);
  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const tagTranslations = useSchedulesStore((s) => s.tagTranslations);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const limits = parseCardTextLimits(settings);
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

  const [treeOpen, setTreeOpen] = useState(false);
  const [expandedTopics, setExpandedTopics] = useState<Record<string, boolean>>({});
  const [stationFilter, setStationFilter] = useState("");
  const prevStationRef = useRef(activeStationId);
  const [recordedOnly, setRecordedOnly] = useState(true);
  const [visibleCount, setVisibleCount] = useState(TAGS_PAGE_SIZE);
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});
  const [ruleTag, setRuleTag] = useState("");
  const [ruleKeywords, setRuleKeywords] = useState("");
  const [ruleStation, setRuleStation] = useState("");
  const [ruleTime, setRuleTime] = useState("");

  useEffect(() => {
    // Open the same Women & Family program collection shown in the reference view.
    // Fall back to the broader Health tag when this station has no Vanitha Vihara tag.
    void loadTags(["ವನಿತಾ ವಿಹಾರ", "Health"]);
    if (isAdmin) void loadAdminData();
  }, [loadTags, loadAdminData, isAdmin]);

  useEffect(() => {
    setStationFilter("");
    setVisibleCount(TAGS_PAGE_SIZE);
  }, [activeTag]);

  useEffect(() => {
    if (prevStationRef.current === activeStationId) return;
    prevStationRef.current = activeStationId;
    if (!activeStationId) {
      setStationFilter("");
      return;
    }
    const hasForStation = programs.some((p) => p.station_id === activeStationId);
    setStationFilter(hasForStation ? activeStationId : "");
    setVisibleCount(TAGS_PAGE_SIZE);
  }, [activeStationId, programs]);

  const visibleTagItems = useMemo(() => {
    const out: Array<{
      tag: string;
      count: number;
      label: string;
      topicId: string;
      topicLabel: string;
      topicAccent?: string;
    }> = [];
    const otherLabel = lang === "kn" ? "ಇತರೆ" : "Other";
    for (const t of tags) {
      const label = resolveStrictTagLabel(t.tag, lang, tagTranslations);
      if (!label && !isAdmin) continue;
      const display = label || t.tag;
      const resolved = resolveCarouselTopic(
        { heading: display, tags: [t.tag, display] },
        carouselTopics,
        lang,
      );
      out.push({
        tag: t.tag,
        count: t.count,
        label: display,
        topicId: resolved?.id || "other",
        topicLabel: resolved?.displayLabel || otherLabel,
        topicAccent: resolved?.accent,
      });
    }
    return out;
  }, [tags, lang, tagTranslations, isAdmin, carouselTopics]);

  const activeTagMeta = useMemo(
    () => visibleTagItems.find((item) => item.tag === activeTag) || null,
    [visibleTagItems, activeTag],
  );

  const treeBuckets = useMemo(
    () =>
      buildTopicBuckets(
        visibleTagItems,
        (item) => resolveCarouselTopic({ heading: item.label, tags: [item.tag, item.label] }, carouselTopics, lang),
        carouselTopics,
        lang,
      ),
    [visibleTagItems, carouselTopics, lang],
  );

  const stationCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const p of programs) {
      if (recordedOnly && (!p.archive_files || p.archive_files.length === 0)) continue;
      counts.set(p.station_id, (counts.get(p.station_id) || 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  }, [programs, recordedOnly]);

  const filteredPrograms = useMemo(() => {
    return programs.filter((p) => {
      if (recordedOnly && (!p.archive_files || p.archive_files.length === 0)) return false;
      if (stationFilter && p.station_id !== stationFilter) return false;
      return true;
    });
  }, [programs, recordedOnly, stationFilter]);

  const displayedPrograms = filteredPrograms.slice(0, visibleCount);
  const remainingCount = Math.max(0, filteredPrograms.length - displayedPrograms.length);
  const totalMatchingStationPool = recordedOnly
    ? programs.filter((p) => (p.archive_files || []).length > 0).length
    : programs.length;

  const isTreeVisible = treeOpen || !activeTag;

  const handleToggleTree = () => {
    const next = !isTreeVisible;
    setTreeOpen(next);
    if (next && activeTagMeta) {
      setExpandedTopics((prev) => ({ ...prev, [activeTagMeta.topicId]: true }));
    }
  };

  const handleSelectTag = (tag: string) => {
    setTreeOpen(false);
    void selectTag(tag);
  };

  return (
    <section id="tags-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          {translateUi(uiStrings, "topic_tags", lang, "Topic Tags")} ({visibleTagItems.length})
        </h2>
      </div>

      {visibleTagItems.length > 0 && (
        <div className="topic-tree-selector" role="region" aria-label="Topic and tag tree selector">
          <button
            type="button"
            className={`topic-tree-breadcrumb${isTreeVisible ? " is-open" : ""}`}
            aria-expanded={isTreeVisible}
            style={
              activeTagMeta?.topicAccent
                ? ({ "--topic-accent": activeTagMeta.topicAccent } as React.CSSProperties)
                : undefined
            }
            onClick={handleToggleTree}
          >
            <span className="topic-tree-breadcrumb-text">
              <span className="topic-chip-dot" aria-hidden="true" />
              {activeTagMeta ? (
                <>
                  <span className="topic-tree-crumb-parent">{activeTagMeta.topicLabel}</span>
                  <span className="topic-tree-crumb-sep" aria-hidden="true">›</span>
                  <strong className="topic-tree-crumb-leaf">
                    {activeTagMeta.label} ({activeTagMeta.count})
                  </strong>
                </>
              ) : (
                <strong>{translateUi(uiStrings, "show_all_tags", lang, "All tags")}</strong>
              )}
            </span>
            <ChevronDownIcon className={`ui-icon chevron-icon${isTreeVisible ? " is-rotated" : ""}`} />
          </button>

          {isTreeVisible && (
            <div id="tags-pills" className="topic-tree-panel" role="tree" aria-label="Topic tags tree">
              {!treeBuckets.length ? (
                <p className="status-inline">
                  {translateUi(uiStrings, "no_programs_found", lang, "No matching tags.")}
                </p>
              ) : (
                <div className="topic-tree-list">
                  {treeBuckets.map((bucket) => {
                    const expanded =
                      Boolean(expandedTopics[bucket.id]) ||
                      (Object.keys(expandedTopics).length === 0 && activeTagMeta?.topicId === bucket.id);
                    return (
                      <TopicTreeBranch
                        key={bucket.id}
                        id={bucket.id}
                        label={bucket.label}
                        count={bucket.items.length}
                        accent={bucket.accent}
                        expanded={expanded}
                        onToggle={() =>
                          setExpandedTopics((prev) => ({ ...prev, [bucket.id]: !expanded }))
                        }
                      >
                        <div className="topic-tree-leaves" role="group">
                          {bucket.items.map((t) => {
                            const active = t.tag === activeTag;
                            return (
                              <button
                                key={t.tag}
                                type="button"
                                role="treeitem"
                                aria-selected={active}
                                className={`topic-tree-leaf${active ? " is-active" : ""}`}
                                onClick={() => handleSelectTag(t.tag)}
                              >
                                <span className="topic-tree-leaf-label">{t.label}</span>
                                <span className="topic-tree-leaf-count">{t.count}</span>
                              </button>
                            );
                          })}
                        </div>
                      </TopicTreeBranch>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {!loading && programs.length > 0 && (
        <div className="tags-results-row" role="region" aria-label="Filter tagged episodes">
          {stationCounts.length > 1 && (
            <InlinePicker
              className="tags-station-select"
              ariaLabel="Filter by station"
              value={stationFilter}
              options={[
                {
                  value: "",
                  label: translateUi(uiStrings, "all_stations", lang, "All stations"),
                  count: totalMatchingStationPool,
                },
                ...stationCounts.map(([stId, cnt]) => ({
                  value: stId,
                  label: getStationLabel(stId, lang),
                  count: cnt,
                })),
              ]}
              onChange={(nextStation) => {
                setStationFilter(nextStation);
                setVisibleCount(TAGS_PAGE_SIZE);
              }}
            />
          )}
          <button
            type="button"
            className={`regulars-chip tags-recorded-btn${recordedOnly ? " is-active" : ""}`}
            aria-pressed={recordedOnly}
            onClick={() => {
              setRecordedOnly((v) => !v);
              setVisibleCount(TAGS_PAGE_SIZE);
            }}
          >
            {translateUi(uiStrings, "recorded_only", lang, "Recorded only")}
          </button>
        </div>
      )}

      {loading && <p className="status-inline">Loading…</p>}
      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}
      {!loading && activeTag && !filteredPrograms.length && (
        <p className="status-inline">
          {translateUi(uiStrings, "no_programs_found", lang, "No programs found.")}
        </p>
      )}

      <div id="tags-programs" className="program-grid">
        {displayedPrograms.map((prog, idx) => {
          const { title, subheading } = resolveProgramCardTextParts(
            {
              heading: prog.heading,
              subheading: prog.subheading,
              program: prog.program,
              programKn: prog.program_kn,
              programEn: prog.program_en,
              programRom: prog.program_rom,
              slotTime: prog.slot_time,
            },
            lang,
          );
          const titleTrunc = truncateText(title, limits.titleMaxChars);
          const subheadingTrunc = truncateText(subheading, limits.subheadingMaxChars);
          const cardKey = `${prog.station_id}|${prog.schedule_date}|${prog.slot_time}`;
          const isExpanded = Boolean(expandedCards[cardKey]);
          const needsExpand = titleTrunc.truncated || subheadingTrunc.truncated;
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
              key={`${cardKey}-${idx}`}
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
                  {Array.isArray((prog as unknown as Record<string, unknown>).syndicated_stations) &&
                    ((prog as unknown as Record<string, unknown>).syndicated_stations as string[]).length > 1 && (
                      <span className="clips-badge">
                        {((prog as unknown as Record<string, unknown>).syndicated_stations as string[]).length}{" "}
                        {translateUi(uiStrings, "stations_label", lang, "stations")}
                      </span>
                    )}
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
                </div>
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
                  <h3 className="program-card-title" title={titleTrunc.full}>
                    {isExpanded ? titleTrunc.full : titleTrunc.text}
                  </h3>
                  {subheading && (
                    <p className="program-card-sub" title={subheadingTrunc.full}>
                      {isExpanded ? subheadingTrunc.full : subheadingTrunc.text}
                    </p>
                  )}
                  {needsExpand && (
                    <button
                      type="button"
                      className="card-text-toggle"
                      aria-expanded={isExpanded}
                      onClick={(event) => {
                        event.stopPropagation();
                        setExpandedCards((current) => ({ ...current, [cardKey]: !isExpanded }));
                      }}
                    >
                      {isExpanded
                        ? translateUi(uiStrings, "less", lang, "Less")
                        : translateUi(uiStrings, "more", lang, "More")}
                    </button>
                  )}
                </div>
              </div>

              {isCurrent && <InlineTilePlayer />}
            </article>
          );
        })}
      </div>

      {remainingCount > 0 && (
        <div className="tags-load-more">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setVisibleCount((c) => c + TAGS_PAGE_SIZE)}
          >
            {translateUi(uiStrings, "show_more", lang, "Show more")} (+{Math.min(TAGS_PAGE_SIZE, remainingCount)} / {remainingCount})
          </button>
        </div>
      )}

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
