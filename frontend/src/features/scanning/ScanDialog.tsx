import { useLocale } from "@/i18n/locale";
import {
  Check,
  ArrowRight,
  Layers,
  Pause,
  TriangleAlert,
  X,
} from "lucide-react";
import { Modal } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { scanPhases, useDemoScan } from "./controller";
import { useCallback, useEffect, useRef } from "react";
import { useStore } from "@/app/store";
const traces = [
  "AI tools / research",
  "Типизированные инструменты",
  "MCP · permissions",
  "Инженерные материалы",
  "Python / architecture",
  "Локальные правила",
];
export function ScanDialog({
  open,
  onClose,
  onComplete,
  onCancel,
}: {
  open: boolean;
  onClose: () => void;
  onComplete: () => void;
  onCancel: () => void;
}) {
  const { t } = useLocale();
  const {
    runScanPhase,
    cancelScan,
    dispatch,
    storage,
    state: appState,
  } = useStore();
  const runId = useRef(crypto.randomUUID());
  const lastStarted = useRef("");
  useEffect(() => {
    if (open && lastStarted.current !== runId.current) {
      lastStarted.current = runId.current;
      dispatch({ type: "scan_start", runId: runId.current });
    }
  }, [open, dispatch]);
  const runJob = useRef(runScanPhase);
  runJob.current = runScanPhase;
  const phaseJob = useCallback(
    (phase: number) => runJob.current(runId.current, phase),
    [],
  );
  const { state, visible, cancel, restart } = useDemoScan(open, phaseJob);
  const running = state.status === "running";
  const completed = state.status === "completed";
  const phase = scanPhases[Math.min(state.completedPhases, 5)];
  const progress = completed
    ? 100
    : Math.min(
        99,
        Math.floor((state.completedPhases / scanPhases.length) * 100),
      );
  const stop = () => {
    if (running) {
      cancel();
      cancelScan(runId.current);
      onCancel();
    }
  };
  return (
    <Modal
      open={open}
      onOpenChange={(v) => {
        if (!v) {
          stop();
          onClose();
        }
      }}
      title={t("Проверка источников")}
      description={t("Демонстрационный режим · без подключения к сети")}
      className="scan-dialog"
    >
      <div className="scan-mode">
        <span className="dot" /> Optical Intelligence{" "}
        <span>{t("Локальная демонстрация")}</span>
      </div>
      <div
        className="optical-surface"
        data-testid="optical-scanner"
        data-status={state.status}
        data-phase={state.completedPhases}
        data-visible={visible}
      >
        {completed ? (
          <div className="scan-result">
            <span className="scan-result-icon">
              <Check size={27} />
            </span>
            <span className="eyebrow">{t("Исследование завершено")}</span>
            <h3>{t("Полезное — на виду.")}</h3>
            <p>
              {t("Проверено") + " "}{state.processed} {t("учебных материалов.")}{storage === "sqlite" && (
                <span>
                  {" "}
                  {t("Новых:")}{" "}
                  {appState.data.scanHistory.find((x) => x.id === runId.current)
                    ?.new_count ?? 0}{" "}
                  {t("· известных:")}{" "}
                  {appState.data.scanHistory.find((x) => x.id === runId.current)
                    ?.duplicate_count ?? 0}
                  .
                </span>
              )}
              <br />
              {t("Теперь можно перейти к обзору.")}</p>
            <div className="scan-result-detail">
              <span>
                <b>{state.processed}</b> {t("материалов")}</span>
              <span>
                <b>6</b> {t("этапов")}</span>
              <span>
                <b>0</b> {t("сетевых запросов")}</span>
            </div>
          </div>
        ) : (
          <>
            <div className="optical-grid" aria-hidden="true" />
            <div className="optical-traces" aria-hidden="true">
              {traces.map((t, i) => (
                <div
                  key={t}
                  className="optical-trace"
                  data-revealed={i <= state.completedPhases}
                >
                  <span>{String(i + 1).padStart(2, "0")}</span>
                  <div>
                    <strong>{t}</strong>
                    <i />
                    <i />
                  </div>
                  <span className="trace-marker" />
                </div>
              ))}
            </div>
            <div className="optical-beam" aria-hidden="true">
              <span />
              <i />
            </div>
            <div className="optical-coordinate" aria-hidden="true">
              TG / RESEARCH SURFACE
            </div>
            <div className="scan-typography">
              <span className="eyebrow">
                {running
                  ? t("Материалы в обработке")
                  : state.status === "cancelled"
                    ? t("Проверка остановлена")
                    : state.status === "error"
                      ? t("Ошибка этапа")
                      : t("Подготовка")}
              </span>
              <div className="scan-counter">
                <strong key={state.processed}>
                  {String(state.processed).padStart(2, "0")}
                </strong>
                <span>/ {state.total}</span>
              </div>
              <span key={phase.label} className="scan-phase">
                {state.status === "cancelled"
                  ? t("Отменено")
                  : state.status === "error"
                    ? t("Нужна повторная проверка")
                    : phase.label}
              </span>
            </div>
          </>
        )}
      </div>
      <div className="scan-live" role="status" aria-live="polite">
        <span>
          {completed
            ? t("Все этапы завершены")
            : running
              ? phase.detail
              : state.status === "cancelled"
                ? t("Демо-проверка отменена")
                : state.error || t("Подготовка проверки")}
        </span>
        <b>{progress}%</b>
      </div>
      <div
        className="scan-phase-track"
        role="progressbar"
        aria-label={t("Прогресс проверки")}
        aria-valuenow={progress}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        {scanPhases.map((p, i) => (
          <span
            key={p.label}
            className={
              i < state.completedPhases
                ? "done"
                : i === state.completedPhases && running
                  ? "current"
                  : ""
            }
            title={p.detail}
          />
        ))}
      </div>
      <div className="scan-context">
        <Layers size={14} />
        <span>
          {running
            ? t("Текущий источник: {source}", {source: t(phase.source)})
            : `Обработано: ${state.processed} / ${state.total}`}
        </span>
        <span>{t("Учебный набор")}</span>
      </div>
      {state.status === "error" ? (
        <div className="scan-warning" role="alert">
          <TriangleAlert size={15} />
          {t(state.error ?? "")}
        </div>
      ) : (
        <div className="scan-warning">
          <TriangleAlert size={15} />
          <span>
            {state.status === "cancelled"
              ? t("Прогресс остановлен. Классификация, заметки и находки в сессии сохранены.")
              : t("У двух примеров нет официального источника. Данные требуют проверки.")}
          </span>
        </div>
      )}
      <div className="scan-bottom">
        <span>
          {t("Обработано:") + " "}{state.processed} / {state.total}
        </span>
        {running ? (
          <Button onClick={stop}>
            <Pause size={14} />
            {t("Отменить проверку")}</Button>
        ) : completed ? (
          <Button variant="default" onClick={onComplete}>
            {t("К результатам")}<ArrowRight size={15} />
          </Button>
        ) : (
          <div>
            <Button variant="ghost" onClick={onClose}>
              <X size={14} />
              {t("Закрыть проверку")}</Button>
            <Button
              onClick={() => {
                runId.current = crypto.randomUUID();
                lastStarted.current = runId.current;
                dispatch({ type: "scan_start", runId: runId.current });
                restart();
              }}
            >
              {t("Повторить проверку")}</Button>
          </div>
        )}
      </div>
    </Modal>
  );
}
