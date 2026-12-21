"use client";

import React, { useEffect, useRef, useState } from "react";
import { ArrowDown, Check, RefreshCw } from "lucide-react";

type PtrPhase = "idle" | "pulling" | "ready" | "refreshing" | "done";

const MAX_PULL_PX = 84;
const TRIGGER_PX = 54;
const HOLDING_PX = 46;

function hasScrolledParent(node: EventTarget | null): boolean {
  let el = node instanceof HTMLElement ? node : null;
  while (el && el !== document.body && el !== document.documentElement) {
    const style = window.getComputedStyle(el);
    const overflowY = style.overflowY;
    if ((overflowY === "auto" || overflowY === "scroll") && el.scrollTop > 1) {
      return true;
    }
    el = el.parentElement;
  }
  return false;
}

function isInteractiveInput(node: EventTarget | null): boolean {
  if (!(node instanceof HTMLElement)) return false;
  const tag = node.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || node.isContentEditable) {
    return true;
  }
  return Boolean(node.closest("[data-no-ptr='true']"));
}

/**
 * Native-feeling Pull-to-Refresh for iOS & Android Home Screen PWA (standalone mode).
 * Only activates when scrolled to the very top and dragging vertically downward.
 */
export function PullToRefresh({
  onRefresh,
  disabled = false,
}: {
  onRefresh: () => Promise<void>;
  disabled?: boolean;
}) {
  const [phase, setPhase] = useState<PtrPhase>("idle");
  const [pullPx, setPullPx] = useState<number>(0);

  const onRefreshRef = useRef(onRefresh);
  onRefreshRef.current = onRefresh;

  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;

  const phaseRef = useRef<PtrPhase>("idle");
  phaseRef.current = phase;

  const pullPxRef = useRef<number>(0);
  pullPxRef.current = pullPx;

  const startXRef = useRef<number>(0);
  const startYRef = useRef<number>(0);
  const trackingRef = useRef<boolean>(false);
  const lockedVerticalRef = useRef<boolean>(false);
  const hapticFiredRef = useRef<boolean>(false);
  const doneTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const resetGesture = () => {
      trackingRef.current = false;
      lockedVerticalRef.current = false;
      hapticFiredRef.current = false;
    };

    const onTouchStart = (e: TouchEvent) => {
      if (disabledRef.current) return;
      if (phaseRef.current === "refreshing") return;
      if (e.touches.length !== 1) return;
      if (window.scrollY > 1) return;
      if (isInteractiveInput(e.target)) return;
      if (hasScrolledParent(e.target)) return;

      if (doneTimerRef.current) {
        window.clearTimeout(doneTimerRef.current);
        doneTimerRef.current = null;
      }

      const t = e.touches[0];
      startXRef.current = t.clientX;
      startYRef.current = t.clientY;
      trackingRef.current = true;
      lockedVerticalRef.current = false;
      hapticFiredRef.current = false;
    };

    const onTouchMove = (e: TouchEvent) => {
      if (!trackingRef.current) return;
      if (e.touches.length !== 1) {
        resetGesture();
        setPhase("idle");
        setPullPx(0);
        return;
      }

      const t = e.touches[0];
      const dx = t.clientX - startXRef.current;
      const dy = t.clientY - startYRef.current;

      if (!lockedVerticalRef.current) {
        // Wait for clear intent (> 10px) before engaging PTR
        if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
        // Abort if scrolling upward, swiping horizontally, or page already scrolled
        if (dy <= 0 || Math.abs(dx) > dy * 0.85 || window.scrollY > 1) {
          resetGesture();
          return;
        }
        lockedVerticalRef.current = true;
      }

      if (dy <= 0) {
        setPullPx(0);
        setPhase("idle");
        return;
      }

      // Prevent native iOS rubber-band fighting once actively pulling down from top
      if (e.cancelable) {
        e.preventDefault();
      }

      // Smooth asymptotic spring damping (feels like native iOS)
      const damped = MAX_PULL_PX * (1 - Math.exp(-dy / 145));
      setPullPx(damped);

      if (damped >= TRIGGER_PX) {
        if (!hapticFiredRef.current) {
          hapticFiredRef.current = true;
          try {
            navigator.vibrate?.(10);
          } catch {
            // ignore unsupported
          }
        }
        setPhase("ready");
      } else {
        setPhase("pulling");
      }
    };

    const onTouchEnd = async () => {
      if (!trackingRef.current) return;
      const wasLocked = lockedVerticalRef.current;
      const reachedTrigger = pullPxRef.current >= TRIGGER_PX;
      resetGesture();

      if (!wasLocked) return;

      if (!reachedTrigger) {
        setPhase("idle");
        setPullPx(0);
        return;
      }

      setPhase("refreshing");
      setPullPx(HOLDING_PX);
      const startedAt = Date.now();
      try {
        await onRefreshRef.current();
      } catch {
        // ignore — page handles its own error state
      }
      // Keep minimum 420ms spin so refresh feels deliberate and readable
      const elapsed = Date.now() - startedAt;
      if (elapsed < 420) {
        await new Promise((r) => window.setTimeout(r, 420 - elapsed));
      }

      setPhase("done");
      setPullPx(HOLDING_PX);
      doneTimerRef.current = window.setTimeout(() => {
        setPhase("idle");
        setPullPx(0);
        doneTimerRef.current = null;
      }, 850);
    };

    window.addEventListener("touchstart", onTouchStart, { passive: true });
    window.addEventListener("touchmove", onTouchMove, { passive: false });
    window.addEventListener("touchend", onTouchEnd, { passive: true });
    window.addEventListener("touchcancel", onTouchEnd, { passive: true });

    return () => {
      if (doneTimerRef.current) {
        window.clearTimeout(doneTimerRef.current);
      }
      window.removeEventListener("touchstart", onTouchStart);
      window.removeEventListener("touchmove", onTouchMove);
      window.removeEventListener("touchend", onTouchEnd);
      window.removeEventListener("touchcancel", onTouchEnd);
    };
  }, []);

  const visibleHeight = phase === "idle" ? 0 : Math.round(pullPx);
  const progress = Math.min(1, pullPx / TRIGGER_PX);
  const isActivelyDragging = phase === "pulling" || phase === "ready";

  return (
    <div
      aria-live="polite"
      className="w-full overflow-hidden flex items-center justify-center pointer-events-none select-none"
      style={{
        height: `${visibleHeight}px`,
        transition: isActivelyDragging ? "none" : "height 220ms cubic-bezier(0.22, 1, 0.36, 1)",
      }}
    >
      {phase !== "idle" && (
        <div
          className={`inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-medium surface-card shadow-sm transition-colors ${
            phase === "ready" || phase === "done" ? "text-emerald-400" : "text-slate-300"
          }`}
          style={{
            opacity: isActivelyDragging ? Math.max(0.25, Math.min(1, progress * 1.15)) : 1,
            transform: `scale(${isActivelyDragging ? 0.92 + progress * 0.08 : 1})`,
            transition: isActivelyDragging ? "none" : "opacity 180ms ease, transform 180ms ease",
          }}
        >
          {phase === "refreshing" ? (
            <RefreshCw className="w-3.5 h-3.5 animate-spin text-emerald-400" />
          ) : phase === "done" ? (
            <Check className="w-3.5 h-3.5 text-emerald-400" />
          ) : (
            <ArrowDown
              className="w-3.5 h-3.5 transition-transform duration-150"
              style={{ transform: `rotate(${phase === "ready" ? 180 : Math.round(progress * 150)}deg)` }}
            />
          )}
          <span>
            {phase === "refreshing"
              ? "Memperbarui data..."
              : phase === "done"
                ? "Data diperbarui"
                : phase === "ready"
                  ? "Lepas untuk perbarui"
                  : "Tarik untuk perbarui"}
          </span>
        </div>
      )}
    </div>
  );
}
