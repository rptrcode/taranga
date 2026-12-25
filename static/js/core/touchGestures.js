/**
 * Domain-agnostic horizontal touch-swipe helper for mobile navigation.
 * Uses passive touch listeners so vertical page scrolling remains native and smooth.
 */

const INTERACTIVE_SELECTOR = "input, select, textarea, button, a, [role='slider']";

/**
 * Attach a horizontal swipe listener to an element.
 *
 * @param {HTMLElement | null} element
 * @param {{
 *   onSwipeLeft?: () => void,
 *   onSwipeRight?: () => void,
 *   thresholdPx?: number,
 * }} [options]
 * @returns {() => void} Cleanup callback to remove listeners.
 */
export function bindHorizontalSwipe(element, options = {}) {
  if (!element) return () => {};
  const thresholdPx = Number(options.thresholdPx) || 56;
  const onSwipeLeft = options.onSwipeLeft || null;
  const onSwipeRight = options.onSwipeRight || null;

  let startTouch = null;

  const handleTouchStart = (event) => {
    if (event.touches.length !== 1) {
      startTouch = null;
      return;
    }
    const target = event.target;
    if (target instanceof Element && target.closest(INTERACTIVE_SELECTOR)) {
      startTouch = null;
      return;
    }
    const t = event.touches[0];
    startTouch = { id: t.identifier, x: t.clientX, y: t.clientY };
  };

  const handleTouchCancel = () => {
    startTouch = null;
  };

  const handleTouchEnd = (event) => {
    if (!startTouch) return;
    const touch = Array.from(event.changedTouches || []).find((t) => t.identifier === startTouch.id);
    const origin = startTouch;
    startTouch = null;
    if (!touch) return;

    const dx = touch.clientX - origin.x;
    const dy = touch.clientY - origin.y;
    // Ignore mostly-vertical gestures so normal scrolling never triggers a swipe.
    if (Math.abs(dx) < thresholdPx || Math.abs(dx) < Math.abs(dy) * 1.4) {
      return;
    }
    if (dx < 0 && onSwipeLeft) onSwipeLeft();
    else if (dx > 0 && onSwipeRight) onSwipeRight();
  };

  element.addEventListener("touchstart", handleTouchStart, { passive: true });
  element.addEventListener("touchcancel", handleTouchCancel, { passive: true });
  element.addEventListener("touchend", handleTouchEnd, { passive: true });

  return () => {
    element.removeEventListener("touchstart", handleTouchStart);
    element.removeEventListener("touchcancel", handleTouchCancel);
    element.removeEventListener("touchend", handleTouchEnd);
  };
}

/**
 * Prevent accidental pinch-to-zoom gestures in installed PWA / mobile viewports
 * while preserving Taranga's built-in font-size zoom controls (A− / A+).
 *
 * @param {Document | HTMLElement} [target=document]
 * @returns {() => void} Cleanup callback to remove listeners.
 */
export function preventPinchZoom(target = document) {
  if (!target || typeof target.addEventListener !== "function") return () => {};

  const blockGesture = (event) => {
    event.preventDefault();
  };
  const blockMultiTouchMove = (event) => {
    if (event.touches && event.touches.length > 1) {
      event.preventDefault();
    }
  };

  target.addEventListener("gesturestart", blockGesture, { passive: false });
  target.addEventListener("gesturechange", blockGesture, { passive: false });
  target.addEventListener("touchmove", blockMultiTouchMove, { passive: false });

  return () => {
    target.removeEventListener("gesturestart", blockGesture);
    target.removeEventListener("gesturechange", blockGesture);
    target.removeEventListener("touchmove", blockMultiTouchMove);
  };
}
