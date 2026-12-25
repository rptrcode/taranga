/**
 * Deep link URL parsing, browser address bar sync, share/clipboard helpers, and lightweight toast.
 *
 * Canonical show URL format:
 *   /?station=<station_id>&date=<YYYY-MM-DD>&time=<HH:MM>
 */

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const HHMM_RE = /^\d{1,2}:\d{2}$/;

/**
 * Parse deep link parameters from a URL search string (defaults to window.location.search).
 * @param {string} [search]
 * @returns {{ station: string, date: string, time: string }}
 */
export function parseDeepLinkParams(search = typeof window !== "undefined" ? window.location.search : "") {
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

/**
 * Build an absolute shareable URL for a station/date/time target.
 * @param {{ stationId?: string, date?: string, time?: string, origin?: string, pathname?: string }} target
 * @returns {string}
 */
export function buildDeepLinkUrl({
  stationId = "",
  date = "",
  time = "",
  origin = typeof window !== "undefined" ? window.location.origin : "",
  pathname = typeof window !== "undefined" ? window.location.pathname : "/",
} = {}) {
  const params = new URLSearchParams();
  if (stationId) params.set("station", String(stationId).trim());
  if (date && ISO_DATE_RE.test(String(date).trim())) params.set("date", String(date).trim());
  if (time && HHMM_RE.test(String(time).trim())) params.set("time", String(time).trim());
  const qs = params.toString();
  const basePath = pathname || "/";
  const rel = qs ? `${basePath}?${qs}` : basePath;
  return origin ? `${origin}${rel}` : rel;
}

/**
 * Update the browser URL bar via history.replaceState without adding history entries.
 */
export function syncBrowserDeepLink({ stationId = "", date = "", time = "" } = {}) {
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

/**
 * Share a show link via Web Share API on mobile when available, or copy to clipboard.
 * @returns {Promise<"shared" | "copied" | "failed">}
 */
export async function shareOrCopyDeepLink({ url, title = "", text = "" } = {}) {
  if (!url) return "failed";
  if (typeof navigator !== "undefined" && typeof navigator.share === "function") {
    try {
      await navigator.share({ title: title || "Taranga", text: text || title || "", url });
      return "shared";
    } catch (err) {
      if (err?.name === "AbortError") return "shared";
      // Fall through to clipboard copy if share is rejected or unsupported for payload.
    }
  }
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(url);
      return "copied";
    } catch {
      // Fall through to legacy textarea copy.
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

let toastTimeoutId = null;

/**
 * Display a brief non-blocking status toast in #app-toast.
 */
export function showAppToast(message, { durationMs = 2400 } = {}) {
  if (typeof document === "undefined" || !message) return;
  const el = document.getElementById("app-toast");
  if (!el) return;
  el.textContent = message;
  el.hidden = false;
  el.classList.add("is-visible");
  if (toastTimeoutId !== null) {
    clearTimeout(toastTimeoutId);
  }
  toastTimeoutId = setTimeout(() => {
    toastTimeoutId = null;
    el.classList.remove("is-visible");
    el.hidden = true;
  }, Math.max(800, Number(durationMs) || 2400));
}
