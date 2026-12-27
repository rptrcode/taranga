import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";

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
      return jsonResp({ stations: [{ id: "AIR_Mysuru", name: "AIR Mysuru", name_kn: "ಆಕಾಶವಾಣಿ ಮೈಸೂರು" }] });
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
    if (url.startsWith("/api/program-catalog")) return jsonResp({ carousel_topics: [], tag_translations: {}, ui_strings: {} });
    if (url.startsWith("/api/reminders")) return jsonResp({ reminders: [] });
    if (url.startsWith("/api/presence")) return jsonResp({ active_listeners: 1 });
    return jsonResp({});
  });
}

describe("App shell", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("hydrates stations, renders schedule carousel card, and switches panels", async () => {
    mockFetchForApp();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Devotional Songs")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Recent/i }));
    expect(screen.getByText("Recently Played")).toBeInTheDocument();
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
