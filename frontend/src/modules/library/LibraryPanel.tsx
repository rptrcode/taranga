import React from "react";
import type { LibraryTab } from "../../core/types";
import { translateUi } from "../../core/uiHelpers";
import { FavoritesPanel } from "../favorites/FavoritesPanel";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { HistoryPanel } from "../history/HistoryPanel";
import { usePlayerStore } from "../player/playerStore";
import { RemindersPanel } from "../reminders/RemindersPanel";
import { useRemindersStore } from "../reminders/remindersStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";

interface LibraryPanelProps {
  activeTab: LibraryTab;
  onSelectTab: (tab: LibraryTab) => void;
}

export const LibraryPanel: React.FC<LibraryPanelProps> = ({ activeTab, onSelectTab }) => {
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const lang = useSettingsStore((s) => s.lang);
  const favoritesCount = useFavoritesStore((s) => s.items.length);
  const historyCount = usePlayerStore((s) => s.history.length);
  const remindersCount = useRemindersStore((s) => s.items.length);

  const tabs: Array<{ id: LibraryTab; label: string; count: number }> = [
    { id: "favorites", label: translateUi(uiStrings, "favorites", lang, "Favorites"), count: favoritesCount },
    { id: "history", label: translateUi(uiStrings, "recent", lang, "Recent"), count: historyCount },
    { id: "reminders", label: translateUi(uiStrings, "reminders", lang, "Reminders"), count: remindersCount },
  ];

  return (
    <div id="library-panel" className="library-shell">
      <div
        className="library-tabs"
        role="tablist"
        aria-label={translateUi(uiStrings, "favorites", lang, "Favorites")}
      >
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            className={`library-tab-btn${activeTab === tab.id ? " is-active" : ""}`}
            onClick={() => onSelectTab(tab.id)}
          >
            <span>{tab.label}</span>
            {tab.count > 0 && <span className="nav-badge">{tab.count}</span>}
          </button>
        ))}
      </div>

      {activeTab === "favorites" && <FavoritesPanel />}
      {activeTab === "history" && <HistoryPanel />}
      {activeTab === "reminders" && <RemindersPanel />}
    </div>
  );
};
