import { useLocale } from "@/i18n/locale";
import { Select, SelectOption } from "@/components/ui/select";
import {
  Bookmark,
  CheckCheck,
  CircleAlert,
  Star,
  SlidersHorizontal,
  ArrowDownWideNarrow,
  Search,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useStore } from "@/app/store";
import { categories, reasons, statusLabels } from "@/data/demo";
import { SourceIcon } from "@/components/common/SourceIcon";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Button } from "@/components/ui/button";
import type { Discovery, ReviewStatus } from "@/types/domain";
import { usePipeline } from "@/features/ai/pipeline-context";
import { publicationStatus,utilityScore,compactSummary,selectedForDigest } from '@/features/ai/presentation';
import {PublicationActions} from '@/features/settings/PublicationActions';
import {useAI} from '@/features/ai/context';
function matchesStatus(x:Discovery,status:ReviewStatus|'all'|'interesting') {
  const archived=['archived','rejected'].includes(x.reviewStatus)||x.digestDecision==='exclude';
  if(status==='archived')return archived;
  if(status==='rejected')return x.reviewStatus==='rejected';
  if(x.processed||archived)return false;
  if(status==='all')return true;
  if(status==='interesting')return x.favorite;
  if(status==='new'&&(selectedForDigest(x)||utilityScore(x)!==undefined))return false;
  return x.reviewStatus===status;
}
export function DiscoveryList({
  items,
  selected,
  onSelect,
  query,
  setQuery,
  review = false,
  collection,
  collectionCount = 0,
  loadCollection,
}: {
  items: Discovery[];
  selected: string;
  onSelect: (id: string) => void;
  query: string;
  setQuery: (s: string) => void;
  review?: boolean;
  collection?: string;
  collectionCount?: number;
  loadCollection?: () => Promise<void>;
}) {
  const { language, t } = useLocale();
  const { dispatch, state, loadMore } = useStore();
  const pipeline=usePipeline();
  const ai=useAI();
  const [loading, setLoading] = useState(false);
  const [pageError, setPageError] = useState("");
  const [status, setStatus] = useState<ReviewStatus | "all" | "interesting">(
    "all",
  );
  const [category, setCategory] = useState("all");
  const [source, setSource] = useState("all");
  const [sort, setSort] = useState("date");
  const [filters, setFilters] = useState(false);
  const [reason, setReason] = useState("all");
  const [checked,setChecked]=useState<string[]>([]);
  const visible = useMemo(
    () =>
      items
        .filter(
          (x) =>
            (collection || matchesStatus(x,status)) &&
            (category === "all" || x.category === category) &&
            (source === "all" || x.sourceType === source || x.sourceId===source) &&
            (reason === "all" || x.reviewReason === reason) &&
            `${x.title} ${x.content?.normalized??x.summary}`
              .toLowerCase()
              .includes(query.toLowerCase()),
        )
        .sort((a, b) =>
          sort === "date"
            ? b.publishedAt.localeCompare(a.publishedAt)
            : { high: 0, medium: 1, low: 2 }[a.priority] -
              { high: 0, medium: 1, low: 2 }[b.priority],
        ),
    [items, status, category, source, sort, query, reason,collection],
  );
  return (
    <section
      className="discovery-pane"
      aria-label={collection ? t("Сохранённые публикации") : review ? t("Список ручной проверки") : t("Список публикаций")}
    >
      {!collection && <div className="list-toolbar">
        {!review && <div className="filter-tabs">
          {(
            [
              ["all", t("Все")],
              ["new", t("Новые")],
              ["interesting", t("Избранное")],
              ["deferred", t("Отложено")],
              ["archived", t("Архив")],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              className={status === value ? "active" : ""}
              onClick={() => setStatus(value)}
            >
              {label}
              <span>
                {
                  items.filter(x=>matchesStatus(x,value)).length
                }
              </span>
            </button>
          ))}
        </div>}
        <Button
          size="icon"
          variant={filters ? "secondary" : "ghost"}
          aria-label={t("Показать фильтры")}
          aria-expanded={filters}
          onClick={() => setFilters((x) => !x)}
        >
          <SlidersHorizontal size={17} />
        </Button>
      </div>}
      {!collection && state.data.sources.some(s=>s.kind==='telegram')&&<div className="advanced-filters"><label>{t("Канал")}<Select aria-label={t("Telegram канал")} value={source.startsWith('telegram-')?source:'all'} onChange={e=>setSource(e.target.value)}><SelectOption value="all">{t("Все источники")}</SelectOption>{state.data.sources.filter(s=>s.kind==='telegram').map(s=><SelectOption key={s.id} value={s.id}>{s.name}</SelectOption>)}</Select></label></div>}
      {!collection && filters && (
        <div className="advanced-filters">
          <label>
            {t("Категория")}<Select
              aria-label={t("Категория")}
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <SelectOption value="all">{t("Все категории")}</SelectOption>
              {categories.map((c) => (
                <SelectOption key={c}>{c}</SelectOption>
              ))}
            </Select>
          </label>
          <label>
            {t("Источник")}<Select
              aria-label={t("Источник")}
              value={source}
              onChange={(e) => setSource(e.target.value)}
            >
              <SelectOption value="all">{t("Все источники")}</SelectOption>
              {["GitHub", "Telegram", "RSS", "Website", "PyPI"].map((s) => (
                <SelectOption key={s}>{s}</SelectOption>
              ))}
              {state.data.sources.filter(s=>s.kind==='telegram').map(s=><SelectOption key={s.id} value={s.id}>{s.name}</SelectOption>)}
            </Select>
          </label>
          <label>
            {t("Статус")}<Select
              aria-label={t("Статус")}
              value={status}
              onChange={(e) =>
                setStatus(e.target.value as ReviewStatus | "all")
              }
            >
              <SelectOption value="all">{t("Активные")}</SelectOption>
              {Object.entries(statusLabels).map(([v, l]) => (
                <SelectOption value={v} key={v}>
                  {l}
                </SelectOption>
              ))}
            </Select>
          </label>
        </div>
      )}
      {review&&<PublicationActions scope="review" disabled={!visible.length} ids={query||category!=='all'||source!=='all'||reason!=='all'||status!=='all'?visible.map(x=>x.id):undefined}/>}
      {status==='archived'&&<><PublicationActions scope="archive"/><PublicationActions scope="selected" ids={checked.filter(id=>visible.some(x=>x.id===id))}/></>}
      {review && (
        <div className="review-reasons">
          <label>
            {t("Причина проверки")}<Select
              aria-label={t("Причина проверки")}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            >
              <SelectOption value="all">{t("Все причины")}</SelectOption>
              {Object.entries(reasons).map(([v, l]) => (
                <SelectOption key={v} value={v}>
                  {l}
                </SelectOption>
              ))}
            </Select>
          </label>
        </div>
      )}
      {!collection && <div className="list-meta">
        <span>
          {visible.length} {t("материалов")}{" "}
          <span className="demo-label">
            {items.some((x) => x.isDemo === false)
              ? items.some(x=>x.isDemo!==false)?t("Источники + демо"):t("Подключённые")
              : t("Демо")}
          </span>
        </span>
        <label>
          <ArrowDownWideNarrow size={14} />
          <Select
            aria-label={t("Сортировка")}
            value={sort}
            onChange={(e) => setSort(e.target.value)}
          >
            <SelectOption value="date">{t("Сначала новые")}</SelectOption>
            <SelectOption value="priority">{t("По приоритету")}</SelectOption>
          </Select>
        </label>
      </div>}
      <div
        className={`discovery-scroll ${state.preferences.density}`}
        role="list"
        aria-label={collection ? t("Публикации коллекции") : t("Публикации")}
        onKeyDown={(e) => {
          if (
            e.target !== e.currentTarget &&
            !(e.target as HTMLElement).classList.contains("discovery-select")
          )
            return;
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            const index = visible.findIndex((x) => x.id === selected);
            const next =
              visible[
                Math.max(
                  0,
                  Math.min(
                    visible.length - 1,
                    index + (e.key === "ArrowDown" ? 1 : -1),
                  ),
                )
              ];
            if (next) {
              onSelect(next.id);
              document.getElementById(`select-${next.id}`)?.focus();
            }
          }
        }}
      >
        {visible.map((item) => (
          <article
            role="listitem"
            key={item.id}
            className={`discovery-row ${selected === item.id ? "selected" : ""}`}
          >
            <button
              id={`select-${item.id}`}
              className="discovery-select"
              onClick={() => onSelect(item.id)}
              aria-pressed={selected === item.id}
            >
              <SourceIcon type={item.sourceType} />
              <div className="discovery-copy">
                <div className="row-title">
                  <h3>{item.title}</h3>
                  {item.favorite && <Bookmark size={14} />}
                </div>
                  <p>{compactSummary(item,null,language).text}</p>
                {!!item.relatedSources?.length&&<small>{t("Также опубликовано в {count} источниках", {count: item.relatedSources.length})}</small>}
                <div className="row-metadata">
                  <span>{item.sourceType}</span>
                  <span>{item.sourceName ?? item.sourceId}</span>
                  <time>
                    {item.publishedAt
                      ? new Date(item.publishedAt).toLocaleString(language, {
                          day: "2-digit",
                          month: "2-digit",
                          hour: "2-digit",
                          minute: "2-digit",
                        })
                      : t("Дата не указана")}
                  </time>
                </div>
                {!collection && <div className="row-tags">
                  {(item.sourceCategory !== "Developer Tools" || item.sourceCategory !== item.category) &&
                    <span className="tag">{item.category}</span>}
                  <span className="quiet-tag">
                    {item.isDemo === false
                      ? ''
                      : t("Демо")}
                  </span>
                  {item.collections.length > 0 && (
                    <span className="quiet-tag">
                      {t("{count} коллекц.", {count: item.collections.length})}</span>
                  )}
                  {item.reviewReason && review && (
                    <span className="amber-text">
                      {reasons[item.reviewReason]}
                    </span>
                  )}
                </div>}
              </div>
            </button>
            {collection ? <div className="row-side"><Menu label={t("Действия: ") + item.title}>
              <MenuItem onSelect={() => dispatch({ type: "collection_member", id: item.id, collection, included: false })}>
                {t("Убрать из коллекции")}</MenuItem>
            </Menu></div> : <div className="row-side">
              {item.isDemo===false&&<span className="status-pill">{item.aiError?t("Последний AI · Ошибка"):utilityScore(item)!==undefined?`AI готов · ${utilityScore(item)}/100`:item.prefilter?.decision==='archive'?t("Фильтр"):item.pipeline?.status==='failed'?t("AI ошибка · Повторить"):t("Без AI")}</span>}
              {status==='archived'&&<input type="checkbox" aria-label={t("Выбрать {title}", {title: item.title})} checked={checked.includes(item.id)} onChange={e=>setChecked(xs=>e.target.checked?[...xs,item.id]:xs.filter(id=>id!==item.id))}/>}
              <span
                className={`status-pill ${item.reviewStatus === "needs_review" ? "warning" : item.digestSelected ? "mint" : item.interesting ? "warning" : ""}`}
              >
                {item.digestSelected ? (
                  <CheckCheck size={12} />
                ) : item.reviewStatus === "needs_review" ? (
                  <CircleAlert size={12} />
                ) : item.interesting ? (
                  <Star size={12} />
                ) : null}
                {item.isDemo===false?t(publicationStatus(item,ai.state?.job?.status==='running'&&ai.state.job.currentId===item.id?'analyzing':pipeline.state?.current?.discovery_id===item.id?pipeline.state.current.status:item.pipeline?.status)):item.digestSelected?t(item.pipeline?.provenance?.demo_fixture ? "В дайджесте" : "В дайджест"):t(statusLabels[item.reviewStatus])}
              </span>
              <Menu label={t("Действия: {title}", {title: item.title})}>
                <MenuItem
                  onSelect={() =>
                    dispatch({
                      type: "patch",
                      id: item.id,
                      patch: { favorite: !item.favorite },
                    })
                  }
                >
                  {item.favorite ? t("Убрать из избранного") : t("В избранное")}
                </MenuItem>
                <MenuItem
                  onSelect={() =>
                    dispatch({
                      type: "patch",
                      id: item.id,
                      patch: { digestSelected: !item.digestSelected },
                    })
                  }
                >
                  {item.digestSelected
                    ? t("Убрать из дайджеста")
                    : t("Добавить в дайджест")}
                </MenuItem>
                <MenuItem
                  onSelect={() =>
                    dispatch({
                      type: "patch",
                      id: item.id,
                      patch: { reviewStatus: "deferred",digestDecision:'later',digestSelected:false },
                    })
                  }
                >
                  {t("Отложить")}</MenuItem>
                <MenuItem
                  onSelect={() =>
                    dispatch({
                      type: "patch",
                      id: item.id,
                      patch: { reviewStatus: "rejected" },
                    })
                  }
                >
                  {t("Отклонить")}</MenuItem>
                <MenuItem
                  onSelect={() =>
                    dispatch({
                      type: "patch",
                      id: item.id,
                      patch: { reviewStatus: "new",digestDecision:null,digestSelected:false },
                    })
                  }
                >
                  {t("Восстановить")}</MenuItem>
              </Menu>
            </div>}
            {review&&<div className="review-item-actions"><Button size="sm" onClick={()=>dispatch({type:'patch',id:item.id,patch:{digestDecision:'keep'}})}>{t("В дайджест")}</Button><Button size="sm" onClick={()=>dispatch({type:'patch',id:item.id,patch:{digestDecision:'later'}})}>{t("Отложить")}</Button><Button size="sm" onClick={()=>dispatch({type:'patch',id:item.id,patch:{digestDecision:'exclude'}})}>{t("В архив")}</Button><PublicationActions scope="selected" ids={[item.id]} reviewItem/><p>{item.pipeline?.reason??item.prefilter?.reason??t("Требуется ручное решение.")}</p></div>}
          </article>
        ))}
        {collection && visible.length === 0 && <div className="empty-state">
          <h3>{query ? t("Ничего не найдено") : collectionCount ? t("Загрузите сохранённые публикации") : t("Коллекция пуста")}</h3>
          {!query && !collectionCount && <p>{t("Откройте публикацию в обзоре и выберите эту коллекцию в Reader.")}</p>}
        </div>}
        {!collection && visible.length === 0 && (
          <div className="empty-state">
            <Search size={28} />
            <h3>
              {review ? t("Нет материалов для проверки") : t("Материалы не найдены")}
            </h3>
            <p>{t("Измените запрос или сбросьте фильтры.")}</p>
            <Button
              onClick={() => {
                setStatus("all");
                setCategory("all");
                setSource("all");
                setReason("all");
                setQuery("");
              }}
            >
              {t("Сбросить фильтры")}</Button>
          </div>
        )}
      </div>
      <div className="list-footer">
        <span>
          {collection ? items.length + " / " + collectionCount + t(" загружено") : state.items.some((x) => x.isDemo === false)
            ? `${state.items.length} загружено / ${state.data.totalItems ?? state.items.length} всего`
            : t("Синтетические материалы · без подключения к сети")}
        </span>
        {(collection ? loadCollection && items.length < collectionCount : loadMore && state.items.length < (state.data.totalItems ?? 0)) && (
          <Button
            size="sm"
            disabled={loading}
            onClick={() => {
              setLoading(true);
              setPageError("");
              void (collection ? loadCollection!() : loadMore!())
                .catch((e) => setPageError(String(e)))
                .finally(() => setLoading(false));
            }}
          >
            {loading ? t("Загрузка…") : t("Загрузить ещё")}
          </Button>
        )}
        {pageError && <span role="alert">{pageError}</span>}
        {!collection && <span>{state.processedIds.length} {t("обработано")}</span>}
      </div>
    </section>
  );
}
