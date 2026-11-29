import { createContext, useContext } from "react";
import type { AIAdapter, AIState } from "@/bridge/ai";
export interface AIContextValue {
  api: AIAdapter | null;
  state: AIState | null;
  busy: boolean;
  error: string | null;
  update: (operation: (api: AIAdapter) => Promise<AIState>) => Promise<boolean>;
}
export const AIContext = createContext<AIContextValue>({ api: null, state: null, busy: false, error: null, update: async () => false });
export const useAI = () => useContext(AIContext);
