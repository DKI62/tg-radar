import { useLocale } from "@/i18n/locale";
import { useEffect, useState } from 'react';
import type { Discovery } from '@/types/domain';
import type { SavedAnalysis } from '@/bridge/ai';
import { useAI } from './context';
import { usePipeline } from './pipeline-context';
import { compactSummary } from './presentation';
export function RussianSummary({item}:{item:Discovery}) {
  const { language, t } = useLocale();
  const ai=useAI();const p=usePipeline();
  const [saved,setSaved]=useState<{id:string;value:SavedAnalysis|null}|null>(null);
  const stamp=(p.state?.counts.completed??0)+(p.state?.counts.needs_review??0);
  useEffect(()=>{
    if(!ai.api)return;let active=true;
    void ai.api.result(item.id).then(v=>{if(active)setSaved({id:item.id,value:v.cached??v.latest});}).catch(()=>{});
    return()=>{active=false;};
  },[ai.api,item.id,ai.state?.job?.completed,stamp]);
  const content=compactSummary(item,saved?.id===item.id?saved.value:null,language);
  return <section className="brief-summary" aria-label={t("Русское содержание")}>
    <span className="quiet-tag">{content.isAI?t(item.id.startsWith('offline-case-')?'Учебный пересказ · без запроса к модели':'AI-пересказ · требует проверки'):t("Выдержка из источника")}</span>
    <h3>{content.isAI?t("Суть новости"):t("Кратко из источника")}</h3><p>{content.text}</p>
    {content.why&&<><h3>{t("Почему интересно")}</h3><p>{content.why}</p></>}
    {content.checks.length>0&&<><h3>{t("Что стоит проверить")}</h3><ul>{content.checks.map(x=><li key={x}>{x}</li>)}</ul></>}
    {!content.isAI&&<p className="muted">{item.telegram&&!item.telegram.aiAllowed?t("Для этого источника доступен режим чтения без AI."):t("Краткий AI-пересказ пока недоступен.")} {t("Полный доступный текст — во вкладке «Читать».")}</p>}
  </section>;
}
