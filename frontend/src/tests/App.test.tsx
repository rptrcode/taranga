import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { useSchedulesStore } from "../modules/schedules/schedulesStore";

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
          { id: "AIR_Mysuru", name: "AIR Mysuru", name_kn: "ಆಕಾಶವಾಣಿ ಮೈಸೂರು" },
          { id: "AIR_Dharwad", name: "AIR Dharwad", name_kn: "ಆಕಾಶವಾಣಿ ಧಾರವಾಡ" },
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
        tag_translations: {},
        ui_strings: {},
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
        hits: [
          {
            station_id: "AIR_Mysuru",
            schedule_date: "2026-12-20",
            slot_time: "06:30",
            snippet: "Morning devotional hymn transcript",
            archive_files: ["AIR_Mysuru/2026-12-20/06-30.m4a"],
          },
        ],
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
    window.history.replaceState({}, "", "/");
    useSchedulesStore.setState({ activeStationId: "", activeDate: "", scheduleCache: {} });
  });

  it("hydrates stations, renders schedule carousel card, and switches Library tabs", async () => {
    mockFetchForApp();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Devotional Songs")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Library/i }));
    expect(screen.getByText(/Personal Favorites/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /Recent/i }));
    expect(screen.getByText("Recently Played")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: /Reminders/i }));
    expect(screen.getByText("Program Reminders")).toBeInTheDocument();
    expect(screen.queryByLabelText("Calendar feed URL")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Calendar Sync/i }));
    expect(screen.getByLabelText("Calendar feed URL")).toBeInTheDocument();
  });

  it("searches across programs, spoken transcripts, regulars, and tags on the unified Search page", async () => {
    mockFetchForApp();
    render(<App />);

    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    const input = screen.getByRole("searchbox", { name: "Search" });
    fireEvent.change(input, { target: { value: "devotional" } });
    fireEvent.submit(input.closest("form")!);

    expect(await screen.findByText("Morning devotional hymn transcript")).toBeInTheDocument();
    expect(screen.getByText("Devotional Songs")).toBeInTheDocument();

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

  it("filters tagged programs by recorded-only and opens topic tree in Tags view", async () => {
    mockFetchForApp();
    render(<App />);
    await screen.findByText("Devotional Songs");
    fireEvent.click(screen.getByRole("button", { name: /Tags/i }));
    expect(await screen.findAllByText("Pradesha Samachara")).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: /Recorded only/i }));
    expect(screen.getAllByText("Pradesha Samachara")).toHaveLength(1);

    // Open Topic -> Tags tree via breadcrumb and expand Music branch
    const crumbBtn = screen.getByRole("button", { name: /Pradesha Samachara \(2\)/i });
    fireEvent.click(crumbBtn);
    const musicBranch = screen.getByRole("button", { name: /Music & Film Songs/i });
    fireEvent.click(musicBranch);
    expect(screen.getByRole("treeitem", { name: /Music/i })).toBeInTheDocument();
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
  });
});
