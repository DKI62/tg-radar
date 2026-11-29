import { useLocale } from "@/i18n/locale";
import { useRef, useState, type FormEvent } from "react";
import { Modal } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Select, SelectOption } from "@/components/ui/select";
import { categories } from "@/data/demo";
import type { SourceInput, SourceRecord } from "@/bridge/data";
import { useStore } from "@/app/store";

export function SourceForm({
  source,
  onClose,
}: {
  source?: SourceRecord;
  onClose: () => void;
}) {
  const { t } = useLocale();
  const { sourceCommand, storage } = useStore();
  const [name, setName] = useState(source?.name ?? "");
  const [kind, setKind] = useState<"rss" | "github">(
    source?.kind === "github" ? "github" : "rss",
  );
  const [url, setUrl] = useState(
    source?.settings?.repository ?? source?.url ?? "",
  );
  const [category, setCategory] = useState(
    source?.settings?.category ?? "Developer Tools",
  );
  const [positive, setPositive] = useState(
    (
      source?.settings?.positive ?? [
        "Codex",
        "MCP",
        "Python",
        "AI agents",
        "developer",
      ]
    ).join(", "),
  );
  const [negative, setNegative] = useState(
    (source?.settings?.negative ?? ["sponsored", "advertisement"]).join(", "),
  );
  const [pageSize, setPageSize] = useState(source?.settings?.pageSize ?? 5);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const errorRef = useRef<HTMLParagraphElement>(null);
  const terms = (text: string) =>
    text
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (!name.trim()) throw new Error("Укажите название источника.");
      if (kind === "rss") {
        let parsed: URL;
        try {
          parsed = new URL(url);
        } catch {
          throw new Error("Укажите полный HTTPS-адрес RSS / Atom.");
        }
        if (
          parsed.protocol !== "https:" ||
          parsed.username ||
          parsed.password ||
          (parsed.port && parsed.port !== "443")
        )
          throw new Error(
            "Разрешён HTTPS без логина, пароля и нестандартного порта.",
          );
      } else if (
        !/^(https:\/\/github\.com\/)?[a-zA-Z0-9-]+\/[a-zA-Z0-9_.-]+\/?$/.test(
          url,
        )
      )
        throw new Error("Укажите GitHub repository: owner/repository.");
      const input: SourceInput = {
        id: source?.id ?? `source-${crypto.randomUUID()}`,
        name: name.trim(),
        kind,
        url: url.trim(),
        enabled: source ? Boolean(source.enabled) : true,
        category,
        positive: terms(positive),
        negative: terms(negative),
        pageSize: url.toLowerCase().includes("openai/codex") ? 1 : pageSize,
      };
      if (
        [input.positive, input.negative].some(
          (list) => list.length > 30 || list.some((x) => x.length > 60),
        )
      )
        throw new Error("Не больше 30 ключевых слов по 60 символов.");
      await sourceCommand({ type: "source_save", source: input });
      onClose();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Не удалось сохранить источник.",
      );
      requestAnimationFrame(() => errorRef.current?.focus());
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      onOpenChange={(v) => {
        if (!v && !busy) onClose();
      }}
      title={source ? t("Изменить источник") : t("Добавить источник")}
      description={
        storage === "sqlite"
          ? t("Публичные RSS / Atom и GitHub Releases. Проверка запускается вручную.")
          : t("Настройка в памяти браузера. Реальная сеть доступна в desktop-приложении.")
      }
      className="source-form-dialog"
    >
      <form
        onSubmit={(e) => {
          void submit(e);
        }}
        className="source-form"
        aria-busy={busy}
        noValidate
      >
        {error && (
          <p className="source-error" role="alert" tabIndex={-1} ref={errorRef}>
            {t(error)}
          </p>
        )}
        <label>
          {t("Название")}<input
            autoFocus
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={busy}
            aria-invalid={Boolean(error && !name.trim())}
          />
        </label>
        <label>
          {t("Тип источника")}<Select
            aria-label={t("Тип источника")}
            value={kind}
            onChange={(e) => setKind(e.target.value as "rss" | "github")}
            disabled={busy}
          >
            <SelectOption value="rss">RSS / Atom</SelectOption>
            <SelectOption value="github">GitHub Releases</SelectOption>
          </Select>
        </label>
        <label>
          {kind === "rss" ? t("Адрес RSS / Atom") : "GitHub repository"}
          <input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={
              kind === "rss"
                ? "https://example.org/feed.xml"
                : "owner/repository"
            }
            disabled={busy}
            maxLength={2048}
          />
        </label>
        <label>
          {t("Категория источника")}<Select
            aria-label={t("Категория источника")}
            value={category}
            onChange={(e) =>
              setCategory(e.target.value as SourceInput["category"])
            }
            disabled={busy}
          >
            {categories.map((x) => (
              <SelectOption key={x}>{x}</SelectOption>
            ))}
          </Select>
        </label>
        <label>
          {t("Положительные ключевые слова")}<input
            value={positive}
            onChange={(e) => setPositive(e.target.value)}
            disabled={busy}
          />
          <small>{t("Через запятую. Совпадения только помечают материалы.")}</small>
        </label>
        <label>
          {t("Отрицательные ключевые слова")}<input
            value={negative}
            onChange={(e) => setNegative(e.target.value)}
            disabled={busy}
          />
        </label>
        {kind === "github" && (
          <label>
            {t("Размер страницы")}<Select
              aria-label={t("Размер страницы")}
              value={pageSize}
              onChange={(e) => setPageSize(Number(e.target.value))}
              disabled={busy}
            >
              <SelectOption value={5}>{t("5 релизов × до 2 страниц")}</SelectOption>
              <SelectOption value={1}>{t("1 релиз × до 3 страниц")}</SelectOption>
            </Select>
            <small>
              {t("Для Codex автоматически используется 1: метаданные assets объёмные.")}</small>
          </label>
        )}
        {source && (
          <p className="muted">
            {t("Изменение адреса создаст новый источник; прежние материалы и заметки сохранятся.")}</p>
        )}
        <div className="scan-bottom">
          <Button
            type="button"
            variant="ghost"
            disabled={busy}
            onClick={onClose}
          >
            {t("Отмена")}</Button>
          <Button type="submit" variant="default" disabled={busy}>
            {busy ? t("Сохраняем…") : t("Сохранить источник")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
