import type { AIState } from "./ai";
export interface InterestProfile {
  id?: string;
  version?: number;
  name: string;
  enabled: boolean;
  priority: "high" | "medium" | "low";
  description: string;
  concepts?: string[];
  exclusions?: string[];
  positiveExamples?: string[];
  negativeExamples?: string[];
}
export interface InterestPreviewItem {
  id: string;
  title: string;
  score: number;
  aiAllowed: boolean;
  interestName?: string | null;
}
export interface InterestPreview {
  sampled: number;
  stronger: InterestPreviewItem[];
  weaker: InterestPreviewItem[];
}
export type InterestFeedback = { profileId: string; itemId: string; value: "useful" | "uninteresting" };
export interface PipelineSettings {
  showDemo: boolean;
  cloudEnabled: boolean;
  autoResume?: boolean;
  batchSize?:number;
  requestDelay?:number;
  newOnly?:boolean;
  profilesCloudConsent: boolean;
  cloudMaxPerRun: number;
  excludeKeywords: string[];
  interestProfiles: InterestProfile[];
}
import type {Discovery} from '@/types/domain';
export interface QueueJob {
  publication?:Discovery;
  origin?:string;
  source_name?:string;
  analysis_checks?:import("./ai").AIOutputDiagnostics|null;
  id: string; discovery_id: string; title: string; priority: number; fingerprint: string;
  provider: string; model: string; actual_model?: string | null; status: string; attempts: number; created_at: string;
  started_at: string | null; completed_at: string | null; error_code: string | null; error: string | null;
  result_ref: number | null; group_with: string | null; route: string; reason: string;
}
export interface PipelineState {
  aiRoute?: AIState["routing"];
  routeAttempts?: AIState["routeHistory"];
  nextRetryAt?: number | null;
  jobFilter?:string;
  filteredTotal?:number;
  newQueued?:number;
  retryBusy?: boolean;
  pausedByUser?: boolean | null;
  resumeCount?:number;
  blockingJob?: { code: string; message: string } | null;
  waitingCount?: number;
  successfulCount?: number;
  batch?:{processed:number;total:number;limit:number|null};
  recentResults?:QueueJob[];
  history?:{items:QueueJob[];total:number;offset:number;pages:number};
  cachedRoutingAvailable?:number;
  settings: PipelineSettings; paused: boolean; running: boolean; current: QueueJob | null; jobs: QueueJob[];
  counts: Record<string, number>; routes: Record<string, number>; total: number; offset: number; revision: number;
  run: { id?: string; status?: string; phase?: string; error?: string | null };
  demo: { total: number; notes: number; collections: number; digests: number; removed?:number };
  simonReplacementAvailable: boolean;
  collection?: { phase?:string;currentSource?:string;checked?:number;total?:number;newCount:number;known:number;fetched:number;status:string;filtered?:number;queueAdded?:number;errors?:number;warnings?:string[] } | null;
}
export type PipelineAction = "collect" | "enqueue" | "analyze" | "analyze_new" | "finish_current" | "pause" | "resume" | "stop" | "retry_failed" | "priority" | "skip" | "remove" | "retry" | "hide_demo" | "cleanup_demo" | "reapply_routes" | "replace_simon" | "use_primary_model" | "hide_history";
export interface PipelineCommand { requestId: string; action: PipelineAction; jobId?: string;limit?:number;telegramDays?:number }
export type PipelinePatch = Partial<PipelineSettings> | { interestFeedback: InterestFeedback };
export interface PipelineAdapter {
  previewInterest?(profile: InterestProfile): Promise<InterestPreview>;
  state(offset?: number, jobFilter?:string): Promise<PipelineState>;
  command(request: PipelineCommand): Promise<PipelineState>;
  configure(patch: PipelinePatch): Promise<PipelineState>;
}
