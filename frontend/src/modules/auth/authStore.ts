import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { AdminSessionStatus, PresenceCounts } from "../../core/types";

const BROWSER_ID_KEY = "taranga_browser_id";
const LISTENER_NAME_KEY = "taranga_listener_name";

function getOrCreateBrowserId(): string {
  if (typeof window === "undefined") return "ssr";
  try {
    const existing = localStorage.getItem(BROWSER_ID_KEY);
    if (existing) return existing;
    const id =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `br_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
    localStorage.setItem(BROWSER_ID_KEY, id);
    return id;
  } catch {
    return `br_${Date.now()}`;
  }
}

function loadStoredListenerName(): string {
  if (typeof window === "undefined") return "";
  try {
    return localStorage.getItem(LISTENER_NAME_KEY) || "";
  } catch {
    return "";
  }
}

export const authApi = {
  getSession: () => apiClient.get<AdminSessionStatus>("/api/admin/session"),
  login: (password: string, remember: boolean) => apiClient.post<AdminSessionStatus>("/api/admin/session", { password, remember }),
  logout: () => apiClient.delete<AdminSessionStatus>("/api/admin/session"),
  sendPresence: (payload: Record<string, unknown>) => apiClient.post<PresenceCounts>("/api/presence", payload),
  getNowPlaying: () => apiClient.get<Record<string, unknown>>("/api/admin/now-playing"),
  setListenerName: (browserId: string, displayName: string) =>
    apiClient.put("/api/admin/listener-name", { browser_id: browserId, display_name: displayName }),
};

interface AuthState {
  configured: boolean;
  authenticated: boolean;
  browserId: string;
  listenerName: string;
  presenceCounts: PresenceCounts;
  authDialogOpen: boolean;
  usernameDialogOpen: boolean;
  nowPlayingDialogOpen: boolean;
  nowPlayingData: Record<string, unknown> | null;
  initSession: () => Promise<void>;
  login: (password: string, remember: boolean) => Promise<void>;
  logout: () => Promise<void>;
  setListenerName: (name: string) => void;
  sendPresence: (playback: Record<string, unknown>) => Promise<void>;
  refreshNowPlaying: () => Promise<void>;
  setAuthDialogOpen: (open: boolean) => void;
  setUsernameDialogOpen: (open: boolean) => void;
  setNowPlayingDialogOpen: (open: boolean) => void;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  configured: false,
  authenticated: false,
  browserId: getOrCreateBrowserId(),
  listenerName: loadStoredListenerName(),
  presenceCounts: {},
  authDialogOpen: false,
  usernameDialogOpen: false,
  nowPlayingDialogOpen: false,
  nowPlayingData: null,

  initSession: async () => {
    try {
      const status = await authApi.getSession();
      set({ configured: Boolean(status.configured), authenticated: Boolean(status.authenticated) });
    } catch {
      // ignore offline
    }
  },

  login: async (password: string, remember: boolean) => {
    const status = await authApi.login(password, remember);
    set({
      configured: Boolean(status.configured),
      authenticated: Boolean(status.authenticated),
      authDialogOpen: false,
    });
  },

  logout: async () => {
    try {
      const status = await authApi.logout();
      set({ configured: Boolean(status.configured), authenticated: Boolean(status.authenticated) });
    } catch {
      set({ authenticated: false });
    }
  },

  setListenerName: (name: string) => {
    const clean = name.trim().slice(0, 80);
    if (!clean) return;
    try {
      localStorage.setItem(LISTENER_NAME_KEY, clean);
    } catch {
      // ignore storage quota errors
    }
    set({ listenerName: clean, usernameDialogOpen: false });
  },

  sendPresence: async (playback) => {
    const { browserId, listenerName } = get();
    try {
      const counts = await authApi.sendPresence({
        browser_id: browserId,
        display_name: listenerName || undefined,
        ...playback,
      });
      if (counts && typeof counts === "object") {
        set({ presenceCounts: counts });
      }
    } catch {
      // ignore transient heartbeat failure
    }
  },

  refreshNowPlaying: async () => {
    const data = await authApi.getNowPlaying();
    set({ nowPlayingData: data });
  },

  setAuthDialogOpen: (open) => set({ authDialogOpen: open }),
  setUsernameDialogOpen: (open) => set({ usernameDialogOpen: open }),
  setNowPlayingDialogOpen: (open) => set({ nowPlayingDialogOpen: open }),
}));
