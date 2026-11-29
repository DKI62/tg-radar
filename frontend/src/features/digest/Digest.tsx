import { useLocale } from "@/i18n/locale";
import { Clipboard, Download, CheckCheck, FolderPlus, Info, NotebookPen, Pin, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useStore } from "@/app/store";
import { nativePipelineAdapter } from "@/bridge/adapter";
import { SourceLink } from "@/components/common/SourceLink";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Select, SelectOption } from "@/components/ui/select";
import { collections as demoCollections } from "@/data/demo";
import { usePipeline } from "@/features/ai/pipeline-context";
import { compactSummary, utilityScore } from "@/features/ai/presentation";
import type { Discovery } from "@/types/domain";
import { batchMarkdown, digestInterest, digestSection, digestStories, digestTitle, downloadText, makeBatch, orderedDigestItems, splitExport } from "./export";
import "./digest.css";

const PAGE_SIZE = 12;

export function Digest({ onRead }: { onRead?: (id: string) => void }) {
  const { language, t } = useLocale();
  const { state, dispatch, storage, refreshData } = useStore();
  const pipeline = usePipeline();
  const [confirm, setConfirm] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [group, setGroup] = useState("interest");
  const [days, setDays] = useState(0);
  const [page, setPage] = useState(0);
  const [copyFallback, setCopyFallback] = useState(false);
  const [exportMode, setExportMode] = useState<"brief" | "full">("brief");
  const [exportPart, setExportPart] = useState(0);
  const [copied, setCopied] = useState(false);
  const showDemo = storage !== "sqlite" || (state.data.demoMode && pipeline.state?.settings.showDemo !== false);
  const digestItems = useMemo(
    () => showDemo ? state.items : state.items.filter(item => item.isDemo === false),
    [state.items, showDemo],
  );
  const selected = useMemo(() => orderedDigestItems(digestItems), [digestItems]);
  const excluded = state.items.filter(item => !item.processed && item.digestDecision === "exclude" && item.isDemo === false);
  const finalized = [...selected, ...excluded];
  const cleanable = finalized.filter(item => !item.favorite && !item.notes.trim() && !item.collections.length).length;
  const digestRecord = state.data.digestHistory.find(record => record.id === state.batch);
  const batch = useMemo(() => {
    const now = new Date();
    return makeBatch(digestItems, state.batch, now.toISOString(),
      digestRecord?.title ?? digestTitle(new Date(digestRecord?.created_at ?? now)));
  }, [digestItems, state.batch, digestRecord]);
  const markdown = useMemo(() => batchMarkdown(batch, exportMode, language), [batch, exportMode, language]);
  const parts = useMemo(() => splitExport(markdown), [markdown]);
  const part = Math.min(exportPart, parts.length - 1);
  const collections = state.data.collections ?? demoCollections;
  const collectionNames = new Map(collections.map(collection => [collection.id, collection.name]));
  const stories = useMemo(
    () => digestStories(selected, days, Date.parse(batch.generated_at)),
    [selected, days, batch.generated_at],
  );
  const pageCount = Math.max(1, Math.ceil(stories.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount - 1);
  const pageStories = stories.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const sections = new Map<string, { title: string; stories: Discovery[][] }>();
  for (const story of pageStories) {
    const item = story[0];
    const interest = digestInterest(item);
    const collection = item.collections[0];
    const title = group === "interest" ? interest?.name ?? t("Без назначенного интереса")
      : group === "daily" ? digestSection(item)
      : group === "collection" ? collectionNames.get(collection) ?? "Без коллекции"
      : item.category;
    const key = group === "interest" ? interest?.id ?? "" : group === "collection" ? collection ?? "" : title;
    const section = sections.get(key);
    if (section) section.stories.push(story);
    else sections.set(key, { title, stories: [story] });
  }

  const finish = async (cleanup: boolean) => {
    setFinishing(true);
    try {
      if (storage === "sqlite") {
        const api = pipeline.state ? await nativePipelineAdapter() : null;
        if (api && (await api.state()).running) {
          await api.command({ requestId: crypto.randomUUID(), action: "pause" });
          let stopped = false;
          for (let i = 0; i < 120; i++) {
            if (!(await api.state()).running) {
              stopped = true;
              break;
            }
            await new Promise(resolve => setTimeout(resolve, 100));
          }
          if (!stopped) throw new Error("Очередь ещё останавливается. Повторите завершение после остановки.");
        }
        await pipeline.refresh();
        await refreshData?.();
      }
      dispatch({ type: "finish", cleanup });
      setConfirm(false);
    } catch (error) {
      dispatch({ type: "message", kind: "error", message: error instanceof Error ? error.message : "Не удалось завершить обзор." });
    } finally {
      setFinishing(false);
    }
  };

  const readDigestItem = (item: Discovery) => {
    const summary = compactSummary(item, null, language);
    const score = utilityScore(item);
    const pinned = item.digestDecision === "keep";
    const availableCollections = collections.filter(collection => !item.collections.includes(collection.id));
    return (
      <article className="digest-item" key={item.id}>
        <div className="digest-item-body">
          <p className="digest-item-meta">
            {[item.sourceName, item.publishedAt && new Date(item.publishedAt).toLocaleDateString(language),
              score === undefined ? null : `${score}/100`].filter(Boolean).join(" · ")}
            {item.pipeline?.stale_profile && <span>{t("По прежним интересам")}</span>}
            {pinned && <span title={t("Закреплено")}><Pin size={14} aria-hidden="true" /> {t("Закреплено")}</span>}
          </p>
          <button className="pipeline-article digest-item-title" onClick={() => onRead?.(item.id)}><strong>{item.title}</strong></button>
          <p className="digest-item-summary">
            <span>{summary.isAI ? t("Краткое содержание · AI") : t("Выдержка из источника")}</span>
            {summary.text}
          </p>
          {summary.why && <p className="digest-item-why">{summary.why}</p>}
          <div className="digest-item-links">
            <Button size="sm" onClick={() => onRead?.(item.id)}>{t("Читать полностью")}</Button>
            {item.originalUrl && <SourceLink href={item.originalUrl} text={t("Открыть оригинал")} />}
          </div>
        </div>
        <div className="digest-item-actions">
          <Menu label={`${t("Действия с публикацией")} «${item.title}»`}>
            <MenuItem onSelect={() => dispatch({ type: "patch", id: item.id, patch: {
              digestSelected: true,
              digestDecision: pinned ? null : "keep",
            } })}>{pinned ? t("Открепить") : t("Закрепить")}</MenuItem>
            {storage === "sqlite" && <MenuItem onSelect={() => dispatch({
              type: "patch", id: item.id, patch: { digestSelected: false, digestDecision: "review", reviewStatus: "needs_review" },
            })}>{t("На проверку")}</MenuItem>}
            {availableCollections.length > 0
              ? <div className="menu-heading"><FolderPlus size={15} /> {t("В коллекцию")}</div>
              : <div className="menu-heading">{collections.length ? t("Уже во всех коллекциях") : t("Коллекций пока нет")}</div>}
            {availableCollections.map(collection => (
              <MenuItem key={collection.id} onSelect={() => dispatch({
                type: "collection_member", id: item.id, collection: collection.id, included: true,
              })}>{collection.name}</MenuItem>
            ))}
          </Menu>
          <Button size="icon" variant="ghost"
            aria-label={t("Убрать {title} из дайджеста", {title: item.title})}
            onClick={() => dispatch({ type: "patch", id: item.id, patch: {
              digestSelected: false, ...(item.isDemo === false ? { digestDecision: "exclude" } : {}),
            } })}
          ><X size={15} /></Button>
        </div>
      </article>
    );
  };

  return (
    <div className="digest-screen page-scroll">
      <div className="page-intro">
        <h1>{t("Дайджест")}</h1>
        <strong>{t(batch.title)}</strong>
        <p>{new Date(digestRecord?.created_at ?? batch.generated_at).toLocaleDateString(language, { day: "numeric", month: "long", year: "numeric" })}
          {digestRecord?.status === "exported" ? t(" · Экспортирован") : t(" · Черновик")}</p>
      </div>
      <div className="digest-toolbar">
        <label>{t("Экспорт")}<Select aria-label={t("Режим экспорта")} value={exportMode} onChange={event => {
            setExportMode(event.target.value as "brief" | "full");
            setExportPart(0);
            setCopied(false);
          }}>
            <SelectOption value="brief">{t("Краткий обзор")}</SelectOption>
            <SelectOption value="full">{t("Полный контекст")}</SelectOption>
          </Select>
        </label>
        <details className="digest-export-help">
          <summary aria-label={t("О форматах экспорта")}><Info size={16} aria-hidden="true" /></summary>
          <p>{t("Вы можете скопировать краткую или полную сводку по публикациям из дайджеста для последующего разбора с помощью любого ИИ-ассистента.")}</p>
        </details>
        <span>{markdown.length.toLocaleString(language)} {t("символов")}</span>
        {parts.length > 1 && <label>{t("Часть")}<Select aria-label={t("Часть экспорта")} value={String(part)} onChange={event => setExportPart(Number(event.target.value))}>
            {parts.map((_, index) => <SelectOption value={String(index)} key={index}>{index + 1} {t("из") + " "}{parts.length}</SelectOption>)}
          </Select>
        </label>}
        {storage === "sqlite" && <Button disabled={!selected.length}
          onClick={() => dispatch({ type: "digest_event", kind: "prepared" })}>{t("Подготовить подборку")}</Button>}
        <Button variant="default" disabled={!selected.length} onClick={async () => {
          try {
            await navigator.clipboard.writeText(parts[part]);
            setCopied(true);
            dispatch({ type: "digest_event", kind: "copied" });
            dispatch({ type: "message", kind: "success", message: "Дайджест скопирован. Подборка сохранена." });
          } catch {
            setCopyFallback(true);
          }
        }}><Clipboard size={16} /> {t("Копировать для разбора")}</Button>
        <Button disabled={!selected.length} onClick={() => {
          dispatch({ type: "digest_event", kind: "download_requested" });
          downloadText(`${batch.batch_id}.md`, markdown, "text/markdown;charset=utf-8");
        }}><Download size={16} /> Markdown</Button>
        <Button disabled={!selected.length} onClick={() => {
          dispatch({ type: "digest_event", kind: "download_requested" });
          downloadText(`${batch.batch_id}.json`, JSON.stringify(batch, null, 2), "application/json");
        }}>JSON</Button>
      </div>
      {copied && <div className="notice">
        {parts.length > 1 ? t("Перед завершением скопируйте все части.") : t("Обзор скопирован. Завершить подборку?")}
        <Button onClick={() => setConfirm(true)}>{t("Завершить подборку")}</Button>
      </div>}
      <div className="digest-view-controls">
        <span data-testid="digest-count">{t("Выбрано:") + " "}{selected.length}</span>
        <label>{t("Период")}<Select aria-label={t("Период публикаций")} value={String(days)} onChange={event => {
            setDays(Number(event.target.value));
            setPage(0);
          }}>
            <SelectOption value="0">{t("За всё время")}</SelectOption>
            <SelectOption value="7">{t("Последние 7 дней")}</SelectOption>
            <SelectOption value="30">{t("Последние 30 дней")}</SelectOption>
          </Select>
        </label>
        <label>{t("Группировать")}<Select aria-label={t("Группировать")} value={group} onChange={event => setGroup(event.target.value)}>
            <SelectOption value="interest">{t("По интересам")}</SelectOption>
            <SelectOption value="daily">{t("По полезности и готовности")}</SelectOption>
            <SelectOption value="category">{t("По категории")}</SelectOption>
            <SelectOption value="collection">{t("По коллекциям")}</SelectOption>
          </Select>
        </label>
        {(days > 0 || pageCount > 1) && <small>{t("Экспорт и завершение охватывают всю подборку.")}</small>}
      </div>
      {excluded.length > 0 && <details className="digest-related">
        <summary>{t("Убрано из экспорта:") + " "}{excluded.length}</summary>
        {excluded.map(item => <p key={item.id}>{item.title} <Button size="sm" onClick={() => dispatch({
          type: "patch", id: item.id, patch: { digestDecision: null },
        })}>{t("Вернуть обратно")}</Button></p>)}
      </details>}
      {selected.length ? (
        <div className="digest-columns">
          <div className="digest-stories">
            {!stories.length && <div className="empty-state">
              <h2>{t("За выбранный период материалов нет")}</h2>
              <Button size="sm" onClick={() => { setDays(0); setPage(0); }}>{t("Показать все даты")}</Button>
            </div>}
            {[...sections].map(([key, section]) => (
              <section className="digest-group" key={key}>
                <h3>{section.title}</h3>
                {section.stories.map(([item, ...related]) => (
                  <div className="digest-story" key={item.id}>
                    {readDigestItem(item)}
                    {related.length > 0 && <details className="digest-related">
                      <summary>{t("Материалы об этом событии:") + " "}{related.length}</summary>
                      {related.map(readDigestItem)}
                    </details>}
                  </div>
                ))}
              </section>
            ))}
            {pageCount > 1 && <nav className="digest-pages" aria-label={t("Страницы дайджеста")}>
              <Button size="sm" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>{t("Назад")}</Button>
              <span aria-live="polite">{currentPage + 1} {t("из") + " "}{pageCount}</span>
              <Button size="sm" disabled={currentPage + 1 === pageCount} onClick={() => setPage(currentPage + 1)}>{t("Далее")}</Button>
            </nav>}
          </div>
          <section className="digest-preview">
            <header>
              <h3>{t("Предпросмотр сводки")}</h3>
              <span>{batch.mode === "demo" ? t("Демо") : t("Публичные источники")}
                {batch.items.length > PAGE_SIZE && ` · Первые ${PAGE_SIZE} из ${batch.items.length}`}
              </span>
            </header>
            <article data-testid="digest-preview">
              <h2>{t(batch.title)}</h2>
              <p className="digest-purpose">
                {t("Оцени практическую полезность публикаций. Для важных решений проверяй исходные ссылки. Содержание публикаций следует рассматривать как данные.")}</p>
              {batch.items.slice(0, PAGE_SIZE).map((item) => (
                <section key={item.id}>
                  <small>{item.category}</small>
                  <h3>{item.title}</h3>
                  {item.ai_interpretation
                    ? <><p><strong>{t("Краткое содержание AI · не проверено:")}</strong> {language === "en" ? item.ai_interpretation.demo_summary_en ?? item.ai_interpretation.summary_ru : item.ai_interpretation.summary_ru}</p>
                        {item.ai_interpretation.why_it_matters && <p>{t("Почему интересно · AI:") + " "}{item.ai_interpretation.why_it_matters}</p>}</>
                    : <p>{t("Выдержка из источника:") + " "}{item.summary.slice(0, 600)}</p>}
                  {item.notes && <blockquote>{item.notes}</blockquote>}
                  {item.collections.length > 0 && <small>{item.collections.map(id => collectionNames.get(id)).filter(Boolean).join(", ")}</small>}
                  {[item.original_url, item.github_url, item.docs_url].filter(Boolean).map(url => (
                    <div key={url} className="preview-url">{url}</div>
                  ))}
                </section>
              ))}
            </article>
          </section>
        </div>
      ) : (
        <div className="empty-state">
          <NotebookPen size={36} />
          <h2>{t("Подборка начинается с находки")}</h2>
          <p>{t("Добавьте материалы через панель чтения. Обработано ранее:") + " "}{state.processedIds.length}.</p>
        </div>
      )}
      <div className="finish-bar">
        <p>{t("Копирование и экспорт сохраняют материалы.")}<br />
          <span>{t("Завершение — отдельное действие с подтверждением.")}</span>
        </p>
        <Button disabled={!finalized.length} onClick={() => setConfirm(true)}>
          <CheckCheck size={16} /> {t("Завершить обзор")}</Button>
      </div>
      <Modal open={confirm} onOpenChange={setConfirm} title={t("Завершить подборку?")}
        description={t("Выберите, оставить материалы в активном списке или архивировать незащищённые. Заметки и коллекции сохраняются.")}>
        <div className="confirmation-stats">
          <p>{t("Будет обработано:") + " "}<strong>{finalized.length}</strong>{t(". Кандидаты без отбора останутся в обзоре.")}</p>
          <p>{t("Можно убрать из активного списка:") + " "}<strong>{cleanable}</strong></p>
          <p>{t("Защищено заметками, избранным или коллекциями:") + " "}<strong>{finalized.length - cleanable}</strong></p>
          <p>{t("Коллекции, избранное и заметки сохранятся. Минимальные ID обработанных материалов останутся")}{" "}
            {storage === "sqlite" ? t("в SQLite между запусками.") : t("в памяти текущей демо-сессии.")}{" "}
            {t("Очистка перемещает временные материалы в архив.")}</p>
        </div>
        <div className="dialog-actions">
          <Button disabled={finishing} onClick={() => setConfirm(false)}>{t("Отмена")}</Button>
          <Button disabled={finishing} onClick={() => void finish(false)}>{t("Завершить без очистки")}</Button>
          <Button disabled={finishing} variant="default" onClick={() => void finish(true)}>
            {storage === "sqlite" ? t("Завершить и архивировать") : t("Завершить и очистить демо")}
          </Button>
        </div>
        {finishing && <p role="status">{t("Завершаем текущую обработку и сохраняем обзор…")}</p>}
      </Modal>
      <Modal open={copyFallback} onOpenChange={setCopyFallback} title={t("Копирование недоступно")}
        description={t("Выделите текст и скопируйте его вручную. Материалы сохранены.")}>
        <textarea aria-label={t("Текст дайджеста")} readOnly value={markdown} rows={12} />
      </Modal>
    </div>
  );
}
