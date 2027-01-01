import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { useFavoritesStore } from "../modules/favorites/favoritesStore";
import { usePlayerStore } from "../modules/player/playerStore";
import { useRegularProgramsStore } from "../modules/regular_programs/regularProgramsStore";
import { TranscriptsDialog } from "../modules/schedules/ScheduleModals";
import { useSchedulesStore } from "../modules/schedules/schedulesStore";
import { useTagsStore } from "../modules/tags/tagsStore";

function mockFetchForApp() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : input.toString();
    const jsonResp = (data: unknown) =>
      new Response(JSON.stringify(data), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

    if (url.startsWith("/api/admin/session")) return jsonResp({ configured: true, authenticated: false });
    if (url.startsWith("/api/settings")) return jsonResp({ settings: { theme: "dark", station_name_language: "english" } });
    if (url.startsWith("/data/stations.json")) {
      return jsonResp({
        stations: [
          { id: "AIR_Mysuru", name: "AIR Mysuru", name_kn: "ಆಕಾಶವಾಣಿ ಮೈಸೂರು", live_stream_url: "https://example.test/mysuru.mp3" },
          { id: "AIR_Dharwad", name: "AIR Dharwad", name_kn: "ಆಕಾಶವಾಣಿ ಧಾರವಾಡ", live_stream_url: "https://example.test/dharwad.mp3" },
        ],
      });
    }
    if (url.startsWith("/data/AIR_Dharwad.json")) {
      return jsonResp({
        station: { id: "AIR_Dharwad", name: "AIR Dharwad" },
        days: {},
      });
    }
    if (url.startsWith("/data/AIR_Mysuru.json")) {
      return jsonResp({
        station: { id: "AIR_Mysuru", name: "AIR Mysuru" },
        days: {
          "2026-12-20": {
            date: "2026-12-20",
            slots: [
              {
                time: "06:30",
                program: { kn: "ಭಕ್ತಿಗೀತೆ", en: "Devotional Songs" },
                archive_files: ["AIR_Mysuru/2026-12-20/06-30.m4a"],
              },
            ],
          },
          "2099-01-01": {
            date: "2099-01-01",
            slots: [
              {
                time: "12:00",
                program: { kn: "ಭವಿಷ್ಯದ ಕಾರ್ಯಕ್ರಮ", en: "Future Program" },
                archive_files: [],
              },
            ],
          },
        },
      });
    }
    if (url.startsWith("/api/program-catalog")) {
      return jsonResp({
        carousel_topics: [
          { id: "bhakti", label: "Bhakti & Devotional", label_kn: "ಭಕ್ತಿ", accent: "#e08e0b", keywords: ["chintana", "devotional"] },
          { id: "news", label: "News & Bulletins", label_kn: "ಸುದ್ದಿ", accent: "#3b82f6", keywords: ["samachara", "news"] },
          { id: "music", label: "Music & Film Songs", label_kn: "ಸಂಗೀತ", accent: "#ec4899", keywords: ["music", "songs"] },
        ],
        tag_translations: { "ವನಿತಾ ವಿಹಾರ": { kn: "ವನಿತಾ ವಿಹಾರ", en: "Vanitha Vihara" } },
        ui_strings: {
          kn: {
            favorites: "ಮೆಚ್ಚಿನವು",
            quick_controls: "ತ್ವರಿತ ನಿಯಂತ್ರಣಗಳು",
            language_label: "ಭಾಷೆ",
            close: "ಮುಚ್ಚಿ",
            theme_mode: "ಥೀಮ್ ಮೋಡ್",
            theme_style: "ಥೀಮ್ ಶೈಲಿ",
            style_vivid: "ವಿವಿಡ್",
            style_aurora: "ಅರೋರಾ",
            text_size: "ಪಠ್ಯದ ಗಾತ್ರ",
            listener_shortcuts: "ಕೇಳುಗ ಮತ್ತು ಕೀಬೋರ್ಡ್ ಶಾರ್ಟ್‌ಕಟ್‌ಗಳು",
            admin_tools: "ನಿರ್ವಾಹಕ ಸಾಧನಗಳು",
          },
          en: { favorites: "Favorites", quick_controls: "Quick Controls", language_label: "Language" },
        },
      });
    }
    if (url.startsWith("/api/schedules/on-now")) {
      return jsonResp({
        time: "06:45",
        stations: [{
          station_id: "AIR_Mysuru",
          current: { time: "06:30", kn: "ವಾರ್ತೆಗಳು", en: "News", subheading: { en: "Morning bulletin" } },
          next: { time: "07:00", rom: "Sangeetha", subheading: { en: "Classical concert" } },
        }],
      });
    }
    if (url.startsWith("/api/regular-programs")) {
      return jsonResp({
        programs: [
          {
            station_id: "AIR_Mysuru",
            time: "06:30",
            program: { kn: "ಚಿಂತನ", en: "Chintana" },
            weekdays: [],
            yaml_configured: true,
            recorded_days_count: 10,
            episodes: [
              { date: "2026-12-20", time: "06:30", archive_files: ["AIR_Mysuru/2026-12-20/06-30.m4a"] },
              { date: "2026-12-19", time: "06:30", archive_files: [] },
            ],
          },
          {
            station_id: "AIR_Mysuru",
            time: "07:15",
            program: { kn: "ಜೀವನ ಜೋಪಾನ", en: "Jeevana Jopana" },
            weekdays: ["Monday"],
            yaml_configured: true,
            recorded_days_count: 2,
          },
          {
            station_id: "AIR_Mysuru",
            time: "09:00",
            program: { kn: "ವನಿತಾ ವಿಹಾರ", en: "Vanitha Vihara" },
            weekdays: ["Wednesday", "Friday"],
            yaml_configured: false,
            recorded_days_count: 3,
          },
        ],
      });
    }
    if (url.startsWith("/api/reminders")) return jsonResp({ reminders: [] });
    if (url.startsWith("/api/tags/programs")) {
      return jsonResp({
        programs: [
          {
            station_id: "AIR_Mysuru",
            schedule_date: "2026-12-27",
            slot_time: "18:40",
            program: { kn: "ಪ್ರದೇಶ ಸಮಾಚಾರ", en: "Pradesha Samachara" },
            program_en: "Pradesha Samachara",
            heading: { kn: "ಪ್ರದೇಶ ಸಮಾಚಾರ", en: "Regional News" },
            subheading: { kn: "ಬೆಳಗಿನ ಪ್ರಾದೇಶಿಕ ಸುದ್ದಿ", en: "Morning regional bulletin" },
            archive_files: ["AIR_Mysuru/2026-12-27/18-40.m4a"],
          },
          {
            station_id: "AIR_Dharwad",
            schedule_date: "2026-12-27",
            slot_time: "14:30",
            program: { kn: "ಪ್ರದೇಶ ಸಮಾಚಾರ", en: "Pradesha Samachara" },
            program_en: "Pradesha Samachara",
            archive_files: [],
          },
        ],
      });
    }
    if (url.startsWith("/api/tags")) {
      return jsonResp({
        tags: [
          { tag: "ವನಿತಾ ವಿಹಾರ", count: 255 },
          { tag: "Health", count: 3 },
          { tag: "Pradesha Samachara", count: 2 },
          { tag: "Music", count: 5 },
        ],
      });
    }
    if (url.startsWith("/api/schedules/search")) {
      return jsonResp({
        results: [
          {
            station_id: "AIR_Mysuru",
            schedule_date: "2026-12-20",
            slot_time: "06:30",
            program: { kn: "ಭಕ್ತಿಗೀತೆ", en: "Devotional Songs" },
            archive_files: ["AIR_Mysuru/2026-12-20/06-30.m4a"],
          },
        ],
      });
    }
    if (url.startsWith("/api/schedules/transcript-search")) {
      return jsonResp({
        results: [
          {
            station_id: "AIR_Mysuru",
            date: "2026-12-20",
            time: "06:35",
            program_en: "Devotional Hymn",
            snippet: "Morning devotional hymn transcript",
            archive_files: ["Week51/201226_Sunday/AIR_Mysuru/0600_201226_60m.m4a"],
          },
          {
            station_id: "AIR_Mysuru",
            date: "2026-12-20",
            time: "18:15",
            program_en: "Evening Devotional",
            snippet: "Evening devotional hymn transcript",
            archive_files: ["Week51/201226_Sunday/AIR_Mysuru/1800_201226_60m.m4a"],
          },
        ],
      });
    }
    if (url.startsWith("/api/capture/status")) {
      return jsonResp({
        available: true,
        shravana_active: true,
        capturing_count: 12,
        total_stations: 12,
        checked_at: "2026-12-29T07:50:00Z",
      });
    }
    if (url.startsWith("/api/presence")) return jsonResp({ active_listeners: 1 });
    return jsonResp({});
  });
}

describe("App shell", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
    window.history.replaceState({}, "", "/");
    useSchedulesStore.setState({ activeStationId: "", activeDate: "", focusedSlotTime: "", scheduleCache: {} });
    useRegularProgramsStore.setState({ groups: [], loading: false, error: "" });
    useTagsStore.setState({ tags: [], activeTag: "", programs: [], loading: false, statusText: "" });
    usePlayerStore.setState({
      mode: "idle",
      isPlaying: false,
      isBuffering: false,
      autoplayBlocked: false,
      stationId: "",
      date: "",
      time: "",
    });
  });

  it("hydrates stations, renders schedule carousel card, and switches Favorites tabs", async () => {
    mockFetchForApp();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Devotional Songs")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Favorites/i }));
    expect(await screen.findByText(/Personal Favorites/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /Recent/i }));
    expect(screen.getByText("Recently Played")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /Reminders/i }));
    expect(screen.getByText("Program Reminders")).toBeInTheDocument();
    expect(screen.queryByLabelText("Calendar feed URL")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Calendar Sync/i }));
    expect(screen.getByLabelText("Calendar feed URL")).toBeInTheDocument();
  });

  it("shows a dismissible completion summary after a UI reload", async () => {
    window.localStorage.setItem("taranga-ui-reload-complete", "1");
    mockFetchForApp();

    render(<App />);

    expect(screen.getByText(/UI reload complete\. The updated version is now active\./)).toBeInTheDocument();
    expect(window.localStorage.getItem("taranga-ui-reload-complete")).toBe("1");
    fireEvent.click(screen.getByRole("button", { name: "Dismiss UI reload confirmation" }));
    expect(screen.queryByText(/UI reload complete/)).not.toBeInTheDocument();
    expect(window.localStorage.getItem("taranga-ui-reload-complete")).toBeNull();
  });

  it("orders navigation tabs and places language switching in Quick Controls", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");

    const nav = screen.getByRole("navigation", { name: "Views" });
    expect(Array.from(nav.querySelectorAll(".nav-label")).map((label) => label.textContent)).toEqual([
      "Regulars",
      "Tags",
      "Favorites",
      "On Now",
      "Search",
    ]);
    expect(screen.queryByRole("button", { name: "ಕನ್ನಡ" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Quick Controls" }));
    fireEvent.click(screen.getByRole("button", { name: "ಕನ್ನಡ" }));

    expect(await screen.findByRole("button", { name: "ಮೆಚ್ಚಿನವು" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "ತ್ವರಿತ ನಿಯಂತ್ರಣಗಳು" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "ಮುಚ್ಚಿ" })).toBeInTheDocument();
    expect(screen.getByText("ಥೀಮ್ ಮೋಡ್")).toBeInTheDocument();
    expect(screen.getByText("ಥೀಮ್ ಶೈಲಿ")).toBeInTheDocument();
    expect(screen.getByText("ಪಠ್ಯದ ಗಾತ್ರ")).toBeInTheDocument();
    expect(screen.getByText("ಕೇಳುಗ ಮತ್ತು ಕೀಬೋರ್ಡ್ ಶಾರ್ಟ್‌ಕಟ್‌ಗಳು")).toBeInTheDocument();
    expect(screen.getByText("ನಿರ್ವಾಹಕ ಸಾಧನಗಳು")).toBeInTheDocument();
  });

  it("searches across programs, spoken transcripts, regulars, and tags on the unified Search page", async () => {
    mockFetchForApp();
    render(<App />);

    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    const input = await screen.findByRole("searchbox", { name: "Search" });
    fireEvent.change(input, { target: { value: "devotional" } });
    fireEvent.submit(input.closest("form")!);

    expect(await screen.findByText("Morning devotional hymn transcript")).toBeInTheDocument();
    expect(screen.getByText("Devotional Songs")).toBeInTheDocument();
    expect(screen.getByText(/20 Dec · 06:35/)).toBeInTheDocument();
    expect(screen.getByText("Devotional Hymn")).toBeInTheDocument();

    // Clicking one transcript hit highlights only that card and starts at 06:35:00 (not 06:00:00)
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
    fireEvent.click(screen.getByText("Morning devotional hymn transcript").closest("article")!);
    await waitFor(() => {
      expect(screen.getAllByLabelText("Inline audio controls")).toHaveLength(1);
    });
    expect(screen.getByText("06:35:00")).toBeInTheDocument();

    // Instant client-side match for Regulars & Tags
    fireEvent.change(input, { target: { value: "vanitha" } });
    expect(await screen.findByText("Vanitha Vihara")).toBeInTheDocument();
  });

  it("renders current and upcoming program titles and details from the On Now API", async () => {
    mockFetchForApp();
    render(<App />);

    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: "On Now" }));

    expect(await screen.findByText("News")).toBeInTheDocument();
    expect(screen.getByText("Morning bulletin")).toBeInTheDocument();
    expect(screen.getByText("Sangeetha")).toBeInTheDocument();
    expect(screen.getByText("Classical concert")).toBeInTheDocument();
    expect(await screen.findByText(/12 \/ 12 streams capturing/i)).toBeInTheDocument();
  });

  it("shows unrecorded future programs in Schedule for guests", async () => {
    mockFetchForApp();
    window.history.replaceState({}, "", "/?station=AIR_Mysuru&date=2099-01-01");
    render(<App />);

    expect(await screen.findByText("Future Program")).toBeInTheDocument();
    expect(screen.getByText("No audio")).toBeInTheDocument();
  });

  it("shows configured and observed recurring days and filters in Regular Programs", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: /Regulars/i }));
    expect(await screen.findByText("Chintana")).toBeInTheDocument();
    expect(screen.getByText("Daily")).toBeInTheDocument();
    expect(screen.getByText("Every Monday")).toBeInTheDocument();
    expect(screen.getByLabelText("Every Wed, Fri")).toBeInTheDocument();

    // Filter to Weekly only
    fireEvent.click(screen.getByRole("button", { name: /Weekly \(2\)/i }));
    expect(screen.queryByText("Chintana")).not.toBeInTheDocument();
    expect(screen.getByText("Jeevana Jopana")).toBeInTheDocument();
    expect(screen.getByText("Vanitha Vihara")).toBeInTheDocument();

    // No inline search bar in Regulars (moved to unified Search page)
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  it("defaults Regular Programs to the Health, Women & Family topic when available", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: /Regulars/i }));
    await screen.findByText("Chintana");

    act(() => {
      useSchedulesStore.setState({
        carouselTopics: [
          { id: "health", label: "Health, Women & Family", label_kn: "ಆರೋಗ್ಯ, ಮಹಿಳಾ ಮತ್ತು ಕುಟುಂಬ", keywords: ["health"] },
        ],
      });
      useRegularProgramsStore.setState({
        groups: [
          {
            station_id: "AIR_Mysuru",
            time: "10:00",
            program: { kn: "ಆರೋಗ್ಯ ಕಾರ್ಯಕ್ರಮ", en: "Health Program" },
            tags: ["health"],
            recorded_days_count: 2,
          },
        ],
      });
    });

    expect(await screen.findByText("Health Program")).toBeInTheDocument();
    expect(screen.queryByText("Chintana")).not.toBeInTheDocument();
  });

  it("defaults Regulars to recorded-only and lets users toggle unrecorded episodes on/off", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: /Regulars/i }));
    await screen.findByText("Chintana");
    const recToggle = screen.getByRole("button", { name: /Recorded only/i });
    expect(recToggle).toHaveAttribute("aria-pressed", "true");

    const chintanaCard = screen.getByText("Chintana").closest(".regular-program-card");
    expect(chintanaCard).not.toBeNull();
    fireEvent.click(chintanaCard!.querySelector(".regular-expand-btn")!);

    expect(chintanaCard!.querySelectorAll(".regular-subtile")).toHaveLength(1);
    expect(chintanaCard!.querySelector(".no-audio-badge")).not.toBeInTheDocument();

    // Toggle Recorded only OFF to reveal unrecorded episodes
    fireEvent.click(recToggle);
    expect(recToggle).toHaveAttribute("aria-pressed", "false");
    expect(chintanaCard!.querySelectorAll(".regular-subtile")).toHaveLength(2);
    expect(chintanaCard!.querySelector(".no-audio-badge")).toBeInTheDocument();

    // Toggle Recorded only back ON
    fireEvent.click(recToggle);
    expect(recToggle).toHaveAttribute("aria-pressed", "true");
    expect(chintanaCard!.querySelectorAll(".regular-subtile")).toHaveLength(1);
  });

  it("defaults Tags view to recorded-only, toggles on/off, and opens topic tree", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");
    act(() => {
      useSchedulesStore.setState((state) => ({
        carouselTopics: [
          ...state.carouselTopics,
          { id: "health", label: "Health, Women & Family", label_kn: "ಆರೋಗ್ಯ, ಮಹಿಳಾ ಮತ್ತು ಕುಟುಂಬ", accent: "#14b8a6", keywords: ["health", "women", "family", "ವನಿತಾ ವಿಹಾರ"] },
        ],
      }));
    });
    fireEvent.click(screen.getByRole("button", { name: /Tags/i }));
    expect(await screen.findByRole("button", { name: /Health/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Vanitha Vihara/ })).toBeInTheDocument();
    expect(await screen.findAllByText("Regional News")).toHaveLength(1);
    expect(screen.getByText("Morning regional bulletin")).toBeInTheDocument();

    const recBtn = screen.getByRole("button", { name: /Recorded only/i });
    expect(recBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText("Pradesha Samachara")).not.toBeInTheDocument();

    // Toggle Recorded only OFF to show unrecorded tagged programs too
    fireEvent.click(recBtn);
    expect(recBtn).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("Pradesha Samachara")).toBeInTheDocument();

    // Toggle back ON
    fireEvent.click(recBtn);
    expect(recBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText("Pradesha Samachara")).not.toBeInTheDocument();

    // Open Topic -> Tags tree via breadcrumb and expand Music branch
    fireEvent.click(screen.getByRole("button", { name: /Health/ }));
    const musicBranch = screen.getByRole("button", { name: /Music & Film Songs/i });
    fireEvent.click(musicBranch);
    expect(screen.getByRole("treeitem", { name: /Music/i })).toBeInTheDocument();
  });

  it("shows concise headings and expandable subheadings in Favorites", async () => {
    mockFetchForApp();
    const longDetail = "A long family health program description with helpful details. ".repeat(4);
    act(() => {
      useFavoritesStore.setState({
        items: [
          {
            station_id: "AIR_Mysuru",
            station_name: "AIR Mysuru",
            schedule_date: "2026-12-20",
            slot_time: "10:00",
            program_kn: "ಪೂರ್ಣ ದೀರ್ಘ ಶೀರ್ಷಿಕೆ",
            program_en: "Long full program description",
            heading: { kn: "ಕುಟುಂಬ ಆರೋಗ್ಯ", en: "Family Health" },
            subheading: { kn: "ಕುಟುಂಬ ಆರೋಗ್ಯದ ದೀರ್ಘ ವಿವರಣೆ", en: longDetail },
            archive_files: ["AIR_Mysuru/2026-12-20/10-00.m4a"],
          },
        ],
        statusText: "",
      });
    });
    render(<App />);
    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: "Favorites" }));

    expect(await screen.findByText("Family Health")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "More" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(document.querySelector(".program-card-sub")).toHaveAttribute("title", longDetail.trim());
  });

  it("retains the active view when switching stations from Regulars", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: /Regulars/i }));
    expect(await screen.findByText("Chintana")).toBeInTheDocument();

    fireEvent.click(document.getElementById("city-picker-btn")!);
    fireEvent.click(screen.getByRole("button", { name: /AIR Dharwad/i }));

    await waitFor(() => {
      expect(document.getElementById("regular-programs-panel")).toBeInTheDocument();
    });
    expect(document.getElementById("schedule-panel")).not.toBeInTheDocument();
  });

  it("switches the live stream when selecting another station", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");

    const playLive = vi.spyOn(usePlayerStore.getState(), "playLive");
    act(() => {
      usePlayerStore.setState({ mode: "live", stationId: "AIR_Mysuru", isPlaying: true });
    });
    fireEvent.click(document.getElementById("city-picker-btn")!);
    fireEvent.click(screen.getByRole("button", { name: /AIR Dharwad/i }));

    await waitFor(() => expect(usePlayerStore.getState().stationId).toBe("AIR_Dharwad"));
    expect(playLive).toHaveBeenCalledWith(
      expect.objectContaining({ id: "AIR_Dharwad", live_stream_url: "https://example.test/dharwad.mp3" }),
      "AIR Dharwad",
      expect.anything(),
    );
  });

  it("opens city picker and date picker dialogs with is-open class", async () => {
    mockFetchForApp();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Devotional Songs")).toBeInTheDocument();
    });

    const cityBtn = document.getElementById("city-picker-btn")!;
    fireEvent.click(cityBtn);
    const cityDialog = document.getElementById("city-picker-dialog");
    expect(cityDialog).toBeInTheDocument();
    expect(cityDialog).toHaveClass("is-open");

    fireEvent.click(document.getElementById("city-picker-close")!);
    expect(document.getElementById("city-picker-dialog")).not.toBeInTheDocument();

    const dateBtn = document.getElementById("date-picker-btn")!;
    fireEvent.click(dateBtn);
    const dateDialog = document.getElementById("date-picker-dialog");
    expect(dateDialog).toBeInTheDocument();
    expect(dateDialog).toHaveClass("is-open");
  });

  it("switches distinct theme styles in the Appearance drawer", async () => {
    mockFetchForApp();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Devotional Songs")).toBeInTheDocument();
    });

    fireEvent.click(document.getElementById("menu-toggle-btn")!);
    expect(document.getElementById("appearance-dialog")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Vivid" }));
    expect(document.documentElement.dataset.carouselTheme).toBe("vivid");

    fireEvent.click(screen.getByRole("button", { name: "Editorial" }));
    expect(document.documentElement.dataset.carouselTheme).toBe("editorial");

    fireEvent.click(screen.getByRole("button", { name: "Retro" }));
    expect(document.documentElement.dataset.carouselTheme).toBe("retro");

    fireEvent.click(screen.getByRole("button", { name: "Minimal" }));
    expect(document.documentElement.dataset.carouselTheme).toBe("minimal");

    // Two-pill language toggle highlights active language and localizes theme styles to Kannada
    const enBtn = screen.getByRole("button", { name: "English" });
    const knBtn = screen.getByRole("button", { name: "ಕನ್ನಡ" });
    expect(enBtn).toHaveAttribute("aria-pressed", "true");
    expect(knBtn).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(knBtn);
    await waitFor(() => {
      expect(knBtn).toHaveAttribute("aria-pressed", "true");
      expect(enBtn).toHaveAttribute("aria-pressed", "false");
      expect(screen.getByRole("button", { name: "ವಿವಿಡ್" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "ಅರೋರಾ" })).toBeInTheDocument();
    });
  });

  it("loads bulletin variants and transcript text in TranscriptsDialog", async () => {
    useSchedulesStore.setState({ activeStationId: "AIR_Dharwad" });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.startsWith("/api/schedule-transcripts")) {
          return new Response(
            JSON.stringify({
              transcripts: [
                {
                  station_id: "AIR_Dharwad",
                  date: "2026-12-28",
                  name: "281226_combined",
                  variants: {
                    clean_kn: "281226_combined_clean_kannada.txt",
                    en: "281226_combined_english.txt",
                  },
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("281226_combined_clean_kannada.txt")) {
          return new Response(JSON.stringify({ text: "1205 ವನಿತಾ ವಿಹಾರ" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.includes("281226_combined_english.txt")) {
          return new Response(JSON.stringify({ text: "1205 Vanita Vihara" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(JSON.stringify({}), { status: 404 });
      }),
    );

    render(<TranscriptsDialog open={true} onClose={() => {}} />);
    expect(await screen.findByText("1205 ವನಿತಾ ವಿಹಾರ")).toBeInTheDocument();

    const variantSelect = screen.getByLabelText("Select transcript variant");
    fireEvent.change(variantSelect, { target: { value: "en" } });
    expect(await screen.findByText("1205 Vanita Vihara")).toBeInTheDocument();
  });

  it("auto-scrolls to and plays the target program from a shared deep link", async () => {
    mockFetchForApp();
    const scrollSpy = vi.fn();
    Element.prototype.scrollIntoView = scrollSpy;
    const playSpy = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);

    window.history.replaceState({}, "", "/?station=AIR_Mysuru&date=2026-12-20&time=06%3A30");
    render(<App />);

    await waitFor(() => {
      expect(playSpy).toHaveBeenCalled();
    });
    expect(usePlayerStore.getState().mode).toBe("archive");
    expect(usePlayerStore.getState().stationId).toBe("AIR_Mysuru");
    expect(usePlayerStore.getState().date).toBe("2026-12-20");
    expect(usePlayerStore.getState().time).toBe("06:30");
    expect(window.location.search).toContain("time=06%3A30");
    expect(scrollSpy).toHaveBeenCalledWith({ behavior: "smooth", block: "center" });
  });

  it("shows a one-tap Play now banner when browser blocks deep-link autoplay", async () => {
    mockFetchForApp();
    Element.prototype.scrollIntoView = vi.fn();
    const playSpy = vi
      .spyOn(HTMLMediaElement.prototype, "play")
      .mockRejectedValueOnce(Object.assign(new Error("Autoplay blocked"), { name: "NotAllowedError" }))
      .mockResolvedValueOnce(undefined);

    window.history.replaceState({}, "", "/?station=AIR_Mysuru&date=2026-12-20&time=06%3A30");
    render(<App />);

    const playNowBtn = await screen.findByRole("button", { name: "Play now" });
    expect(playNowBtn).toBeInTheDocument();
    expect(usePlayerStore.getState().autoplayBlocked).toBe(true);

    fireEvent.click(playNowBtn);
    await waitFor(() => {
      expect(playSpy).toHaveBeenCalledTimes(2);
      expect(usePlayerStore.getState().autoplayBlocked).toBe(false);
    });
  });
});
