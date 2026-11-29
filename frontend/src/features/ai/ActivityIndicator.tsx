import type { Language } from "@/types/domain";
import { translate, useLocale } from "@/i18n/locale";
import { Sparkles } from "lucide-react";
import type { AIState } from "@/bridge/ai";
import type { PipelineState } from "@/bridge/pipeline";
import { usePipeline } from "./pipeline-context";
import { useAI } from "./context";

export function waitingPublications(state: PipelineState) {
  return ["queued", "paused", "waiting_for_route"].reduce((total, status) => total + (state.counts[status] ?? 0), 0);
}

export function batchFinished(state: PipelineState) {
  const batch = state.batch;
  return !state.running && !state.pausedByUser && !state.nextRetryAt && state.resumeCount === 0 &&
    !!batch && batch.total > 0 && batch.processed >= batch.total;
}

export function engineStatus(state: PipelineState | null, ai: AIState | null, error: string | null, language: Language = "ru") {
  if (error) return { label: "Ошибка", tone: "danger", detail: error };
  if (!state) return { label: "Нет связи", tone: "muted", detail: "Состояние очереди пока недоступно." };
  const manual = ai?.job?.status === "running";
  const collecting = state.collection?.status === "running" || state.run.phase === "collecting";
  if ((state.running && (!collecting || state.current)) || manual) {
    const batch = state.batch;
    return { label: batch && batch.total > 0 ? translate(language, "Анализ ") + batch.processed.toLocaleString(language) + "/" + batch.total.toLocaleString(language) : "Анализируется",
      tone: "active", detail: state.current?.title };
  }
  if (state.nextRetryAt && !state.retryBusy) return { label: "Ждёт квоту", tone: "warning", detail: new Date(state.nextRetryAt * 1000).toLocaleString(language) };
  if (state.pausedByUser ?? (state.paused && !state.nextRetryAt && !(state.waitingCount || state.counts.waiting_for_route))) {
    return { label: "Пауза", tone: "muted" };
  }
  if (batchFinished(state)) return { label: "Готово", tone: "ready", detail: "Подтверждённая партия завершена." };
  if (state.blockingJob) {
    const code = state.blockingJob.code;
    const requiresAction = ["AI_AUTH", "AI_KEY_MISSING", "AI_BILLING", "AI_CONSENT", "AI_BUDGET", "CLOUD_RUN_LIMIT", "AI_MONEY_LIMIT"].includes(code);
    return { label: requiresAction ? "Ошибка" : "Нет маршрута", tone: requiresAction ? "danger" : "warning", detail: state.blockingJob.message };
  }
  if (state.running || state.nextRetryAt) return { label: "Подготовка", tone: "muted" };
  if ((state.resumeCount ?? 0) > 0 && !state.blockingJob) {
    return { label: "Партия остановлена", tone: "muted", detail: "Ожидающие задания можно продолжить." };
  }
  if (ai?.ollamaServer?.status === "starting" || ai?.connections && Object.values(ai.connections).includes("checking")) {
    return { label: "Проверка", tone: "muted" };
  }
  const mode = ai?.settings.mode;
  const provider = mode === "ollama" ? "ollama" : mode === "manual" ? ai?.settings.manualProvider ?? "openrouter" : null;
  const ready = provider ? ai?.connections[provider] === "available" : Boolean(ai?.catalog?.models.some(model =>
    model.provider === "openrouter" && model.available && model.fresh &&
    (model.freeAccess === "zero_price" || mode === "budget" && model.freeAccess === "paid") &&
    ai.settings.consent && ai.settings.enabledCloud?.includes(model.provider) && !model.policy.excluded)
    || ai?.settings.fallback && ai?.connections.ollama === "available");
  return (ai?.routeReady ?? ready) ? { label: "Готов", tone: "ready" } : { label: "Нет маршрута", tone: "muted" };
}

export function ActivityIndicator({ onQueue }: { onQueue: () => void }) {
  const { language, t } = useLocale();
  const pipeline = usePipeline();
  const ai = useAI();
  const status = engineStatus(pipeline.state, ai.state, pipeline.error ?? (pipeline.state ? null : ai.error), language);
  const count = pipeline.state ? waitingPublications(pipeline.state) : null;
  const label = "AI · " + t(status.label);
  const description = label + (count === null ? "" : t(" · ожидают ") + count.toLocaleString(language)) + t(" · открыть очередь");
  return <button type="button" className="ai-navigation" data-tone={status.tone} aria-label={description}
    title={description + (status.detail ? "\n" + t(status.detail) : "")} onClick={onQueue}>
    <Sparkles size={16} aria-hidden="true" /><span className="ai-navigation-label">{label}</span>
    {count !== null && <b className="ai-navigation-count" aria-hidden="true">{count.toLocaleString(language)}</b>}
  </button>;
}
