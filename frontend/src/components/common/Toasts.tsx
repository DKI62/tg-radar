import { useLocale } from "@/i18n/locale";
import { useCallback, useEffect, useRef, useState, type Dispatch } from "react";
import {
  CheckCircle2,
  Info,
  TriangleAlert,
  CircleAlert,
  Undo2,
  X,
} from "lucide-react";
import { useStore, type Action } from "@/app/store";
import type { Notification, NotificationKind } from "@/types/domain";
import { Button } from "@/components/ui/button";
export const toastDurations: Record<NotificationKind, number> = {
  success: 3000,
  info: 3000,
  warning: 5000,
  error: Infinity,
  undo: 6000,
};
export function ToastItem({
  notification,
  dispatch,
}: {
  notification: Notification;
  dispatch: Dispatch<Action>;
}) {
  const [hover, setHover] = useState(false);
  const [focused, setFocused] = useState(false);
  const { t } = useLocale();
  const [closing, setClosing] = useState(false);
  const remaining = useRef(toastDurations[notification.kind]);
  const close = useCallback(() => setClosing(true), []);
  useEffect(() => {
    if (closing || hover || focused || !Number.isFinite(remaining.current))
      return;
    const started = Date.now();
    const timer = setTimeout(close, remaining.current);
    return () => {
      clearTimeout(timer);
      remaining.current = Math.max(
        0,
        remaining.current - (Date.now() - started),
      );
    };
  }, [closing, hover, focused, close]);
  useEffect(() => {
    if (!closing) return;
    const timer = setTimeout(
      () => dispatch({ type: "dismiss_notification", id: notification.id }),
      180,
    );
    return () => clearTimeout(timer);
  }, [closing, dispatch, notification.id]);
  const Icon = {
    success: CheckCircle2,
    info: Info,
    warning: TriangleAlert,
    error: CircleAlert,
    undo: Undo2,
  }[notification.kind];
  return (
    <div
      className={`toast toast-${notification.kind} ${closing ? "toast-exit" : ""}`}
      data-testid="toast"
      role={notification.kind === "error" ? "alert" : "status"}
      aria-live={notification.kind === "error" ? "assertive" : "polite"}
      aria-atomic="true"
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
      onFocusCapture={() => setFocused(true)}
      onBlurCapture={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setFocused(false);
      }}
    >
      <Icon size={17} />
      <span>{t(notification.message)}</span>
      {notification.kind === "undo" && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() =>
            dispatch({ type: "undo", notificationId: notification.id })
          }
        >
          {t("Отменить")}
        </Button>
      )}
      <Button
        size="icon"
        variant="ghost"
        aria-label={t("Скрыть уведомление")}
        onClick={close}
      >
        <X size={14} />
      </Button>
    </div>
  );
}
export function ToastHost() {
  const { state, dispatch } = useStore();
  return (
    <div
      className={`toast-host ${state.preferences.reducedMotion ? "reduced-motion" : ""}`}
    >
      {state.notification && (
        <ToastItem
          key={state.notification.id}
          notification={state.notification}
          dispatch={dispatch}
        />
      )}
    </div>
  );
}
