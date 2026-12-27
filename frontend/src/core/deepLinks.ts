/**
 * Deep link URL parsing, browser address bar sync, and share/clipboard helpers.
 */

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const HHMM_RE = /^\d{1,2}:\d{2}$/;

export interface DeepLinkParams {
  station: string;
  date: string;
  time: string;
}

export function parseDeepLinkParams(
  search: string = typeof window !== "undefined" ? window.location.search : "",
): DeepLinkParams {
  const params = new URLSearchParams(search || "");
  const rawStation = String(params.get("station") || "").trim();
  const rawDate = String(params.get("date") || "").trim();
  const rawTime = String(params.get("time") || "").trim();

  const date = ISO_DATE_RE.test(rawDate) ? rawDate : "";
  let time = "";
  if (HHMM_RE.test(rawTime)) {
    const [hh, mm] = rawTime.split(":");
    time = `${hh.padStart(2, "0")}:${mm}`;
  }
  return { station: rawStation, date, time };
}

export function buildDeepLinkUrl({
  stationId = "",
  date = "",
  time = "",
  origin = typeof window !== "undefined" ? window.location.origin : "",
  pathname = typeof window !== "undefined" ? window.location.pathname : "/",
}: {
  stationId?: string;
  date?: string;
  time?: string;
  origin?: string;
  pathname?: string;
} = {}): string {
  const params = new URLSearchParams();
  if (stationId) params.set("station", String(stationId).trim());
  if (date && ISO_DATE_RE.test(String(date).trim())) params.set("date", String(date).trim());
  if (time && HHMM_RE.test(String(time).trim())) params.set("time", String(time).trim());
  const qs = params.toString();
  const basePath = pathname || "/";
  const rel = qs ? `${basePath}?${qs}` : basePath;
  return origin ? `${origin}${rel}` : rel;
}

export function syncBrowserDeepLink({
  stationId = "",
  date = "",
  time = "",
}: {
  stationId?: string;
  date?: string;
  time?: string;
} = {}): void {
  if (typeof window === "undefined" || !window.history?.replaceState) return;
  const params = new URLSearchParams();
  if (stationId) params.set("station", String(stationId).trim());
  if (date && ISO_DATE_RE.test(String(date).trim())) params.set("date", String(date).trim());
  if (time && HHMM_RE.test(String(time).trim())) params.set("time", String(time).trim());
  const qs = params.toString();
  const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
  if (`${window.location.pathname}${window.location.search}` !== nextUrl) {
    try {
      window.history.replaceState(null, "", nextUrl);
    } catch {
      // Ignore SecurityError in restricted environments.
    }
  }
}

export async function shareOrCopyDeepLink({
  url,
  title = "",
  text = "",
}: {
  url: string;
  title?: string;
  text?: string;
}): Promise<"shared" | "copied" | "failed"> {
  if (!url) return "failed";
  if (typeof navigator !== "undefined" && typeof navigator.share === "function") {
    try {
      await navigator.share({ title: title || "Taranga", text: text || title || "", url });
      return "shared";
    } catch (err: unknown) {
      if (err && typeof err === "object" && "name" in err && (err as { name: string }).name === "AbortError") {
        return "shared";
      }
    }
  }
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(url);
      return "copied";
    } catch {
      // Fall through to legacy copy
    }
  }
  if (typeof document !== "undefined") {
    try {
      const ta = document.createElement("textarea");
      ta.value = url;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok ? "copied" : "failed";
    } catch {
      return "failed";
    }
  }
  return "failed";
}
