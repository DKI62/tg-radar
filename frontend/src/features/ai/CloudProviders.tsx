import { useLocale } from "@/i18n/locale";
import { useRef, useState } from "react";
import { Cloud, Info } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SourceLink } from "@/components/common/SourceLink";
import { formatInstant } from "./RoutingCatalog";
import { providerNames, type AIAdapter, type AISettings, type AIState, type CloudProviderId } from "@/bridge/ai";

const setup = {
  openrouter: ["https://openrouter.ai/keys", "Создайте ключ OpenRouter. Для анализа доступны модели с подтверждённой нулевой ценой."],
  groq: ["https://console.groq.com/keys", "Создайте ключ в Groq Console и проверьте тариф организации."],
  gemini: ["https://aistudio.google.com/app/apikey", "Создайте ключ в Google AI Studio и проверьте настройки биллинга проекта."],
  omniroute: ["http://127.0.0.1:20128", "Откройте установленный шлюз на этом компьютере и создайте ключ, если шлюз его требует. Проверьте стоимость выбранного маршрута."],
  agentrouter: ["https://agentrouter.org", "Некоторые аккаунты используют бонусные кредиты. Проверьте баланс и тариф на стороне AgentRouter."],
  custom: ["", "Укажите публичный HTTPS Base URL с /v1. При отсутствии каталога укажите ID модели из документации сервера."],
} satisfies Record<CloudProviderId, [string, string]>;
const endpoints: Record<CloudProviderId,string> = {
  openrouter:"https://openrouter.ai/api/v1",groq:"https://api.groq.com/openai/v1",
  gemini:"https://generativelanguage.googleapis.com/v1beta/openai",omniroute:"http://127.0.0.1:20128/v1",
  agentrouter:"https://agentrouter.org/v1",custom:"",
};
export const cloudProviders = Object.keys(setup) as CloudProviderId[];
export const connectionStatus: Record<string, string> = {
  not_checked: "Не проверено", checking: "Проверка", available: "Подключён",
  no_models: "Подходящих моделей нет", catalog: "Каталог получен", unavailable: "Недоступен",
  error: "Ошибка авторизации", quota: "Квота исчерпана", billing: "Требуется оплата",
};

export function CloudProviderSettings({ provider, state, disabled, update, configure, expanded, onToggle }: {
  provider: CloudProviderId;
  expanded: boolean;
  onToggle: () => void;
  state: AIState;
  disabled: boolean;
  update: (operation: (api: AIAdapter) => Promise<AIState>) => Promise<boolean>;
  configure: (patch: Partial<AISettings>) => void;
}) {
  const { t, language } = useLocale();
  const input = useRef<HTMLInputElement>(null);
  const [checking, setChecking] = useState(false);
  const [help, setHelp] = useState(false);
  const name = provider === "custom" ? state.settings.customName || providerNames.custom : providerNames[provider];
  const endpoint = provider==="custom" ? state.settings.customEndpoint : provider==="omniroute" ? state.settings.omnirouteEndpoint || endpoints.omniroute : endpoints[provider];
  const [connectionEdit,setConnectionEdit]=useState(false);
  const models=state.catalog?.models.filter(model=>model.provider===provider)??state.models[provider]??[];
  const field=(provider+"Model") as `${CloudProviderId}Model`;
  const savedModel=state.settings[field]??"";
  const checked=state.catalog?.sources[provider]?.checkedAt;
  const quotaNow = state.catalog?.quotas[provider];
  const enabled = state.settings.enabledCloud ?? [];
  const approved = state.settings.approvedCloud ?? [];
  const key = state.credentials?.[provider] ?? (provider === "openrouter" && state.configured ? "environment" : "missing");
  const status = state.connections[provider] ?? "not_checked";
  const statusText = checking ? "Проверка" : status === "not_checked" && key === "missing" && provider !== "omniroute"
    ? "Не настроен" : connectionStatus[status] ?? status;
  const quota = quotaNow;
  const enabledHere = enabled.includes(provider);
  const toggleEnabled=(checked:boolean)=>configure({enabledCloud:checked?[...enabled,provider]:enabled.filter(id=>id!==provider)});
  const verify=()=>{
    setChecking(true);
    void update(api=>api.checkProvider?api.checkProvider(provider):api.discover(provider)).finally(()=>setChecking(false));
  };
  const cost=provider==="openrouter" ? "Бесплатные и тарифные модели" :
    provider==="agentrouter" ? "Цена и бонусный баланс по аккаунту" : "Цена не подтверждена";

  function save(remove = false) {
    const value = remove ? null : input.current?.value.trim();
    if (value === undefined || value === "") return;
    if (input.current) input.current.value = "";
    void update((api) => api.saveCredential ? api.saveCredential(provider, value) : api.state());
  }

  return <div className="ai-cloud-provider">
    <div className="ai-provider-heading">
      <div><h3><Cloud size={15} aria-hidden="true"/>{name}</h3><span role="status">{t(statusText)}</span>
        <p className="ai-provider-meta">{provider==="omniroute"?t("Локальный шлюз"):t("OpenAI-совместимый API")}
          {" · "}{models.length} {t("моделей ·") + " "}{cost}{quota ? t(" · остаток ")+quota.remaining : ""}</p></div>
      <Button variant="ghost" size="icon" aria-label={t("Инструкция ") + name} aria-expanded={help} onClick={() => setHelp(!help)}><Info size={16} /></Button>
      <Button variant={expanded ? "ghost" : "secondary"} aria-expanded={expanded} onClick={onToggle}>{expanded ? t("Свернуть") : t("Настроить")}</Button>
    </div>
    {help && <ol><li>{t(setup[provider][1])}</li><li>{t("Сохраните ключ и проверьте подключение.")}</li><li>{t("Включите провайдера. Ручной маршрут можно выбрать на вкладке «Обзор».")}</li></ol>}
    {expanded && <div className="ai-provider-form">
    <div className="ai-provider-actions">
      <label className="ai-policy-check"><input type="checkbox" role="switch" checked={enabledHere} disabled={disabled}
        onChange={event=>toggleEnabled(event.target.checked)}/>{t("Включить") + " "}{name}</label>
      <Button size="sm" variant="secondary" disabled={disabled||checking||provider==="custom"&&!endpoint}
        onClick={verify}>{t("Проверить") + " "}{name} {t("и модели")}</Button>
    </div>
    <p className="ai-provider-endpoint">Base URL · {endpoint || t("не задан")}</p>
    {checked && <p className="muted">{t("Проверка каталога без генерации ·") + " "}{formatInstant(checked, language)}</p>}
    {(provider==="custom"||provider==="omniroute")&&<>
      <Button size="sm" disabled={disabled} aria-expanded={connectionEdit} onClick={()=>setConnectionEdit(!connectionEdit)}>
        {connectionEdit?t("Свернуть параметры подключения"):t("Параметры подключения")}</Button>
      {(connectionEdit||!endpoint)&&<form className="ai-route-controls" onSubmit={event=>{
        event.preventDefault();
        const form=new FormData(event.currentTarget);
        const url=String(form.get("endpoint")??"").trim();
        if(provider==="custom")configure({customEndpoint:url,customName:String(form.get("name")??"").trim(),
          customModel:String(form.get("model")??"").trim(),customContext:Number(form.get("context")),
          customOutput:Number(form.get("output"))});
        else configure({omnirouteEndpoint:url===endpoints.omniroute?"":url,
          gatewayUpstream:String(form.get("upstream")) as AISettings["gatewayUpstream"]});
      }}>
        {provider==="custom"&&<label>{t("Имя подключения")}<input name="name" required maxLength={80} defaultValue={state.settings.customName}/></label>}
        <label>Base URL<input name="endpoint" type="url" required maxLength={200} defaultValue={endpoint} placeholder="https://example.org/v1"/></label>
        {provider==="custom"? <>
          <label>{t("ID модели вручную")}<input name="model" maxLength={200} defaultValue={savedModel}/></label>
          <label>{t("Контекст (0 — неизвестно)")}<input name="context" type="number" min={0} max={2000000} defaultValue={state.settings.customContext??0}/></label>
          <label>{t("Макс. вывод (0 — неизвестно)")}<input name="output" type="number" min={0} max={2000000} defaultValue={state.settings.customOutput??0}/></label>
        </>:<label>{t("Общая квота с upstream")}<select name="upstream" defaultValue={state.settings.gatewayUpstream??"none"}>
          <option value="none">{t("Не указано")}</option><option value="groq">Groq</option><option value="agentrouter">AgentRouter</option>
        </select></label>}
        <Button type="submit" disabled={disabled}>{t("Сохранить подключение")}</Button>
      </form>}
    </>}
    <form className="ai-credential-form" onSubmit={(event) => { event.preventDefault(); save(); }}>
      <label>{t("API-ключ") + " "}{name}<input ref={input} aria-label={t("API-ключ {provider}", {provider: name})} type="password" autoComplete="new-password"
        maxLength={512} disabled={disabled} placeholder={key === "locked" ? t("Ключ недоступен для этой учётной записи Windows") : key === "stored" ? t("Ключ сохранён") : key === "environment" ? t("Ключ из окружения") : t("Ключ отсутствует")} /></label>
      <div className="ai-actions"><Button type="submit" disabled={disabled}>{key === "missing" || key === "locked" ? t("Сохранить ключ") : t("Заменить ключ")}</Button>
      {key !== "missing" && key !== "locked" && <Button type="button" disabled={disabled} onClick={() => save(true)}>{t("Удалить ключ")}</Button>}</div>
    </form>
    {quota && <p className="ai-quota muted">{t("Последний остаток") + " "}{quota.remaining}{t(", проверено") + " "}{formatInstant(quota.observedAt, language)}
      {quota.resetAt && t(" · восстановление ") + formatInstant(quota.resetAt, language)}</p>}
    {state.catalog?.sources[provider]?.error && <p className="ai-error">{t(state.catalog.sources[provider]?.error ?? "")}</p>}
    {provider !== "omniroute" && provider !== "custom" && <SourceLink href={setup[provider][0]} text={t("Страница провайдера")} />}
    {provider==="custom"&&endpoint&&<Button disabled={disabled} onClick={()=>{
      void update(api=>api.saveCredential!(provider,null)).then(ok=>{if(ok)configure({customEndpoint:"",customModel:"",
        enabledCloud:enabled.filter(id=>id!==provider),approvedCloud:approved.filter(id=>id!==provider)});});
    }}>{t("Удалить подключение")}</Button>}
    </div>}
  </div>;
}
