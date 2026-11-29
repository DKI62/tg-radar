import type { InterestProfile } from "./pipeline";
export type CloudProviderId = "openrouter" | "groq" | "gemini" | "omniroute" | "agentrouter" | "custom";
export type AIProviderId = CloudProviderId | "ollama";
export const providerNames: Record<AIProviderId, string> = {
  openrouter: "OpenRouter", groq: "Groq", gemini: "Google Gemini",
  omniroute: "OmniRoute", agentrouter: "AgentRouter", custom: "Совместимый API", ollama: "Ollama",
};
export type QualityLevel = "A" | "B" | "C";
export const qualityMetrics = {
  classification: "Классификация", relevance: "Релевантность", json: "JSON",
  russian: "Русский язык", explanation: "Объяснение приоритета",
} as const;
export interface ModelPolicy {
  level?: QualityLevel;
  excluded?: boolean;
  pinned?: boolean;
  scores?: Partial<Record<keyof typeof qualityMetrics, number>>;
}
export interface CatalogModel extends AIModel {
  provider: AIProviderId;
  freeAccess: "zero_price" | "paid" | "unverified" | "local" | "account_unverified" | "gateway_unverified";
  price: Record<string, string> | null;
  checkedAt: number;
  fresh: boolean;
  available: boolean;
  reason?: string | null;
  nextRetryAt?: number | null;
  grade: QualityLevel;
  lastDurationMs?:number|null;
  lastProfile?:"full"|"compact"|"legacy"|null;
  policy: ModelPolicy;
}
export interface AIStateCatalog {
  models: CatalogModel[];
  sources: Partial<Record<AIProviderId, {checkedAt: number | null; fresh: boolean; error?: string | null}>>;
  quotas: Partial<Record<CloudProviderId, {remaining: number; resetAt: number | null; observedAt: number} | null>>;
}
export type AIConfigurationAction =
  | {action: "start_ollama" | "stop_ollama" | "refresh_catalog"}
  | {action: "credential"; provider: CloudProviderId; key: string | null}
  | {action: "check_provider"; provider: CloudProviderId}
  | {action: "model_policy"; provider: AIProviderId; model: string; policy: ModelPolicy};
export interface AISettings {
  mode: "ollama" | "openrouter" | "prefer_openrouter" | "auto" | "budget" | "manual";
  enabledCloud?: CloudProviderId[];
  approvedCloud?: CloudProviderId[];
  manualProvider?: CloudProviderId;
  groqModel?: string;
  geminiModel?: string;
  omnirouteModel?: string;
  agentrouterModel?: string;
  customModel?: string;
  customName?: string;
  customEndpoint?: string;
  omnirouteEndpoint?: string;
  customContext?: number;
  customOutput?: number;
  paidOpenRouter?: boolean;
  moneyPerDay?: number;
  moneyTotal?: number;
  moneyPerItem?: number;
  gatewayUpstream?: "none"|"groq"|"agentrouter";
  priorityPreset?:"quality"|"balance"|"economy";
  openrouterFallback?: string;
  localFirst?: boolean;
  allowUnverifiedCost?: boolean;
  openrouterModel: string;
  ollamaModel: string;
  minimumQuality?: QualityLevel;
  dailyBudget: number;
  consent: boolean;
  fallback: boolean;
}
export interface AIModel {
  id: string;
  name: string;
  context?: number;
  parameters?: string[];
  size?: number;
  free?: boolean;
}
export interface AIResult {
  quality?:{summary_allowed:boolean;interpretation_allowed?:boolean;safe_fallback:boolean;reasons:string[];routing_score:number|null;score_support:string;adjusted_scores:Record<string,number|null>;score_limits?:Record<string,string[]>};
  analysis_version?: 5;
  demo_fixture?: boolean;
  demo_summary_en?: string;
  topic?:string;
  interest_id?:string|null;
  interest_profile_id?:string|null;
  interest_name?:string|null;
  reason?:string;
  uncertainties?: (string | {kind: "missing_detail" | "material"; text: string})[];
  scores?:Record<string,number|null>;
  score_reasons?:Record<"relevance"|"practicality"|"novelty"|"substance"|"project_value",string>;
  utility?:{score:number|null;weights:Record<string,number>;algorithm_version:number;actual_model:string;assessed_at:string};
  uncertainty?:string;
  grounding?: {source_sections:{source_id:string;start:number;end:number;text:string}[];claims:{claim_id:string;claim:string;quote:string;normalized_excerpt?:string;quote_match?:"exact"|"formatting"|"missing"|"outside_context"|"wrong_source";quote_present:boolean;claim_supported:boolean|null;semantic_check:string;source_id:string;start:number|null;end:number|null}[];warnings:string[]};
  evidence_completeness?: "sufficient" | "partial" | "insufficient";
  proposed_route?: "digest" | "review" | "watch" | "archive";
  key_facts?: {text:string;quote:string;ref:string}[];
  contradictions?: boolean;
  assumptions?: boolean;
  summary_ru: string;
  relevance_score: number;
  verdict: "worth_testing" | "watch" | "low_relevance" | "insufficient_information";
  why_it_matters: string;
  nova_relevance: string;
  practical_use: string;
  verification_needed: string[];
  limitations: string[];
  suggested_categories: string[];
  confidence: "low" | "medium" | "high";
}
export interface AIOutputDiagnostics {
  profile?: "lean" | "full" | "compact" | "legacy";
  requestedModel?: string;
  actualModel?: string;
  outputBudget?: number;
  contextLimit?: number | null;
  inputTokenEstimate?: number;
  normalizedFields?: string[];
  retryDecision?: "route_policy" | "attempt_limit" | "output_limit" | "larger_budget";
  finishReason?: string | null;
  responseReceived?:boolean;
  schemaIssue?:{path:string;expected:string;received:string;rule:string};
  quoteCoverage?:{matched:number;total:number};
  scoresAdjusted?:boolean;
  json?: "valid" | "invalid" | "not_checked";
  schema?: "valid" | "invalid" | "not_checked";
  prompt_tokens?: number;
  prompt_eval_count?: number;
  completion_tokens?: number;
  eval_count?: number;
  reasoning_tokens?: number;
}
export interface SavedAnalysis {
  stale?: boolean;
  discovery_id: string;
  provider: AIProviderId;
  model: string;
  actual_model: string;
  prompt_version: number;
  schema_version: number;
  fingerprint: string;
  result: AIResult;
  created_at: string;
  updated_at: string;
  duration_ms: number;
  usage: AIOutputDiagnostics;
  fallback: boolean;
}
export interface AnalysisView {
  cached: SavedAnalysis | null;
  latest: SavedAnalysis | null;
  attempt: { status: string; error: string | null;provider?:AIProviderId;created_at?:string;updated_at?:string;duration_ms?:number;code?:string | null;jobId?:string;origin?:string;diagnostics?:AIOutputDiagnostics } | null;
  prefilter: { score: number; keywords: string[]; alreadyAnalyzed: boolean };
}
export interface AIState {
  routeReady?: boolean;
  catalog?: AIStateCatalog;
  routeHistory?: {
    at: number; itemId: string; provider: AIProviderId | null; model: string; reason: string; status: string;
    job_id?: string; origin?: string; mode?: string; stage?: string; code?: string; http_status?: number;
    attempt?: number; duration?: number; retryable?: boolean; diagnostics?: AIOutputDiagnostics;
  }[];
  ollamaOwned?: boolean;
  ollamaServer?: { status: 'not_checked' | 'starting' | 'ready' | 'external' | 'error'; error: string | null };
  settings: AISettings;
  configured: boolean;
  connections: Record<"openrouter" | "ollama", string> & Partial<Record<CloudProviderId, string>>;
  models: Record<"openrouter" | "ollama", AIModel[]> & Partial<Record<CloudProviderId, AIModel[]>>;
  credentials?: Partial<Record<CloudProviderId, "stored" | "environment" | "missing" | "locked">>;
  routing?: { provider: AIProviderId; model: string; reason: string; phase?: string; profile?: "lean"|"full"|"compact"|"legacy" } | null;
  cooldowns?: Partial<Record<CloudProviderId, number>>;
  accounting: { used: number; day: string; cooldownUntil: number; moneyToday?:number; moneyTotal?:number };
  job: {
    kind?: "interest_preview";
    preview?: { summary: string; score: number | null; interestName: string | null; reason: string; safe: boolean } | null;
    id: string;
    status: string;
    currentId: string | null;
    pendingIds?: string[];
    total: number;
    completed: number;
    provider: AIProviderId | null;
    model: string;
    error?: string | null;
    results: { id: string; status: string; error?: string; provider?: AIProviderId; model?: string; fallback?: boolean; code?: string | null }[];
  } | null;
}
export interface AIPreview {
  candidates: { id: string; title: string; score: number; keywords: string[]; alreadyAnalyzed: boolean }[];
  requests: number;
  remote: boolean;
  scope: string;
}
export interface AIAdapter {
  state(): Promise<AIState>;
  configure(patch: Partial<AISettings>): Promise<AIState>;
  startOllama?(): Promise<AIState>;
  stopOllama?(): Promise<AIState>;
  refreshCatalog?(): Promise<AIState>;
  configureModel?(provider: AIProviderId, model: string, policy: ModelPolicy): Promise<AIState>;
  saveCredential?(provider: CloudProviderId, key: string | null): Promise<AIState>;
  checkProvider?(provider: CloudProviderId): Promise<AIState>;
  discover(provider: AIProviderId): Promise<AIState>;
  result(id: string): Promise<AnalysisView>;
  preview(limit: number, force?: boolean): Promise<AIPreview>;
  start(ids: string[], force: boolean, depth?: "detailed", interestPreview?: InterestProfile): Promise<AIState>;
  cancel(): Promise<AIState>;
}
