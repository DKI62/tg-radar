import { useState, useRef, useEffect, useCallback, type ReactNode } from "react";
import { useStore } from "@/app/store";
import { nativePipelineAdapter } from "@/bridge/adapter";
import type { PipelineAdapter, PipelineState, PipelineAction, PipelinePatch } from "@/bridge/pipeline";
import { PipelineContext } from "./pipeline-context";

function readPage(adapter: PipelineAdapter, offset: number, filter: string) {
  return filter === "all" ? adapter.state(offset) : adapter.state(offset, filter);
}
export function PipelineProvider({children,adapter}:{children:ReactNode;adapter?:PipelineAdapter}) {
  const store=useStore(); const storeRef=useRef(store); storeRef.current=store;
  const [api,setApi]=useState<PipelineAdapter|null>(adapter??null);
  const [state,setState]=useState<PipelineState|null>(null);
  const [error,setError]=useState<string|null>(null); const [busy,setBusy]=useState(false);
  const [epoch,setEpoch]=useState(0); const revision=useRef(-1);
  const position=useRef(0);
  const historyMode=useRef(false);
  const queuePosition=useRef(0);
  const historyPosition=useRef(0);
  const jobFilter=useRef("all");
  const align=useCallback(async(a:PipelineAdapter,value:PipelineState)=>{
    const filter=historyMode.current?"all":jobFilter.current;
    const aligned=value.offset!==position.current||(value.jobFilter??"all")!==filter
      ? await readPage(a,position.current,filter):value;
    if(historyMode.current&&aligned.history)historyPosition.current=position.current=aligned.history.offset;
    return aligned;
  },[]);
  const accept=useCallback(async (value:PipelineState)=> {
    setState(value);
    if (revision.current!==value.revision) { revision.current=value.revision; await storeRef.current.refreshData?.(); }
  },[]);
  useEffect(()=> {
    if (!adapter && store.storage!=="sqlite") return;
    let active=true;
    void (adapter?Promise.resolve(adapter):nativePipelineAdapter()).then(async resolved=>{
      if (!resolved) return;
      if (active) setApi(resolved);
      const value=await resolved.state(); if (active) await accept(value);
    }).catch(()=>{if(active)setError("Очередь недоступна. Повторите загрузку.");});
    return ()=>{active=false;};
  },[adapter,store.storage,accept]);
  const perform=useCallback(async (operation:(a:PipelineAdapter)=>Promise<PipelineState>)=>{
    if (!api) return false; setBusy(true);setError(null);
    try {await storeRef.current.refreshData?.();await accept(await align(api,await operation(api)));setEpoch(x=>x+1);return true;}
    catch(e){setError(e instanceof Error?e.message:"Операция очереди не выполнена.");return false;}
    finally{setBusy(false);}
  },[api,accept,align]);
  const page=useCallback(async(offset:number,filter?:string)=>{
    historyMode.current=false;
    position.current=queuePosition.current=offset;
    if(filter!==undefined)jobFilter.current=filter;
    await perform(a=>readPage(a,offset,jobFilter.current));
  },[perform]);
  const showQueue=useCallback(async()=>{
    if(historyMode.current)await page(queuePosition.current);
  },[page]);
  const active=!!state && (state.running || !!state.nextRetryAt);
  const dataRevision=store.state.data.revision;
  useEffect(()=>{
    if(!api||active||busy||revision.current===dataRevision)return;
    let mounted=true;
    void readPage(api,position.current,historyMode.current?"all":jobFilter.current).then(async value=>{if(mounted)await accept(await align(api,value));}).catch(()=>{if(mounted)setError('Не удалось обновить состояние отбора.');});
    return()=>{mounted=false;};
  },[api,active,busy,dataRevision,accept,align]);
  useEffect(()=>{
    if(!api || !active)return;
    let mounted=true;let timer:ReturnType<typeof setTimeout>;
    const poll=async()=>{try{const value=await align(api,await readPage(api,position.current,historyMode.current?"all":jobFilter.current));if(!mounted)return;setError(null);await accept(value);
      const wait=value.running ? 800 : Math.max(1000,Math.min(30000,(value.nextRetryAt??0)*1000-Date.now()));
      if(mounted && (value.running || value.nextRetryAt)) timer=setTimeout(()=>void poll(),wait);
    }catch{if(mounted){setError("Временно нет связи с очередью.");timer=setTimeout(()=>void poll(),2500);}}};
    timer=setTimeout(()=>void poll(),800);return()=>{mounted=false;clearTimeout(timer);};
  },[api,active,accept,epoch,state?.offset,align]);
  return <PipelineContext.Provider value={{state,busy,error,
    command:(action:PipelineAction,jobId?:string,limit?:number,telegramDays?:number)=>perform(a=>a.command({requestId:crypto.randomUUID(),action,...(jobId?{jobId}:{}),...(limit!==undefined?{limit}:{}),...(telegramDays!==undefined?{telegramDays}:{})})),
    configure:(patch:PipelinePatch)=>perform(a=>a.configure(patch)),
    previewInterest:api?.previewInterest,
    refresh:async()=>{await perform(a=>readPage(a,position.current,historyMode.current?"all":jobFilter.current));},
    page,showQueue,
    historyPage:async(offset=historyPosition.current)=>{historyMode.current=true;position.current=offset;await perform(a=>a.state(offset));}
  }}>{children}</PipelineContext.Provider>;
}
