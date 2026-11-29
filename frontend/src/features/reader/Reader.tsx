import { useLocale } from "@/i18n/locale";
import { Select, SelectOption } from "@/components/ui/select";
import { useRef, useState, useLayoutEffect, useEffect, type CSSProperties } from "react";
import {
  ArrowLeft,
  Bookmark,
  Check,
  CheckCircle2,
  CircleHelp,
  Focus,
  Star,
  Clock3,
  X,
  BookOpen,
  FolderPlus,
  ShieldQuestion,
  NotebookPen,
} from "lucide-react";
import { useStore } from "@/app/store";
import { categories, collections as demoCollections, statusLabels } from "@/data/demo";
import { SourceIcon } from "@/components/common/SourceIcon";
import { SourceLink } from "@/components/common/SourceLink";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { ReadingSettings, readingWidths } from "./ReadingSettings";
export { FontControls } from "./ReadingSettings";
import type { Discovery } from "@/types/domain";
import { Analysis } from "@/features/ai/Analysis";
import { publicationStatus } from '@/features/ai/presentation';
import { RussianSummary } from "@/features/ai/RussianSummary";
import { TelegramPost } from './TelegramPost';
export type ReaderTab = "summary" | "article" | "analysis" | "sources";
export function Reader({
  item,
  focus,
  setFocus,
  onBack,
  analysisRequest=0,
  articleRequest=0,
  onQueue,
}: {
  item: Discovery;
  focus: boolean;
  setFocus: (s: boolean) => void;
  onBack: () => void;
  analysisRequest?: number;
  articleRequest?:number;
  onQueue?: ()=>void;
}) {
  const { t } = useLocale();
  const { state, dispatch, storage, saving, error, flushNotes } = useStore();
  const real = item.isDemo === false;
  const isSavedDemo = item.pipeline?.provenance?.demo_fixture === true;
  const showSourceText = real || (state.data.offlineDemo && Boolean(item.content?.normalized));
  const collections = state.data.collections ?? demoCollections;
  const [tab, setTab] = useState<ReaderTab>("summary");
  useEffect(()=>{if(analysisRequest)setTab("analysis");},[analysisRequest]);
  useEffect(()=>{if(articleRequest)setTab('article');},[articleRequest]);
  const [normalNotes, setNormalNotes] = useState(false);
  const [focusNotes, setFocusNotes] = useState(false);
  const focusButton = useRef<HTMLButtonElement>(null);
  const wasFocused = useRef(focus);
  useLayoutEffect(() => {
    if (wasFocused.current && !focus)
      focusButton.current?.focus({ preventScroll: true });
    wasFocused.current = focus;
  }, [focus]);
  const notesOpen = focus ? focusNotes : normalNotes;
  const toggleNotes = () =>
    focus ? setFocusNotes((x) => !x) : setNormalNotes((x) => !x);
  const scroll = useRef<HTMLDivElement>(null);
  const positions = useRef<Record<ReaderTab, number>>({
    summary: 0,
    article: 0,
    analysis: 0,
    sources: 0,
  });
  const patch = (p: Partial<Discovery>) =>
    dispatch({ type: "patch", id: item.id, patch: p });
  const switchTab = (next: ReaderTab) => {
    if (scroll.current) positions.current[tab] = scroll.current.scrollTop;
    setTab(next);
  };
  useLayoutEffect(() => {
    if (scroll.current) scroll.current.scrollTop = positions.current[tab];
  }, [tab]);
  const noteEditor = (
    <label className="note-label">
      {t("Мои заметки")}<textarea
        autoFocus={focus}
        value={item.notes}
        onChange={(e) =>
          dispatch({ type: "note", id: item.id, notes: e.target.value })
        }
        onBlur={flushNotes}
        placeholder={t("Добавить заметку…")}
        rows={3}
      />
      <small role="status">
        {storage === "browser"
          ? t("Только в текущей демо-сессии")
          : error
            ? t("Запись не подтверждена")
            : saving
              ? t("Сохраняем…")
              : t("Сохранено в SQLite")}
      </small>
      {storage === "sqlite" && (
        <Button size="sm" onClick={flushNotes}>
          {t("Сохранить заметку")}</Button>
      )}
    </label>
  );

  return (
    <section
      className={`reader ${focus ? "focus-reader" : ""}`}
      data-reading-width={state.preferences.readingWidth}
      style={
        {
          "--reading-width": `${readingWidths.find((w) => w.id === state.preferences.readingWidth)!.px}px`,
          "--reading-size": `${state.preferences.fontSize}px`,
        } as CSSProperties
      }
      aria-label={t("Панель чтения")}
    >
      {focus ? (
        <div className="focus-toolbar">
          <Button variant="ghost" size="sm" onClick={() => setFocus(false)}>
            <ArrowLeft size={16} />{t("К обзору")}</Button>
          <span className="focus-short-title" title={item.title}>
            {item.title}
          </span>
          <span className="focus-source">{item.sourceType}</span>
          <ReadingSettings />
          {item.originalUrl && (
            <SourceLink href={item.originalUrl} text={t("Оригинал")} />
          )}
          <Menu label={t("Действия чтения")}>
            <MenuItem onSelect={toggleNotes}>
              {notesOpen ? t("Скрыть заметки") : t("Показать заметки")}
            </MenuItem>
            <MenuItem
              onSelect={() => patch({ digestSelected: !item.digestSelected })}
            >
              {item.digestSelected
                ? t("Убрать из дайджеста")
                : t("Добавить в дайджест")}
            </MenuItem>
            <MenuItem onSelect={() => patch({ favorite: !item.favorite })}>
              {item.favorite ? t("Убрать из избранного") : t("В избранное")}
            </MenuItem>
          </Menu>
        </div>
      ) : (
        <div className="reader-top">
          <Button className="mobile-back" size="sm" onClick={onBack}>
            <ArrowLeft size={15} />{t("К списку")}</Button>
          <div className="reader-source">
            <SourceIcon small type={item.sourceType} />
            <span>{item.sourceType}</span>
            <span className="reader-source-id">
              {item.sourceName ?? item.sourceId}
            </span>
          </div>
          <div className="reader-tools">
            <ReadingSettings />
            <Button
              variant="ghost"
              size="icon"
              aria-label={
                item.favorite ? t("Убрать из избранного") : t("В избранное")
              }
              aria-pressed={item.favorite}
              onClick={() => patch({ favorite: !item.favorite })}
            >
              <Bookmark
                size={16}
                fill={item.favorite ? "currentColor" : "none"}
              />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label={t("Фокусное чтение")}
              ref={focusButton}
              title={t("Фокусное чтение")}
              onClick={() => setFocus(true)}
            >
              <Focus size={17} />
            </Button>
          </div>
        </div>
      )}
      <header className="reader-heading">
        <span className="eyebrow">
          {real ? item.telegram?t("Telegram · доступный канал"):t("Публичный источник") : t("Учебный материал")} ·{" "}
          {real ? item.sourceName : item.id}
        </span>
        <h2>{item.title}</h2>
        <div className="row-tags">
          {(item.sourceCategory !== "Developer Tools" || item.category !== item.sourceCategory) &&
            <span className="tag">{item.category}</span>}
          <span className="tag">
            {real
              ? t("Метаданные источника")
              : item.sourceType === "GitHub"
                ? "Open Source"
                : "Demo content"}
          </span>
          <span className="quiet-tag">{t(real||isSavedDemo?publicationStatus(item):statusLabels[item.reviewStatus])}</span>
        </div>
      </header>
      <div
        className="reader-tabs"
        role="tablist"
        aria-label={t("Разделы материала")}
      >
        {(
          [
            ["summary", t("Кратко")],
            ["article", t("Читать")],
            ["analysis", t("Анализ")],
            ["sources", t("Источники")],
          ] as const
        ).map(([value, label], i) => (
          <button
            key={value}
            id={`tab-${value}`}
            role="tab"
            aria-controls={`panel-${value}`}
            aria-selected={tab === value}
            tabIndex={tab === value ? 0 : -1}
            onClick={() => switchTab(value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                e.preventDefault();
                const tabs: ReaderTab[] = [
                  "summary",
                  "article",
                  "analysis",
                  "sources",
                ];
                const next = tabs[(i + (e.key === "ArrowRight" ? 1 : 3)) % 4];
                switchTab(next);
                document.getElementById(`tab-${next}`)?.focus();
              }
            }}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        ref={scroll}
        className="reader-scroll"
        onScroll={(e) => {
          positions.current[tab] = e.currentTarget.scrollTop;
        }}
      >
        <div
          className="reader-inner"
          role="tabpanel"
          id={`panel-${tab}`}
          aria-labelledby={`tab-${tab}`}
        >
          {focus && (
            <header className="article-title">
              <span className="eyebrow">
                {item.sourceName ?? item.sourceId} ·{" "}
                {real ? item.telegram?t("Telegram · доступный канал"):t("Публичный источник") : t("Учебный материал")}
              </span>
              <h2>{item.title}</h2>
            </header>
          )}
          {tab==="summary"&&storage==="sqlite"&&<RussianSummary item={item}/>}
          {tab === "summary" && !real && !isSavedDemo && (
            <>
              {storage === "browser" && <section><h3>{t("Суть")}</h3><p>{item.summary}</p></section>}
              <section>
                <h3>{t("Почему это интересно")}</h3>
                <p>{item.why}</p>
              </section>
              <section>
                <h3>{t("Что стоит проверить")}</h3>
                <div className="checklist">
                  {[
                    t("Лицензия и ограничения использования"),
                    t("Поддержка Windows и версии Python"),
                    t("Документация и рабочие примеры"),
                    t("Стабильность API и зависимости"),
                    t("Передача данных и разрешения"),
                    t("Применимость к вашим проектам"),
                  ].map((t) => (
                    <div key={t}>
                      <CircleHelp size={15} />
                      {t}
                    </div>
                  ))}
                </div>
              </section>
              <div className="analysis-grid">
                <section>
                  <h3>{t("Подтверждённые сведения")}</h3>
                  <dl>
                    <dt>{t("Тип источника")}</dt>
                    <dd>{item.sourceType}</dd>
                    <dt>{t("Лицензия")}</dt>
                    <dd>{t("Не проверена")}</dd>
                    <dt>{t("Документация")}</dt>
                    <dd>{item.docsUrl ? t("Ссылка добавлена") : t("Не указана")}</dd>
                    <dt>{t("Совместимость")}</dt>
                    <dd>{t("Требует проверки")}</dd>
                  </dl>
                </section>
                <section>
                  <h3>
                  {t("Демонстрационные правила") + " "}<span className="demo-label">{t("Демо")}</span>
                  </h3>
                  <dl>
                    <dt>{t("Приоритет")}</dt>
                    <dd className="mint-text">
                      {
                        { high: t("Высокий"), medium: t("Средний"), low: t("Низкий") }[
                          item.priority
                        ]
                      }
                    </dd>
                    <dt>{t("Категория")}</dt>
                    <dd>{item.sourceCategory === item.category ? item.category + t(" (рубрика канала)") : item.category}</dd>
                    <dt>{t("Потенциал")}</dt>
                    <dd>{t("Нужен эксперимент")}</dd>
                    <dt>{t("Достоверность")}</dt>
                    <dd className="amber-text">{t("Не подтверждена")}</dd>
                  </dl>
                </section>
              </div>
              <section className="recommendation">
                <ShieldQuestion size={18} />
                <div>
                  <strong>{t("Рекомендация")}</strong>
                  <p>
                    {t("Изучить первоисточник и проверить небольшой пример. Фактический результат AI доступен отдельно во вкладке «Анализ».")}</p>
                </div>
              </section>
            </>
          )}
          {tab === 'article' && real && item.telegram && <TelegramPost item={item}/>}
          {tab === 'article' && showSourceText && !item.telegram && item.content?.normalized && <section><h3>{t("Текст, предоставленный источником")}</h3><div className="telegram-text">{item.content.normalized}</div>{item.content.truncated&&<p className="muted">{t("Сохранён ограниченный фрагмент, полный текст доступен в первоисточнике.")}</p>}</section>}
          {tab === "article" && real && !item.telegram && !item.content?.normalized && (
            <section className="empty-state">
              <BookOpen size={26} />
              <h3>{t("Полный текст не загружен")}</h3>
              <p>
                {t("Сохранён короткий фрагмент источника. Для чтения публикации откройте оригинал в обычном браузере.")}</p>
              {item.originalUrl ? (
                <SourceLink href={item.originalUrl} text={t("Оригинал")} />
              ) : (
                <p>{t("Источник не предоставил безопасную HTTPS-ссылку.")}</p>
              )}
            </section>
          )}
          {tab === "article" && !showSourceText && (
            <>
              <div className="article-controls">
                <span>
                  <BookOpen size={16} /> {t("Синтетическая статья")}</span>
                <span>{t("Синтетический текст · без AI-запросов")}</span>
              </div>
              <article className="article-content">
                {item.article.map((block, i) =>
                  block.type === "quote" ? (
                    <blockquote key={i}>{block.text}</blockquote>
                  ) : block.type === "inline_code" ? (
                    <p key={i}>
                      {t("Пример значения:") + " "}<code>{block.text}</code>
                    </p>
                  ) : block.type === "link" ? (
                    <p key={i}>
                      <SourceLink href={block.href} text={block.text} />
                    </p>
                  ) : block.type === "heading" ? (
                    <h3 key={i}>{block.text}</h3>
                  ) : block.type === "code" ? (
                    <pre key={i}>
                      <code>{block.text}</code>
                    </pre>
                  ) : block.type === "list" ? (
                    <ul key={i}>
                      {block.items.map((x) => (
                        <li key={x}>{x}</li>
                      ))}
                    </ul>
                  ) : (
                    <p key={i}>{block.text}</p>
                  ),
                )}
                <p>
                  {t("Официальные ссылки, если доступны, находятся во вкладке «Источники».")}</p>
                <Button onClick={() => switchTab("sources")}>
                  {t("Перейти к источникам")}</Button>
              </article>
            </>
          )}
          {tab === "analysis" && (
            <>
              <Analysis id={item.id} item={item} onQueue={onQueue}/>
              {storage === "browser" && <div className="notice">
                <ShieldQuestion size={18} />
                <span>
                  {real
                    ? t("Локальная классификация. Модель не подключена; запросы к AI не выполнялись.")
                    : t("Демонстрационный анализ. Модель не подключена; запросы к AI не выполнялись.")}
                </span>
              </div>}
            </>
          )}
          {tab === "sources" && (
            <>
              <details className="analysis-details">
              <summary>{t("Категория и приоритет")}</summary>
              <label>
                {t("Категория")}<Select
                  aria-label={t("Категория")}
                  value={item.category}
                  onChange={(e) =>
                    patch({ category: e.target.value as Discovery["category"] })
                  }
                >
                  {categories.map((c) => (
                    <SelectOption key={c}>{c}</SelectOption>
                  ))}
                </Select>
              </label>
              <label>
                {t("Приоритет")}<Select
                  aria-label={t("Приоритет")}
                  value={item.priority}
                  onChange={(e) =>
                    patch({ priority: e.target.value as Discovery["priority"] })
                  }
                >
                  <SelectOption value="high">{t("Высокий")}</SelectOption>
                  <SelectOption value="medium">{t("Средний")}</SelectOption>
                  <SelectOption value="low">{t("Низкий")}</SelectOption>
                </Select>
              </label>
              </details>
              {!!item.relatedSources?.length&&<section><h3>{t("Другие публикации этого события")}</h3>{item.relatedSources.map(s=><p key={s.id}>{s.url?<SourceLink href={s.url} text={s.name}/>:s.name}</p>)}</section>}
              <div className="notice">
                <CircleHelp size={18} />
                <span>
                  {t("Ссылки не проверялись по сети. Внешняя навигация в desktop-окне отключена.")}</span>
              </div>
              {[
                [t("Оригинал"), item.originalUrl],
                ["GitHub", item.githubUrl],
                [t("Документация"), item.docsUrl],
              ].map(([label, url]) => (
                <section className="source-link" key={label}>
                  <h3>{label}</h3>
                  <p>{url || t("Ссылка не указана")}</p>
                  {url && (
                    <Button
                      size="sm"
                      onClick={() => {
                        void navigator.clipboard
                          .writeText(url)
                          .then(() =>
                            dispatch({
                              type: "message",
                              message:
                                "Адрес скопирован. Откройте его в обычном браузере.",
                            }),
                          )
                          .catch(() =>
                            dispatch({
                              type: "message",
                              message:
                                "Копирование недоступно. Выделите адрес вручную.",
                              kind: "warning",
                            }),
                          );
                      }}
                    >
                      {t("Копировать адрес")}</Button>
                  )}
                </section>
              ))}
              <dl>
                <dt>{t("Тип источника")}</dt>
                <dd>{item.sourceType}</dd>
                <dt>{t("Проверка")}</dt>
                <dd>{t("Не выполнялась")}</dd>
                <dt>{t("Последняя проверка")}</dt>
                <dd>{item.lastCheckedAt || t("Не проводилась")}</dd>
              </dl>
            </>
          )}
        </div>
      </div>
      {focus && notesOpen && (
        <aside className="focus-notes" aria-label={t("Заметка к статье")}>
          <div>
            <strong>{t("Личная заметка")}</strong>
            <Button
              variant="ghost"
              size="icon"
              aria-label={t("Скрыть заметки")}
              onClick={toggleNotes}
            >
              <X size={15} />
            </Button>
          </div>
          {noteEditor}
        </aside>
      )}
      {!focus && (
        <footer className="reader-footer">
          <div className="reader-actions">
            <Button
              variant="default"
              size="sm"
              onClick={() => patch({ digestSelected: !item.digestSelected })}
            >
              <NotebookPen size={15} />
              {item.digestSelected
                ? t("Убрать из дайджеста")
                : t("Добавить в дайджест")}
            </Button>
            <Button
              size="icon"
              aria-label={t("Избранное")}
              aria-pressed={item.favorite}
              onClick={() => patch({ favorite: !item.favorite })}
            >
              <Star
                size={16}
                fill={item.favorite ? "currentColor" : "none"}
              />
            </Button>
            <Menu label={t("Назначить коллекции")} icon={<FolderPlus size={17} />}>
              <div className="menu-heading">
                <FolderPlus size={15} /> {t("Коллекции")}</div>
              {!collections.length && <p className="menu-heading">{t("Создайте коллекцию в разделе «Коллекции»")}</p>}
              {collections.map((c) => (
                <MenuItem
                  key={c.id}
                  onSelect={() => dispatch({ type: "collection_member", id: item.id,
                    collection: c.id, included: !item.collections.includes(c.id) })}
                >
                  {item.collections.includes(c.id) ? (
                    <Check size={15} />
                  ) : (
                    <span className="check-space" />
                  )}
                  {c.name}
                </MenuItem>
              ))}
            </Menu>
            <Menu label={t("Статус материала")}>
              <MenuItem
                onSelect={() =>
                  patch({
                    reviewStatus: "needs_review",
                    reviewReason:
                      item.reviewReason || "Technical verification required",
                  })
                }
              >
                <CircleHelp size={15} />
                {t("На проверку")}</MenuItem>
              <MenuItem onSelect={() => patch({ reviewStatus: "reviewed" })}>
                <CheckCircle2 size={15} />
                {t("Проверено")}</MenuItem>
              <MenuItem onSelect={() => patch({ reviewStatus: "deferred" })}>
                <Clock3 size={15} />
                {t("Отложить")}</MenuItem>
              <MenuItem onSelect={() => patch({ reviewStatus: "rejected" })}>
                <X size={15} />
                {t("Отклонить")}</MenuItem>
              <MenuItem onSelect={() => patch({ reviewStatus: "new" })}>
                {t("Восстановить")}</MenuItem>
              <MenuItem
                onSelect={() =>
                  patch({ reviewStatus: "reviewed", digestSelected: true })
                }
              >
                {t("Одобрить для дайджеста")}</MenuItem>
            </Menu>
          </div>
          <div className="reader-collections">
            {item.collections.map((id) => (
              <button
                key={id}
                title={t("Убрать из коллекции")}
                onClick={() =>
                  dispatch({ type: "collection_member", id: item.id, collection: id, included: false })
                }
              >
                {collections.find((c) => c.id === id)?.name}
                <X size={11} />
              </button>
            ))}
          </div>
          <button
            className="notes-toggle"
            aria-expanded={notesOpen}
            onClick={toggleNotes}
          >
            <NotebookPen size={14} />
            {notesOpen ? t("Скрыть заметки") : t("Показать заметки")}
            {item.notes && <span className="dot" />}
          </button>
          {notesOpen && noteEditor}
        </footer>
      )}
    </section>
  );
}
