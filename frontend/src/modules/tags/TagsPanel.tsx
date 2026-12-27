import React, { useEffect, useState } from "react";
import { AppDialog } from "../../core/AppDialog";
import { formatShortDate } from "../../core/dateFormat";
import { pickStrictLocalizedText, resolveStrictTagLabel } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { translateUi } from "../../core/uiHelpers";
import { useAuthStore } from "../auth/authStore";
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
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const tagTranslations = useSchedulesStore((s) => s.tagTranslations);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const showToast = useToastStore((s) => s.showToast);

  const [ruleTag, setRuleTag] = useState("");
  const [ruleKeywords, setRuleKeywords] = useState("");
  const [ruleStation, setRuleStation] = useState("");
  const [ruleTime, setRuleTime] = useState("");

  useEffect(() => {
    void loadTags();
    if (isAdmin) void loadAdminData();
  }, [loadTags, loadAdminData, isAdmin]);

  return (
    <section id="tags-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          {translateUi(uiStrings, "topic_tags", lang, "Topic Tags")} ({tags.length})
        </h2>
      </div>
      {loading && <p className="status-inline">Loading…</p>}
      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}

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
              onClick={() => void selectTag(t.tag)}
            >
              {label || t.tag} ({t.count})
            </button>
          );
        })}
      </div>

      <div id="tags-programs" className="tags-programs">
        {programs.map((prog, idx) => {
          const title =
            pickStrictLocalizedText(prog.program, lang) ||
            (lang === "kn" ? prog.program_kn || prog.program_en : prog.program_en || prog.program_kn) ||
            prog.slot_time;
          const recs = prog.archive_files || [];
          return (
            <article key={`${prog.station_id}-${prog.schedule_date}-${prog.slot_time}-${idx}`} className="favorite-item">
              <div>
                <strong>{title}</strong>
                <div className="status-inline">
                  {getStationLabel(prog.station_id, lang)} · {formatShortDate(prog.schedule_date, lang)} · {prog.slot_time}
                </div>
              </div>
              {recs.length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() =>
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
                    )
                  }
                >
                  ▶
                </button>
              )}
            </article>
          );
        })}
      </div>

      {isAdmin && (
        <section className="tags-admin-section">
          <h3>Auto-Tag Rules</h3>
          <form
            className="tag-rule-form"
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
            <input
              type="text"
              className="control"
              placeholder="Tag name"
              value={ruleTag}
              onChange={(e) => setRuleTag(e.target.value)}
              required
            />
            <input
              type="text"
              className="control"
              placeholder="Keywords (comma-separated)"
              value={ruleKeywords}
              onChange={(e) => setRuleKeywords(e.target.value)}
            />
            <input
              type="text"
              className="control"
              placeholder="Station ID (optional)"
              value={ruleStation}
              onChange={(e) => setRuleStation(e.target.value)}
            />
            <input
              type="text"
              className="control"
              placeholder="HH:MM (optional)"
              value={ruleTime}
              onChange={(e) => setRuleTime(e.target.value)}
            />
            <button
              type="button"
              className="btn"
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
              Preview
            </button>
            <button type="submit" className="btn btn-primary">
              Add Rule
            </button>
          </form>

          <div className="tags-rules-list">
            {rules.map((r) => (
              <div key={r.id} className="favorite-item">
                <span>
                  <strong>{r.tag}</strong>: {r.keywords} {r.station_id ? `(${r.station_id})` : ""} {r.slot_time || ""}
                </span>
                <button type="button" className="btn btn-sm btn-danger" onClick={() => void deleteRule(r.id)}>
                  Delete
                </button>
              </div>
            ))}
          </div>

          <div className="dialog-header">
            <h3>Single-Date Exclusions ({exclusions.length})</h3>
            <button type="button" className="btn" onClick={() => void cleanupExclusions()}>
              Clean stale
            </button>
          </div>
          <div className="tags-rules-list">
            {exclusions.map((ex) => (
              <div key={ex.id} className="favorite-item">
                <span>
                  {ex.station_id} · {ex.schedule_date} {ex.slot_time} — <strong>{ex.tag}</strong>
                </span>
                <button type="button" className="btn btn-sm btn-danger" onClick={() => void deleteExclusion(ex.id)}>
                  Remove
                </button>
              </div>
            ))}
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
