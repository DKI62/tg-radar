import { useLocale } from "@/i18n/locale";
import {useEffect,useRef,useState} from 'react';
import {ScanLine,CheckCheck,CircleAlert,Pause,Play} from 'lucide-react';
import {useStore} from '@/app/store';
import {Select, SelectOption} from "@/components/ui/select";
import {Button} from '@/components/ui/button';
import {usePipeline, queueLabels} from './pipeline-context';
import { Modal } from '@/components/ui/dialog';
import { PipelinePanel } from './PipelinePanel';
import { ViewTabs } from "@/components/ui/view-tabs";
import { batchFinished, engineStatus, waitingPublications } from './ActivityIndicator';
import { useAI } from './context';
import {compactSummary,utilityScore,routeLabels} from './presentation';
import {providerNames} from "@/bridge/ai";
import type {QueueJob} from '@/bridge/pipeline';
import '@/styles/processing.css';
const views = ["Сейчас", "История"] as const;
export function QueueWorkspace({onRead,onDigest,onCollect}:{onRead:(id:string)=>void;onDigest:()=>void;onCollect:()=>void}){
  const { t, language } = useLocale();
  const p=usePipeline();const store=useStore();const s=p.state;
  const ai=useAI().state;
  const [view,setView]=useState<typeof views[number]>("Сейчас");
  const [launch,setLaunch]=useState<number|null>(null);
  const [stopOpen,setStopOpen]=useState(false);
  const {showQueue}=p;
  useEffect(()=>{if(view==="Сейчас")void showQueue?.();},[view,showQueue]);
  const selectView=(next:typeof views[number])=>{
    if(next===view)return;
    setView(next);
    if(next==="История")void (p.historyPage ? p.historyPage() : p.page(s?.history?.offset??0));
  };
  const [limit,setLimit]=useState(s?.settings?.batchSize??12);
  const [tick,setTick]=useState(0);
  const [recentKey,setRecentKey]=useState<string | null>(null);
  const latest=s?.recentResults?.[0];
  const key=latest ? latest.id + ":" + latest.completed_at : null;
  const seen=useRef(key);
  useEffect(() => {
    if (key === seen.current) return;
    seen.current = key;
    if (!key) return;
    setRecentKey(key);
    const timer = setTimeout(() => setRecentKey(null), 5000);
    return () => clearTimeout(timer);
  }, [key]);
  const result: QueueJob | null = key && key === recentKey ? latest ?? null : null;
  const current=s?.running?s.current:null;
  const id=current?.discovery_id??result?.discovery_id;
  const refresh=useRef(store.refreshData);
  refresh.current=store.refreshData;
  useEffect(() => { if (id) void refresh.current?.(id).catch(() => {}); }, [id]);
  const clockRunning=Boolean(current);
  useEffect(() => {
    if (!clockRunning) return;
    const timer=setInterval(()=>setTick(value=>value+1),1000);
    return()=>clearInterval(timer);
  }, [clockRunning]);
  if(!s)return <div role="status">{t(p.error || "Загружаем очередь…")} {p.error&&<Button onClick={()=>void p.refresh()}>{t("Обновить очередь")}</Button>}</div>;
  const job=current;
  const item=store.state.items.find(x=>x.id===job?.discovery_id);
  const resultItem=store.state.items.find(x=>x.id===result?.discovery_id);
  const resultScore=resultItem?utilityScore(resultItem):undefined;
  const done=s.batch?.processed??0;
  const total=s.batch?.total??0;
  const waiting=waitingPublications(s);
  const resumeCount=s.resumeCount??(s.paused?waiting:0);
  const invalidLimit=!Number.isInteger(limit)||limit<1||limit>1000;
  const elapsed=current?.started_at?Math.max(0,Math.floor((Date.now()-Date.parse(current.started_at))/1000)):0;
  const stage:Record<string,string>={enriching:'Подготовка',waiting_for_model:'Ожидание модели',analyzing:'Генерация',validating:'Проверка результата'};
  const history=s.history??{items:s.jobs.filter(j=>['completed','needs_review','failed'].includes(j.status)).sort((a,b)=>(a.completed_at??'').localeCompare(b.completed_at??'')||a.id.localeCompare(b.id)).slice(0,10),total:0,offset:0,pages:1};
  const page=Math.floor(history.offset/10)+1;
  const pages=[...new Set([1,history.pages,...Array.from({length:5},(_,i)=>page+i-2)])].filter(n=>n>=1&&n<=history.pages).sort((a,b)=>a-b);
  const goPage=(offset:number)=>void(p.historyPage??p.page)(offset);
  const status=engineStatus(s,ai,p.error,language);
  const completed=batchFinished(s);
  return <div className="queue-workspace" data-clock={tick}>
    <ViewTabs tabs={views} active={view} onChange={selectView} label={t("Представление обработки")}>
    {view==="Сейчас" && <>
      <div className="processing-progress">
        <strong>{completed ? t("Партия завершена") : t(status.label)}</strong>
        <span>{total>0 ? done.toLocaleString(language)+t(" из ")+total.toLocaleString(language) : t("Ожидают ")+waiting.toLocaleString(language)}</span>
      </div>
      {total>0 && <progress className="ai-batch-progress" aria-label={t("Прогресс партии")} value={done} max={total}/>}
      <section className={job ? "processing-card is-processing" : "processing-card"}
        aria-label={t("Текущая публикация")} aria-busy={!!job}>
        {job ? <>
          <div className="processing-beam" aria-hidden="true"/>
          <div className="processing-stage"><ScanLine size={19} aria-hidden="true"/>
            {total > 0 && <span>{t("Публикация") + " "}{Math.min(done + 1, total)} {t("из") + " "}{total} · </span>}
            {t(stage[job.status]??job.status)}</div>
          <span className="muted">{item?.sourceName??job.source_name}</span>
          <h2 key={job.id}>{job.title}</h2>
          {item && <p className="processing-excerpt">{compactSummary(item,null,language).text}</p>}
          <p>{s.aiRoute?.model ? t("Маршрут ") + s.aiRoute.model : t("Маршрут определяется")} · {elapsed} {t("с")}</p>
          <Button onClick={()=>onRead(job.discovery_id)}>{t("Открыть публикацию")}</Button>
        </> : <p>{completed ? t("Решения партии доступны в истории.")
          : status.detail ? t(status.detail) : (waiting ? t("Выберите размер партии и запустите анализ.") : t("Соберите новости в разделе «Источники»."))}</p>}
      </section>
      {result && <article className="processing-latest" key={key} aria-label={t("Последнее решение")}>
        {result.status==="failed" ? <CircleAlert size={18} aria-hidden="true"/> : <CheckCheck size={18} aria-hidden="true"/>}
        <div><strong>{result.title}</strong>
          <p>{result.status==="failed" ? t("Анализ не завершён") : t(routeLabels[result.route]??"Результат сохранён")}
            {resultScore===undefined ? "" : " · "+resultScore+"/100"}</p>
          {result.actual_model && <p>{result.actual_model}</p>}
          <p>{t(result.error || result.reason || "")}</p></div>
        <Button size="sm" onClick={()=>onRead(result.discovery_id)}>{t("Открыть")}</Button>
      </article>}
      <div className="processing-counts" aria-label={t("Результаты анализа")}>
        {(["digest","watch","review","archive"] as const).map(route=><span key={route}>{t(routeLabels[route])} <b>{(s.routes[route]??0).toLocaleString(language)}</b></span>)}
      </div>
      {p.error&&<p role="alert">{t(p.error)}</p>}
      {!completed&&s.run.error&&<p role="alert">{t(s.run.error)}</p>}
    <div className="ai-actions processing-controls">
      <label>{t("Публикаций в партии")}<input type="number" min={1} max={1000} aria-label={t("Публикаций в партии")} value={limit} onChange={e=>setLimit(Number(e.target.value))}/></label>
      <Button variant="default" disabled={p.busy||s.running||invalidLimit||!(s.counts.queued??0)} onClick={()=>setLaunch(limit)}><Play size={16}/>{t("Запустить AI-анализ")}</Button>
      <Button disabled={p.busy||s.running||!(s.counts.queued??0)} onClick={()=>setLaunch(0)}>{t("Анализировать всех кандидатов")}</Button>
      <Button disabled={p.busy||(!s.running&&!s.nextRetryAt)} onClick={()=>void p.command('pause')}><Pause size={16}/>{t("Пауза")}</Button>
      <Button disabled={p.busy||s.running||!resumeCount} onClick={()=>void p.command('resume')}>{t("Продолжить")}</Button>
      {!!s.counts.failed&&<Button disabled={p.busy||s.running||invalidLimit} onClick={()=>void p.command('retry_failed',undefined,limit)}>{t("Повторить ошибки AI")}</Button>}
      <Button disabled={p.busy||!s.running} onClick={()=>void p.command('finish_current')}>{t("Остановить после текущей задачи")}</Button>
      <Button onClick={onCollect}>{t("К источникам")}</Button>
    </div>
    <details className="ai-diagnostics queue-advanced"><summary>{t("Управление заданиями")}</summary><PipelinePanel onOpen={onRead}/></details>
    <details className="ai-diagnostics"><summary>{t("Отмена очереди")}</summary>
      <Button disabled={p.busy||!s.running&&!waiting} onClick={()=>setStopOpen(true)}>{t("Отменить активные и ожидающие задания")}</Button>
    </details>
    </>}
    {view==="История"&&    <section className="processing-history"><div className="ai-control-heading"><h2>{t("История обработки") + " "}<small>{history.total.toLocaleString(language)}</small></h2><Button size="sm" onClick={onDigest}>{t("К дайджесту")}</Button></div>{history.items.map(j=><div className="history-row" key={j.id}><button className="history-open" onClick={()=>onRead(j.discovery_id)}><span className="history-copy"><strong>{j.title}</strong><small>{[j.actual_model||j.publication?.pipeline?.provenance?.utility?.actual_model||j.model,t(j.reason||j.publication?.pipeline?.reason||"")].filter(Boolean).join(' · ')}</small></span><b>{j.publication?.processed?t("Обзор завершён"):t(routeLabels[j.route]??queueLabels[j.status]??"Завершено")}{j.publication&&utilityScore(j.publication)!==undefined?' · '+utilityScore(j.publication)+'/100':''}</b></button><Button size="sm" disabled={p.busy} aria-label={t("Скрыть из истории: ") + j.title} onClick={()=>void p.command('hide_history',j.id)}>{t("Скрыть")}</Button>
      {j.status==="failed" && <details className="history-error"><summary>{t("Причина ошибки")}</summary><p>{j.error||t("Анализ не завершён. Публикация сохранена.")}</p>
        <Button size="sm" disabled={p.busy||s.running} onClick={()=>void p.command("retry",j.id)}>{t("Повторить анализ")}</Button></details>}
      </div>)}{!history.items.length&&<p>{t("Завершённых анализов пока нет.")}</p>}<nav className="history-pagination" aria-label={t("Страницы истории")}><Button disabled={p.busy||page<=1} onClick={()=>goPage((page-2)*10)}>{t("Предыдущая")}</Button>{pages.map((n,i)=><span key={n}>{i>0&&n>pages[i-1]+1&&<span>…</span>}<Button aria-label={t("Страница {page}", {page: n})} aria-current={page===n?'page':undefined} disabled={p.busy} onClick={()=>goPage((n-1)*10)}>{n}</Button></span>)}<Button disabled={p.busy||page>=history.pages} onClick={()=>goPage(page*10)}>{t("Следующая")}</Button></nav></section>
    }
    </ViewTabs>
    <Modal open={stopOpen} onOpenChange={setStopOpen} title={t("Отменить активные и ожидающие задания?")}
      description={t("Ожидающих заданий: ")+waiting+t(". Публикации и сохранённые анализы останутся доступны.")}>
      <div className="dialog-actions"><Button onClick={()=>setStopOpen(false)}>{t("Назад")}</Button>
        <Button disabled={p.busy} onClick={()=>void p.command("stop").then(ok=>{if(ok)setStopOpen(false);})}>{t("Подтвердить отмену")}</Button></div>
    </Modal>
    {launch!==null&&<QueueStartConfirmation limit={launch} onClose={()=>setLaunch(null)}/>}
  </div>;
}


export function QueueStartConfirmation({limit,onClose,onStarted}:{limit:number;onClose:()=>void;onStarted?:()=>void}) {
  const { t } = useLocale();
  const pipeline=usePipeline();
  const state=pipeline.state;
  const ai=useAI().state;
  const [newOnly,setNewOnly]=useState(limit!==0 && !!state?.settings.newOnly);
  const queued=newOnly ? state?.newQueued??0 : state?.counts.queued??0;
  const settings=ai?.settings;
  const mode=settings?.mode??"ollama";
  const auto=mode==="auto"||mode==="budget";
  const cloudAllowed=settings?.consent && !!state?.settings.profilesCloudConsent;
  const usesOpenRouter=auto && cloudAllowed && settings?.enabledCloud?.includes("openrouter");
  const paid=mode==="budget" && usesOpenRouter && settings?.paidOpenRouter &&
    !!settings.moneyPerItem && !!settings.moneyPerDay && !!settings.moneyTotal;
  const cloud = usesOpenRouter ? ["OpenRouter"] : [];
  const manualProvider=settings?.manualProvider??"openrouter";
  if(mode==="manual" && cloudAllowed && settings?.enabledCloud?.includes(manualProvider)
    && (manualProvider==="openrouter" || settings.allowUnverifiedCost && settings.approvedCloud?.includes(manualProvider))) {
    cloud.push(providerNames[manualProvider]);
  }
  const routes = mode==="ollama" || auto && settings?.fallback ? [...cloud,"Ollama"] : cloud;
  const cost = paid
    ? "Денежные лимиты: до "+((settings.moneyPerItem??0)/100).toFixed(2)+" USD на публикацию, "+
      ((settings.moneyPerDay??0)/100).toFixed(2)+" USD в день и "+((settings.moneyTotal??0)/100).toFixed(2)+" USD всего."
    : mode==="manual" && cloud.length ? "Ручной маршрут может расходовать квоту или средства по тарифу провайдера."
      : "Денежный расход отключён.";
  const policy={ollama:"Локальный Ollama.",manual:"Ручной маршрут. Действуют сохранённые разрешения и лимит запросов.",
    budget:"Сначала бесплатные маршруты, затем допустимые в пределах заданного бюджета.",
    auto:"Только подтверждённые бесплатные маршруты и явно разрешённый локальный резерв.",
    openrouter:"OpenRouter.",prefer_openrouter:"Ограниченный автоматический маршрут."};
  return <Modal open onOpenChange={open=>{if(!open)onClose();}} title={t("Запустить обработку?")}
    description={t("В партии до ")+Math.min(limit||Infinity,queued)+t(" подготовленных заданий.")}>
    {limit!==0 && <label>{t("Публикации")}<Select aria-label={t("Публикации")} value={newOnly ? "new" : "all"}
      onChange={event=>setNewOnly(event.target.value==="new")}>
      <SelectOption value="all">{t("Все подготовленные")}</SelectOption>
      <SelectOption value="new">{t("Только новые из последнего сбора")}</SelectOption>
    </Select></label>}
    {newOnly && !queued && <p>{t("В последнем сборе нет новых публикаций, ожидающих AI.")}</p>}
    <p>{policy[mode]}</p>
    <p>{t("Разрешённые источники ·") + " "}{routes.join(", ") || t("нет")}</p>
    <p>{cost}</p>
    {ai?.routeReady===false && <p>{t("Сейчас доступный маршрут не подтверждён.")}</p>}
    {state?.blockingJob?.message && <p>{state.blockingJob.message}</p>}
    <p>{t("При исчерпании маршрутов очередь приостановится.") + " "}{state?.settings.autoResume === false
      ? t("Возобновите её вручную.") : t("При известном времени восстановления квоты очередь попробует продолжить автоматически.")}</p>
    <div className="dialog-actions"><Button onClick={onClose}>{t("Отмена")}</Button>
      <Button disabled={pipeline.busy||state?.running||!queued} onClick={()=>void pipeline.command(newOnly?'analyze_new':'analyze',undefined,limit).then(ok=>{
        if(ok){onClose();onStarted?.();}
      })}>{t("Запустить")}</Button></div>
  </Modal>;
}
