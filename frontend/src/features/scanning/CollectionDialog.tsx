import { useLocale } from "@/i18n/locale";
import {useState} from 'react';
import {usePipeline} from '@/features/ai/pipeline-context';
import {Button} from '@/components/ui/button';
import {Modal} from '@/components/ui/dialog';
import {Select,SelectOption} from '@/components/ui/select';
export function CollectionDialog({onClose,onAnalysis}:{onClose:()=>void;onAnalysis:()=>void}){
  const { t } = useLocale();
  const p=usePipeline();const [days,setDays]=useState('0');const [started,setStarted]=useState(!!p.state?.running&&p.state.run.phase==='collecting');
  const c=started?p.state?.collection:null;const done=started&&!p.busy&&!p.state?.running;
  const start=async()=>{if(await p.command('collect',undefined,undefined,Number(days)))setStarted(true);};
  return <Modal open title={started?t("Сбор новостей · прогресс"):t("Сбор новостей")} onOpenChange={open=>{if(!open)onClose();}} description={t("Выбранные источники · исходные тексты · без автоматического AI")} className="scan-dialog">
    {!started?<><label>{t("Период")}<Select aria-label={t("Период сбора")} value={days} onChange={e=>setDays(e.target.value)}>{[0,1,3,7,14,30].map(n=><SelectOption key={n} value={String(n)}>{n?`За ${n} ${n===1?t("день"):n===3?t("дня"):t("дней")}`:t("Только новые")}</SelectOption>)}</Select></label><p>{days==='0'?t("Собрать новые сообщения с момента предыдущего успешного сбора. Уже обработанные и удалённые публикации повторно не появятся."):t("Проверить публикации за выбранный период. Уже известные сообщения будут пропущены.")}</p><div className="dialog-actions"><Button disabled={p.busy} onClick={onClose}>{t("Отмена")}</Button><Button disabled={p.busy||p.state?.running} onClick={()=>void start()}>{t("Начать сбор")}</Button></div></>:<>
      <div className="optical-surface collection-optical" data-testid="collection-scanner" data-status={done?c?.status??'error':'running'}>{!done&&<div className="optical-beam" aria-hidden="true"><span/><i/></div>}<div className="collection-progress"><strong role="status">{done?(c?.status==='cancelled'?t("Сбор отменён"):c?.status==='error'?t("Сбор завершился с ошибками"):c?.status==='partial'?t("Сбор завершён частично"):t("Сбор завершён")):t("Сбор выполняется")}</strong><p>{!done&&c?.currentSource}</p></div></div>
      <dl className="collection-counts">{[[t("Проверено источников"),c?.checked],[t("Получено сообщений"),c?.fetched],[t("Новых публикаций"),c?.newCount],[t("Пропущено известных"),c?.known],[t("Отсеяно фильтром"),c?.filtered],[t("Ошибок"),c?.errors],[t("Добавлено в AI-очередь"),c?.queueAdded]].map(([label,n])=><div key={label}><dt>{label}</dt><dd>{n??'—'}</dd></div>)}</dl>
      {c?.warnings?.map(w=><p key={w}>{w}</p>)}<div className="dialog-actions">{!done&&<Button disabled={p.busy} onClick={()=>void p.command('pause')}>{t("Остановить сбор")}</Button>}<Button onClick={onClose}>{done?t("Закрыть"):t("Свернуть")}</Button>{done&&<Button onClick={onAnalysis}>{t("Перейти к AI-анализу")}</Button>}</div>
    </>}{p.error&&<p role="alert">{t(p.error)}</p>}{started&&p.state?.run.error&&<p role="alert">{t(p.state.run.error)}</p>}
  </Modal>;
}
