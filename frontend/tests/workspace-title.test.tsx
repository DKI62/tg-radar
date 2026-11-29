import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useWorkspaceTitle, workspaceTitleAt } from '@/app/workspace-title';

describe('local workspace title', () => {
  afterEach(() => vi.useRealTimers());

  it.each([
    [4, 59, 'Ночной обзор'], [5, 0, 'Утренний обзор'],
    [11, 59, 'Утренний обзор'], [12, 0, 'Дневной обзор'],
    [16, 59, 'Дневной обзор'], [17, 0, 'Вечерний обзор'],
    [22, 59, 'Вечерний обзор'], [23, 0, 'Ночной обзор'],
    [0, 0, 'Ночной обзор'],
  ])('uses local time %i:%i', (hour, minute, expected) => {
    expect(workspaceTitleAt(new Date(2026, 9, 29, hour, minute))).toBe(expected);
  });

  it.each([
    [4, 59, 'Ночной обзор', 'Утренний обзор'],
    [11, 59, 'Утренний обзор', 'Дневной обзор'],
    [16, 59, 'Дневной обзор', 'Вечерний обзор'],
    [22, 59, 'Вечерний обзор', 'Ночной обзор'],
  ])('updates at the next period without restarting', (hour, minute, before, after) => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 9, 29, hour, minute, 59));
    const { result, unmount } = renderHook(() => useWorkspaceTitle());
    expect(result.current).toBe(before);
    act(() => vi.advanceTimersByTime(1000));
    expect(result.current).toBe(after);
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('keeps the night title across midnight and refreshes after a clock change on focus', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 9, 29, 23, 59, 59));
    const { result, unmount } = renderHook(() => useWorkspaceTitle());
    act(() => vi.advanceTimersByTime(1000));
    expect(result.current).toBe('Ночной обзор');
    vi.setSystemTime(new Date(2026, 9, 30, 12, 1));
    act(() => window.dispatchEvent(new Event('focus')));
    expect(result.current).toBe('Дневной обзор');
    unmount();
  });
});
