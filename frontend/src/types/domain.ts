export type ReviewStatus =
  "new" | "needs_review" | "reviewed" | "deferred" | "rejected" | "archived";
export type CollectionId = string;
export type Category =
  "AI Agents" | "MCP" | "Developer Tools" | "LLM" | "Python" | "Research";
export type ReviewReason =
  | "Needs official source"
  | "Possible duplicate"
  | "Possible advertisement"
  | "AI uncertain"
  | "Missing documentation"
  | "Technical verification required";
export type ArticleBlock =
  | {
      type: "paragraph" | "heading" | "code" | "quote" | "inline_code";
      text: string;
    }
  | { type: "list"; items: string[] }
  | { type: "link"; text: string; href: string };
export interface Discovery {
  prefilter?:{decision:string;reason:string;score:number};
  digestDecision?:'keep'|'exclude'|'review'|'later'|null;
  relatedSources?:{id:string;name:string;url:string|null}[];
  processed?:boolean;
  aiError?:string;
  telegram?: {channelId:number;channelName:string;username:string|null;messageId:number;messageIds:number[];groupedId:string|null;linkOnly:boolean;aiAllowed:boolean;messages:{id:number;text:string;date:string;editedAt:string|null;mediaType:string|null;forward:unknown}[]};
  content?: { normalized: string; preview: string; ai_excerpt: string; availability: string; source: string; quality: string; truncated: boolean; language: string; references: {id:string;url:string}[] };
  pipeline?: { id?: string; status?: string; group_with?: string | null; route?: string; reason?: string; legacy_unverified?:boolean;stale_input?:boolean;stale_profile?:boolean; provenance?: { demo_fixture?: boolean; source_authenticity:string;verification_status:string;evidence_completeness:string;ai_confidence:string|null;user_override:boolean;legacy_auto_preserved?:boolean;automatically_proposed:boolean;policy_version?:number;utility?:{score:number|null;weights:Record<string,number>;algorithm_version:number;actual_model:string;assessed_at:string}|null;quality?:{summary_allowed:boolean;interpretation_allowed?:boolean;safe_fallback:boolean;reasons:string[];routing_score:number|null;score_support:string;adjusted_scores:Record<string,number|null>}|null;special_priority_signal?:boolean;grounding?: {source_sections:{source_id:string;start:number;end:number;text:string}[];warnings?:string[]};ai_interpretation?:{summary_ru:string;demo_summary_en?:string;interest_id?:string;interest_name?:string;why_it_matters?:string;nova_relevance?:string;practical_use?:string;limitations?:string[];verification_needed?:string[];uncertainty?:string}|null } };
  isDemo?: boolean;
  sourceName?: string;
  discoveredAt?: string;
  sourceUpdatedAt?: string | null;
  author?: string;
  tags?: string[];
  release?: {
    repository: string;
    tag: string;
    prerelease: boolean;
    releaseId?: number;
  };
  relevance?: { score: number; positive: string[]; negative: string[] };
  id: string;
  title: string;
  summary: string;
  sourceId: string;
  sourceType: "GitHub" | "Telegram" | "RSS" | "Website" | "PyPI";
  publishedAt: string;
  category: Category;
  sourceCategory?: Category;
  reviewStatus: ReviewStatus;
  collections: CollectionId[];
  interesting: boolean;
  favorite: boolean;
  digestSelected: boolean;
  priority: "high" | "medium" | "low";
  verified: boolean;
  originalUrl?: string;
  githubUrl?: string;
  docsUrl?: string;
  lastCheckedAt?: string;
  notes: string;
  reviewReason?: ReviewReason;
  article: ArticleBlock[];
  why: string;
}
export type Screen =
  | "overview"
  | "review"
  | "collections"
  | "digest"
  | "sources"
  | "analyzer"
  | "settings";
export type WelcomeStep = "start" | "telegram" | "interests" | "ai" | "finish" | "done";
export type Language = "ru" | "en";
export interface Preferences {
  language?: Language;
  welcomeStep?: WelcomeStep;
  sidebarCollapsed: boolean;
  sidebarAuto: boolean;
  fontSize: number;
  readingWidth: "narrow" | "comfortable" | "wide";
  reducedMotion: boolean;
  density: "compact" | "comfortable";
  split: number;
  provider: "openrouter" | "ollama" | "rules";
  fallback: boolean;
  rulesOnly: boolean;
  batchAnalysis: boolean;
  askCleanup: boolean;
  preserveMemory: boolean;
  cloudPermission: boolean;
}
export interface AppState {
  data: import("@/bridge/data").DataMetadata;
  items: Discovery[];
  processedIds: string[];
  batch: number;
  preferences: Preferences;
  undo: Discovery[] | null;
  notification: Notification | null;
  notificationId: number;
}
export type NotificationKind =
  "success" | "info" | "warning" | "error" | "undo";
export interface Notification {
  id: number;
  message: string;
  kind: NotificationKind;
}
export interface ProviderAdapter {
  readonly id: Preferences["provider"];
  readonly connected: false;
  analyze(
    items: readonly Discovery[],
  ): Promise<{ mode: "demo"; ids: string[] }>;
}
