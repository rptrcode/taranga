/**
 * Desktop keyboard shortcuts manager & help dialog wiring.
 *
 * Ignores keystrokes inside editable controls and while modal dialogs are open
 * (except `?` to toggle the shortcuts help dialog).
 */

function isEditableTarget(target) {
  if (!target || !(target instanceof Element)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (target.isContentEditable) return true;
  return Boolean(target.closest("[contenteditable='true']"));
}

function hasOtherOpenDialog(shortcutsDialog) {
  const openDialogs = document.querySelectorAll("dialog[open]");
  for (const dlg of openDialogs) {
    if (dlg !== shortcutsDialog) return true;
  }
  return false;
}

/**
 * Bind desktop keyboard shortcuts and the optional shortcuts help dialog trigger.
 * @param {{
 *   shortcutsDialog?: HTMLDialogElement | null,
 *   shortcutsBtn?: HTMLButtonElement | null,
 *   shortcutsCloseBtn?: HTMLButtonElement | null,
 *   onPlayPause?: () => void,
 *   onSeekBack?: () => void,
 *   onSeekForward?: () => void,
 *   onPrev?: () => void,
 *   onNext?: () => void,
 *   onSpeedDown?: () => void,
 *   onSpeedUp?: () => void,
 *   onSpeedReset?: () => void,
 *   onToggleAutoPlay?: () => void,
 *   onCycleSleep?: () => void,
 *   onFocusSearch?: () => void,
 *   onOpenCityPicker?: () => void,
 *   onOpenDatePicker?: () => void,
 *   onOpenTimePicker?: () => void,
 *   onToggleLive?: () => void,
 *   onSwitchMode?: (mode: "schedule" | "favorites" | "regulars" | "tags") => void,
 * }} handlers
 */
export function bindKeyboardShortcuts(handlers = {}) {
  const { shortcutsDialog, shortcutsBtn, shortcutsCloseBtn } = handlers;

  const toggleHelp = () => {
    if (!shortcutsDialog) return;
    if (shortcutsDialog.open) {
      shortcutsDialog.close();
    } else if (!hasOtherOpenDialog(shortcutsDialog)) {
      shortcutsDialog.showModal();
    }
  };

  shortcutsBtn?.addEventListener("click", toggleHelp);
  shortcutsCloseBtn?.addEventListener("click", () => shortcutsDialog?.close());
  shortcutsDialog?.addEventListener("click", (event) => {
    if (event.target === shortcutsDialog) shortcutsDialog.close();
  });

  const onKeyDown = (event) => {
    if (event.defaultPrevented) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;

    const key = event.key;

    if (isEditableTarget(event.target)) {
      if (key === "Escape" && event.target instanceof HTMLElement) {
        event.target.blur();
      }
      return;
    }

    if (key === "?" || (key === "/" && event.shiftKey)) {
      event.preventDefault();
      toggleHelp();
      return;
    }

    if (shortcutsDialog?.open || hasOtherOpenDialog(shortcutsDialog)) {
      return;
    }

    if (key === " " || key === "k" || key === "K") {
      // Avoid hijacking Space when a button or link is explicitly focused.
      if (key === " " && event.target instanceof Element && event.target.closest("button, a, summary")) {
        return;
      }
      event.preventDefault();
      handlers.onPlayPause?.();
      return;
    }

    if ((key === "ArrowLeft" && event.shiftKey) || key === "," || key === "<") {
      event.preventDefault();
      handlers.onPrev?.();
      return;
    }

    if ((key === "ArrowRight" && event.shiftKey) || key === "." || key === ">") {
      event.preventDefault();
      handlers.onNext?.();
      return;
    }

    if (key === "ArrowLeft" || key === "j" || key === "J") {
      event.preventDefault();
      handlers.onSeekBack?.();
      return;
    }

    if (key === "ArrowRight" || key === "l" || key === "L") {
      event.preventDefault();
      handlers.onSeekForward?.();
      return;
    }

    if (key === "[") {
      event.preventDefault();
      handlers.onSpeedDown?.();
      return;
    }

    if (key === "]") {
      event.preventDefault();
      handlers.onSpeedUp?.();
      return;
    }

    if (key === "0") {
      event.preventDefault();
      handlers.onSpeedReset?.();
      return;
    }

    if (key === "a" || key === "A") {
      event.preventDefault();
      handlers.onToggleAutoPlay?.();
      return;
    }

    if (key === "s" || key === "S") {
      event.preventDefault();
      handlers.onCycleSleep?.();
      return;
    }

    if (key === "/") {
      event.preventDefault();
      handlers.onFocusSearch?.();
      return;
    }

    if (key === "c" || key === "C") {
      event.preventDefault();
      handlers.onOpenCityPicker?.();
      return;
    }

    if (key === "d" || key === "D") {
      event.preventDefault();
      handlers.onOpenDatePicker?.();
      return;
    }

    if (key === "t" || key === "T") {
      event.preventDefault();
      handlers.onOpenTimePicker?.();
      return;
    }

    if (key === "r" || key === "R") {
      event.preventDefault();
      handlers.onToggleLive?.();
      return;
    }

    if (key === "n" || key === "N") {
      event.preventDefault();
      handlers.onSwitchMode?.("on-now");
      return;
    }

    if (key === "h" || key === "H") {
      event.preventDefault();
      handlers.onSwitchMode?.("history");
      return;
    }

    if (key === "1") {
      event.preventDefault();
      handlers.onSwitchMode?.("schedule");
      return;
    }
    if (key === "2") {
      event.preventDefault();
      handlers.onSwitchMode?.("favorites");
      return;
    }
    if (key === "3") {
      event.preventDefault();
      handlers.onSwitchMode?.("regulars");
      return;
    }
    if (key === "4") {
      event.preventDefault();
      handlers.onSwitchMode?.("tags");
    }
  };

  document.addEventListener("keydown", onKeyDown);
  return () => document.removeEventListener("keydown", onKeyDown);
}
