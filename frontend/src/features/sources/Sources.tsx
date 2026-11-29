import { translate, useLocale } from "@/i18n/locale";
import { Select, SelectOption } from "@/components/ui/select";
import { useStore } from "@/app/store";
import { Plus } from "lucide-react";
import { SourceIcon } from "@/components/common/SourceIcon";
import { Button } from "@/components/ui/button";
import { Toggle } from "@/features/settings/Settings";
import type { Discovery, Language } from "@/types/domain";
import { useState } from "react";
import type { SourceRecord, SourceScanRequest } from "@/bridge/data";
import { SourceForm } from "./SourceForm";
import { Modal } from "@/components/ui/dialog";
import { TelegramSettings } from '@/features/settings/TelegramSettings';
const timestamp = (value: string | null | undefined, language: Language) =>
  value ? new Date(value).toLocaleString(language) : translate(language, "Ещё не проверялся");
const statuses: Record<string, string> = {
  idle: "Готов",
  checking: "Проверяется",
  success: "Успешно",
  not_modified: "Без изменений · 304",
  partial: "Есть ещё записи",
  error: "Ошибка",
  cancelled: "Отменено",
};
export function Sources({
  onScan,onCollect,
}: {
  onScan?: (request: Omit<SourceScanRequest, "runId">) => void;
  onCollect?:()=>void;
}) {
  const { t, language } = useLocale();
  const { state, dispatch, storage, sourceCommand } = useStore();
  const [form, setForm] = useState<SourceRecord | "new" | null>(null);
  const [remove, setRemove] = useState<SourceRecord | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const real = state.data.sources.filter((x) => x.kind && x.kind !== "demo" && x.kind !== 'telegram');
  const update = async (source: SourceRecord, enabled: boolean) => {
    setBusy(true);
    setError("");
    try {
      await sourceCommand({
        type: "source_save",
        source: {
          id: source.id,
          name: source.name,
          kind: source.kind as "rss" | "github",
          url: source.url!,
          enabled,
          category: source.settings!.category,
          positive: source.settings!.positive,
          negative: source.settings!.negative,
          pageSize: source.settings?.pageSize,
        },
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось сохранить.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="sources-screen page-scroll product-page">
      <header className="product-heading"><h1>{t("Источники")}</h1>
        {storage === "sqlite" && <Button variant="default" onClick={() => onCollect?.()}>{t("Собрать новости")}</Button>}
      </header>
      <TelegramSettings />
      <div className="sources-secondary-heading"><h2>{t("RSS и GitHub")}</h2>
        <Button onClick={() => setForm("new")}><Plus size={16}/>{t("Добавить источник")}</Button>
      </div>
      {error && (
        <p className="source-error" role="alert">
          {t(error)}
        </p>
      )}
      <div className="source-catalog">
        {real.map((source) => (
          <section
            className="public-source"
            key={source.id}
            aria-label={source.name}
          >
            <div className="public-source-heading">
              <SourceIcon type={source.type} />
              <div>
                <h2>{source.name}</h2>
                <p>
                  {source.kind === "github" ? "GitHub Releases" : "RSS / Atom"}{" "}
                  {t("· Публичный источник")}</p>
              </div>
              <span
                className={`status-pill ${source.status === "error" ? "warning" : ""}`}
              >
                {t(statuses[source.status ?? "idle"] ?? source.status ?? "")}
              </span>
            </div>
            <p className="source-address">
              {source.settings?.repository ?? source.url}
            </p>
            <dl className="source-statistics">
              <div>
                <dt>{t("Последняя попытка")}</dt>
                <dd>{timestamp(source.last_attempt_at, language)}</dd>
              </div>
              <div>
                <dt>{t("Успешная проверка")}</dt>
                <dd>{timestamp(source.last_success_at, language)}</dd>
              </div>
              <div>
                <dt>{t("Получено / новых / известных")}</dt>
                <dd>
                  {source.fetched_count ?? 0} / {source.new_count ?? 0} /{" "}
                  {source.known_count ?? 0}
                </dd>
              </div>
              <div>
                <dt>{t("Категория")}</dt>
                <dd>{source.settings?.category}</dd>
              </div>
            </dl>
            {source.error && <p className="source-error">{t(source.error)}</p>}
            {source.next_allowed_at && (
              <p className="amber-text">
                {t("Следующий запрос после") + " "}{timestamp(source.next_allowed_at, language)}
              </p>
            )}
            <div className="public-source-actions">
              <Toggle
                label={t("Включить {source}", {source: source.name})}
                checked={Boolean(source.enabled)}
                onChange={(v) => {
                  if (!busy) void update(source, v);
                }}
              />
              <Button size="sm" onClick={() => setForm(source)} disabled={busy}>
                {t("Изменить")}</Button>
              <Button
                size="sm"
                disabled={storage !== "sqlite" || busy}
                onClick={() =>
                  onScan?.({ sourceIds: [source.id], testOnly: true })
                }
              >
                {t("Тест соединения")}</Button>
              <Button
                size="sm"
                disabled={storage !== "sqlite" || busy}
                onClick={() => onScan?.({ sourceIds: [source.id] })}
              >
                {t("Проверить источник")}</Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setRemove(source)}
                disabled={busy}
              >
                {t("Деактивировать")}</Button>
            </div>
          </section>
        ))}
        {!real.length && (
          <p className="empty-state">
            {t("Добавьте публичный RSS / Atom или GitHub repository.")}</p>
        )}
      </div>
      {(storage==='browser'||state.data.demoMode)&&<>
      <h2 className="demo-sources-heading">
        {t("Демо-план · отдельный учебный сценарий")}</h2>
      {(
        [
          "Telegram",
          "GitHub",
          "RSS",
          "Website",
          "PyPI",
        ] as Discovery["sourceType"][]
      ).map((type) => (
        <section className="source-settings" key={type}>
          <SourceIcon type={type} />
          <div>
            <h2>
              {type === "Website"
                ? t("Официальные сайты")
                : type === "PyPI"
                  ? t("PyPI / релизы")
                  : type}
            </h2>
            <p>
              {
                {
                  Telegram: t("Каналы о технологиях"),
                  GitHub: t("Репозитории и MCP-серверы"),
                  RSS: t("Инженерные блоги"),
                  Website: t("Документация и новости проектов"),
                  PyPI: t("Библиотеки Python"),
                }[type]
              }{" "}
              {t("· Демо")}</p>
            <span className="status-pill">{t("Не подключено · Доступно позже")}</span>
          </div>
          <div className="source-controls">
            <Toggle
              label={t("Включить {source} в демо-план", {source: type})}
              checked={Boolean(
                state.data.sources.find(
                  (x) => x.type === type && (!x.kind || x.kind === "demo"),
                )?.enabled,
              )}
              onChange={(v) =>
                dispatch({ type: "source", sourceType: type, enabled: v })
              }
            />
            <label>
              {t("Интервал")}<Select
                aria-label={t("Интервал {source}", {source: type})}
                value={
                  state.data.sources.find(
                    (x) => x.type === type && (!x.kind || x.kind === "demo"),
                  )?.interval || "evening"
                }
                onChange={(e) =>
                  dispatch({
                    type: "source",
                    sourceType: type,
                    interval: e.target.value,
                  })
                }
              >
                <SelectOption value="evening">{t("По вечерам")}</SelectOption>
                <SelectOption value="manual">{t("Вручную")}</SelectOption>
                <SelectOption value="hourly">{t("Раз в час")}</SelectOption>
              </Select>
            </label>
            <Button size="sm" disabled title={t("Настоящие проверки отключены")}>
              {t("Проверить вручную")}</Button>
          </div>
        </section>
      ))}
      </>}
      {form && (
        <SourceForm
          source={form === "new" ? undefined : form}
          onClose={() => setForm(null)}
        />
      )}
      <Modal
        open={Boolean(remove)}
        onOpenChange={(v) => {
          if (!v && !busy) setRemove(null);
        }}
        title={t("Деактивировать источник?")}
        description={t("Сохранённые находки, заметки, коллекции и история останутся в SQLite.")}
      >
        <p>{remove?.name}</p>
        <div className="scan-bottom">
          <Button disabled={busy} onClick={() => setRemove(null)}>
            {t("Отмена")}</Button>
          <Button
            disabled={busy}
            onClick={() => {
              if (!remove) return;
              setBusy(true);
              void sourceCommand({ type: "source_deactivate", id: remove.id })
                .then(() => setRemove(null))
                .catch((e) => setError(String(e)))
                .finally(() => setBusy(false));
            }}
          >
            {t("Подтвердить деактивацию")}</Button>
        </div>
      </Modal>
    </div>
  );
}
