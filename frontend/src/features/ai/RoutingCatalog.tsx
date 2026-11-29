import type { Language } from "@/types/domain";
import { useLocale } from "@/i18n/locale";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Select, SelectOption } from "@/components/ui/select";
import { providerNames, qualityMetrics, type AIAdapter, type AIState, type CatalogModel, type ModelPolicy, type QualityLevel } from "@/bridge/ai";

const grades: QualityLevel[] = ["A", "B", "C"];
const gradeNames = { A: "Приоритет", B: "Резерв", C: "Слабые модели" };
const accessLabels: Record<CatalogModel["freeAccess"], string> = {
  zero_price: "Нулевая цена", paid: "Платная", unverified: "Цена не подтверждена", local: "Локальная",
  account_unverified: "Тариф аккаунта неизвестен", gateway_unverified: "Цена маршрута неизвестна",
};
export const formatInstant = (value: number, language: Language) => new Date(value * 1000).toLocaleString(language);

function CatalogPolicy({ model, disabled, save }: { model: CatalogModel; disabled: boolean; save: (policy: ModelPolicy) => void }) {
  const { t, language } = useLocale();
  const [error, setError] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [override, setOverride] = useState<QualityLevel | "measured">(model.policy.level ?? "measured");
  return <details className="ai-model" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>
      <div className="ai-model-title">
        <strong title={model.id}>{model.name}</strong>
        <span className="muted">{providerNames[model.provider]} · {t(accessLabels[model.freeAccess])}</span>
      </div>
      <span className="ai-model-flags">
        {model.policy.excluded ? <span>{t("Исключена")}</span> : model.policy.pinned ? <span>{t("Закреплена")}</span> : null}
        {!model.fresh ? <span>{t("Устарела")}</span> : model.reason && <span>{t("Ограничена")}</span>}
      </span>
    </summary>
    {expanded && <div className="ai-model-detail">
      <code aria-label={t("Полный идентификатор модели")}>{model.id}</code>
      {model.reason && <p>{t(model.reason)}{model.nextRetryAt ? " · " + formatInstant(model.nextRetryAt, language) : ""}</p>}
      <p>{model.context ? t("Контекст: ") + model.context.toLocaleString(language) : t("Контекст не указан")} · {model.fresh ? t("Проверена ") + formatInstant(model.checkedAt, language) : t("Каталог требует обновления")}</p>
      <p>{model.lastProfile ? t("Последний успешный профиль · ")+model.lastProfile : t("Профиль генерации не подтверждён")}
        {typeof model.lastDurationMs === "number" ? " · "+(model.lastDurationMs/1000).toFixed(1)+t(" с") : ""}</p>
      {model.price && <p>{t("Цена за токен в USD: вход") + " "}{model.price.prompt ?? "—"}{t(", выход") + " "}{model.price.completion ?? "—"}{model.price.request !== undefined && t(", запрос ") + model.price.request}</p>}
      <form onSubmit={event => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const metrics = Object.keys(qualityMetrics) as (keyof typeof qualityMetrics)[];
        const entered = metrics.filter(key => fields.get(key) !== "");
        if (entered.length && entered.length !== metrics.length) { setError(true); return; }
        setError(false);
        save({ ...(override !== "measured" ? { level: override } : {}),
          excluded: fields.has("excluded"), pinned: fields.has("pinned"),
          scores: Object.fromEntries(entered.map(key => [key, Number(fields.get(key))])) });
      }}>
        <div className="ai-model-controls">
          <label>{t("Уровень модели")}<Select aria-label={t("Уровень модели")} value={override} disabled={disabled}
            onChange={event => setOverride(event.target.value as QualityLevel | "measured")}>
            <SelectOption value="measured">{t("По результатам проверки")}</SelectOption>
            {grades.map(grade => <SelectOption key={grade} value={grade}>{grade}</SelectOption>)}
          </Select></label>
          <label><input name="pinned" type="checkbox" disabled={disabled} defaultChecked={model.policy.pinned} /> {t("Закрепить")}</label>
          <label><input name="excluded" type="checkbox" disabled={disabled} defaultChecked={model.policy.excluded} /> {t("Исключить из автоматического выбора")}</label>
        </div>
        <details>
          <summary>{t("Локальная контрольная оценка")}</summary>
          <p>{t("Введите результаты проверки на синтетических примерах по шкале от 0 до 100.")}</p>
          <div className="ai-score-inputs">{Object.entries(qualityMetrics).map(([key, label]) =>
            <label key={key}>{label}<input name={key} type="number" min="0" max="100" step="1"
              disabled={disabled} defaultValue={model.policy.scores?.[key as keyof typeof qualityMetrics]} /></label>
          )}</div>
        </details>
        {error && <p role="alert">{t("Заполните все пять оценок или оставьте все пустыми.")}</p>}
        <Button type="submit" disabled={disabled}>{t("Сохранить правила модели")}</Button>
      </form>
    </div>}
  </details>;
}

export function RoutingCatalog({ state, disabled, update }: {
  state: AIState;
  disabled: boolean;
  update: (operation: (api: AIAdapter) => Promise<AIState>) => Promise<boolean>;
}) {
  const { t } = useLocale();
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState("all");
  const [filter, setFilter] = useState("all");
  const [profile,setProfile]=useState("all");
  const needle = query.trim().toLowerCase();
  const models = (state.catalog?.models ?? []).filter(model =>
    (provider === "all" || provider === model.provider) &&
    (profile === "all" || model.lastProfile === profile) &&
    (filter === "all" || (filter === "free" && model.fresh && (model.freeAccess === "zero_price" || model.freeAccess === "local")) ||
      (filter === "ready" && model.available)) &&
    [model.name, model.id, providerNames[model.provider]].some(value => value.toLowerCase().includes(needle)));
  return <div className="ai-catalog">
    <div className="ai-catalog-toolbar">
      <h3>{t("Каталог моделей")}</h3>
      <Button variant="secondary" disabled={disabled} onClick={() => void update(api => api.refreshCatalog ? api.refreshCatalog() : api.state())}>{t("Обновить каталог")}</Button>
    </div>
    <div className="ai-catalog-filters">
      <label>{t("Поиск моделей")}<input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label>{t("Источник")}<Select aria-label={t("Источник моделей")} value={provider} onChange={event => setProvider(event.target.value)}>
        <SelectOption value="all">{t("Все источники")}</SelectOption>
        {Object.entries(providerNames).map(([id, name]) => <SelectOption key={id} value={id}>{name}</SelectOption>)}
      </Select></label>
      <label>{t("Доступ")}<Select aria-label={t("Доступ моделей")} value={filter} onChange={event => setFilter(event.target.value)}>
        <SelectOption value="all">{t("Все модели")}</SelectOption><SelectOption value="free">{t("Нулевая цена или локальная")}</SelectOption><SelectOption value="ready">{t("Доступные")}</SelectOption>
      </Select></label>
      <label>{t("Проверенный профиль")}<Select value={profile} onChange={event=>setProfile(event.target.value)}>
        <SelectOption value="all">{t("Все профили")}</SelectOption><SelectOption value="full">Full</SelectOption><SelectOption value="compact">Compact</SelectOption>
      </Select></label>
    </div>
    {!models.length && <p className="muted">{t("Подходящих моделей нет. Проверьте фильтры или обновите каталог.")}</p>}
    {grades.map(grade => {
      const group = models.filter(model => model.grade === grade);
      if (!group.length) return null;
      return <section aria-label={grade + " · " + gradeNames[grade]} key={grade} className="ai-model-level">
        <h4>{grade} · {gradeNames[grade]} <span className="muted">{group.length}</span></h4>
        {group.map(model => <CatalogPolicy key={model.provider + ":" + model.id + ":" + JSON.stringify(model.policy)}
          model={model} disabled={disabled} save={policy => void update(api => api.configureModel
            ? api.configureModel(model.provider, model.id, policy) : api.state())} />)}
      </section>;
    })}
  </div>;
}

export function RoutingDiagnostics({ state, nextRetryAt, refresh }: { state: AIState; nextRetryAt?: number | null; refresh: () => void }) {
  const { t, language } = useLocale();
  const history = state.routeHistory ?? [];
  const latest = history.slice().reverse().find(entry => entry.status === "success");
  return <details className="ai-diagnostics">
    <summary>{t("Диагностика")}</summary>
    <Button onClick={refresh}>{t("Обновить диагностику")}</Button>
    {latest?.provider && <p>{t("Последний анализ:") + " "}{providerNames[latest.provider]} · {latest.model}</p>}
    {nextRetryAt && <p>{t("Следующая попытка очереди:") + " "}{formatInstant(nextRetryAt, language)}</p>}
    {Object.entries(state.catalog?.sources ?? {}).map(([provider, source]) => <p key={provider}>
      {providerNames[provider as keyof typeof providerNames]} · {source.checkedAt ? formatInstant(source.checkedAt, language) : t("Каталог не проверен")}
      {source.checkedAt && !source.fresh ? t(" · устарел") : ""}{source.error ? " · " + source.error : ""}
    </p>)}
    {Object.entries(state.catalog?.quotas ?? {}).map(([provider, quota]) => quota && <p key={provider}>
      {providerNames[provider as keyof typeof providerNames]} {t("· последний измеренный остаток") + " "}{quota.remaining} ({formatInstant(quota.observedAt, language)})
      {quota.resetAt ? t(" · восстановление ") + formatInstant(quota.resetAt, language) : ""}
    </p>)}
    {history.length > 0 && <ol>{history.slice(-12).reverse().map((entry, index) =>
      <li key={entry.at + ":" + index}>
        <p>{formatInstant(entry.at, language)} · {entry.provider ? providerNames[entry.provider] : t("Маршрут не выбран")}
          {entry.model && " · " + entry.model} · {entry.reason}</p>
        {entry.job_id && <small className="muted">
          {entry.origin} · {entry.mode} · {entry.stage}{entry.code && " · " + entry.code}
          {entry.http_status && " · HTTP " + entry.http_status}
          {entry.attempt !== undefined && t(" · попытка ") + entry.attempt}
          {entry.duration !== undefined && " · " + (entry.duration / 1000).toFixed(1) + t(" с")}
          {t(" · задание ") + entry.job_id}
        </small>}
      </li>)}</ol>}
  </details>;
}
