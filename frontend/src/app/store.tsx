import { useEffect, useCallback, useState, type ReactNode } from "react";
import { isNativeHost, type DataAdapter } from "@/bridge/data";
import { NativeStore } from "./native-store";
import { BrowserSessionAdapter } from "@/bridge/browser-data";
import { preferenceKey, type Action } from "./state";
import { Store } from "./store-context";
export { useStore } from "./store-context";
export {
  initialState,
  reducer,
  preferenceKey,
  defaultPreferences,
  type Action,
} from "./state";
export function StoreProvider({
  children,
  adapter,
}: {
  children: ReactNode;
  adapter?: DataAdapter;
}) {
  return adapter || isNativeHost() ? (
    <NativeStore adapter={adapter}>{children}</NativeStore>
  ) : (
    <BrowserStore>{children}</BrowserStore>
  );
}
function BrowserStore({ children }: { children: ReactNode }) {
  const [adapter] = useState(() => new BrowserSessionAdapter());
  const [state, setState] = useState(adapter.state);
  const dispatch = useCallback(
    (action: Action) => {
      setState(adapter.apply(action));
    },
    [adapter],
  );
  useEffect(() => {
    document.documentElement.dataset.reducedMotion = String(
      state.preferences.reducedMotion,
    );
    try {
      localStorage.setItem(preferenceKey, JSON.stringify(state.preferences));
    } catch {
      /* Restricted storage does not break the app. */
    }
  }, [state.preferences]);
  return (
    <Store.Provider
      value={{
        state,
        dispatch,
        storage: "browser",
        saving: false,
        error: null,
        flushNotes: () => {},
        retry: () => {},
        discard: () => {},
        runScanPhase: async (runId, phase) => {
          dispatch({ type: "scan_step", runId, phase });
          return 2;
        },
        cancelScan: (runId) => dispatch({ type: "scan_cancel", runId }),
        sourceCommand: async (action) => {
          dispatch(action);
        },
      }}
    >
      {children}
    </Store.Provider>
  );
}
