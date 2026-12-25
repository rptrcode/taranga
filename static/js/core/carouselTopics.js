/**
 * Shared carousel topic matching & card styling helper (domain-agnostic UI utility).
 * Matches against all available multilingual fields (kn/en/rom) and tags so cards
 * resolve consistent topic icons regardless of the active UI language.
 */

import { resolveStrictTopicLabel } from "./langFilter.js";

function collectTextParts(sources) {
  if (!sources || typeof sources !== "object") return [];
  const parts = [];
  const push = (val) => {
    if (typeof val === "string" && val.trim()) parts.push(val.trim());
  };

  push(sources.heading);
  push(sources.subheading);
  push(sources.title);
  push(sources.program_kn);
  push(sources.program_en);
  push(sources.program_rom);

  const prog = sources.program;
  if (typeof prog === "string") {
    push(prog);
  } else if (prog && typeof prog === "object") {
    push(prog.kn);
    push(prog.en);
    push(prog.rom);
  }

  if (Array.isArray(sources.tags)) {
    for (const tag of sources.tags) {
      if (typeof tag === "string") push(tag);
      else if (tag && typeof tag === "object") {
        push(tag.canonical);
        push(tag.label);
      }
    }
  }
  return parts;
}

export function resolveCarouselTopic(sources, carouselTopics, lang = "kn") {
  if (!Array.isArray(carouselTopics) || !carouselTopics.length) return null;
  const haystack = collectTextParts(sources).join(" ").toLowerCase();
  let fallback = null;

  for (const topic of carouselTopics) {
    if (!topic || !topic.id) continue;
    if (topic.id === "default") {
      fallback = topic;
      continue;
    }
    const keywords = Array.isArray(topic.keywords) ? topic.keywords : [];
    if (keywords.some((kw) => kw && haystack.includes(String(kw).toLowerCase()))) {
      return {
        ...topic,
        displayLabel: resolveStrictTopicLabel(topic, lang),
      };
    }
  }

  if (!fallback) return null;
  return {
    ...fallback,
    displayLabel: resolveStrictTopicLabel(fallback, lang),
  };
}

export function applyCardTopic(card, topic) {
  if (!card || !topic || typeof topic !== "object") return;
  if (topic.id) card.dataset.topic = topic.id;
  if (topic.accent) card.style.setProperty("--topic-accent", topic.accent);
  if (topic.icon_svg) card.style.setProperty("--topic-icon", `url("${topic.icon_svg}")`);
}
