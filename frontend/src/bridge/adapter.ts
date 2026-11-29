import type {
  DataDelta,
  DataRequest,
  DataResult,
  DataSnapshot,
  SourceScanRequest,
  SourceScanReply,
} from "./data";
import type { AIAdapter, AIState, AISettings, AIProviderId, AIConfigurationAction, AnalysisView, AIPreview } from "./ai";
export interface AppInfo {
  name: string;
  version: string;
  mode: "demo" | 'local';
}
export interface RuntimeStatus {
  engine: string;
  integrations: "disconnected" | 'connected';
}
import type { InterestProfile, InterestPreview, PipelinePatch } from "./pipeline";
interface NativeApi {
  manage_publications?(request:import('./publications').PublicationRequest):Promise<DataResult<import('./publications').PublicationReply>>;
  get_telegram_state?(): Promise<DataResult<import('./telegram').TelegramState>>;
  telegram_action?(request:import('./telegram').TelegramAction): Promise<DataResult<import('./telegram').TelegramState>>;
  get_discovery?(id: string): Promise<DataResult<DataDelta>>;
  get_pipeline_state?(offset: number, jobFilter?:string): Promise<DataResult<import("./pipeline").PipelineState>>;
  pipeline_command?(request: import("./pipeline").PipelineCommand): Promise<DataResult<import("./pipeline").PipelineState>>;
  configure_pipeline?(patch: PipelinePatch): Promise<DataResult<import("./pipeline").PipelineState>>;
  get_ai_state?(): Promise<DataResult<AIState>>;
  configure_ai?(patch: Partial<AISettings> | AIConfigurationAction): Promise<DataResult<AIState>>;
  discover_ai_models?(provider: AIProviderId): Promise<DataResult<AIState>>;
  get_ai_result?(id: string): Promise<DataResult<AnalysisView>>;
  preview_ai_batch?(limit: number, force?: boolean, interest?: InterestProfile): Promise<DataResult<AIPreview | InterestPreview>>;
  start_ai_analysis?(request: { ids: string[]; force: boolean; depth?: "detailed"; interestPreview?: InterestProfile }): Promise<DataResult<AIState>>;
  cancel_ai_analysis?(): Promise<DataResult<AIState>>;
  get_app_info(): Promise<AppInfo>;
  get_runtime_status(): Promise<RuntimeStatus>;
  get_data_snapshot?(): Promise<DataResult<DataSnapshot>>;
  apply_data_action?(request: DataRequest): Promise<DataResult<DataDelta>>;
  start_source_scan?(
    request: SourceScanRequest,
  ): Promise<DataResult<SourceScanReply>>;
  get_source_scan?(request: {
    runId: string;
    revision: number;
  }): Promise<DataResult<SourceScanReply>>;
  cancel_source_scan?(runId: string): Promise<DataResult<SourceScanReply>>;
  get_discoveries_page?(
    offset: number,
    limit: number,
    collection?: string,
  ): Promise<DataResult<DataDelta>>;
}
export async function nativePipelineAdapter(): Promise<import("./pipeline").PipelineAdapter | null> {
  await resolveBridge(10000);
  const api=window.pywebview?.api;
  if (!api?.get_pipeline_state) return null;
  const unwrap=<T,>(r: DataResult<T>): T => { if (!r.ok) throw new Error(r.error.message); return r.data; };
  return {
    state: async (offset=0,jobFilter="all") => unwrap(await (jobFilter==="all"?api.get_pipeline_state!(offset):api.get_pipeline_state!(offset,jobFilter))),
    command: async (request) => unwrap(await api.pipeline_command!(request)),
    configure: async (patch) => unwrap(await api.configure_pipeline!(patch)),
    ...(api.preview_ai_batch ? {
      previewInterest: async (profile: InterestProfile) => unwrap(await api.preview_ai_batch!(5, false, profile)) as InterestPreview,
    } : {}),
  };
}
export async function nativeAIAdapter(): Promise<AIAdapter> {
  await resolveBridge(10000);
  const api = window.pywebview?.api;
  if (!api?.get_ai_state) throw new Error("AI bridge недоступен. Перезапустите desktop-приложение.");
  const unwrap = <T,>(r: DataResult<T>): T => {
    if (!r.ok) throw new Error(r.error.message);
    return r.data;
  };
  return {
    state: async () => unwrap(await api.get_ai_state!()),
    configure: async (patch) => unwrap(await api.configure_ai!(patch)),
    startOllama: async () => unwrap(await api.configure_ai!({action:'start_ollama'})),
    stopOllama: async () => unwrap(await api.configure_ai!({action:'stop_ollama'})),
    refreshCatalog: async () => unwrap(await api.configure_ai!({action:'refresh_catalog'})),
    configureModel: async (provider,model,policy) => unwrap(await api.configure_ai!({action:'model_policy',provider,model,policy})),
    discover: async (provider) => unwrap(await api.discover_ai_models!(provider)),
    saveCredential: async (provider, key) => unwrap(await api.configure_ai!({action:'credential',provider,key})),
    checkProvider: async (provider) => unwrap(await api.configure_ai!({action:'check_provider',provider})),
    result: async (id) => unwrap(await api.get_ai_result!(id)),
    preview: async (limit, force) => unwrap(await api.preview_ai_batch!(limit, force ?? false)) as AIPreview,
    start: async (ids, force, depth, interestPreview) => unwrap(await api.start_ai_analysis!({
      ids, force, ...(depth ? {depth} : {}), ...(interestPreview ? {interestPreview} : {}),
    })),
    cancel: async () => unwrap(await api.cancel_ai_analysis!()),
  };
}
declare global {
  interface Window {
    pywebview?: { api?: NativeApi };
  }
}
export interface Bridge {
  getAppInfo(): Promise<AppInfo>;
  getRuntimeStatus(): Promise<RuntimeStatus>;
}
export const mockBridge: Bridge = {
  async getAppInfo() {
    return { name: "TG Radar", version: "0.1.0", mode: "demo" };
  },
  async getRuntimeStatus() {
    return { engine: "Browser mock", integrations: "disconnected" };
  },
};
export async function resolveBridge(timeout = 1800): Promise<Bridge> {
  if (!window.pywebview?.api) {
    await new Promise<void>((resolve) => {
      const finish = () => {
        window.removeEventListener("pywebviewready", finish);
        clearTimeout(timer);
        resolve();
      };
      const timer = setTimeout(finish, timeout);
      window.addEventListener("pywebviewready", finish, { once: true });
    });
  }
  const api = window.pywebview?.api;
  return api
    ? {
        getAppInfo: () => api.get_app_info(),
        getRuntimeStatus: () => api.get_runtime_status(),
      }
    : mockBridge;
}
