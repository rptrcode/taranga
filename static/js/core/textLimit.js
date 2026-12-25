/**
 * Shared card title/subheading truncation and expand/collapse helpers.
 * Limits are configured in config/ui_settings.yaml and applied live by SettingsView.
 */

export const DEFAULT_CARD_TEXT_LIMITS = {
  titleMaxChars: 60,
  subheadingMaxChars: 140,
  titleMaxLines: 2,
  subheadingMaxLines: 3,
};

let activeLimits = { ...DEFAULT_CARD_TEXT_LIMITS };
let activeLabels = { moreLabel: "More", lessLabel: "Less" };

function parseClampedInt(raw, fallback, min, max) {
  const num = Number.parseInt(String(raw ?? ""), 10);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, num));
}

export function parseCardTextLimits(settings = null) {
  const s = settings && typeof settings === "object" ? settings : {};
  return {
    titleMaxChars: parseClampedInt(s.card_title_max_chars, DEFAULT_CARD_TEXT_LIMITS.titleMaxChars, 20, 200),
    subheadingMaxChars: parseClampedInt(
      s.card_subheading_max_chars,
      DEFAULT_CARD_TEXT_LIMITS.subheadingMaxChars,
      40,
      500,
    ),
    titleMaxLines: parseClampedInt(s.card_title_max_lines, DEFAULT_CARD_TEXT_LIMITS.titleMaxLines, 1, 6),
    subheadingMaxLines: parseClampedInt(
      s.card_subheading_max_lines,
      DEFAULT_CARD_TEXT_LIMITS.subheadingMaxLines,
      1,
      10,
    ),
  };
}

export function setActiveCardTextLimits(limits) {
  activeLimits = { ...DEFAULT_CARD_TEXT_LIMITS, ...(limits || {}) };
}

export function getActiveCardTextLimits() {
  return { ...activeLimits };
}

export function setActiveCardTextLabels({ moreLabel = "More", lessLabel = "Less" } = {}) {
  activeLabels = {
    moreLabel: String(moreLabel || "More"),
    lessLabel: String(lessLabel || "Less"),
  };
}

export function getActiveCardTextLabels() {
  return { ...activeLabels };
}

/**
 * Truncate text cleanly at a word boundary when possible, appending an ellipsis.
 * @param {string} text
 * @param {number} maxChars
 * @returns {{ text: string, full: string, truncated: boolean }}
 */
export function truncateText(text, maxChars) {
  const full = String(text || "").trim();
  const limit = Number.isFinite(maxChars) && maxChars > 1 ? Math.floor(maxChars) : 0;
  if (!full || !limit || full.length <= limit) {
    return { text: full, full, truncated: false };
  }
  let slice = full.slice(0, limit - 1);
  const lastSpace = slice.lastIndexOf(" ");
  if (lastSpace >= Math.floor(limit * 0.6)) {
    slice = slice.slice(0, lastSpace);
  }
  const clean = slice.replace(/[\s,.;:\-–—]+$/u, "").trimEnd();
  return { text: `${clean || full.slice(0, limit - 1).trimEnd()}…`, full, truncated: true };
}

/**
 * Populate an element with a Text node holding truncated text (preserving sibling badges)
 * and return a toggle target when truncated.
 * @param {HTMLElement} el
 * @param {string} rawText
 * @param {number} maxChars
 * @returns {{ node: Text, short: string, full: string } | null}
 */
export function setTruncatedText(el, rawText, maxChars) {
  const info = truncateText(rawText, maxChars);
  const textNode = document.createTextNode(info.text);
  el.appendChild(textNode);
  if (info.truncated) {
    el.title = info.full;
    return { node: textNode, short: info.text, full: info.full };
  }
  return null;
}

/**
 * Build an inline More/Less toggle button for a card with truncated title/subheading.
 * @param {{
 *   card: HTMLElement,
 *   targets: Array<{ node: Text, short: string, full: string }>,
 *   moreLabel?: string,
 *   lessLabel?: string,
 * }} options
 * @returns {HTMLButtonElement}
 */
export function buildCardTextToggle({ card, targets, moreLabel, lessLabel }) {
  const labels = getActiveCardTextLabels();
  const moreText = moreLabel || labels.moreLabel;
  const lessText = lessLabel || labels.lessLabel;

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "card-text-toggle";
  btn.setAttribute("aria-expanded", "false");
  btn.textContent = moreText;
  btn.addEventListener("click", (event) => {
    event.stopPropagation();
    const expanded = !card.classList.contains("is-text-expanded");
    card.classList.toggle("is-text-expanded", expanded);
    btn.setAttribute("aria-expanded", String(expanded));
    btn.textContent = expanded ? lessText : moreText;
    for (const target of targets) {
      if (target?.node) {
        target.node.textContent = expanded ? target.full : target.short;
      }
    }
  });
  return btn;
}
