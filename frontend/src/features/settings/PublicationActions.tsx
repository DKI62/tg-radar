import { useLocale } from "@/i18n/locale";
import {useState} from 'react';
import {useStore} from '@/app/store';
import {usePipeline} from '@/features/ai/pipeline-context';
import {useAI} from '@/features/ai/context';
import {Button} from '@/components/ui/button';
import {Modal} from '@/components/ui/dialog';
import {managePublications,type PublicationReply,type PublicationScope,type PublicationOperation} from '@/bridge/publications';
import {contextMarkdown,splitExport} from '@/features/digest/export';
export function PublicationActions({scope,ids,reviewItem=false,disabled=false}:{scope:PublicationScope;ids?:string[];reviewItem?:boolean;disabled?:boolean}){
  const { t, language } = useLocale();
  const store=useStore();const pipeline=usePipeline();const ai=useAI();
  const [preview,setPreview]=useState<PublicationReply|null>(null);const [operation,setOperation]=useState<PublicationOperation>('delete');
  const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [days,setDays]=useState(3);
  const [parts,setParts]=useState<string[]>([]);const [part,setPart]=useState(0);const [copiedPart,setCopiedPart]=useState<number|null>(null);
  if(store.storage!=='sqlite')return null;
  const begin=async(op:PublicationOperation)=>{setBusy(true);setError('');try{
    store.flushNotes();await store.refreshData?.();
    const result=await managePublications({scope,ids,operation:op==='export'?'export':'preview',...(op==='export'?{offset:0,limit:25}:{})});
    if(op==='export'){
      if(!result.items?.length){setError('Нет материалов для копирования.');return;}
      const chunks:string[]=[];let carry='';let current=result;let offset=0;
      for(;;){
        const text=(offset?'\n\n':'')+contextMarkdown(current.items??[],'На проверку',offset,offset===0,language);
        const divided=splitExport(carry+text);carry=divided.pop()??'';chunks.push(...divided);
        if(current.nextOffset==null)break;
        offset=current.nextOffset;
        current=await managePublications({scope,ids,operation:'export',offset,limit:25,token:result.token});
      }
      chunks.push(carry);setParts(chunks);setPart(0);setCopiedPart(null);
    }
    else{setOperation(op);setPreview(result);}
  }catch(e){setError(e instanceof Error?e.message:'Операция недоступна.');}finally{setBusy(false);}};
  const confirm=async()=>{if(!preview)return;setBusy(true);setError('');try{
    const result=await managePublications({scope,ids,operation,token:preview.token,confirm:true,days});
    await store.reloadData?.();await pipeline.refresh();if(ai.api)await ai.update(a=>a.state());setPreview(null);
    store.dispatch({type:'message',kind:'success',message:`Обработано публикаций: ${result.count}.${result.backup?' SQLite backup: '+result.backup:''}`});
  }catch(e){setError(e instanceof Error?e.message:'Изменения не выполнены.');}finally{setBusy(false);}};
  return <div className="publication-actions">
    <div className="ai-actions">
      {scope==='all'?<Button disabled={busy||store.saving} onClick={()=>void begin('reset')}>{t("Очистить публикации и начать заново")}</Button>:<>
        {scope==='review'&&<><Button disabled={busy||disabled} onClick={()=>void begin('export')}>{t("Скопировать всё для ChatGPT")}</Button><Button disabled={busy||disabled} onClick={()=>void begin('archive')}>{t("Переместить всё в архив")}</Button></>}
        {scope==='selected'&&!reviewItem&&<Button disabled={busy||!ids?.length} onClick={()=>void begin('restore')}>{t("Восстановить выбранные")}</Button>}
        <Button size={reviewItem?'sm':undefined} disabled={busy||disabled||scope==='selected'&&!ids?.length} onClick={()=>void begin('delete')}>{reviewItem?t("Удалить"):scope==='archive'?t("Очистить архив"):scope==='selected'?t("Удалить выбранные"):t("Удалить всё")}</Button>
      </>}
    </div>
    {error&&<p role="alert">{t(error)}</p>}
    <Modal open={!!preview} onOpenChange={open=>{if(!open&&!busy)setPreview(null);}} title={operation==='reset'?t("Очистить публикации и начать заново?"):operation==='archive'?t("Переместить материалы в архив?"):operation==='restore'?t("Восстановить выбранные?"):t("Удалить публикации?")} description={t("Публикаций: {count}; AI-результатов: {analyses}; заданий: {jobs}. С заметками, избранным, коллекциями или ручными решениями: {protected}.", {count: preview?.count??0, analyses: preview?.analyses??0, jobs: preview?.jobs??0, protected: preview?.protected??0})}>
      <p>{operation==='reset'?t("Будут удалены публикации, связанные заметки, привязки к коллекциям, решения, анализы, старая история подборок и checkpoints. Telegram, выбранные каналы, защищённая сессия, модель и настройки останутся. SQLite backup создаётся перед удалением."):operation==='delete'?t("Заметки и связанные результаты этих публикаций удалятся; SQLite backup сохранится. Минимальные идентификаторы останутся: обычный сбор не вернёт удалённые записи."):t("Исходный текст и заметки сохранятся. Ручное решение имеет приоритет.")}</p>
      {operation==='reset'&&<label>{t("Начальная история, дней")}<input aria-label={t("Начальная история, дней")} type="number" min={1} max={30} value={days} onChange={e=>setDays(Number(e.target.value))}/></label>}
      {error&&<p role="alert">{t(error)}</p>}
      <div className="dialog-actions"><Button disabled={busy} onClick={()=>setPreview(null)}>{t("Отмена")}</Button><Button disabled={busy||!Number.isInteger(days)||days<1||days>30} onClick={()=>void confirm()}>{busy?t("Выполняем…"):t("Подтверждаю")}</Button></div>
    </Modal>
    <Modal open={parts.length>0} onOpenChange={open=>{if(!open)setParts([]);}} title={t("Материалы для ChatGPT")} description={t("Полный текст без потерь · часть {part} из {total}", {part: part+1, total: parts.length})}>
      <textarea aria-label={t("Полный контекст Review")} readOnly value={parts[part]??''} rows={12}/>
      {error&&<p role="alert">{t(error)}</p>}
      {copiedPart!==null&&<p role="status">{t("Часть") + " "}{copiedPart+1} {t("скопирована.")}</p>}
      <div className="dialog-actions"><Button disabled={part===0} onClick={()=>setPart(x=>x-1)}>{t("Предыдущая часть")}</Button><Button onClick={()=>{setError('');setCopiedPart(null);if(!navigator.clipboard){setError('Буфер обмена недоступен. Выделите и скопируйте текст вручную.');return;}void navigator.clipboard.writeText(parts[part]??'').then(()=>setCopiedPart(part)).catch(()=>setError('Не удалось скопировать. Выделите и скопируйте текст вручную.'));}}>{t("Скопировать часть")}</Button><Button disabled={part+1>=parts.length} onClick={()=>setPart(x=>x+1)}>{t("Следующая часть")}</Button></div>
    </Modal>
  </div>;
}
