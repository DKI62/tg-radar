import { useLocale } from "@/i18n/locale";
import { useEffect, useRef, useState } from "react";
import { Check, Pause, TriangleAlert } from "lucide-react";
import { Modal } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { useStore } from "@/app/store";
import type { SourceScanProgress, SourceScanRequest } from "@/bridge/data";
import { BridgeError } from "@/bridge/data";
export const terminalScan = (status: string) =>
  ["completed", "partial", "cancelled", "error"].includes(status);
const phases: Record<string, string> = {
  preparing: "Подготовка",
  fetching: "Получаем источник",
  parsing: "Разбираем метаданные",
  deduplicating: "Проверяем identities",
  saving: "Сохраняем в SQLite",
  cancelling: "Завершаем текущую операцию",
  completed: "Проверка завершена",
  partial: "Проверка завершена частично",
  cancelled: "Проверка отменена",
  error: "Проверка завершилась с ошибкой",
};
const results: Record<string, string> = {
  success: "Успешно",
  not_modified: "Без изменений · 304",
  partial: "Есть ещё записи",
  error: "Ошибка",
  cancelled: "Отменено",
};

export function RealScanDialog({
  request,
  onClose,
  onResults,
}: {
  request: SourceScanRequest;
  onClose: () => void;
  onResults: () => void;
}) {
  const { t } = useLocale();
  const { sourcesApi } = useStore();
  const api = useRef(sourcesApi);
  api.current = sourcesApi;
  const start = useRef<Promise<SourceScanProgress> | null>(null);
  const [progress, setProgress] = useState<SourceScanProgress | null>(null);
  const [error, setError] = useState("");
  const [cancelled, setCancelled] = useState(false);
  const [notStarted, setNotStarted] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const done = progress !== null && terminalScan(progress.status);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const publish = (value: SourceScanProgress) => {
      if (active) {
        setProgress(value);
        setError("");
      }
    };
    const poll = async () => {
      try {
        if (!api.current)
          throw new Error("Реальный сбор доступен в desktop-приложении.");
        const value = await api.current.poll(request.runId);
        if (!active) return;
        publish(value);
        if (!terminalScan(value.status))
          timer = setTimeout(() => {
            void poll();
          }, 500);
      } catch (e) {
        if (active)
          setError(
            e instanceof Error
              ? e.message
              : "Не удалось получить прогресс. Проверка может ещё выполняться.",
          );
      }
    };
    const begin = async () => {
      try {
        if (!api.current)
          throw new Error("Реальный сбор доступен в desktop-приложении.");
        setNotStarted(false);
        start.current ??= api.current.start(request);
        const value = await start.current;
        if (!active) return;
        publish(value);
        // Always poll once, including a fast terminal reply, to merge its committed delta.
        await poll();
      } catch (e) {
        if (active) {
          start.current = null;
          setNotStarted(
            e instanceof BridgeError &&
              ["INVALID_INPUT", "SCAN_BUSY"].includes(e.code),
          );
          setError(
            e instanceof Error
              ? e.message
              : "Запуск не подтверждён. Повторите запрос с тем же ID.",
          );
        }
      }
    };
    void begin();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [request, attempt]);
  const cancel = async () => {
    if (done || notStarted) {
      onClose();
      return;
    }
    setCancelled(true);
    try {
      await start.current;
      if (!api.current) return;
      const value = await api.current.cancel(request.runId);
      setProgress(value);
      setAttempt((x) => x + 1);
    } catch (e) {
      setCancelled(false);
      setError(
        e instanceof Error
          ? e.message
          : "Отмена не подтверждена. Повторите запрос.",
      );
    }
  };
  const percent = progress?.total
    ? Math.floor((progress.checked / progress.total) * 100)
    : done
      ? 100
      : 0;
  return (
    <Modal
      open
      onOpenChange={(v) => {
        if (!v) void cancel();
      }}
      title={
        request.testOnly ? t("Тест соединения") : t("Проверка публичных источников")
      }
      description={
        request.testOnly
          ? t("Реальный запрос и разбор, без импорта записей и продвижения checkpoint.")
          : t("Реальная сеть · короткие фрагменты · SQLite · без AI")
      }
      className="scan-dialog real-scan-dialog"
    >
      <div className="scan-mode">
        <span className="dot" /> Optical Intelligence{" "}
        <span>{t("Публичные источники")}</span>
      </div>
      <div
        className="optical-surface"
        data-testid="real-optical-scanner"
        data-status={done ? progress.status : "running"}
      >
        <div className="optical-grid" aria-hidden="true" />
        {!done && (
          <div className="optical-beam" aria-hidden="true">
            <span />
            <i />
          </div>
        )}
        <div className="optical-coordinate" aria-hidden="true">
          TG / PUBLIC SOURCES
        </div>
        <div className="scan-typography">
          <span className="eyebrow">
            {progress?.currentSource || t("Подготовка источников")}
          </span>
          <div className="scan-counter">
            <strong>{progress?.checked ?? 0}</strong>
            <span>/ {progress?.total ?? "…"}</span>
          </div>
          <span className="scan-phase">
            {t(phases[progress?.phase ?? "preparing"] ?? progress?.phase ?? "")}
          </span>
        </div>
        {done && (
          <span className="real-scan-terminal">
            {progress.errors ? (
              <TriangleAlert size={30} />
            ) : (
              <Check size={30} />
            )}
          </span>
        )}
      </div>
      <div className="scan-live" role="status">
        <span>{t(phases[progress?.phase ?? "preparing"] ?? "")}</span>
        <b>{percent}{t("% источников")}</b>
      </div>
      <div
        className="scan-phase-track"
        role="progressbar"
        aria-label={t("Проверено источников")}
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <span
          className={done ? "done" : "current"}
          style={{ flex: Math.max(1, percent) }}
        />
        <span style={{ flex: Math.max(1, 100 - percent) }} />
      </div>
      <div className="real-scan-counts">
        <span>
          {t("Получено") + " "}<b>{progress?.fetched ?? 0}</b>
        </span>
        <span>
          {t("Новых") + " "}<b>{progress?.newCount ?? 0}</b>
        </span>
        <span>
          {t("Известных") + " "}<b>{progress?.known ?? 0}</b>
        </span>
        <span>
          {t("Ошибок") + " "}<b>{progress?.errors ?? 0}</b>
        </span>
      </div>
      <div className="real-scan-results">
        {progress?.results.map((result) => (
          <div key={result.sourceId}>
            <strong>{result.name}</strong>
            <span>
              {results[result.status] ?? result.status} · {result.fetched}{" "}
              {t("получено ·") + " "}{result.newCount} {t("новых ·") + " "}{result.known} {t("известных")}</span>
            {result.error && <p className="source-error">{t(result.error)}</p>}
            {result.warning && <p>{result.warning}</p>}
          </div>
        ))}
      </div>
      {done && progress.total === 0 && (
        <p className="notice">
          {t("Нет включённых публичных источников. Добавьте или включите источник.")}</p>
      )}
      {error && (
        <div role="alert" className="source-error">
          <p>{t(error)}</p>
          <Button onClick={() => setAttempt((x) => x + 1)}>
            {t("Повторить получение состояния")}</Button>
          {notStarted && <Button onClick={onClose}>{t("Закрыть")}</Button>}
        </div>
      )}
      {progress?.error && (
        <p className="source-error" role="alert">
          {t(progress.error)}
        </p>
      )}
      <div className="scan-bottom">
        <span>
          {done
            ? t("Подтверждённые данные сохранены")
            : t("Отмена дождётся текущего сетевого чтения")}
        </span>
        {done ? (
          <>
            <Button onClick={onClose}>{t("Закрыть")}</Button>
            {!request.testOnly && (
              <Button variant="default" onClick={onResults}>
                {t("К находкам")}</Button>
            )}
          </>
        ) : (
          <Button
            onClick={() => {
              void cancel();
            }}
            disabled={cancelled && !error}
          >
            <Pause size={14} />
            {cancelled ? t("Отменяем…") : t("Отменить проверку")}
          </Button>
        )}
      </div>
    </Modal>
  );
}
