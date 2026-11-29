import { cleanup,fireEvent,render,screen,within,waitFor } from "@testing-library/react";
import { afterEach,beforeAll,describe,it,expect,vi } from "vitest";
import { StoreProvider,initialState } from "@/app/store";
import { QueueStartConfirmation, QueueWorkspace } from "@/features/ai/ProcessingScreen";
import { PipelinePanel } from "@/features/ai/PipelinePanel";
import { ActivityIndicator, engineStatus } from "@/features/ai/ActivityIndicator";
import { PipelineContext } from "@/features/ai/pipeline-context";
import { AIContext } from "@/features/ai/context";
import { RussianSummary } from "@/features/ai/RussianSummary";
import { Reader } from "@/features/reader/Reader";
import { makeBatch,batchMarkdown } from "@/features/digest/export";
import type { PipelineState } from "@/bridge/pipeline";
import type { SavedAnalysis,AIAdapter,AIState } from "@/bridge/ai";
beforeAll(()=>{window.HTMLElement.prototype.scrollIntoView=vi.fn();});
afterEach(cleanup);
function pipeline():PipelineState { return {
  settings:{showDemo:false,cloudEnabled:false,profilesCloudConsent:false,cloudMaxPerRun:5,excludeKeywords:[],interestProfiles:[]},running:false,paused:false,
  current:null,counts:{queued:1},routes:{},total:1,offset:0,revision:1,run:{status:"completed"},
  demo:{total:12,notes:2,collections:3,digests:2},simonReplacementAvailable:true,
  jobs:[{id:"job",discovery_id:"publication",title:"Python MCP v1.2",priority:70,fingerprint:"fp",provider:"ollama",model:"fixture:2b",status:"queued",attempts:0,created_at:"2026-11-03",started_at:null,completed_at:null,error_code:null,error:null,result_ref:null,group_with:null,route:"",reason:""}]
};}
function mount(node:React.ReactNode,s=pipeline()) {
  const command=vi.fn(async()=>true);const configure=vi.fn(async()=>true);const open=vi.fn();const collect=vi.fn();
  const ui=render(<StoreProvider><PipelineContext.Provider value={{state:s,busy:false,error:null,command,configure,refresh:vi.fn(),page:vi.fn()}}>{node==="workspace"?<QueueWorkspace onRead={open} onDigest={vi.fn()} onCollect={collect}/>:typeof node==="string"?<PipelinePanel onOpen={open}/>:node}</PipelineContext.Provider></StoreProvider>);
  return {...ui,command,configure,open,collect};
}
describe("pipeline UX",()=>{
  it("shows durable queue counters, jobs and exact model",()=>{
    mount("workspace");expect(screen.getByText("Ожидают 1")).toBeVisible();
    fireEvent.click(screen.getByText("Управление заданиями"));
    expect(screen.getByText("Python MCP v1.2")).toBeVisible();expect(screen.getByText("ollama · fixture:2b")).toBeVisible();
  });
  it("separates collection from the confirmed bounded AI start",()=>{
    const f=mount("workspace");fireEvent.click(screen.getByText("К источникам"));expect(f.collect).toHaveBeenCalledOnce();
    expect(f.command).not.toHaveBeenCalled();fireEvent.click(screen.getByText("Запустить AI-анализ"));
    expect(f.command).not.toHaveBeenCalled();expect(screen.getByRole("dialog")).toHaveTextContent("1 подготовленных");
    fireEvent.click(within(screen.getByRole("dialog")).getByText("Запустить"));
    expect(f.command).toHaveBeenLastCalledWith("analyze",undefined,12);
  });
  it.each([false,true])("shows the budget and source only with queue cloud consent: %s", (consent)=>{
    const s=pipeline();
    s.settings.profilesCloudConsent=consent;
    const ai={settings:{mode:"budget",consent:true,enabledCloud:["openrouter"],paidOpenRouter:true,
      moneyPerItem:25,moneyPerDay:100,moneyTotal:200}} as AIState;
    const f=mount(<AIContext.Provider value={{api:null,state:ai,busy:false,error:null,update:vi.fn()}}>
      <QueueStartConfirmation limit={12} onClose={vi.fn()}/>
    </AIContext.Provider>,s);
    const dialog=screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(consent ? "Разрешённые источники · OpenRouter" : "Разрешённые источники · нет");
    expect(dialog).toHaveTextContent(consent ? "0.25 USD на публикацию" : "Денежный расход отключён");
    expect(f.command).not.toHaveBeenCalled();
  });
  it("allows priority, skip and removal without deleting a discovery",()=>{const f=mount("panel");fireEvent.click(screen.getByText("Выше"));expect(f.command).toHaveBeenCalledWith("priority","job");fireEvent.click(screen.getByText("Пропустить"));expect(f.command).toHaveBeenCalledWith("skip","job");fireEvent.click(screen.getByText("Убрать из очереди"));expect(f.command).toHaveBeenCalledWith("remove","job");});
  it("disables duplicate starts while allowing pause and finish-current",()=>{
    const s=pipeline();s.running=true;s.current={...s.jobs[0],status:"analyzing"};
    const f=mount("workspace",s);expect(screen.getByText("Запустить AI-анализ")).toBeDisabled();
    fireEvent.click(screen.getByText("Пауза"));expect(f.command).toHaveBeenCalledWith("pause");
    fireEvent.click(screen.getByText("Остановить после текущей задачи"));expect(f.command).toHaveBeenCalledWith("finish_current");
  });
  it("confirms demo counts and protects notes/links before hiding",async()=>{const f=mount("panel");fireEvent.click(screen.getByText("Очистить демонстрационные записи"));const d=screen.getByRole("dialog");expect(within(d).getByText(/Демо: 12; с заметками: 2; в коллекциях: 3; в дайджестах: 2/)).toBeVisible();expect(f.command).not.toHaveBeenCalled();fireEvent.click(within(d).getByText("Подтверждаю"));await waitFor(()=>expect(f.command).toHaveBeenCalledWith("cleanup_demo"));});
  it("shows batch completion independently of an unrelated waiting job",()=>{
    const s={...pipeline(),resumeCount:0,batch:{processed:1,total:1,limit:1},
      blockingJob:{code:"AI_AUTH",message:"У другого задания нет ключа"}};
    mount("workspace",s);
    expect(screen.getByText("Партия завершена")).toBeVisible();
    expect(engineStatus(s,null,null).label).toBe("Готово");
  });
  it("continues a stopped batch using the saved scope, without a new size or a new start",()=>{
    const s={...pipeline(),resumeCount:1,batch:{processed:1,total:2,limit:2}};
    const f=mount("workspace",s);
    expect(screen.getByText("Партия остановлена")).toBeVisible();
    fireEvent.click(screen.getByRole("button",{name:/^Продолжить$/}));
    expect(f.command).toHaveBeenCalledExactlyOnceWith("resume");
  });
  it("uses one cloud consent control in AI Engine",()=>{mount("panel");expect(screen.queryByText("Разрешить внешний AI для очереди")).not.toBeInTheDocument();});
  it("confirms non-destructive Simon source replacement",async()=>{const f=mount("panel");fireEvent.click(screen.getByText("Заменить Simon feed на entries"));expect(screen.getByRole("dialog")).toHaveTextContent("canonical URL");fireEvent.click(within(screen.getByRole("dialog")).getByText("Подтверждаю"));await waitFor(()=>expect(f.command).toHaveBeenCalledWith("replace_simon"));});
  it("opens the unified queue passively with exact batch progress and independent waiting count",()=>{
    const state={...pipeline(),running:true,counts:{queued:654,completed:23},batch:{processed:7,total:20,limit:20}};
    const open=vi.fn();
    const f=mount(<ActivityIndicator onQueue={open}/>,state);
    fireEvent.click(screen.getByRole("button",{name:"AI · Анализ 7/20 · ожидают 654 · открыть очередь"}));
    expect(open).toHaveBeenCalledOnce();expect(f.command).not.toHaveBeenCalled();
  });
  it("distinguishes preparation, quota, pause, missing route, error and ready",()=>{
    const state=pipeline();
    const ready={settings:{mode:"ollama"},connections:{ollama:"available"}} as AIState;
    expect(engineStatus(state,ready,null).label).toBe("Готов");
    expect(engineStatus(null,ready,null).label).toBe("Нет связи");
    expect(engineStatus({...state,running:true},ready,null).label).toBe("Анализируется");
    expect(engineStatus({...state,paused:true,pausedByUser:true},ready,null).label).toBe("Пауза");
    expect(engineStatus({...state,nextRetryAt:2000000000},ready,null).label).toBe("Ждёт квоту");
    expect(engineStatus({...state,nextRetryAt:2000000000,retryBusy:true},ready,null).label).toBe("Подготовка");
    expect(engineStatus({...state,blockingJob:{code:"AI_FREE_WAIT",message:"Нет модели"}},ready,null).label).toBe("Нет маршрута");
    expect(engineStatus({...state,blockingJob:{code:"AI_MONEY_LIMIT",message:"Лимит"}},ready,null).label).toBe("Ошибка");
    expect(engineStatus(state,ready,"Сбой моста").label).toBe("Ошибка");
  });
  it("does not fabricate progress for a running single item without a recorded batch",()=>{
    const state={job:{status:"running",currentId:"manual-post",provider:"ollama",model:"fixture",completed:0,total:1}} as AIState;
    const open=vi.fn();
    const f=mount(<AIContext.Provider value={{api:null,state,busy:false,error:null,update:vi.fn()}}><ActivityIndicator onQueue={open}/></AIContext.Provider>);
    fireEvent.click(screen.getByRole("button",{name:/AI · Анализируется/}));expect(open).toHaveBeenCalledOnce();expect(f.command).not.toHaveBeenCalled();
  });
  it("Russian/original switch preserves technical text and never triggers inference",async()=>{
    const item={...initialState().items[0],title:"MCP Python API v1.2",summary:"Original MCP API v1.2"};
    const saved={schema_version:4,result:{summary_ru:"Русское изложение MCP Python API v1.2",quality:{summary_allowed:true},key_facts:[],grounding:{warnings:[]}}} as unknown as SavedAnalysis;
    const api={result:vi.fn(async()=>({cached:saved,latest:saved})),start:vi.fn()} as unknown as AIAdapter;
    render(<StoreProvider><AIContext.Provider value={{api,state:null,busy:false,error:null,update:vi.fn()}}><RussianSummary item={item}/></AIContext.Provider></StoreProvider>);
    expect(await screen.findByText("Русское изложение MCP Python API v1.2")).toBeVisible();expect(screen.getByText(/AI-пересказ · требует проверки/)).toBeVisible();
    expect(screen.queryByText("Original MCP API v1.2")).not.toBeInTheDocument();expect(api.start).not.toHaveBeenCalled();
  });
  it("hides a contradictory AI summary and falls back to source text",async()=>{
    const item={...initialState().items[0],summary:"The source says very slowly."};
    const saved={schema_version:3,result:{summary_ru:"Работает быстро",grounding:{warnings:["Возможное противоречие скорости"]}}} as unknown as SavedAnalysis;
    const api={result:vi.fn(async()=>({cached:saved,latest:saved}))} as unknown as AIAdapter;
    render(<StoreProvider><AIContext.Provider value={{api,state:null,busy:false,error:null,update:vi.fn()}}><RussianSummary item={item}/></AIContext.Provider></StoreProvider>);
    expect(await screen.findByText("Выдержка из источника")).toBeVisible();expect(screen.queryByText("Работает быстро")).not.toBeInTheDocument();expect(screen.getByText("The source says very slowly.")).toBeVisible();
  });
  it("exports source excerpts and never exports an unsupported AI interpretation",()=>{
    const item={...initialState().items[0],isDemo:false,digestSelected:true,summary:"The emulator runs very slowly.",pipeline:{route:"digest",provenance:{source_authenticity:"official_source",verification_status:"source_confirmed",evidence_completeness:"unverified",ai_confidence:"high",user_override:false,automatically_proposed:true,grounding:{source_sections:[{source_id:"source:0",start:0,end:29,text:"The emulator runs very slowly."}],warnings:["contradiction"]},ai_interpretation:{summary_ru:"Работает быстро",why_it_matters:"",nova_relevance:"",practical_use:"",limitations:[],verification_needed:[],uncertainty:""}}}};
    const markdown=batchMarkdown(makeBatch([item],1));expect(markdown).toContain("The emulator runs very slowly.");expect(markdown).not.toContain("Работает быстро");
  });
  it("exports allowed AI summary separately and labels it unverified",()=>{
    const item={...initialState().items[0],isDemo:false,digestSelected:true,summary:"A documented MCP release.",pipeline:{route:"digest",provenance:{source_authenticity:"official_source",verification_status:"source_confirmed",evidence_completeness:"unverified",ai_confidence:"medium",user_override:false,automatically_proposed:true,quality:{summary_allowed:true,safe_fallback:false,reasons:[],routing_score:70,score_support:"unverified",adjusted_scores:{}},grounding:{source_sections:[{source_id:"source:0",start:0,end:25,text:"A documented MCP release."}],warnings:[]},ai_interpretation:{summary_ru:"Вышел релиз MCP",why_it_matters:"Возможен интерес разработчикам",nova_relevance:"",practical_use:"",limitations:[],verification_needed:[],uncertainty:""}}}};
    const markdown=batchMarkdown(makeBatch([item],1));expect(markdown).toContain("Краткое содержание (AI, не проверено):\nВышел релиз MCP");expect(markdown).not.toContain("Фрагмент источника (source:0");
  });
  it("Reader honors an explicit topbar analysis request without stale no-analysis wording",async()=>{
    const item=initialState().items[0];const base=initialState();
    render(<StoreProvider adapter={{snapshot:async()=>({contractVersion:1,...base.data,items:[item],preferences:base.preferences}),execute:vi.fn()}}><Reader item={item} focus={false} setFocus={vi.fn()} onBack={vi.fn()} analysisRequest={1}/></StoreProvider>);
    expect(await screen.findByRole("tab",{name:"Анализ"})).toHaveAttribute("aria-selected","true");expect(screen.queryByText(/AI-анализ не выполнялся/)).not.toBeInTheDocument();
  });
});
