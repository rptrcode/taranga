/**
 * Archive audio URL helpers and Live HLS station stream registry
 * populated dynamically from /data/stations.json (config/stations.yaml).
 */

import { request } from "../../core/apiClient.js";

export const LIVE_STREAM_URLS = new Map();

const LOCAL_HLS_ESM_URL = "/static/vendor/hls.mjs";
const HLS_ESM_URL = "https://cdn.jsdelivr.net/npm/hls.js@1.6.13/dist/hls.mjs";
let _hlsConstructorPromise = null;

/**
 * Lazily import hls.js only when a browser lacks native HLS (.m3u8) playback.
 * Loads the locally vendored ES module first so ad-blockers/CDNs cannot break Live Radio.
 */
export function loadHlsConstructor() {
  if (!_hlsConstructorPromise) {
    _hlsConstructorPromise = import(LOCAL_HLS_ESM_URL)
      .catch(() => import(HLS_ESM_URL))
      .then((mod) => mod?.default || null)
      .catch((err) => {
        console.warn("Failed to load hls.js module:", err);
        _hlsConstructorPromise = null;
        return null;
      });
  }
  return _hlsConstructorPromise;
}

export const playerApi = {
  /**
   * Populate live HLS stream URLs from the station manifest served by /data/stations.json.
   * @param {Array<{ id?: string, live_stream_url?: string }>} stations
   */
  setLiveStreams(stations) {
    LIVE_STREAM_URLS.clear();
    if (!Array.isArray(stations)) return;
    for (const station of stations) {
      const id = String(station?.id || "").trim();
      const url = String(station?.live_stream_url || "").trim();
      if (id && url) {
        LIVE_STREAM_URLS.set(id, url);
      }
    }
  },

  /**
   * Build a safely encoded /archive/{rel_path} streaming URL preserving path separators.
   */
  buildArchiveUrl(relPath) {
    const encoded = String(relPath || "")
      .split("/")
      .filter(Boolean)
      .map((segment) => encodeURIComponent(segment))
      .join("/");
    return `/archive/${encoded}`;
  },

  getLiveStreamUrl(stationId) {
    return LIVE_STREAM_URLS.get(stationId) || null;
  },

  hasLiveStream(stationId) {
    return LIVE_STREAM_URLS.has(stationId);
  },

  async checkArchiveAvailable(relPath) {
    try {
      await request(this.buildArchiveUrl(relPath), {
        method: "HEAD",
        cache: "no-store",
      });
      return true;
    } catch (err) {
      console.debug(`Archive availability check failed for ${relPath}:`, err);
      return false;
    }
  },
};
