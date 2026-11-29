import { useLocale } from "@/i18n/locale";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Select, SelectOption } from "@/components/ui/select";
import { Modal } from "@/components/ui/dialog";
import { providerNames } from "@/bridge/ai";
import { usePipeline, queueLabels } from "./pipeline-context";
import { useAI } from "./context";
import { AnalysisChecks } from "./AnalysisChecks";

export function PipelinePanel({onOpen}:{onOpen?:(id:string)=>void}) {
  const { t, language } = useLocale();
  const p=usePipeline();
  const legacyRoutes=useAI().state?.routeHistory;
  const [confirm,setConfirm]=useState<"demo"|"simon"|null>(null);
  const s=p.state;
  if(!s)return null;
  const routes=s.routeAttempts??legacyRoutes;
  const filter=s.jobFilter??"all";
  const total=s.filteredTotal??s.total;
  return <section className="pipeline-panel" aria-label={t("Задания очереди")}>
    <div className="ai-actions">
      <label>{t("Состояние")}<Select aria-label={t("Фильтр заданий")} value={filter} onChange={event=>void p.page(0,event.target.value)}>
        <SelectOption value="all">{t("Все задания")}</SelectOption><SelectOption value="active">{t("В работе")}</SelectOption>
        <SelectOption value="quota">{t("Ожидают квоту")}</SelectOption>
        {["queued","paused","waiting_for_route","completed","needs_review","failed","canceled"].map(status=>
          <SelectOption key={status} value={status}>{t(queueLabels[status])}</SelectOption>)}
      </Select></label>
      <Button disabled={p.busy} onClick={()=>void p.refresh()}>{t("Обновить очередь")}</Button>
    </div>
    <div className="pipeline-table-wrap"><table className="pipeline-table"><thead><tr><th>{t("Публикация / причина")}</th><th>{t("Состояние")}</th><th>{t("Управление")}</th></tr></thead><tbody>
      {s.jobs.map(j=><tr key={j.id}><td><button className="pipeline-article" onClick={()=>onOpen?.(j.discovery_id)}>{j.title}</button>{(j.actual_model || j.model) && <small>{j.provider} · {j.actual_model || j.model}</small>}{(j.error || j.reason) && <small>{t(j.error || j.reason || "")}</small>}{j.group_with&&<button onClick={()=>onOpen?.(j.group_with!)}>{t("Исходная публикация группы")}</button>}</td><td><span>{t(queueLabels[j.status]??j.status)}</span><small>{t("Приоритет") + " "}{j.priority} {t("· попыток") + " "}{j.attempts}</small><small>{j.source_name || t("Источник в Reader")} · {new Date(j.created_at).toLocaleString(language)}</small>
        {j.started_at && j.completed_at && <small>{Math.max(0,Math.round((Date.parse(j.completed_at)-Date.parse(j.started_at))/1000))} {t("с")}</small>}
        {routes?.some(attempt=>attempt.job_id ? attempt.job_id===j.id : attempt.itemId===j.discovery_id) && <details><summary>{t("Попытки")}</summary>
          <ul>{routes.filter(attempt=>attempt.job_id ? attempt.job_id===j.id : attempt.itemId===j.discovery_id).map((attempt,i)=><li key={i}>
            {attempt.provider && providerNames[attempt.provider]} {attempt.model} · {attempt.reason}
            {attempt.diagnostics && <><small>{attempt.diagnostics.profile} {t("· лимит") + " "}{attempt.diagnostics.outputBudget}</small><AnalysisChecks diagnostics={attempt.diagnostics}/></>}
          </li>)}</ul></details>}{j.route&&<small>{({digest:t("Фрагменты источника в черновике"),watch:t("Наблюдение"),review:t("Ручная проверка"),archive:t("Обратимый архив")} as Record<string,string>)[j.route]}</small>}</td><td><div className="ai-actions"><Button size="sm" disabled={p.busy} onClick={()=>void p.command("priority",j.id)}>{t("Выше")}</Button><Button size="sm" disabled={p.busy} onClick={()=>void p.command("skip",j.id)}>{t("Пропустить")}</Button>{["failed","paused","canceled","waiting_for_model","waiting_for_route"].includes(j.status)&&<Button size="sm" disabled={p.busy||s.running} onClick={()=>void p.command("retry",j.id)}>{t("Повторить")}</Button>}<Button size="sm" disabled={p.busy} onClick={()=>void p.command("remove",j.id)}>{t("Убрать из очереди")}</Button></div></td></tr>)}
    </tbody></table></div>
    {!s.jobs.length&&<p className="muted">{filter==="all" ? t("Очередь пуста. Соберите новости для подготовки кандидатов.") : t("Нет заданий с таким статусом.")}</p>}
    {total>100&&<div className="ai-actions"><Button disabled={!s.offset||p.busy} onClick={()=>void p.page(Math.max(0,s.offset-100))}>{t("Предыдущие")}</Button><span>{s.offset+1}–{Math.min(s.offset+100,total)} / {total}</span><Button disabled={s.offset+100>=total||p.busy} onClick={()=>void p.page(s.offset+100)}>{t("Следующие")}</Button></div>}
    <details><summary>{t("Правила и безопасное обслуживание")}</summary>
      <label>{t("Явные слова исключения (через запятую)")}<input aria-label={t("Слова исключения")} defaultValue={(s.settings?.excludeKeywords??[]).join(", ")} disabled={s.running||p.busy} onBlur={e=>{const words=e.target.value.split(",").map(x=>x.trim()).filter(Boolean);if(JSON.stringify(words)!==JSON.stringify(s.settings?.excludeKeywords??[]))void p.configure({excludeKeywords:words});}}/></label>
      <p>{t("Правила исключения не удаляют записи. Неоднозначные и короткие материалы сохраняются для наблюдения; ошибки доступны отдельно.")}</p>
      <div className="ai-actions">
        <Button disabled={p.busy} onClick={()=>setConfirm("demo")}>{t("Очистить демонстрационные записи")}</Button>
        {s.simonReplacementAvailable&&<Button disabled={p.busy||s.running} onClick={()=>setConfirm("simon")}>{t("Заменить Simon feed на entries")}</Button>}
      </div>
    </details>
    <Modal open={confirm!==null} onOpenChange={open=>{if(!open)setConfirm(null);}}
      title={confirm==="demo"?t("Очистить неизменённые demo-записи?"):t("Перейти на технические статьи Simon Willison?")}
      description={confirm==="demo"?`Демо: ${s.demo.total}; с заметками: ${s.demo.notes}; в коллекциях: ${s.demo.collections}; в дайджестах: ${s.demo.digests}. Защищённые записи сохраняются.`:t("Старый источник будет выключен. Его история, публикации и защита от дублей по canonical URL сохранятся.")}>
      <div className="dialog-actions"><Button onClick={()=>setConfirm(null)}>{t("Отмена")}</Button>
        <Button disabled={p.busy} onClick={()=>void p.command(confirm==="demo"?"cleanup_demo":"replace_simon").then(ok=>{if(ok)setConfirm(null);})}>{t("Подтверждаю")}</Button></div>
    </Modal>
  </section>;
}
