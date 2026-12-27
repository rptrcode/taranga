import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { ReminderItem } from "../../core/types";

export const remindersApi = {
  list: () => apiClient.get<{ reminders?: ReminderItem[]; items?: ReminderItem[]; config?: Record<string, unknown> }>("/api/reminders"),
  create: (payload: Record<string, unknown>) => apiClient.post<ReminderItem>("/api/reminders", payload),
  update: (id: number, payload: Record<string, unknown>) =>
    apiClient.put<ReminderItem>(`/api/reminders/${encodeURIComponent(id)}`, payload),
  remove: (id: number) => apiClient.delete(`/api/reminders/${encodeURIComponent(id)}`),
};

export interface ReminderDraft {
  id?: number;
  station_id: string;
  station_name?: string;
  title: string;
  program_kn?: string;
  program_en?: string;
  program_rom?: string;
  schedule_date: string;
  slot_time: string;
  duration_minutes: number;
  repeat_type: string;
  repeat_weekdays: string[];
  repeat_until: string;
  lead_minutes: number;
  notes: string;
}

interface RemindersState {
  items: ReminderItem[];
  config: Record<string, unknown>;
  loading: boolean;
  dialogOpen: boolean;
  draft: ReminderDraft | null;
  lastSaved: ReminderItem | null;
  load: () => Promise<void>;
  openModal: (draft: ReminderDraft) => void;
  closeModal: () => void;
  saveReminder: (draft: ReminderDraft) => Promise<ReminderItem>;
  deleteReminder: (id: number) => Promise<void>;
}

export const useRemindersStore = create<RemindersState>((set, get) => ({
  items: [],
  config: {},
  loading: false,
  dialogOpen: false,
  draft: null,
  lastSaved: null,

  load: async () => {
    set({ loading: true });
    try {
      const resp = await remindersApi.list();
      set({
        items: resp.reminders || resp.items || [],
        config: resp.config || {},
        loading: false,
      });
    } catch {
      set({ loading: false });
    }
  },

  openModal: (draft) => set({ dialogOpen: true, draft, lastSaved: null }),
  closeModal: () => set({ dialogOpen: false, draft: null }),

  saveReminder: async (draft) => {
    const payload = {
      station_id: draft.station_id,
      station_name: draft.station_name || "",
      title: draft.title,
      program_kn: draft.program_kn || draft.title || "",
      program_en: draft.program_en || draft.title || "",
      program_rom: draft.program_rom || "",
      schedule_date: draft.schedule_date,
      slot_time: draft.slot_time,
      duration_minutes: draft.duration_minutes,
      repeat_type: draft.repeat_type,
      repeat_days: draft.repeat_weekdays,
      repeat_until: draft.repeat_until || null,
      lead_minutes: draft.lead_minutes,
      notes: draft.notes,
    };
    const saved = draft.id
      ? await remindersApi.update(draft.id, payload)
      : await remindersApi.create(payload);
    set({ lastSaved: saved });
    await get().load();
    return saved;
  },

  deleteReminder: async (id) => {
    await remindersApi.remove(id);
    set({ dialogOpen: false, draft: null });
    await get().load();
  },
}));
