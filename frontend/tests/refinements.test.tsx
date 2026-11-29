import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ToastItem, toastDurations } from "@/components/common/Toasts";
import type { NotificationKind } from "@/types/domain";
import { initialState, reducer } from "@/app/store";
import {
  initialScan,
  scanReducer,
  useDemoScan,
} from "@/features/scanning/controller";
describe("notification lifecycle", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());
  for (const kind of [
    "success",
    "info",
    "warning",
    "undo",
  ] as NotificationKind[])
    it(`dismisses ${kind} after its duration and exit`, () => {
      const dispatch = vi.fn();
      render(
        <ToastItem
          notification={{ id: 1, message: "Session update", kind }}
          dispatch={dispatch}
        />,
      );
      act(() => vi.advanceTimersByTime(toastDurations[kind] - 1));
      expect(dispatch).not.toHaveBeenCalled();
      act(() => vi.advanceTimersByTime(1));
      expect(screen.getByTestId("toast")).toHaveClass("toast-exit");
      act(() => vi.advanceTimersByTime(180));
      expect(dispatch).toHaveBeenCalledWith({
        type: "dismiss_notification",
        id: 1,
      });
    });
  it("pauses while hovered and resumes remaining time", () => {
    const dispatch = vi.fn();
    render(
      <ToastItem
        notification={{ id: 2, message: "Hover", kind: "info" }}
        dispatch={dispatch}
      />,
    );
    act(() => vi.advanceTimersByTime(1000));
    fireEvent.pointerEnter(screen.getByTestId("toast"));
    act(() => vi.advanceTimersByTime(10000));
    expect(dispatch).not.toHaveBeenCalled();
    fireEvent.pointerLeave(screen.getByTestId("toast"));
    act(() => vi.advanceTimersByTime(1999));
    expect(screen.getByTestId("toast")).not.toHaveClass("toast-exit");
    act(() => vi.advanceTimersByTime(1));
    expect(screen.getByTestId("toast")).toHaveClass("toast-exit");
  });
  it("pauses while a control is focused", () => {
    const dispatch = vi.fn();
    render(
      <ToastItem
        notification={{ id: 3, message: "Focus", kind: "info" }}
        dispatch={dispatch}
      />,
    );
    fireEvent.focus(screen.getByRole("button", { name: "Скрыть уведомление" }));
    act(() => vi.advanceTimersByTime(9000));
    expect(dispatch).not.toHaveBeenCalled();
    fireEvent.blur(screen.getByRole("button", { name: "Скрыть уведомление" }), {
      relatedTarget: null,
    });
    act(() => vi.advanceTimersByTime(3000));
    act(() => vi.advanceTimersByTime(180));
    expect(dispatch).toHaveBeenCalledTimes(1);
  });
  it("keeps important errors until explicitly closed", () => {
    const dispatch = vi.fn();
    render(
      <ToastItem
        notification={{ id: 4, message: "Important error", kind: "error" }}
        dispatch={dispatch}
      />,
    );
    act(() => vi.advanceTimersByTime(600000));
    expect(dispatch).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Скрыть уведомление" }));
    act(() => vi.advanceTimersByTime(180));
    expect(dispatch).toHaveBeenCalledWith({
      type: "dismiss_notification",
      id: 4,
    });
  });
  it("clears all dismissal timers on unmount", () => {
    const dispatch = vi.fn();
    const { unmount } = render(
      <ToastItem
        notification={{ id: 5, message: "Temporary", kind: "undo" }}
        dispatch={dispatch}
      />,
    );
    unmount();
    act(() => vi.runAllTimers());
    expect(dispatch).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
  it("rejects stale dismiss and undo callbacks after a newer action", () => {
    let state = reducer(initialState(), {
      type: "patch",
      id: "demo-001",
      patch: { interesting: false },
    });
    const oldId = state.notification!.id;
    state = reducer(state, {
      type: "patch",
      id: "demo-002",
      patch: { favorite: true },
    });
    const before = state;
    expect(reducer(state, { type: "dismiss_notification", id: oldId })).toBe(
      before,
    );
    expect(reducer(state, { type: "undo", notificationId: oldId })).toBe(
      before,
    );
    expect(
      reducer(state, { type: "undo", notificationId: state.notification!.id })
        .items[1].favorite,
    ).toBe(false);
  });
});
describe("bounded demo scan controller", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
  });
  afterEach(() => vi.useRealTimers());
  it("keeps idle static and does no work while closed", () => {
    const job = vi.fn(() => 2);
    const { result } = renderHook(() => useDemoScan(false, job));
    act(() => vi.advanceTimersByTime(10000));
    expect(result.current.state.status).toBe("idle");
    expect(job).not.toHaveBeenCalled();
  });
  it("finishes only after all six actual demo jobs", () => {
    const job = vi.fn(() => 2);
    const { result } = renderHook(() => useDemoScan(true, job));
    for (let i = 1; i <= 6; i++) {
      act(() => vi.advanceTimersByTime(1100));
      expect(result.current.state.processed).toBe(i * 2);
      expect(result.current.state.status).toBe(
        i === 6 ? "completed" : "running",
      );
    }
    act(() => vi.advanceTimersByTime(10000));
    expect(job).toHaveBeenCalledTimes(6);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("cancels without losing completed work and can restart cleanly", () => {
    const job = vi.fn(() => 2);
    const { result } = renderHook(() => useDemoScan(true, job));
    act(() => vi.advanceTimersByTime(1100));
    act(() => result.current.cancel());
    act(() => vi.advanceTimersByTime(5000));
    expect(result.current.state).toMatchObject({
      status: "cancelled",
      processed: 2,
    });
    expect(job).toHaveBeenCalledTimes(1);
    act(() => result.current.restart());
    expect(result.current.state.processed).toBe(0);
    for (let i = 0; i < 6; i++) act(() => vi.advanceTimersByTime(1100));
    expect(result.current.state.status).toBe("completed");
    expect(job).toHaveBeenCalledTimes(7);
  });
  it("stops at a meaningful error instead of reporting success", () => {
    const job = vi.fn(() => {
      throw Error("demo job failed");
    });
    const { result } = renderHook(() => useDemoScan(true, job));
    act(() => vi.advanceTimersByTime(1100));
    expect(result.current.state).toMatchObject({
      status: "error",
      processed: 0,
    });
    act(() => vi.advanceTimersByTime(11000));
    expect(job).toHaveBeenCalledTimes(1);
  });
  it("pauses work in a hidden document and cleans up after unmount", () => {
    const job = vi.fn(() => 2);
    const { unmount } = renderHook(() => useDemoScan(true, job));
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    act(() => vi.advanceTimersByTime(9000));
    expect(job).not.toHaveBeenCalled();
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    act(() => vi.advanceTimersByTime(1100));
    expect(job).toHaveBeenCalledTimes(1);
    unmount();
    act(() => vi.runAllTimers());
    expect(job).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("ignores late phase callbacks after cancellation", () => {
    const cancelled = scanReducer(
      { ...initialScan, status: "running", processed: 4, completedPhases: 2 },
      { type: "cancel" },
    );
    expect(scanReducer(cancelled, { type: "advance", processed: 2 })).toBe(
      cancelled,
    );
  });
});
