import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { nativeAIAdapter } from "@/bridge/adapter";
import type { AIAdapter, AIState } from "@/bridge/ai";
import { useStore } from "@/app/store";
import { AIContext } from "./context";
export function AIProvider({ children, adapter }: { children: ReactNode; adapter?: AIAdapter }) {
  const store=useStore();const storeRef=useRef(store);storeRef.current=store;
  const { storage } = store;
  const [api, setApi] = useState<AIAdapter | null>(adapter ?? null);
  const [state, setState] = useState<AIState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pollEpoch, setPollEpoch] = useState(0);
  useEffect(() => {
    if (!adapter && storage !== "sqlite") return;
    let active = true;
    void (adapter ? Promise.resolve(adapter) : nativeAIAdapter()).then(async (resolved) => {
      const value = await resolved.state();
      if (active) { setApi(resolved); setState(value); }
    }).catch(() => { if (active) setError("Не удалось прочитать настройки AI. Перезапустите приложение."); });
    return () => { active = false; };
  }, [adapter, storage]);
  const update = useCallback(async (operation: (api: AIAdapter) => Promise<AIState>) => {
    if (!api) return false;
    setBusy(true); setError(null);
    try { setState(await operation(api)); setPollEpoch((x) => x + 1); return true; }
    catch (e) {
      setError(e instanceof Error ? e.message : "Операция AI не выполнена.");
      try { setState(await api.state()); } catch { /* Keep last acknowledged state and visible error. */ }
      return false;
    }
    finally { setBusy(false); }
  }, [api]);
  const running = state?.job?.status === "running" || state?.ollamaServer?.status === 'starting';
  const jobId=state?.job?.id;const jobStatus=state?.job?.status;const jobCompleted=state?.job?.completed;
  useEffect(()=>{
    if(jobId&&jobStatus!=='running')void storeRef.current.refreshData?.().catch(()=>setError('Анализ сохранён; обновите список материалов.'));
  },[jobId,jobStatus,jobCompleted]);
  useEffect(() => {
    if (!api || !running) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const value = await api.state();
        if (!active) return;
        setState(value);
        if (value.job?.status === "running" || value.ollamaServer?.status === 'starting') timer = setTimeout(() => void poll(), 700);
      } catch { if (active) setError("Не удалось обновить очередь AI. Обновите статус или отмените очередь."); }
    };
    timer = setTimeout(() => void poll(), 700);
    return () => { active = false; clearTimeout(timer); };
  }, [api, running, pollEpoch]);
  return <AIContext.Provider value={{ api, state, busy, error, update }}>{children}</AIContext.Provider>;
}
