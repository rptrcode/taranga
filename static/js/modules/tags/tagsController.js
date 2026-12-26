/**
 * Controller for topic tags, auto-tag rules, preview, and single-date exclusions.
 */

import { resolveCarouselTopic } from "../../core/carouselTopics.js";
import { formatShortDate } from "../../core/dateFormat.js";
import {
  filterStrictTagDescriptors,
  filterStrictText,
  pickStrictLocalizedText,
  resolveStrictTagLabel,
} from "../../core/langFilter.js";
import { tagsApi } from "./tagsApi.js";

function makeProgramKey(stationId, scheduleDate, slotTime) {
  return `${String(stationId || "").trim()}|${String(scheduleDate || "").trim()}|${String(slotTime || "").trim()}`;
}

export class TagsController {
  constructor(
    view,
    {
      isAdmin,
      onChange,
      getLang,
      getTagTranslations,
      getCarouselTopics,
      getStationLabel,
      getUiStrings,
      getPlaybackSnapshot,
      getArchiveTracks,
      isFavorited,
    } = {},
  ) {
    this.view = view;
    this.isAdmin = isAdmin || (() => false);
    this.onChange = onChange || (() => {});
    this.getLang = getLang || (() => "kn");
    this.getTagTranslations = getTagTranslations || (() => ({}));
    this.getCarouselTopics = getCarouselTopics || (() => []);
    this.getStationLabel = getStationLabel || (() => "");
    this.getUiStrings = getUiStrings || (() => null);
    this.getPlaybackSnapshot = getPlaybackSnapshot || (() => null);
    this.getArchiveTracks = getArchiveTracks || (() => []);
    this.isFavorited = isFavorited || (() => false);
    this.tags = [];
    this.byProgram = {};
    this.activeTag = "";
    this.tagsCollapsed = false;
    this.activePrograms = [];
    this.rules = [];
    this.exclusions = [];
    this._lastInlinePlayerKey = "";
    this._pendingRowTagTarget = null;
    this._dialogEl = null;
    this._onOpenPanel = null;
  }

  _inlinePlayerKey(snapshot) {
    if (!snapshot || snapshot.mode !== "archive" || !snapshot.slotContext) return "";
    const { station_id, schedule_date, slot_time } = snapshot.slotContext;
    if (!station_id || !schedule_date || !slot_time) return "";
    return makeProgramKey(station_id, schedule_date, slot_time);
  }

  syncPlaybackState(snapshot) {
    const nextKey = this._inlinePlayerKey(snapshot);
    if (nextKey !== this._lastInlinePlayerKey) {
      this._renderActivePrograms();
      return;
    }
    if (nextKey) {
      this.view.updateInlinePlayer(snapshot);
    }
  }

  syncPlaybackProgress(snapshot) {
    if (this._lastInlinePlayerKey && this._inlinePlayerKey(snapshot) === this._lastInlinePlayerKey) {
      this.view.updateInlinePlayer(snapshot);
    }
  }

  showStatus(message) {
    this.view.renderStatus(message || "");
  }

  getProgramByKey(key) {
    if (!key) return null;
    return (
      this.activePrograms.find(
        (prog) => (prog.key || makeProgramKey(prog.station_id, prog.schedule_date, prog.slot_time)) === key,
      ) || null
    );
  }

  expandTags() {
    if (!this.tagsCollapsed) return false;
    this.tagsCollapsed = false;
    this._renderPills();
    return true;
  }

  refreshView() {
    this._renderPills();
    this._renderActivePrograms();
    if (this.exclusions.length) {
      this._renderExclusions();
    }
  }

  _buildDisplayTags() {
    const lang = this.getLang();
    const translations = this.getTagTranslations();
    const visible = [];
    for (const item of this.tags) {
      const playableCount =
        item.recorded_count !== undefined ? Number(item.recorded_count) : Number(item.count || 0);
      if (playableCount <= 0) continue;
      const label = resolveStrictTagLabel(item.tag, lang, translations);
      if (label) {
        visible.push({ ...item, label, count: playableCount });
      }
    }
    return visible;
  }

  _renderPills() {
    this.view.renderPills(this._buildDisplayTags(), this.activeTag, this.tags, {
      collapsed: Boolean(this.activeTag && this.tagsCollapsed),
    });
  }

  _renderActivePrograms() {
    const lang = this.getLang();
    const translations = this.getTagTranslations();
    const carouselTopics = this.getCarouselTopics();
    const snap = this.getPlaybackSnapshot();
    const playingKey = this._inlinePlayerKey(snap);
    let matchedKey = "";
    const mapped = this.activePrograms
      .filter((prog) => {
        const tracks = this.getArchiveTracks(prog);
        return Array.isArray(tracks) && tracks.length > 0;
      })
      .map((prog) => {
        const key = prog.key || makeProgramKey(prog.station_id, prog.schedule_date, prog.slot_time);
        const inlinePlayer = playingKey && key === playingKey ? snap : null;
        if (inlinePlayer) matchedKey = playingKey;
        return {
          ...prog,
          key,
          displayTitle: pickStrictLocalizedText(
            { kn: prog.program_kn, en: prog.program_en, rom: prog.program_rom },
            lang,
          ),
          stationLabel:
            this.getStationLabel(prog.station_id, lang) || filterStrictText(prog.station_name || "", lang),
          dateLabel: formatShortDate(prog.schedule_date, lang),
          displayTags: filterStrictTagDescriptors(prog.tags || [], lang, translations),
          isFavorited: Boolean(this.isFavorited(prog.station_id, prog.schedule_date, prog.slot_time)),
          hasTracks: true,
          noRecordingLabel: "",
          inlinePlayer,
          topic: resolveCarouselTopic(
            {
              program_kn: prog.program_kn,
              program_en: prog.program_en,
              program_rom: prog.program_rom,
              tags: prog.tags || [],
            },
            carouselTopics,
            lang,
          ),
        };
      });
    this._lastInlinePlayerKey = matchedKey;
    this.view.renderPrograms(mapped, {
      isAdmin: this.isAdmin(),
      hasActiveTag: Boolean(this.activeTag),
    });
  }

  _renderExclusions() {
    const lang = this.getLang();
    const mapped = this.exclusions.map((ex) => ({
      ...ex,
      dateLabel: formatShortDate(ex.schedule_date, lang),
    }));
    this.view.renderExclusions(mapped);
  }

  getTagsForProgram(stationId, scheduleDate, slotTime) {
    const key = `${String(stationId || "").trim()}|${String(scheduleDate || "").trim()}|${String(slotTime || "").trim()}`;
    return Array.isArray(this.byProgram[key]) ? this.byProgram[key] : [];
  }

  async init() {
    await this.refreshTags();
  }

  async refreshTags() {
    const data = await tagsApi.listTags();
    this.tags = Array.isArray(data?.tags) ? data.tags : [];
    this.byProgram = data?.by_program || {};
    this._renderPills();
    if (this.activeTag) {
      await this._loadActivePrograms(this.activeTag);
    }
    this.onChange();
  }

  async addTagsToProgram(payload) {
    const res = await tagsApi.addTags(payload);
    await this.refreshTags();
    return res;
  }

  async _loadActivePrograms(tag) {
    const data = await tagsApi.listTaggedPrograms(tag);
    this.activePrograms = Array.isArray(data?.programs) ? data.programs : [];
    this._renderActivePrograms();
  }

  async selectTag(tag, { toggleIfActive = true } = {}) {
    if (!tag) {
      this.activeTag = "";
      this.tagsCollapsed = false;
      this.activePrograms = [];
      this.view.renderStatus("");
      this._renderPills();
      this._renderActivePrograms();
      return;
    }
    if (toggleIfActive && this.activeTag === tag) {
      this.tagsCollapsed = !this.tagsCollapsed;
      this._renderPills();
      return;
    }
    this.activeTag = tag;
    this.tagsCollapsed = true;
    this.view.renderStatus("");
    this._renderPills();
    await this._loadActivePrograms(tag);
  }

  async refreshAdminData() {
    if (!this.isAdmin()) return;
    const [rulesRes, exclRes] = await Promise.all([
      tagsApi.listRules(),
      tagsApi.listExclusions(),
    ]);
    this.rules = rulesRes?.rules || [];
    this.exclusions = exclRes?.exclusions || [];
    this.view.renderRules(this.rules);
    this._renderExclusions();
  }

  async removeTagFromProgram({ station_id, schedule_date, slot_time, tag }) {
    await tagsApi.deleteTag({ station_id, schedule_date, slot_time, tag });
    await this.refreshTags();
    await this.refreshAdminData();
  }

  async previewRule(payload) {
    const res = await tagsApi.previewRule(payload);
    this.view.renderStatus(`Preview: ${res.match_count ?? 0} matching broadcast(s).`);
    return res;
  }

  async createRule(payload) {
    await tagsApi.createRule(payload);
    this.view.renderStatus(`Created rule for "${payload.tag}".`);
    await this.refreshTags();
    await this.refreshAdminData();
  }

  async deleteRule(ruleId) {
    await tagsApi.deleteRule(ruleId);
    this.view.renderStatus(`Deleted rule #${ruleId}.`);
    await this.refreshTags();
    await this.refreshAdminData();
  }

  async deleteExclusion(exclusionId) {
    await tagsApi.deleteExclusion(exclusionId);
    this.view.renderStatus(`Restored exclusion #${exclusionId}.`);
    await this.refreshTags();
    await this.refreshAdminData();
  }

  async cleanupExclusions() {
    const res = await tagsApi.cleanupExclusions();
    this.view.renderStatus(`Cleaned ${res.removed ?? 0} stale exclusion(s).`);
    await this.refreshAdminData();
  }

  async renameTag(oldTag, newTag) {
    const res = await tagsApi.renameTag(oldTag, newTag);
    this.view.renderStatus(
      `Renamed "${oldTag}" → "${newTag}" (${res.programs_updated ?? 0} programs, ${res.rules_updated ?? 0} rules).`,
    );
    if (this.activeTag.toLowerCase() === oldTag.toLowerCase()) {
      this.activeTag = newTag;
    }
    await this.refreshTags();
    await this.refreshAdminData();
  }

  openRowTagModal(meta) {
    if (!meta) return;
    this._pendingRowTagTarget = meta;
    const dateLabel = formatShortDate(meta.date, this.getLang());
    this.view.openRowTagDialog(`${meta.stationName} · ${dateLabel} ${meta.time} — ${meta.heading}`);
  }

  async openTagFilter(tagName) {
    if (this._onOpenPanel) this._onOpenPanel();
    else this._dialogEl?.showModal();
    await Promise.all([
      this.selectTag(tagName || "", { toggleIfActive: false }),
      this.refreshAdminData(),
    ]);
  }

  /**
   * Wire Tags canvas toggle, filter pills, tile playback, inline player controls,
   * tag removal, auto-tag rule form, exclusions, and row-tag modal.
   */
  bindEvents(
    dom,
    { onTogglePanel, onOpenPanel, isPanelOpen, onPlayProgram, onToggleFavorite, onInlinePlayerAction } = {},
  ) {
    this._dialogEl = dom.dialogEl || null;
    this._onOpenPanel = onOpenPanel || null;
    const readRuleForm = () => ({
      tag: dom.ruleTagInput?.value.trim() || "",
      keywords: dom.ruleKeywordsInput?.value.trim() || "",
      station_id: dom.ruleStationInput?.value.trim() || "",
      slot_time: dom.ruleTimeInput?.value.trim() || "",
    });

    dom.openBtn?.addEventListener("click", async () => {
      if (isPanelOpen?.() && this.tagsCollapsed) {
        this.expandTags();
        return;
      }
      if (onTogglePanel) {
        const opened = onTogglePanel();
        if (!opened) return;
      } else {
        dom.dialogEl?.showModal();
      }
      try {
        await this.refreshTags();
        await this.refreshAdminData();
      } catch (err) {
        console.warn("Failed to load tags data:", err);
        this.view.renderStatus(err?.message || "Failed to load tags.");
      }
    });
    dom.closeBtn?.addEventListener("click", () => dom.dialogEl?.close());
    dom.pillsEl?.addEventListener("click", (event) => {
      const btn = event.target.closest("button[data-tag-filter]");
      if (btn) {
        this.selectTag(btn.dataset.tagFilter).catch((err) => {
          console.warn("Failed to load tagged programs:", err);
          this.view.renderStatus(err?.message || "Failed to load tagged programs.");
        });
      }
    });
    dom.programsEl?.addEventListener("click", (event) => {
      const inlineBtn = event.target.closest("[data-inline-player-action]");
      if (inlineBtn) {
        event.stopPropagation();
        onInlinePlayerAction?.({
          action: inlineBtn.dataset.inlinePlayerAction,
          trackIndex:
            inlineBtn.dataset.trackIndex !== undefined ? Number(inlineBtn.dataset.trackIndex) : undefined,
        });
        return;
      }
      if (event.target.closest(".inline-card-player")) {
        event.stopPropagation();
        return;
      }
      const favBtn = event.target.closest("button[data-tag-favorite-key]");
      if (favBtn) {
        event.stopPropagation();
        const prog = this.getProgramByKey(favBtn.dataset.tagFavoriteKey);
        if (prog && onToggleFavorite) {
          onToggleFavorite(prog);
        }
        return;
      }
      const btn = event.target.closest("button[data-tag-remove]");
      if (btn) {
        event.stopPropagation();
        this.removeTagFromProgram({
          station_id: btn.dataset.stationId,
          schedule_date: btn.dataset.scheduleDate,
          slot_time: btn.dataset.slotTime,
          tag: btn.dataset.tagRemove,
        }).catch((err) => this.view.renderStatus(err?.message || "Failed to remove tag."));
        return;
      }
      const card = event.target.closest("[data-tag-program-key]");
      if (!card) return;
      const prog = this.getProgramByKey(card.dataset.tagProgramKey);
      if (prog && onPlayProgram) {
        onPlayProgram(prog);
      }
    });
    dom.programsEl?.addEventListener("change", (event) => {
      const seekEl = event.target.closest(".inline-player-seek");
      if (!seekEl) return;
      event.stopPropagation();
      onInlinePlayerAction?.({ action: "seek", value: Number(seekEl.value) });
    });
    dom.rulePreviewBtn?.addEventListener("click", () => {
      this.previewRule(readRuleForm()).catch((err) => {
        this.view.renderStatus(err?.message || "Preview failed.");
      });
    });
    dom.ruleForm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        await this.createRule(readRuleForm());
        dom.ruleForm.reset();
      } catch (err) {
        this.view.renderStatus(err?.message || "Failed to create rule.");
      }
    });
    dom.rulesListEl?.addEventListener("click", (event) => {
      const btn = event.target.closest("button[data-delete-rule-id]");
      if (btn) {
        this.deleteRule(Number(btn.dataset.deleteRuleId)).catch((err) => {
          this.view.renderStatus(err?.message || "Failed to delete rule.");
        });
      }
    });
    dom.exclusionsListEl?.addEventListener("click", (event) => {
      const btn = event.target.closest("button[data-delete-exclusion-id]");
      if (btn) {
        this.deleteExclusion(Number(btn.dataset.deleteExclusionId)).catch((err) => {
          this.view.renderStatus(err?.message || "Failed to restore exclusion.");
        });
      }
    });
    dom.exclusionsCleanupBtn?.addEventListener("click", () => {
      this.cleanupExclusions().catch((err) => {
        this.view.renderStatus(err?.message || "Cleanup failed.");
      });
    });
    dom.rowTagCancelBtn?.addEventListener("click", () => this.view.closeRowTagDialog());
    dom.rowTagForm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const target = this._pendingRowTagTarget;
      if (!target) return;
      const rawTag = dom.rowTagInput?.value.trim() || "";
      if (!rawTag) return;
      this.view.renderRowTagError("");
      try {
        await this.addTagsToProgram({
          station_id: target.stationId,
          station_name: target.stationName,
          schedule_date: target.date,
          slot_time: target.time,
          tag: rawTag,
          program_kn: target.programKn || target.heading,
          program_en: target.programEn,
          archive_files: (target.tracks || []).map((t) => ({ rel_path: t.relPath, filename: t.label })),
        });
        this.view.closeRowTagDialog();
      } catch (err) {
        this.view.renderRowTagError(err?.message || "Failed to add tag.");
      }
    });
  }
}
