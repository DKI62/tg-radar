import { useEffect, useReducer, useRef, useState } from "react";
export const scanPhases = [
  {
    label: "Обнаружение",
    detail: "Проверка источников",
    source: "Telegram · демо",
  },
  { label: "Извлечение", detail: "Поиск записей", source: "GitHub · демо" },
  { label: "Проверка", detail: "Удаление дубликатов", source: "RSS · демо" },
  {
    label: "Фильтрация",
    detail: "Применение локальных правил",
    source: "Локальные правила",
  },
  {
    label: "Классификация",
    detail: "Классификация материалов",
    source: "Демо-классификатор",
  },
  {
    label: "Подготовка",
    detail: "Подготовка результатов",
    source: "Учебный набор",
  },
];
export interface ScanState {
  status: "idle" | "running" | "cancelled" | "completed" | "error";
  completedPhases: number;
  processed: number;
  total: number;
  error?: string;
}
export const initialScan: ScanState = {
  status: "idle",
  completedPhases: 0,
  processed: 0,
  total: 12,
};
export type ScanAction =
  | { type: "start" }
  | { type: "advance"; processed: number }
  | { type: "cancel" }
  | { type: "error"; message: string };
export function scanReducer(state: ScanState, action: ScanAction): ScanState {
  switch (action.type) {
    case "start":
      return state.status === "running"
        ? state
        : { ...initialScan, status: "running" };
    case "cancel":
      return state.status === "running"
        ? { ...state, status: "cancelled" }
        : state;
    case "error":
      return state.status === "running"
        ? { ...state, status: "error", error: action.message }
        : state;
    case "advance": {
      if (state.status !== "running") return state;
      const completedPhases = state.completedPhases + 1;
      return {
        ...state,
        completedPhases,
        processed: Math.min(state.total, state.processed + action.processed),
        status: completedPhases === scanPhases.length ? "completed" : "running",
      };
    }
  }
}
// A bounded local demo job; no source, network or model is accessed.
export function runDemoPhase(phase: number): number {
  if (phase < 0 || phase >= scanPhases.length)
    throw new RangeError("Unknown demo phase");
  return 2;
}
export function useDemoScan(
  open: boolean,
  runPhase: (phase: number) => number | Promise<number> = runDemoPhase,
) {
  const [state, dispatch] = useReducer(scanReducer, initialScan);
  const [visible, setVisible] = useState(!document.hidden);
  const generation = useRef(0);
  const inFlight = useRef<string | null>(null);
  useEffect(() => {
    const handler = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", handler);
    return () => document.removeEventListener("visibilitychange", handler);
  }, []);
  useEffect(() => {
    if (open) {
      generation.current++;
      dispatch({ type: "start" });
    }
  }, [open]);
  useEffect(() => {
    if (!open || !visible || state.status !== "running") return;
    const epoch = generation.current;
    const jobKey = `${epoch}:${state.completedPhases}`;
    if (inFlight.current === jobKey) return;
    const timer = setTimeout(async () => {
      inFlight.current = jobKey;
      try {
        const job = runPhase(state.completedPhases);
        const processed = typeof job === "number" ? job : await job;
        if (generation.current === epoch)
          dispatch({
            type: "advance",
            processed,
          });
      } catch {
        if (generation.current === epoch)
          dispatch({
            type: "error",
            message:
              "Не удалось завершить локальный этап. Находки не изменены.",
          });
      } finally {
        if (inFlight.current === jobKey) inFlight.current = null;
      }
    }, 1100);
    return () => clearTimeout(timer);
  }, [open, visible, state.status, state.completedPhases, runPhase]);
  return {
    state,
    visible,
    cancel: () => {
      generation.current++;
      dispatch({ type: "cancel" });
    },
    restart: () => {
      generation.current++;
      dispatch({ type: "start" });
    },
  };
}
