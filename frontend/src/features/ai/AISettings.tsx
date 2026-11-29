import { useLocale } from "@/i18n/locale";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Select, SelectOption } from "@/components/ui/select";
import { Modal } from "@/components/ui/dialog";
import { ViewTabs } from "@/components/ui/view-tabs";
import { providerNames, type AIPreview, type AISettings, type CloudProviderId, type QualityLevel } from "@/bridge/ai";
import { CloudProviderSettings, cloudProviders, connectionStatus } from "./CloudProviders";
import { engineStatus } from "./ActivityIndicator";
import { RoutingCatalog, RoutingDiagnostics } from "./RoutingCatalog";
import { useAI } from "./context";
import { usePipeline } from "./pipeline-context";

const tabs = ["Обзор", "Провайдеры", "Автоматизация", "Обработка"] as const;
type EngineTab = typeof tabs[number];
const jobLabels: Record<string,string> = {
  running: "Выполняется", waiting: "Ожидает", failed: "Есть ошибки", cancelled: "Отменён", completed: "Готов",
};

export function AISettingsPanel({ queue, queueOpen }: { queue?: ReactNode; queueOpen?: boolean } = {}) {
  const { t, language } = useLocale();
  const { state, api, busy, error, update } = useAI();
  const pipeline=usePipeline();
  const [tab, setTab] = useState<EngineTab>(queueOpen ? "Обработка" : "Обзор");
  const [providerPanel, setProviderPanel] = useState<CloudProviderId | "ollama" | null>(null);
  const [providerQuery,setProviderQuery] = useState("");
  const [preview, setPreview] = useState<{ batch: AIPreview; force: boolean } | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [consent, setConsent] = useState(false);
  const [permissions, setPermissions] = useState(false);
  const [cloudLimit, setCloudLimit] = useState<string | null>(null);
  if (!state || !api) return <div className="notice" role="status">{t(error || "Загружаем AI-настройки…")}</div>;
  const p = state.settings;
  const routing = pipeline.state?.aiRoute ?? (state.job?.status === "running" ? state.routing : null);
  const running = state.job?.status === "running";
  const disabled = busy || running || !!pipeline.state?.running;
  const status = engineStatus(pipeline.state, state, pipeline.error, language);
  const consentGranted = p.consent && !!pipeline.state?.settings.profilesCloudConsent;
  const manualProvider = p.manualProvider ?? "openrouter";
  const visibleProviders = cloudProviders.filter(provider => provider !== "agentrouter" ||
    manualProvider === provider || !!p.agentrouterModel || p.enabledCloud?.includes(provider) ||
    state.credentials?.[provider] === "stored" || state.credentials?.[provider] === "locked");
  const manualField = `${manualProvider}Model` as const;
  const manualModel = p[manualField] ?? "";
  const checkedModels = state.models[manualProvider] ?? [];
  const manualModels = new Map([
    ...(state.catalog?.models ?? []).filter(model => model.provider === manualProvider &&
      (manualProvider !== "openrouter" || model.freeAccess === "zero_price")),
    ...checkedModels,
  ].map(model => [model.id, model]));
  const noManualModel = " ";
  const manualConnection = state.connections[manualProvider] ?? "not_checked";
  const unknownPrice = manualProvider !== "openrouter";
  const manualApproved = consentGranted && p.enabledCloud?.includes(manualProvider)
    && (!unknownPrice || (p.approvedCloud?.includes(manualProvider) && p.allowUnverifiedCost));
  const priceNotice = "Стоимость вызова этого маршрута не подтверждена. Провайдер может списать средства.";
  const manualStatus = manualConnection === "available" && manualModel
    ? checkedModels.some(model => model.id === manualModel)
      ? "Модель найдена в каталоге провайдера."
      : "Выбранной модели нет в полученном каталоге."
    : state.catalog?.sources[manualProvider]?.error ?? connectionStatus[manualConnection];
  const priorAnalyses=pipeline.state?.routeAttempts??state.routeHistory??[];
  const testedManual=priorAnalyses.some(row=>row.provider===manualProvider && row.status==="success" &&
    row.diagnostics?.requestedModel===manualModel && row.diagnostics.profile==="lean" && row.diagnostics.schema==="valid");
  const confirmConsent = async () => {
    if (await update(a => a.configure({ consent: true })) &&
        (pipeline.state?.settings.profilesCloudConsent || await pipeline.configure({ profilesCloudConsent: true }))) {
      setConsent(false);
    }
  };
  const configure = (patch: Partial<AISettings>) => {
    void update(a => a.configure(patch)).then(ok => {
      if (ok) void pipeline.refresh();
    });
  };
  const prepareBatch = (force: boolean) => {
    setPreparing(true);
    setLocalError(null);
    void api.preview(5, force).then(batch => setPreview({batch,force}))
      .catch(() => setLocalError("Не удалось подготовить кандидатов.")).finally(() => setPreparing(false));
  };
  const connections: Record<string, string> = { not_checked: "Не проверено", available: "Доступен", no_models: "Подходящих моделей нет", unavailable: "Недоступен" };
  const routeLabel = routing
    ? [providerNames[routing.provider], routing.model, routing.profile].filter(Boolean).join(" · ")
    : p.mode === "manual" && manualModel ? providerNames[manualProvider] + " · " + manualModel
      : p.mode === "ollama" ? "Ollama · " + (p.ollamaModel || t("модель не выбрана")) : t("Маршрут выбирается при запуске.");

  return <section className="ai-engine" aria-label="AI Engine">
    <header className="ai-control-header"><h1>AI Control Center</h1>
      <span className="ai-control-status" data-tone={status.tone} title={status.detail && t(status.detail)}><i aria-hidden="true"/>{t(status.label)}</span>
    </header>
    {(error || localError) && <p className="ai-error" role="alert">{t(error || localError || "")}</p>}
    {busy && <p role="status">{t("Выполняется операция AI…")}</p>}
    <ViewTabs tabs={tabs} active={tab} onChange={setTab} label={t("Раздел AI Engine")} className="settings-group ai-settings ai-engine-panel">
    {tab === "Обзор" && <>
      <h2>{t("Маршрут анализа")}</h2>
      <div className="ai-route-controls"><label>{t("Режим анализа")}<Select aria-label={t("Режим анализа")} value={p.mode} disabled={disabled} onChange={(e) => configure({ mode: e.target.value as AISettings["mode"] })}>
        <SelectOption value="ollama">{t("Только Ollama")}</SelectOption>
        <SelectOption value="auto">{t("Auto Free · только бесплатные")}</SelectOption>
        <SelectOption value="budget">{t("Auto с бюджетом")}</SelectOption>
        <SelectOption value="manual">{t("Ручной облачный")}</SelectOption>
      </Select></label>
      {p.mode === "ollama" && <><label>{t("Локальная модель")}<Select optionClassName="ai-model-option" aria-label={t("Локальная модель")} value={p.ollamaModel || "none"} disabled={disabled} onChange={(e) => configure({ ollamaModel: e.target.value === "none" ? "" : e.target.value })}>
        <SelectOption value="none">{t("Выберите установленную модель")}</SelectOption>
        {p.ollamaModel && !state.models.ollama.some((m) => m.id === p.ollamaModel) && <SelectOption value={p.ollamaModel}>{p.ollamaModel} {t("· обновите список")}</SelectOption>}
        {state.models.ollama.map((m) => <SelectOption key={m.id} value={m.id}>{m.name} · {((m.size ?? 0) / 1e9).toFixed(1)} GB</SelectOption>)}
      </Select></label>
      <p role="status">{t(connections[state.connections.ollama] ?? "Не проверено")}</p></>}
      {p.mode === "manual" && <>
        <label>{t("Провайдер")}<Select aria-label={t("Провайдер")} value={manualProvider} disabled={disabled}
          onChange={event => configure({ manualProvider: event.target.value as CloudProviderId })}>
          {visibleProviders.map(provider => <SelectOption key={provider} value={provider}>{provider==="custom"?p.customName||providerNames[provider]:providerNames[provider]}</SelectOption>)}
        </Select></label>
        <label>{t("Модель или комбо")}<Select aria-label={t("Модель или комбо")} optionClassName="ai-model-option"
          value={manualModel || noManualModel} disabled={disabled || manualModels.size === 0}
          onChange={event => configure({ [manualField]: event.target.value })}>
          <SelectOption value={noManualModel} disabled>{t("Выберите модель")}</SelectOption>
          {manualModel && !manualModels.has(manualModel) && <SelectOption value={manualModel}>{manualModel}</SelectOption>}
          {[...manualModels.values()].map(model => <SelectOption key={model.id} value={model.id}>
            {manualProvider === "omniroute" ? model.id : model.name}
          </SelectOption>)}
        </Select></label>
      </>}
      </div>
      {p.mode === "manual" && <>
        <p role="status">{t(manualStatus)} {manualModels.size === 0 && t("Проверьте маршрут, чтобы загрузить список моделей.")}</p>
        {manualModel && <p className="muted">{testedManual
          ? t("Краткий анализ успешно сохранён с этим маршрутом. Пригодность для партии ещё не подтверждена.")
          : t("Проверка каталога не запускает анализ. Совместимость можно проверить на одной публикации.")}</p>}
        {unknownPrice && manualModel && <p className="muted">{t(priceNotice)}</p>}
        <div className="ai-actions">
          <Button variant="secondary" disabled={disabled}
            onClick={() => void update(a => a.checkProvider ? a.checkProvider(manualProvider) : a.discover(manualProvider))}>
            {t("Проверить маршрут")}</Button>
          {!manualApproved && manualModel && <Button disabled={disabled} onClick={() => {
            setProviderPanel(manualProvider);
            setPermissions(true);
            setTab("Провайдеры");
          }}>{t("Настроить разрешения")}</Button>}
        </div>
      </>}
      {(p.mode === "auto" || p.mode === "budget") && <p className="muted">
        {p.mode === "auto" ? t("OpenRouter с подтверждённой нулевой ценой и Ollama при разрешённом резерве.")
          : t("OpenRouter в пределах сохранённых лимитов и Ollama при разрешённом резерве.")}
      </p>}
      <div className="ai-actions">
        <Button variant="default" onClick={() => setTab("Обработка")}>{t("К обработке")}</Button>
      </div>
      <details className="ai-diagnostics"><summary>{t("Состояние маршрута")}</summary>
        <p className="ai-route-label" title={routeLabel}>{routeLabel}</p>
        {routing?.reason && <p>{routing.reason}</p>}
        {status.detail && <p>{t(status.detail)}</p>}
      </details>
    </>}
    {tab === "Обработка" && <>
      {queue}
      <details className="ai-diagnostics">
      <summary>{t("Пакетный анализ")}</summary>
      <p>{t("До пяти кандидатов из последних 200 материалов, по локальным правилам. Любую другую находку можно проанализировать вручную в Reader.")}</p>
      <div className="ai-actions">
        <Button disabled={disabled || preparing} onClick={() => prepareBatch(false)}>{t("Предпросмотр до 5 материалов")}</Button>
        <Button disabled={disabled || preparing} onClick={() => prepareBatch(true)}>{t("Повторный анализ пакета")}</Button>
      </div>
      {state.job && <div className="ai-job" role="status"><p>{t(jobLabels[state.job.status] ?? state.job.status)} {t("· сохранено") + " "}{state.job.completed}/{state.job.total}{state.job.model && " · " + state.job.model}</p>
        {state.job.error && <p>{t(state.job.error)}</p>}
        {state.job.results.filter(r => r.fallback).map(r => <p key={r.id}>{t("Резервный маршрут ·") + " "}{r.model}</p>)}
      </div>}
      {(busy || running) && <Button onClick={() => void update((a) => a.cancel())}>{t("Приостановить анализ")}</Button>}
      {error && <Button onClick={() => void update((a) => a.state())}>{t("Обновить статус AI")}</Button>}
      </details>
    </>}
    {tab === "Автоматизация" && <>
      <h2>{t("Политика маршрутизации")}</h2>
      <p>{t("Режим ·") + " "}{p.mode==="auto"?"Auto Free":p.mode==="budget"?t("Auto с бюджетом"):p.mode==="manual"?t("Ручной облачный"):t("Только Ollama")}</p>
      {pipeline.state && <label className="ai-policy-check"><input type="checkbox" checked={pipeline.state.settings.autoResume!==false}
        disabled={disabled||pipeline.busy} onChange={event=>void pipeline.configure({autoResume:event.target.checked})}/>{t("Возобновлять после восстановления квоты")}</label>}
      <BudgetControls settings={p} accounting={state.accounting} disabled={disabled} configure={configure}/>
      <label>{t("Приоритет")}<Select aria-label={t("Приоритет маршрутизации")} value={p.priorityPreset??"quality"} disabled={disabled}
        onChange={event=>configure({priorityPreset:event.target.value as AISettings["priorityPreset"]})}>
        <SelectOption value="quality">{t("Качество")}</SelectOption>
        <SelectOption value="balance">{t("Качество и измеренная скорость")}</SelectOption>
        <SelectOption value="economy">{t("Экономия бюджета")}</SelectOption>
      </Select></label>
      <details className="ai-diagnostics"><summary>{t("Дополнительные параметры автоматизации")}</summary>
      {pipeline.state&&<div className="ai-route-controls">
        <label>{t("Область запуска")}<Select aria-label={t("Область запуска")} value={pipeline.state.settings.newOnly ? "new" : "all"}
          disabled={disabled||pipeline.busy} onChange={event=>void pipeline.configure({newOnly:event.target.value==="new"})}>
          <SelectOption value="all">{t("Все подготовленные")}</SelectOption>
          <SelectOption value="new">{t("Только новые из последнего сбора")}</SelectOption>
        </Select></label>
        <label>{t("Размер партии")}<input type="number" min={1} max={1000} defaultValue={pipeline.state.settings.batchSize??12} disabled={disabled}
          onBlur={event=>{const n=event.currentTarget.valueAsNumber;if(Number.isInteger(n)&&n>=1&&n<=1000&&n!==(pipeline.state?.settings.batchSize??12))void pipeline.configure({batchSize:n});}}/></label>
        <label>{t("Пауза между запросами, с")}<input type="number" min={0} max={60} defaultValue={pipeline.state.settings.requestDelay??4} disabled={disabled}
          onBlur={event=>{const n=event.currentTarget.valueAsNumber;if(Number.isInteger(n)&&n>=0&&n<=60&&n!==(pipeline.state?.settings.requestDelay??4))void pipeline.configure({requestDelay:n});}}/></label>
      </div>}
      <div className="ai-route-controls"><label>{t("Минимальное качество")}<Select aria-label={t("Минимальное качество")} value={p.minimumQuality ?? "B"} disabled={disabled}
        onChange={event => configure({ minimumQuality: event.target.value as QualityLevel })}>
        <SelectOption value="A">{t("A · только приоритетные")}</SelectOption>
        <SelectOption value="B">{t("B · включить резерв")}</SelectOption>
        <SelectOption value="C">{t("C · разрешить слабые")}</SelectOption>
      </Select></label>
      <label className="toggle-row"><span><strong>{t("Разрешить fallback на Ollama")}</strong></span>
        <input type="checkbox" role="switch" aria-label={t("Разрешить fallback на Ollama")} checked={p.fallback} disabled={disabled}
          onChange={event => configure({ fallback: event.target.checked })} /></label>
      {p.fallback && <label>{t("Порядок")}<Select aria-label={t("Порядок маршрутов")} value={p.localFirst ? "local" : "cloud"} disabled={disabled}
        onChange={event => configure({ localFirst: event.target.value === "local" })}>
        <SelectOption value="cloud">{t("Облако, затем Ollama")}</SelectOption><SelectOption value="local">{t("Ollama, затем облако")}</SelectOption>
      </Select></label>}
      </div>
      <p className="muted">{t("Новые модели получают предварительный уровень B. Цена подтверждается каталогом, отдельно от квоты.")}</p>
      </details>
      <details className="ai-diagnostics"><summary>{t("Каталог и приоритеты моделей")}</summary>
        <RoutingCatalog state={state} disabled={disabled} update={update}/>
      </details>
      <RoutingDiagnostics state={state} nextRetryAt={pipeline.state?.nextRetryAt}
        refresh={() => void update(a => a.state())} />
    </>}
    {tab === "Провайдеры" && <>
      <div className="ai-control-heading"><h2>{t("Подключения")}</h2>
        <Button onClick={()=>{setProviderQuery("");setProviderPanel("custom");}}>{t("Добавить совместимый API")}</Button></div>
      <label>{t("Поиск провайдера")}<input type="search" value={providerQuery} onChange={event=>setProviderQuery(event.target.value)}/></label>
      <div className="ai-provider-list">{visibleProviders.filter(provider=>
        (providerNames[provider] + (provider==="custom" ? p.customName ?? "" : "")).toLocaleLowerCase().includes(providerQuery.trim().toLocaleLowerCase())).map(provider => <CloudProviderSettings key={provider} provider={provider} state={state}
        configure={configure} update={update} disabled={disabled} expanded={providerPanel === provider}
        onToggle={() => setProviderPanel(providerPanel === provider ? null : provider)} />)}</div>
      {("ollama".includes(providerQuery.trim().toLocaleLowerCase()))&&<div className="ai-cloud-provider">
        <div className="ai-provider-heading"><div><h3>Ollama</h3><span>{t("Локальный запуск ·") + " "}{t(connections[state.connections.ollama] ?? "Не проверено")}</span></div>
          <Button aria-expanded={providerPanel==="ollama"} onClick={()=>setProviderPanel(providerPanel==="ollama"?null:"ollama")}>{t("Настроить Ollama")}</Button>
        </div>
        {providerPanel==="ollama"&&<div className="ai-provider-form">
      <p role="status">127.0.0.1:11434 · {t(connections[state.connections.ollama] ?? "Не проверено")}</p>
      {state.ollamaServer && <p role="status">{{not_checked:t("Сервер не проверен"),starting:t("Запускаем сервер…"),ready:t("Сервер готов"),external:t("Сервер уже запущен"),error:state.ollamaServer.error || t("Ошибка запуска")}[state.ollamaServer.status]}</p>}
      <div className="ai-actions">{api.startOllama && state.ollamaServer?.status !== 'ready' && state.ollamaServer?.status !== 'external' && <Button disabled={disabled || state.ollamaServer?.status === 'starting'} onClick={() => void update((a) => a.startOllama!())}>{t("Запустить Ollama")}</Button>}
      {api.stopOllama && state.ollamaOwned && <Button disabled={disabled} onClick={() => void update(a => a.stopOllama!())}>{t("Остановить Ollama")}</Button>}
      <Button disabled={disabled} onClick={() => void update((a) => a.discover("ollama"))}>{t("Проверить Ollama и модели")}</Button></div>
      <p className="muted">{t("TG Radar использует установленные модели. Во время очереди Ollama держит последнюю модель в памяти до пяти минут.")}</p>
        </div>}
      </div>}
      <details className="ai-diagnostics" open={permissions || undefined} onToggle={event => setPermissions(event.currentTarget.open)}>
      <summary>{t("Разрешения и лимиты")}</summary>
      <div className="ai-limits">
        <label>{t("Суточный лимит (UTC)")}<input key={p.dailyBudget} aria-label={t("Суточный лимит")} type="number" min={0} max={30} disabled={disabled} defaultValue={p.dailyBudget} onBlur={event => {
          const value = event.target.valueAsNumber;
          if (Number.isInteger(value) && value >= 0 && value <= 30) {
            if (value !== p.dailyBudget) configure({ dailyBudget: value });
            setLocalError(null);
          } else setLocalError("Суточный лимит должен быть целым числом от 0 до 30.");
        }} /></label>
        {pipeline.state && <label>{t("Лимит отправок за запуск")}<input type="number" min={1} max={5}
          disabled={disabled} value={cloudLimit ?? pipeline.state.settings.cloudMaxPerRun}
          onChange={event => setCloudLimit(event.target.value)}
          onBlur={event => {
            const value=event.target.valueAsNumber;
            setCloudLimit(null);
            if (Number.isInteger(value) && value >= 1 && value <= 5 && value !== pipeline.state?.settings.cloudMaxPerRun) {
              void pipeline.configure({cloudMaxPerRun:value});
            }
          }} /></label>}
      </div>
      <p>{t("Отправлено сегодня") + " "}{state.accounting.used} {t("из") + " "}{p.dailyBudget}{t(". Неуспешные отправки входят в счётчик.")}</p>
      <p>{t("Передаются публичные сведения и разрешённые профили интересов. OmniRoute может отправлять их внешним AI-провайдерам даже при подключении через localhost.")}</p>
      <fieldset className="ai-permission-list"><legend>{t("Разрешить передачу выбранным провайдерам")}</legend>
        {visibleProviders.filter(provider => provider !== "openrouter").map(provider => <label key={provider} className="ai-policy-check">
          <input type="checkbox" checked={p.approvedCloud?.includes(provider) ?? false} disabled={disabled} onChange={event => configure({
            approvedCloud: event.target.checked ? [...(p.approvedCloud ?? []), provider] : (p.approvedCloud ?? []).filter(id => id !== provider),
          })}/>{providerNames[provider]}</label>)}
      </fieldset>
      <label className="ai-policy-check"><input type="checkbox" checked={p.allowUnverifiedCost ?? false} disabled={disabled}
        onChange={event => configure({ allowUnverifiedCost: event.target.checked })}/>
        {t("Разрешить ручные запросы с неподтверждённой стоимостью")}</label>
      <Button disabled={consentGranted ? busy : disabled}
        onClick={() => consentGranted ? configure({ consent: false }) : setConsent(true)}>
        {consentGranted ? t("Отозвать разрешение облака") : t("Разрешить передачу публичных фрагментов")}
      </Button>
      </details>
    </>}
    </ViewTabs>
    <Modal open={consent} onOpenChange={setConsent}
      title={t("Разрешить облачную обработку?")}
      description={t("Публичные фрагменты публикаций и включённые профили интересов могут передаваться разрешённым провайдерам. Лимиты запросов и разрешения расходов задаются отдельно.")}>
      <div className="dialog-actions"><Button onClick={() => setConsent(false)}>{t("Отмена")}</Button>
        <Button disabled={disabled} onClick={() => void confirmConsent()}>{t("Подтверждаю передачу")}</Button></div>
    </Modal>
    <Modal open={preview !== null} onOpenChange={(open) => { if (!open) setPreview(null); }} title={preview?.force ? t("Подтвердить повторный анализ") : t("Подтвердить пакетный анализ")} description={preview?.batch.scope ?? ""}>
      <p>{t("Материалов к анализу:") + " "}{preview?.batch.requests ?? 0}. {preview?.batch.remote ? t("При переключении маршрута возможны повторные попытки в пределах бюджета.") : ""} {preview?.force ? t("Предыдущие результаты сохраняются до успешной записи новых.") : t("Готовые результаты берутся из кеша.")}</p>
      <ol>{preview?.batch.candidates.map((x) => <li key={x.id}>{x.title} {t("· правила:") + " "}{x.score}/100 · {x.keywords.join(", ") || t("приоритет / дата")}</li>)}</ol>
      <div className="dialog-actions"><Button onClick={() => setPreview(null)}>{t("Отмена")}</Button><Button disabled={disabled || !preview?.batch.requests} onClick={() => { if (preview) void update((a) => a.start(preview.batch.candidates.map((x) => x.id), preview.force)).then((ok) => { if (ok) { setPreview(null); void pipeline.refresh(); } }); }}>{t("Запустить подтверждённый пакет")}</Button></div>
    </Modal>
  </section>;
}

function BudgetControls({settings,accounting,disabled,configure}:{
  settings:AISettings;accounting:{moneyToday?:number;moneyTotal?:number};
  disabled:boolean;configure:(patch:Partial<AISettings>)=>void;
}) {
  const { t } = useLocale();
  const fields = [["moneyPerDay","На день"],["moneyTotal","Всего"],["moneyPerItem","На публикацию"]] as const;
  return <details className="ai-diagnostics" open={settings.mode==="budget"||undefined}>
    <summary>{t("Денежные лимиты OpenRouter")}</summary>
    <p>{t("Суммы указываются в USD. Для платных маршрутов OpenRouter нужен ключ с постоянным лимитом и учётом BYOK.")}</p>
    <div className="ai-limits">{fields.map(([key,label])=><label key={key}>{label}<input type="number" min={0} max={1000} step={0.01}
      key={settings[key]} disabled={disabled} defaultValue={(settings[key]??0)/100}
      onBlur={event=>{
        const value=event.target.valueAsNumber;
        if(Number.isFinite(value)&&value>=0&&value<=1000&&Math.round(value*100)!==(settings[key]??0))configure({[key]:Math.round(value*100)});
      }}/></label>)}</div>
    <label className="ai-policy-check"><input type="checkbox" disabled={disabled} checked={settings.paidOpenRouter??false}
      onChange={event=>configure({paidOpenRouter:event.target.checked})}/>{t("Разрешаю расход кредитов OpenRouter в рамках заданных лимитов")}</label>
    <p>{t("Зарезервировано сегодня") + " "}{(accounting.moneyToday??0).toFixed(4)} {t("USD · всего") + " "}{(accounting.moneyTotal??0).toFixed(4)} USD</p>
  </details>;
}
