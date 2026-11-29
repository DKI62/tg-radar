import { collections, makeDemo } from "@/data/demo";
import type { CollectionAction, DataAction } from "@/bridge/data";
import type {
  AppState,
  Discovery,
  Preferences,
  NotificationKind,
} from "@/types/domain";
export const defaultPreferences: Preferences = {
  language: "ru",
  sidebarCollapsed: false,
  sidebarAuto: true,
  fontSize: 17,
  readingWidth: "comfortable",
  reducedMotion: false,
  density: "comfortable",
  split: 55,
  provider: "rules",
  fallback: false,
  rulesOnly: true,
  batchAnalysis: false,
  askCleanup: true,
  preserveMemory: true,
  cloudPermission: false,
};
export const preferenceKey = "tg-radar:ui-prefs:v1";
export function initialState(): AppState {
  const saved: Partial<Preferences> = {};
  try {
    const p = JSON.parse(localStorage.getItem(preferenceKey) || "{}") as Record<
      string,
      unknown
    >;
    for (const k of Object.keys(defaultPreferences) as (keyof Preferences)[]) {
      if (typeof p[k] === typeof defaultPreferences[k])
        Object.assign(saved, { [k]: p[k] });
    }
  } catch {
    /* Storage is optional. */
  }
  const preferences = { ...defaultPreferences, ...saved };
  preferences.fontSize = [15, 17, 19, 21].reduce((a, b) =>
    Math.abs(b - preferences.fontSize) <= Math.abs(a - preferences.fontSize)
      ? b
      : a,
  );
  if (!["narrow", "comfortable", "wide"].includes(preferences.readingWidth))
    preferences.readingWidth = "comfortable";
  preferences.split = Math.min(66, Math.max(40, preferences.split));
  if (!["rules", "openrouter", "ollama"].includes(preferences.provider))
    preferences.provider = "rules";
  if (!["compact", "comfortable"].includes(preferences.density))
    preferences.density = "comfortable";
  return {
    data: {
      collections,
      revision: 0,
      batch: 1,
      processedIds: [],
      digestHistory: [
        {
          id: 1,
          status: "draft",
          created_at: new Date().toISOString(),
          completed_at: null,
          cleaned_at: null,
        },
      ],
      scanHistory: [],
      activity: [],
      sources: [
        ...new Map(
          makeDemo().map((x) => [
            x.sourceId,
            {
              id: x.sourceId,
              type: x.sourceType,
              name: x.sourceId,
              enabled: Number(["GitHub", "RSS"].includes(x.sourceType)),
              interval: "evening",
            },
          ]),
        ).values(),
      ],
    },
    items: makeDemo(),
    processedIds: [],
    batch: 1,
    preferences,
    undo: null,
    notification: null,
    notificationId: 0,
  };
}
export type Action =
  | CollectionAction
  | Extract<DataAction, { type: "source_save" | "source_deactivate" }>
  | {
      type: "source";
      sourceType: Discovery["sourceType"];
      enabled?: boolean;
      interval?: string;
    }
  | { type: "digest_event"; kind: "prepared" | "copied" | "download_requested" }
  | { type: "scan_step"; runId: string; phase: number }
  | { type: "scan_cancel"; runId: string }
  | { type: "scan_start"; runId: string }
  | { type: "patch"; id: string; patch: Partial<Discovery> }
  | { type: "note"; id: string; notes: string }
  | { type: "undo"; notificationId?: number }
  | { type: "prefs"; patch: Partial<Preferences> }
  | { type: "finish"; cleanup: boolean }
  | { type: "reset" }
  | { type: "message"; message: string; kind?: NotificationKind }
  | { type: "dismiss_notification"; id: number };
function notify(state: AppState, message: string, kind: NotificationKind) {
  return {
    notificationId: state.notificationId + 1,
    notification: message
      ? { id: state.notificationId + 1, message, kind }
      : null,
  };
}
export function reducer(state: AppState, action: Action): AppState {
  switch (action.type) {
    case "collection_save": {
      const list = state.data.collections ?? collections;
      const name = action.name.trim();
      if (!name) return state;
      return { ...state, data: { ...state.data, collections: action.collection
        ? list.map(row => row.id === action.collection ? { ...row, name } : row)
        : [...list, { id: crypto.randomUUID(), name }] } };
    }
    case "collection_delete":
      return {
        ...state,
        data: { ...state.data, collections: (state.data.collections ?? collections).filter(row => row.id !== action.collection) },
        items: state.items.map(item => item.collections.includes(action.collection)
          ? { ...item, collections: item.collections.filter(id => id !== action.collection) } : item),
        undo: state.undo?.map(item => ({ ...item, collections: item.collections.filter(id => id !== action.collection) })) ?? null,
      };
    case "collection_member":
      return { ...state, items: state.items.map(item => item.id !== action.id ? item : {
        ...item, collections: action.included
          ? [...new Set([...item.collections, action.collection])]
          : item.collections.filter(id => id !== action.collection),
      }) };
    case "source_deactivate":
      return {
        ...state,
        data: {
          ...state.data,
          sources: state.data.sources.filter((x) => x.id !== action.id),
        },
      };
    case "source_save": {
      const input = action.source;
      const source = {
        id: input.id!,
        name: input.name,
        type: (input.kind === "github"
          ? "GitHub"
          : "RSS") as Discovery["sourceType"],
        kind: input.kind,
        url: input.url,
        enabled: Number(input.enabled),
        interval: "manual",
        settings: {
          category: input.category,
          positive: input.positive,
          negative: input.negative,
          pageSize: input.pageSize,
        },
      };
      return {
        ...state,
        data: {
          ...state.data,
          sources: [
            ...state.data.sources.filter((x) => x.id !== source.id),
            source,
          ],
        },
      };
    }
    case "source":
      return {
        ...state,
        data: {
          ...state.data,
          sources: state.data.sources.map((x) =>
            x.type === action.sourceType && (!x.kind || x.kind === "demo")
              ? {
                  ...x,
                  ...(action.enabled === undefined
                    ? {}
                    : { enabled: Number(action.enabled) }),
                  ...(action.interval ? { interval: action.interval } : {}),
                }
              : x,
          ),
        },
      };
    case "digest_event":
      return {
        ...state,
        data: {
          ...state.data,
          digestHistory: state.data.digestHistory.map((x) =>
            x.id === state.batch
              ? {
                  ...x,
                  status: action.kind === "copied" ? "exported" : "prepared",
                }
              : x,
          ),
        },
      };
    case "scan_start":
      return state.data.scanHistory.some((x) => x.id === action.runId)
        ? state
        : {
            ...state,
            data: {
              ...state.data,
              scanHistory: [
                {
                  id: action.runId,
                  status: "running",
                  processed: 0,
                  new_count: 0,
                  duplicate_count: 0,
                  started_at: new Date().toISOString(),
                },
                ...state.data.scanHistory,
              ],
            },
          };
    case "scan_step":
      return {
        ...state,
        data: {
          ...state.data,
          scanHistory: state.data.scanHistory.map((x) =>
            x.id === action.runId
              ? {
                  ...x,
                  processed: (action.phase + 1) * 2,
                  duplicate_count: (action.phase + 1) * 2,
                  status: action.phase === 5 ? "completed" : "running",
                }
              : x,
          ),
        },
      };
    case "scan_cancel":
      return {
        ...state,
        data: {
          ...state.data,
          scanHistory: state.data.scanHistory.map((x) =>
            x.id === action.runId && x.status === "running"
              ? { ...x, status: "cancelled" }
              : x,
          ),
        },
      };
    case "patch":
      if (action.patch.digestSelected && state.processedIds.includes(action.id))
        return {
          ...state,
          ...notify(
            state,
            "Материал уже включён в завершённую подборку.",
            "info",
          ),
        };
      return {
        ...state,
        undo: state.items,
        items: state.items.map((x) =>
          x.id === action.id ? { ...x, ...action.patch } : x,
        ),
        ...notify(state, "Изменено в этой сессии.", "undo"),
      };
    case "note":
      return {
        ...state,
        items: state.items.map((x) =>
          x.id === action.id ? { ...x, notes: action.notes } : x,
        ),
        undo:
          state.undo?.map((x) =>
            x.id === action.id ? { ...x, notes: action.notes } : x,
          ) ?? null,
      };
    case "undo":
      return state.undo &&
        (action.notificationId === undefined ||
          (state.notification?.id === action.notificationId &&
            state.notification.kind === "undo"))
        ? {
            ...state,
            items: state.undo,
            undo: null,
            ...notify(state, "Последнее изменение отменено.", "success"),
          }
        : state;
    case "prefs":
      return {
        ...state,
        preferences: { ...state.preferences, ...action.patch },
      };
    case "finish": {
      const selected = state.items.filter((x) => x.digestSelected);
      return {
        ...state,
        batch: state.batch + 1,
        data: {
          ...state.data,
          batch: state.batch + 1,
          digestHistory: [
            {
              id: state.batch + 1,
              status: "draft",
              created_at: new Date().toISOString(),
              completed_at: null,
              cleaned_at: null,
            },
            ...state.data.digestHistory.map((x) =>
              x.id === state.batch
                ? {
                    ...x,
                    status: action.cleanup ? "cleaned" : "completed",
                    completed_at: new Date().toISOString(),
                    cleaned_at: action.cleanup
                      ? new Date().toISOString()
                      : null,
                  }
                : x,
            ),
          ],
        },
        processedIds: [
          ...new Set([...state.processedIds, ...selected.map((x) => x.id)]),
        ],
        undo: null,
        items: state.items.map((x) =>
          x.digestSelected
            ? {
                ...x,
                digestSelected: false,
                ...(action.cleanup &&
                !x.favorite &&
                !x.notes.trim() &&
                !x.collections.length
                  ? { reviewStatus: "archived" as const }
                  : {}),
              }
            : x,
        ),
        ...notify(
          state,
          `Подборка завершена · ${selected.length} материалов.`,
          "success",
        ),
      };
    }
    case "reset":
      return {
        ...state,
        items: makeDemo(),
        processedIds: [],
        batch: 1,
        undo: null,
        ...notify(state, "Демо-данные сброшены.", "info"),
      };
    case "message":
      return {
        ...state,
        ...notify(state, action.message, action.kind || "info"),
      };
    case "dismiss_notification":
      return state.notification?.id === action.id
        ? { ...state, notification: null }
        : state;
  }
}
