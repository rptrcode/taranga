/**
 * Shared domain-agnostic UI motion & panel dismissal helpers:
 * - Visibility-aware periodic Taranga brand icon ↔ wave ↔ wordmark animation.
 * - Smooth open/close + outside-click dismissal for native <dialog> panels.
 * - Smooth open/close + outside-click dismissal for mobile collapsible drawers.
 */

const prefersReducedMotion = () =>
  typeof window !== "undefined" &&
  typeof window.matchMedia === "function" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * Trigger the CSS brand morph animation (icon -> wave -> text -> wave -> icon)
 * once on initial visibility and once every `intervalMs` (default: 2 minutes)
 * only while the brand stage is visible in an active tab.
 *
 * @param {HTMLElement | null} stageEl
 * @param {{ intervalMs?: number, initialDelayMs?: number, durationMs?: number }} [options]
 * @returns {{ trigger: () => void, destroy: () => void }}
 */
export function initBrandWaveAnimation(
  stageEl,
  { intervalMs = 120_000, initialDelayMs = 1_200, durationMs = 6_800 } = {},
) {
  if (!stageEl || prefersReducedMotion()) {
    return { trigger: () => {}, destroy: () => {} };
  }

  let isIntersecting = true;
  let isAnimating = false;
  let scheduleTimer = null;
  let finishTimer = null;
  let lastRunAt = 0;

  const isVisible = () => isIntersecting && document.visibilityState === "visible";

  const clearTimers = () => {
    if (scheduleTimer !== null) {
      window.clearTimeout(scheduleTimer);
      scheduleTimer = null;
    }
    if (finishTimer !== null) {
      window.clearTimeout(finishTimer);
      finishTimer = null;
    }
  };

  const scheduleNext = (delayMs) => {
    if (scheduleTimer !== null) {
      window.clearTimeout(scheduleTimer);
      scheduleTimer = null;
    }
    if (!isVisible()) return;
    scheduleTimer = window.setTimeout(() => {
      scheduleTimer = null;
      if (isVisible()) trigger();
    }, Math.max(0, delayMs));
  };

  const finishAnimation = () => {
    if (!isAnimating) return;
    isAnimating = false;
    stageEl.classList.remove("is-animating");
    if (finishTimer !== null) {
      window.clearTimeout(finishTimer);
      finishTimer = null;
    }
    scheduleNext(intervalMs);
  };

  const trigger = () => {
    if (isAnimating || prefersReducedMotion()) return;
    if (scheduleTimer !== null) {
      window.clearTimeout(scheduleTimer);
      scheduleTimer = null;
    }
    isAnimating = true;
    lastRunAt = Date.now();
    // Restart animation cleanly if triggered manually right after completion.
    stageEl.classList.remove("is-animating");
    void stageEl.offsetWidth;
    stageEl.classList.add("is-animating");
    finishTimer = window.setTimeout(finishAnimation, durationMs + 150);
  };

  const syncSchedule = () => {
    if (!isVisible()) {
      if (scheduleTimer !== null) {
        window.clearTimeout(scheduleTimer);
        scheduleTimer = null;
      }
      return;
    }
    if (isAnimating || scheduleTimer !== null) return;
    if (!lastRunAt) {
      scheduleNext(initialDelayMs);
      return;
    }
    const elapsed = Date.now() - lastRunAt;
    const remaining = elapsed >= intervalMs ? initialDelayMs : intervalMs - elapsed;
    scheduleNext(remaining);
  };

  const onVisibilityChange = () => syncSchedule();
  const onStageClick = () => trigger();
  const onStageKeyDown = (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      trigger();
    }
  };

  document.addEventListener("visibilitychange", onVisibilityChange);
  stageEl.addEventListener("click", onStageClick);
  stageEl.addEventListener("keydown", onStageKeyDown);

  let observer = null;
  if (typeof IntersectionObserver === "function") {
    observer = new IntersectionObserver(
      (entries) => {
        isIntersecting = entries.some((entry) => entry.isIntersecting);
        syncSchedule();
      },
      { threshold: 0.1 },
    );
    observer.observe(stageEl);
  }

  syncSchedule();

  return {
    trigger,
    destroy: () => {
      clearTimers();
      observer?.disconnect();
      document.removeEventListener("visibilitychange", onVisibilityChange);
      stageEl.removeEventListener("click", onStageClick);
      stageEl.removeEventListener("keydown", onStageKeyDown);
      stageEl.classList.remove("is-animating");
    },
  };
}

/**
 * Read the active unified UI transition style & duration from `:root`
 * (`data-ui-anim` + `--ui-anim-duration`), respecting `prefers-reduced-motion`.
 *
 * @returns {{ style: "unfold" | "slide" | "zoom" | "none", durationMs: number }}
 */
export function getUiTransitionConfig() {
  if (prefersReducedMotion() || typeof document === "undefined") {
    return { style: "none", durationMs: 0 };
  }
  const root = document.documentElement;
  const style = String(root?.dataset?.uiAnim || "unfold").trim().toLowerCase();
  if (style === "none") return { style: "none", durationMs: 0 };
  const raw = root?.style?.getPropertyValue("--ui-anim-duration") || "";
  const match = raw.trim().match(/^([\d.]+)\s*(ms|s)?$/i);
  let durationMs = 3000;
  if (match) {
    const val = Number(match[1]);
    if (Number.isFinite(val) && val >= 0) {
      durationMs = match[2]?.toLowerCase() === "ms" ? val : val * 1000;
    }
  }
  if (durationMs <= 0) return { style: "none", durationMs: 0 };
  return {
    style: style === "slide" || style === "zoom" ? style : "unfold",
    durationMs: Math.round(durationMs),
  };
}

/**
 * Open a `.ui-anim-shell` collapsible container smoothly using the configured UI transition.
 */
export function openCollapsibleShell(shellEl, { animate = true } = {}) {
  if (!shellEl) return;
  const { durationMs } = getUiTransitionConfig();
  shellEl.classList.remove("is-closing");
  if (!animate || durationMs <= 0) {
    shellEl.classList.add("is-open");
    return;
  }
  shellEl.classList.remove("is-open");
  window.requestAnimationFrame(() => {
    window.requestAnimationFrame(() => {
      if (shellEl.isConnected && !shellEl.classList.contains("is-closing")) {
        shellEl.classList.add("is-open");
      }
    });
  });
}

/**
 * Collapse a `.ui-anim-shell` smoothly and invoke `onDone` once finished.
 * Returns a cancel function to abort the callback if interrupted.
 */
export function closeCollapsibleShell(shellEl, onDone) {
  if (!shellEl) {
    onDone?.();
    return () => {};
  }
  const { durationMs } = getUiTransitionConfig();
  if (durationMs <= 0) {
    shellEl.classList.remove("is-open", "is-closing");
    onDone?.();
    return () => {};
  }
  let finished = false;
  let timer = null;
  const cleanup = () => {
    if (timer !== null) {
      window.clearTimeout(timer);
      timer = null;
    }
    shellEl.removeEventListener("transitionend", onTransitionEnd);
  };
  const finish = () => {
    if (finished) return;
    finished = true;
    cleanup();
    onDone?.();
  };
  const onTransitionEnd = (event) => {
    if (event.target !== shellEl) return;
    if (event.propertyName && event.propertyName !== "grid-template-rows") return;
    finish();
  };
  shellEl.classList.remove("is-open");
  shellEl.classList.add("is-closing");
  shellEl.addEventListener("transitionend", onTransitionEnd);
  timer = window.setTimeout(finish, durationMs + 140);
  return () => {
    finished = true;
    cleanup();
  };
}

/**
 * Trigger the unified entrance animation (`unfold` | `slide` | `zoom`) on a panel or list.
 */
export function triggerEnterAnimation(el) {
  if (!el) return;
  const { durationMs } = getUiTransitionConfig();
  if (durationMs <= 0) return;
  el.classList.remove("ui-anim-enter");
  void el.offsetWidth;
  el.classList.add("ui-anim-enter");
}

/**
 * Bind smooth CSS open/close transitions and backdrop outside-click dismissal
 * onto a native `<dialog>` element.
 *
 * @param {HTMLDialogElement | null} dialogEl
 * @param {{
 *   openTriggerEl?: HTMLElement | null,
 *   closeTriggerEl?: HTMLElement | null,
 *   closeDurationMs?: number,
 *   onBeforeOpen?: () => void,
 *   onAfterClose?: () => void,
 * }} [options]
 * @returns {{ open: () => void, close: () => void }}
 */
export function bindAnimatedDialog(
  dialogEl,
  { openTriggerEl = null, closeTriggerEl = null, closeDurationMs = 260, onBeforeOpen, onAfterClose } = {},
) {
  if (!dialogEl) {
    return { open: () => {}, close: () => {} };
  }

  let closeTimer = null;
  let isClosing = false;

  const finalizeClose = () => {
    if (closeTimer !== null) {
      window.clearTimeout(closeTimer);
      closeTimer = null;
    }
    isClosing = false;
    dialogEl.classList.remove("is-open", "is-closing");
    if (dialogEl.open) dialogEl.close();
    onAfterClose?.();
  };

  const open = () => {
    if (closeTimer !== null) {
      window.clearTimeout(closeTimer);
      closeTimer = null;
    }
    isClosing = false;
    dialogEl.classList.remove("is-closing");
    onBeforeOpen?.();
    if (!dialogEl.open) {
      dialogEl.showModal();
    }
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        if (dialogEl.open && !isClosing) {
          dialogEl.classList.add("is-open");
        }
      });
    });
  };

  const close = () => {
    if (!dialogEl.open || isClosing) return;
    const { durationMs } = getUiTransitionConfig();
    if (durationMs <= 0) {
      finalizeClose();
      return;
    }
    isClosing = true;
    dialogEl.classList.remove("is-open");
    dialogEl.classList.add("is-closing");

    const onTransitionEnd = (event) => {
      if (event.target !== dialogEl) return;
      dialogEl.removeEventListener("transitionend", onTransitionEnd);
      finalizeClose();
    };
    dialogEl.addEventListener("transitionend", onTransitionEnd);
    const effectiveWait = Math.max(durationMs, closeDurationMs);
    closeTimer = window.setTimeout(() => {
      dialogEl.removeEventListener("transitionend", onTransitionEnd);
      finalizeClose();
    }, effectiveWait + 120);
  };

  openTriggerEl?.addEventListener("click", () => open());
  closeTriggerEl?.addEventListener("click", () => close());

  dialogEl.addEventListener("click", (event) => {
    if (event.target !== dialogEl) return;
    // Verify pointer coordinates are outside the dialog box (native backdrop click).
    const rect = dialogEl.getBoundingClientRect();
    const clickedOutside =
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom;
    if (clickedOutside || (event.clientX === 0 && event.clientY === 0)) {
      close();
    }
  });

  dialogEl.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });

  return { open, close };
}

/**
 * Bind a smooth collapsible mobile drawer with outside-click, Escape, and
 * optional scroll dismissal.
 *
 * @param {HTMLElement | null} buttonEl
 * @param {HTMLElement | null} targetEl
 * @param {{ closeOnScroll?: boolean, closeOnOutsideClick?: boolean }} [options]
 * @returns {{ setOpen: (open: boolean) => void, isOpen: () => boolean }}
 */
export function bindAnimatedDrawer(
  buttonEl,
  targetEl,
  { closeOnScroll = false, closeOnOutsideClick = true, scrollGraceMs = 350 } = {},
) {
  if (!buttonEl || !targetEl) {
    return { setOpen: () => {}, isOpen: () => false };
  }

  let openedScrollY = 0;
  let openedAt = 0;

  const isOpen = () => targetEl.classList.contains("is-mobile-open");

  const setOpen = (open) => {
    const next = Boolean(open);
    if (isOpen() === next) return;
    targetEl.classList.toggle("is-mobile-open", next);
    buttonEl.setAttribute("aria-expanded", String(next));
    if (next) {
      openedScrollY = window.scrollY || 0;
      openedAt = Date.now();
    }
  };

  buttonEl.addEventListener("click", (event) => {
    event.stopPropagation();
    setOpen(!isOpen());
  });

  if (closeOnOutsideClick) {
    document.addEventListener("pointerdown", (event) => {
      if (!isOpen()) return;
      const target = event.target;
      if (target instanceof Node && (targetEl.contains(target) || buttonEl.contains(target))) {
        return;
      }
      setOpen(false);
    });
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && isOpen()) {
      setOpen(false);
    }
  });

  if (closeOnScroll) {
    window.addEventListener(
      "scroll",
      () => {
        if (!isOpen()) return;
        const currentY = window.scrollY || 0;
        if (Date.now() - openedAt < scrollGraceMs) {
          openedScrollY = currentY;
          return;
        }
        if (Math.abs(currentY - openedScrollY) > 40) setOpen(false);
      },
      { passive: true },
    );
  }

  return { setOpen, isOpen };
}
