import { useLocale } from "@/i18n/locale";
import { useEffect, useState } from 'react';
import { CircleAlert, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { AIOutputDiagnostics, AnalysisView } from '@/bridge/ai';
import type { Discovery } from '@/types/domain';
import { useAI } from './context';
import { AnalysisChecks } from './AnalysisChecks';
import { usePipeline } from './pipeline-context';
import { scoreLabels,publicationStatus,routeLabels } from './presentation';
function Diagnostics({ diagnostics, provider }: {diagnostics?: AIOutputDiagnostics; provider?: string}) {
  const { t } = useLocale();
  if (!diagnostics?.profile) return null;
  return <div>
        <p>{t("Запрос ·") + " "}{provider} · {diagnostics.requestedModel}
          {" · "}{diagnostics.profile === "lean" ? t("Краткий v5") : diagnostics.profile === "full" ? "Full" : diagnostics.profile === "compact" ? "Compact" : t("Базовый")}</p>
        <p>{t("Фактическая модель ·") + " "}{diagnostics.actualModel ?? t("не сообщена")} {t("· контекст") + " "}{diagnostics.contextLimit ?? t("не подтверждён")}</p>
        <p>{t("Лимит ответа") + " "}{diagnostics.outputBudget} {t("· вход") + " "}{diagnostics.prompt_tokens ?? diagnostics.prompt_eval_count ?? "—"}
          {" · "}{t("выход") + " "}{diagnostics.completion_tokens ?? diagnostics.eval_count ?? "—"}
          {diagnostics.reasoning_tokens === undefined ? "" : " · reasoning " + diagnostics.reasoning_tokens}</p>
        <p>{t("Завершение ·") + " "}{diagnostics.finishReason ?? t("не сообщено")}</p>
        {diagnostics.normalizedFields?.includes("reason") && <p>{t("Причина приведена к схеме. Удалены лишние пробелы или точные повторы.")}</p>}
        {diagnostics.retryDecision && <p>{t({
          route_policy: "Автоповтор для этого маршрута запрещён.",
          attempt_limit: "Лимит попыток исчерпан.",
          output_limit: "Достигнут предельный бюджет вывода.",
          larger_budget: "Запланирована одна попытка с увеличенным бюджетом.",
        }[diagnostics.retryDecision])}</p>}
        <AnalysisChecks diagnostics={diagnostics}/>
  </div>;
}

export function Analysis({id,item,onQueue}:{id:string;item?:Discovery;onQueue?:()=>void}) {
  const { t, language } = useLocale();
  const {api,state,busy,error,update}=useAI();const pipeline=usePipeline();
  const [loaded,setLoaded]=useState<{id:string;view:AnalysisView}|null>(null);
  const [loadError,setLoadError]=useState(false);const [reload,setReload]=useState(0);
  const stamp=pipeline.state?.revision;
  const readerJob=state?.job?.kind==="interest_preview"?null:state?.job;
  const recent=readerJob?.results?.find(result=>result.id===id);
  const [feedback,setFeedback]=useState<{id:string;message:string;accepted:boolean}|null>(null);
  const job=pipeline.state?.jobs?.find(entry=>entry.discovery_id===id);
  const running=readerJob?.status==='running';
  useEffect(()=>{
    if(!api)return;let active=true;
    void api.result(id).then(view=>{if(active){setLoaded({id,view});setLoadError(false);}}).catch(()=>{if(active)setLoadError(true);});
    return()=>{active=false;};
  },[api,id,state?.job?.id,state?.job?.status,reload,stamp]);
  const view=loaded?.id===id?loaded.view:null;
  const saved=view?.cached??view?.latest;const result=saved?.result;
  const failedAttempt = view?.attempt?.error ? view.attempt : null;
  const analysisError=error??job?.error??recent?.error??view?.attempt?.error;
  const errorCode=job?.error_code??recent?.code??view?.attempt?.code;
  const legacy=item?.isDemo===false&&!!saved&&saved.schema_version<4;
  const stale=saved?.stale||item?.pipeline?.stale_input;
  const status=item?publicationStatus(item,job?.status):saved?'Ответ AI сохранён':'Новая';
  const pending=running&&readerJob?.pendingIds?.includes(id);
  const current=pipeline.state?.current;
  const activeRoute = current?.discovery_id === id ? pipeline.state?.aiRoute : undefined;
  const active=(current?.origin!=="interest_preview"&&current?.discovery_id===id)||(running&&readerJob?.currentId===id);
  if(item?.telegram&&!item.telegram.aiAllowed)return <div className="notice">{t("Исходник сохранён. Для этой публикации доступен режим чтения без AI.")}</div>;
  if(!api||!state)return <div className="notice">{t("AI доступен в desktop-приложении.")}</div>;
  const lean=result?.analysis_version===5;
  const interest=pipeline.state?.settings?.interestProfiles?.find(p=>p.enabled&&p.id===result?.interest_profile_id&&!!p.id);
  const title=item?.title.trim().slice(0,200).toLocaleLowerCase();
  const markedUseful=!!title&&interest?.positiveExamples?.some(v=>v.toLocaleLowerCase()===title);
  const markedUninteresting=!!title&&interest?.negativeExamples?.some(v=>v.toLocaleLowerCase()===title);
  async function markInterest(value:"useful"|"uninteresting") {
    if (!interest?.id) return;
    const accepted=await pipeline.configure({interestFeedback:{profileId:interest.id,itemId:id,value}});
    setFeedback({id,accepted,message:accepted?"Пример сохранён. Его можно изменить в настройках интересов.":"Не удалось сохранить пример."});
  }
  const score=!stale?result?.quality?.routing_score??result?.utility?.score:undefined;
  const leanScores=[['relevance','Соответствие интересам'],['practical_value','Практическая ценность'],
    ['information_gain','Информативность поста']] as const;
  const claims=result?.grounding?.claims;
  const quoteMatchLabels={exact:'Совпадает',formatting:'Совпадает с учётом пробелов',outside_context:'Есть в оригинале, вне контекста запроса',
    missing:'Отсутствует в сохранённом оригинале',wrong_source:'Неверная ссылка на фрагмент'};
  const interpretationAllowed=result?.quality?.interpretation_allowed??(result?.quality?.summary_allowed&&!result.assumptions);
  const route=item?.pipeline?.route;
  const outcome=item?.digestSelected ? "В дайджесте" : route ? routeLabels[route] : null;
  const material=result?.uncertainties?.find(entry => typeof entry === "string" ? lean : entry.kind === "material");
  return <section className="ai-analysis" aria-label={t("AI-анализ")} aria-busy={active}>
    {(active || pending || saved && analysisError) && <div className="ai-heading">
      <h3><Sparkles size={17}/>{active ? t("Анализируется") : pending ? t("В очереди") : t("Предыдущий анализ")}</h3>
    </div>}
    {active && <p>{t("Текущий маршрут ·")} {activeRoute ? `${activeRoute.provider} · ${activeRoute.model}` : t("Маршрут определяется")}</p>}
    {!active && analysisError && <div className="analysis-warning" role="alert">
      <strong><CircleAlert size={16} aria-hidden="true"/> {t("Анализ не завершён. Публикация сохранена.")}</strong>
      {(errorCode || error) && <p>{t(analysisError)}</p>}
    </div>}
    {loadError && <p role="alert">{t("Не удалось загрузить анализ.") + " "}<Button size="sm" onClick={()=>setReload(x=>x+1)}>{t("Повторить загрузку")}</Button></p>}
    {result && <div className="ai-result" data-testid="ai-result">
      <div className="utility-head"><strong>{score==null ? "—" : score+"/100"}</strong>
        <div><span>{t("Полезность")}</span>{outcome && <b>{t(outcome)}</b>}</div></div>
      {lean && <p className="ai-result-topic"><strong>{/^p[1-9][0-9]?$/i.test(result.topic?.trim() ?? "") ? item?.title ?? result.interest_name : result.topic}</strong>{result.interest_name && " · "+result.interest_name}</p>}
      {!stale && (interpretationAllowed ? <p>{result.demo_fixture ? t(result.reason ?? "") : lean ? result.reason : result.why_it_matters || result.verdict}</p>
        : <p>{t("Пересказ требует сверки с оригиналом.")}</p>)}
      {material && interpretationAllowed && !stale && <p className="analysis-warning">
        {typeof material === "string" ? material : material.text}</p>}
      {stale && <p className="muted">{item?.pipeline?.stale_profile
        ? t("Интересы изменились. Доступен предыдущий анализ.") : t("Исходник изменился. Доступен предыдущий результат.")}</p>}
      {interest && item && !!title && !item.pipeline?.stale_input && <div className="interest-feedback">
        <p>{t("Добавить название публикации как пример для интереса «")}{interest.name}»</p>
        <div className="ai-actions">
          <Button size="sm" aria-pressed={!!markedUseful} disabled={pipeline.busy || active || markedUseful}
            onClick={()=>void markInterest("useful")}>{t("Полезно")}</Button>
          <Button size="sm" aria-pressed={!!markedUninteresting} disabled={pipeline.busy || active || markedUninteresting}
            onClick={()=>void markInterest("uninteresting")}>{t("Неинтересно")}</Button>
        </div>
        {feedback?.id===id && <p role={feedback.accepted?"status":"alert"}>{feedback.accepted?feedback.message:pipeline.error||feedback.message}</p>}
      </div>}
      {legacy && <p className="muted">{t("Для нового индекса полезности нужен повторный анализ.")}</p>}
    </div>}
    {!saved && !active && !analysisError && <div className="analysis-preview">
      <h3>{t(status)}</h3>
      <p>{item?.prefilter?.reason || t("Анализа пока нет. Оригинальная публикация доступна для чтения.")}</p>
    </div>}
    <div className="ai-actions">
      {!active && <Button size="sm" variant="default" disabled={busy||pending}
        onClick={()=>void update(a=>a.start([id],!!saved)).then(ok=>{if(ok)void pipeline.refresh();})}>
        {analysisError ? t("Повторить анализ") : saved ? t("Проанализировать заново") : t("Анализировать материал")}
      </Button>}
      {(active || analysisError) && onQueue && <Button size="sm" onClick={onQueue}>{t("К обработке")}</Button>}
    </div>
    <details className="analysis-details" key={id}><summary>{t("Технические детали анализа")}</summary>
      {item?.isDemo===false&&<Button size="sm" disabled={busy||active||pending}
        onClick={()=>void update(a=>a.start([id],true,"detailed")).then(ok=>{if(ok)void pipeline.refresh();})}>{t("Подробный анализ")}</Button>}
      <p>Prefilter: {view?.prefilter.score??'—'}{t("/100 — приоритет очереди.")}</p>
      <p>{t(item?.pipeline?.reason ?? "")}</p>{errorCode && <p>{t("Код ошибки") + " "}{errorCode}</p>}{!errorCode && view?.attempt?.error && <p>{t(view.attempt.error)}</p>}
      {failedAttempt && <section aria-label={t("Последняя неудачная попытка")}>
        <h4>{t("Последняя неудачная попытка")}</h4>
        {(failedAttempt.updated_at || failedAttempt.duration_ms !== undefined) && <p>
          {failedAttempt.duration_ms === undefined ? "" : (failedAttempt.duration_ms / 1000).toLocaleString(language, {maximumFractionDigits:1}) + " " + t("с ·") + " "}
          {failedAttempt.updated_at && new Date(failedAttempt.updated_at).toLocaleString(language)}
        </p>}
        <Diagnostics diagnostics={failedAttempt.diagnostics} provider={failedAttempt.provider}/>
      </section>}
      {saved&&<><section aria-label={t("Сохранённый успешный анализ")}>
        <h4>{t("Сохранённый успешный анализ")}</h4>
        <p>{saved.provider} · {saved.actual_model} · {(saved.duration_ms/1000).toLocaleString(language, {minimumFractionDigits:1,maximumFractionDigits:1})} {t("с ·") + " "}{new Date(saved.updated_at).toLocaleString(language)}</p>
        <Diagnostics diagnostics={saved.usage} provider={saved.provider}/>
      </section>
        <p>{t("Контракт") + " "}{saved.schema_version}; {saved.stale?t("устаревший результат"):t("сохранённый результат")}{t(". Независимая проверка фактов не выполнялась.")}</p>
        {lean && <>
          {leanScores.map(([key,label])=><p key={key}>{t(label)} · {result.scores?.[key]==null ? t("Неизвестно") : result.scores[key]+"/4"}</p>)}
          {!!result.uncertainties?.length && <p>{t("Неопределённость ·") + " "}{result.uncertainties.map(entry => typeof entry === "string" ? entry : entry.text).join(" ")}</p>}
        </>}
        {!lean&&scoreLabels.map(([key,label])=><p key={key}>{t(label)}: {result?.scores?.[key]??'—'} → {result?.quality?.adjusted_scores[key]??'—'} · {result?.score_reasons?.[key]}
          {result?.quality?.score_limits?.[key]?.length ? " · "+result.quality.score_limits[key].join(" ") : ""}</p>)}
        <p>{t("Защитные ограничения:") + " "}{result?.quality?.reasons.join(' ')||t("Ограничения не обнаружены.")}</p>
        <p>{t("Предложение AI:") + " "}{result?.proposed_route}{t("; фактический маршрут:") + " "}{item?.pipeline?.route??t("ручной анализ")}.</p>
        {claims?.map(c=><blockquote key={c.claim_id}>{c.claim}<br/>
          {c.quote_present ? c.normalized_excerpt??c.quote : null}
          <small>{c.quote_match ? t(quoteMatchLabels[c.quote_match]) : c.quote_present ? t("Цитата найдена") : t("Цитата не найдена")}</small>
        </blockquote>)}
        <p>Provenance: {item?.pipeline?.provenance?.source_authenticity??'unknown_source'}; {item?.pipeline?.provenance?.verification_status??'unverified'}.</p>
        {!lean&&<><p>{t("Ограничения AI:") + " "}{result?.limitations?.join(' ')}</p><p>{t("Что проверить:") + " "}{result?.verification_needed?.join(' ')}</p></>}
      </>}
    </details>
  </section>;
}
