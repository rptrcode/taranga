import { create } from "zustand";

interface ToastState {
  message: string;
  visible: boolean;
  showToast: (msg: string, durationMs?: number) => void;
  hideToast: () => void;
}

let timerId: ReturnType<typeof setTimeout> | null = null;

export const useToastStore = create<ToastState>((set) => ({
  message: "",
  visible: false,
  showToast: (msg, durationMs = 2400) => {
    if (!msg) return;
    if (timerId !== null) clearTimeout(timerId);
    set({ message: msg, visible: true });
    timerId = setTimeout(() => {
      timerId = null;
      set({ visible: false });
    }, Math.max(800, durationMs));
  },
  hideToast: () => {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
    set({ visible: false });
  },
}));
