import React from "react";
import type { CarouselTopic, UiLang } from "./types";
import type { ResolvedCarouselTopic } from "./uiHelpers";
import { translateUi } from "./uiHelpers";

export interface TopicBucket<T> {
  id: string;
  label: string;
  accent?: string;
  items: T[];
}

export function buildTopicBuckets<T>(
  items: T[],
  getTopic: (item: T) => ResolvedCarouselTopic | null,
  carouselTopics: CarouselTopic[],
  lang: UiLang,
): TopicBucket<T>[] {
  const map = new Map<string, TopicBucket<T>>();
  const orderIndex = new Map<string, number>();
  carouselTopics.forEach((t, idx) => {
    if (t?.id) orderIndex.set(t.id, idx);
  });

  const otherLabel = lang === "kn" ? "ಇತರೆ" : "Other";

  for (const item of items) {
    const resolved = getTopic(item);
    const id = resolved?.id || "other";
    const label = resolved?.displayLabel || otherLabel;
    const accent = resolved?.accent;
    const existing = map.get(id);
    if (existing) {
      existing.items.push(item);
    } else {
      map.set(id, { id, label, accent, items: [item] });
    }
  }

  return Array.from(map.values()).sort((a, b) => {
    const ia = orderIndex.has(a.id) ? (orderIndex.get(a.id) as number) : 9999;
    const ib = orderIndex.has(b.id) ? (orderIndex.get(b.id) as number) : 9999;
    if (ia !== ib) return ia - ib;
    return b.items.length - a.items.length;
  });
}

interface TopicFilterBarProps<T> {
  buckets: TopicBucket<T>[];
  totalCount: number;
  selectedTopicId: string;
  onSelectTopic: (topicId: string) => void;
  groupByTopic: boolean;
  onToggleGroupByTopic: () => void;
  uiStrings: Record<string, Record<string, string | undefined>>;
  lang: UiLang;
  ariaLabel?: string;
}

export function TopicFilterBar<T>({
  buckets,
  totalCount,
  selectedTopicId,
  onSelectTopic,
  groupByTopic,
  onToggleGroupByTopic,
  uiStrings,
  lang,
  ariaLabel = "Filter or group by topic",
}: TopicFilterBarProps<T>): React.ReactElement | null {
  if (buckets.length === 0) return null;

  return (
    <div className="topic-filter-bar" role="region" aria-label={ariaLabel}>
      <div className="topic-filter-strip">
        <button
          type="button"
          className={`regulars-chip topic-group-toggle${groupByTopic ? " is-active" : ""}`}
          aria-pressed={groupByTopic}
          onClick={onToggleGroupByTopic}
        >
          {translateUi(uiStrings, "by_topic", lang, lang === "kn" ? "ವಿಷಯವಾರು" : "By topic")}
        </button>

        {buckets.length > 1 && (
          <>
            <button
              type="button"
              className={`regulars-chip regulars-chip-subtle${selectedTopicId === "" ? " is-active" : ""}`}
              aria-pressed={selectedTopicId === ""}
              onClick={() => onSelectTopic("")}
            >
              {translateUi(uiStrings, "all_topics", lang, lang === "kn" ? "ಎಲ್ಲಾ ವಿಷಯಗಳು" : "All topics")} ({totalCount})
            </button>

            {buckets.map((bucket) => {
              const active = selectedTopicId === bucket.id;
              return (
                <button
                  key={bucket.id}
                  type="button"
                  className={`regulars-chip regulars-chip-subtle topic-chip${active ? " is-active" : ""}`}
                  aria-pressed={active}
                  style={
                    bucket.accent
                      ? ({ "--topic-accent": bucket.accent } as React.CSSProperties)
                      : undefined
                  }
                  onClick={() => onSelectTopic(active ? "" : bucket.id)}
                >
                  <span className="topic-chip-dot" aria-hidden="true" />
                  <span>{bucket.label}</span>
                  <span className="topic-chip-count">({bucket.items.length})</span>
                </button>
              );
            })}
          </>
        )}
      </div>
    </div>
  );
}
