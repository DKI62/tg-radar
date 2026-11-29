import type { Discovery, Preferences } from "@/types/domain";
import { resolveBridge } from "./adapter";

export interface SourceRecord {
  id: string;
  type: Discovery["sourceType"];
  name: string;
  enabled: number;
  interval: string;
  kind?: "demo" | "rss" | "github" | "telegram";
  url?: string;
  settings?: SourceSettings;
  last_attempt_at?: string | null;
  last_success_at?: string | null;
  status?: string;
  error?: string | null;
  fetched_count?: number;
  new_count?: number;
  known_count?: number;
  http_status?: number | null;
  next_allowed_at?: string | null;
}
export interface SourceSettings {
  channelId?:number;
  username?:string|null;
  aiAllowed?:boolean;
  backfillDays?:number;
  category: Discovery["category"];
  positive: string[];
  negative: string[];
  repository?: string;
  pageSize?: number;
}
export interface SourceInput extends SourceSettings {
  id?: string;
  name: string;
  kind: "rss" | "github";
  url: string;
  enabled: boolean;
}
export interface SourceScanRequest {
  runId: string;
  sourceIds?: string[];
  testOnly?: boolean;
}
export interface SourceScanProgress {
  runId: string;
  status: string;
  phase: string;
  currentSource: string | null;
  checked: number;
  total: number;
  fetched: number;
  newCount: number;
  known: number;
  errors: number;
  skipped: number;
  message?: string;
  error?: string;
  results: {
    sourceId: string;
    name: string;
    status: string;
    fetched: number;
    newCount: number;
    known: number;
    error?: string;
    warning?: string;
  }[];
}
export interface SourceScanReply {
  progress: SourceScanProgress;
  delta?: DataDelta;
}
export interface SourcesApi {
  start(request: SourceScanRequest): Promise<SourceScanProgress>;
  poll(runId: string): Promise<SourceScanProgress>;
  cancel(runId: string): Promise<SourceScanProgress>;
}
export interface DigestRecord {
  id: number;
  status: string;
  created_at: string;
  title?: string | null;
  completed_at: string | null;
  cleaned_at: string | null;
}
export interface ScanRecord {
  kind?: string;
  id: string;
  status: string;
  processed: number;
  new_count: number;
  duplicate_count: number;
  started_at: string;
}
export interface ActivityRecord {
  id: number;
  kind: string;
  discovery_id: string | null;
  created_at: string;
}
export interface CollectionRecord {
  id: string;
  name: string;
  realCount?: number;
  demoCount?: number;
}
export interface DataMetadata {
  offlineDemo?: boolean;
  collections?: CollectionRecord[];
  demoMode?:boolean;
  workflowCounts?:{digest:number;review:number;watch:number;candidates:number;active:number;archive:number};
  totalItems?: number;
  nextOffset?: number;
  revision: number;
  batch: number;
  processedIds: string[];
  sources: SourceRecord[];
  digestHistory: DigestRecord[];
  scanHistory: ScanRecord[];
  activity: ActivityRecord[];
}
export interface DataSnapshot extends DataMetadata {
  contractVersion: 1;
  items: Discovery[];
  preferences: Preferences;
}
export interface DataDelta extends DataMetadata {
  contractVersion: 1;
  items: Discovery[];
  preferences?: Preferences;
  processed?: number;
}
export type CollectionAction =
  | { type: "collection_save"; collection?: string; name: string }
  | { type: "collection_delete"; collection: string }
  | { type: "collection_member"; id: string; collection: string; included: boolean };
export type DataAction =
  | CollectionAction
  | { type: "source_save"; source: SourceInput }
  | { type: "source_deactivate"; id: string }
  | { type: "patch"; id: string; patch: Partial<Discovery> }
  | { type: "note"; id: string; notes: string }
  | { type: "prefs"; patch: Partial<Preferences> }
  | { type: "undo" }
  | { type: "finish"; cleanup: boolean }
  | { type: "digest_event"; kind: "prepared" | "copied" | "download_requested" }
  | {
      type: "source";
      sourceType: Discovery["sourceType"];
      enabled?: boolean;
      interval?: string;
    }
  | { type: "scan_step"; runId: string; phase: number }
  | { type: "scan_start"; runId: string }
  | { type: "scan_cancel"; runId: string };
export interface DataRequest {
  contractVersion: 1;
  requestId: string;
  revision: number;
  action: DataAction;
}
export type DataResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: { code: string; message: string } };
export interface DataAdapter {
  item?(id: string): Promise<DataDelta>;
  snapshot(): Promise<DataSnapshot>;
  execute(request: DataRequest): Promise<DataDelta>;
  startScan?(request: SourceScanRequest): Promise<SourceScanProgress>;
  pollScan?(runId: string, revision: number): Promise<SourceScanReply>;
  cancelScan?(runId: string): Promise<SourceScanProgress>;
  page?(offset: number, limit: number, collection?: string): Promise<DataDelta>;
}
declare global {
  interface Window {
    __tgPrepareClose?: () => Promise<boolean>;
    __tgCancelClose?: () => void;
  }
}
export function isNativeHost() {
  return navigator.userAgent.includes("TG-Radar-Native/");
}
export class BridgeError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message);
  }
}
function unwrap<T>(result: DataResult<T>): T {
  if (!result.ok)
    throw new BridgeError(result.error.code, result.error.message);
  return result.data;
}
export async function nativeDataAdapter(): Promise<DataAdapter> {
  await resolveBridge(10000);
  const api = window.pywebview?.api;
  if (!api?.get_data_snapshot || !api.apply_data_action)
    throw new Error(
      "Хранилище SQLite недоступно. Перезапустите desktop-приложение.",
    );
  return {
    item: async (id) => unwrap(await api.get_discovery!(id)),
    snapshot: async () => unwrap(await api.get_data_snapshot!()),
    execute: async (request) => unwrap(await api.apply_data_action!(request)),
    startScan: async (request) =>
      unwrap(await api.start_source_scan!(request)).progress,
    pollScan: async (runId, revision) =>
      unwrap(await api.get_source_scan!({ runId, revision })),
    cancelScan: async (runId) =>
      unwrap(await api.cancel_source_scan!(runId)).progress,
    page: async (offset, limit, collection) =>
      unwrap(await (collection === undefined ? api.get_discoveries_page!(offset, limit) : api.get_discoveries_page!(offset, limit, collection))),
  };
}
