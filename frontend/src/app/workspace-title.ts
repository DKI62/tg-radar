import { useEffect, useState } from 'react';

/** The workspace title follows the user's local clock, independently of saved digests. */
export function workspaceTitleAt(date: Date): string {
  const hour = date.getHours();
  if (hour >= 5 && hour < 12) return 'Утренний обзор';
  if (hour >= 12 && hour < 17) return 'Дневной обзор';
  if (hour >= 17 && hour < 23) return 'Вечерний обзор';
  return 'Ночной обзор';
}

export function useWorkspaceTitle(): string {
  const [title, setTitle] = useState(() => workspaceTitleAt(new Date()));
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const update = () => {
      clearTimeout(timer);
      const now = new Date();
      setTitle(workspaceTitleAt(now));
      const next = new Date(now);
      const nextHour = [5, 12, 17, 23].find(hour => hour > now.getHours());
      if (nextHour === undefined) {
        next.setDate(next.getDate() + 1);
        next.setHours(5, 0, 0, 0);
      } else {
        next.setHours(nextHour, 0, 0, 0);
      }
      timer = setTimeout(update, Math.max(1, next.getTime() - now.getTime()));
    };
    update();
    window.addEventListener('focus', update);
    document.addEventListener('visibilitychange', update);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('focus', update);
      document.removeEventListener('visibilitychange', update);
    };
  }, []);
  return title;
}
