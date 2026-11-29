import { createContext, useContext } from "react";
import type { PipelineState, PipelineAction, PipelineAdapter, PipelinePatch } from "@/bridge/pipeline";
export const PipelineContext = createContext<{
  state: PipelineState | null; busy: boolean; error: string | null;
  command: (action: PipelineAction, jobId?: string,limit?:number,telegramDays?:number) => Promise<boolean>;
  configure: (patch: PipelinePatch) => Promise<boolean>;
  previewInterest?: PipelineAdapter["previewInterest"];
  refresh: () => Promise<void>; page: (offset: number, jobFilter?:string) => Promise<void>;
  historyPage?: (offset?:number)=>Promise<void>;
  showQueue?: () => Promise<void>;
}>({ state:null,busy:false,error:null,command:async()=>false,configure:async()=>false,refresh:async()=>{},page:async()=>{} });
export const usePipeline=()=>useContext(PipelineContext);
export const queueLabels: Record<string,string> = { queued:"В очереди",enriching:"Получение данных",waiting_for_model:"Выбор модели",waiting_for_route:"Требуется маршрут",analyzing:"Анализируется",validating:"Проверка результата",completed:"Готово",needs_review:"Требует проверки",failed:"Ошибка",paused:"Приостановлено",canceled:"Отменено" };
