import { createContext, useContext, type Dispatch } from "react";
import type { AppState } from "@/types/domain";
import type { Action } from "./state";
import type { DataAction, SourcesApi } from "@/bridge/data";
export const Store = createContext<{
  state: AppState;
  dispatch: Dispatch<Action>;
  storage: "browser" | "sqlite";
  saving: boolean;
  error: string | null;
  flushNotes: () => void;
  retry: () => void;
  discard: () => void;
  runScanPhase: (runId: string, phase: number) => Promise<number>;
  cancelScan: (runId: string) => void;
  sourceCommand: (
    action: Extract<DataAction, { type: "source_save" | "source_deactivate" }>,
  ) => Promise<void>;
  sourcesApi?: SourcesApi;
  loadMore?: () => Promise<void>;
  collectionPage?: (collection: string, offset: number) => Promise<number>;
  refreshData?: (id?: string) => Promise<void>;
  reloadData?: () => Promise<void>;
} | null>(null);
export function useStore() {
  const store = useContext(Store);
  if (!store) throw new Error("StoreProvider missing");
  return store;
}
