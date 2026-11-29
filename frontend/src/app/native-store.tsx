import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  nativeDataAdapter,
  BridgeError,
  type DataAction,
  type DataAdapter,
  type DataRequest,
  type DataDelta,
  type DataSnapshot,
  type SourcesApi,
} from "@/bridge/data";
import { initialState, reducer, type Action } from "./state";
import { Store } from "./store-context";
import { translate } from "@/i18n/locale";
import type { AppState } from "@/types/domain";

function hydrate(base: AppState, snapshot: DataSnapshot): AppState {
  return {
    ...base,
    items: snapshot.items,
    preferences: snapshot.preferences,
    processedIds: snapshot.processedIds,
    batch: snapshot.batch,
    data: snapshot,
    undo: null,
  };
}
export function NativeStore({
  children,
  adapter: provided,
}: {
  children: ReactNode;
  adapter?: DataAdapter;
}) {
  const [state, setState] = useState(initialState);
  const confirmed = useRef(state);
  const adapter = useRef<DataAdapter | null>(provided ?? null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [closing, setClosing] = useState(false);
  const mounted = useRef(true);
  const loadVersion = useRef(0);
  const tail = useRef(Promise.resolve());
  const pending = useRef(0);
  const notes = useRef(new Map<string, string>());
  const queuedNotes = useRef(new Map<string, string>());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const failure = useRef<{ request: DataRequest; action: Action } | null>(null);
  const pageOffset = useRef(0);
  const updatePending = useCallback(() => {
    const busy = pending.current > 0 || notes.current.size > 0;
    document.documentElement.dataset.dataPending = String(busy);
    if (mounted.current) setSaving(busy);
  }, []);
  const publish = useCallback((next: AppState) => {
    confirmed.current = next;
    if (mounted.current)
      setState({
        ...next,
        items: next.items.map((x) =>
          notes.current.has(x.id)
            ? { ...x, notes: notes.current.get(x.id)! }
            : x,
        ),
      });
  }, []);
  const load = useCallback(async () => {
    const version = ++loadVersion.current;
    setError(null);
    try {
      adapter.current ??= await nativeDataAdapter();
      const snapshot = await adapter.current.snapshot();
      if (mounted.current && version === loadVersion.current) {
        publish(hydrate(confirmed.current, snapshot));
        pageOffset.current = snapshot.nextOffset ?? snapshot.items.length;
        setReady(true);
      }
    } catch (e) {
      if (mounted.current && version === loadVersion.current)
        setError(e instanceof Error ? e.message : "Хранилище недоступно.");
    }
  }, [publish]);
  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);
  useEffect(() => {
    document.documentElement.dataset.reducedMotion = String(
      state.preferences.reducedMotion,
    );
  }, [state.preferences.reducedMotion]);

  const accept = useCallback(
    (action: Action | null, delta: DataDelta) => {
      if(delta.revision<confirmed.current.data.revision)return;
      let next = action && action.type !== "collection_save"
        ? reducer(confirmed.current, action)
        : confirmed.current;
      // Backend undo returns the affected record, not a historical whole list.
      // Keep publications imported since the previous classification.
      if (action?.type === "undo")
        next = { ...next, items: confirmed.current.items };
      const changes = new Map(delta.items.map((x) => [x.id, x]));
      const existing = new Set(next.items.map((x) => x.id));
      next = {
        ...next,
        items: [
          ...next.items.map((x) => changes.get(x.id) ?? x),
          ...delta.items.filter((x) => !existing.has(x.id)),
        ],
        preferences: delta.preferences ?? next.preferences,
        batch: delta.batch,
        processedIds: delta.processedIds,
        data: { ...next.data, ...delta },
      };
      if (
        action?.type === "note" &&
        notes.current.get(action.id) === action.notes
      )
        notes.current.delete(action.id);
      if (action?.type === "patch")
        next = reducer(next, {
          type: "message",
          message: "Изменение сохранено в SQLite.",
          kind: "undo",
        });
      publish(next);
    },
    [publish],
  );
  const enqueue = useCallback(
    (action: DataAction, uiAction: Action = action): Promise<DataDelta> => {
      pending.current++;
      updatePending();
      const work = tail.current.then(async () => {
        if (failure.current)
          throw new Error("Сначала повторите неподтверждённую запись.");
        const base = confirmed.current;
        const request: DataRequest = {
          contractVersion: 1,
          requestId: crypto.randomUUID(),
          revision: confirmed.current.data.revision,
          action,
        };
        try {
          if (!adapter.current) throw new Error("Хранилище недоступно.");
          let delta: DataDelta;
          try {
            delta = await adapter.current.execute(request);
          } catch (e) {
            if (!(e instanceof BridgeError && e.code === 'REVISION_CONFLICT')) throw e;
            const snapshot = await adapter.current.snapshot();
            accept(null, snapshot);
            const before = action.type === 'patch' ? base.items.find(x => x.id === action.id) : null;
            const latest = action.type === 'patch' ? snapshot.items.find(x => x.id === action.id) : null;
            // Rebase only explicit digest intent, never notes, finish, or another user's decision.
            const safe = action.type === 'patch' && Object.keys(action.patch).length > 0 &&
              Object.keys(action.patch).every(key => key === 'digestDecision' || key === 'digestSelected') &&
              before && latest && !latest.processed && snapshot.batch === base.batch &&
              before.digestDecision === latest.digestDecision;
            if (!safe) throw new BridgeError('INVALID_INPUT', 'Данные обновлены. Проверьте состояние и повторите действие.');
            request.revision = snapshot.revision;
            try { delta = await adapter.current.execute(request); }
            catch (retryError) {
              if (retryError instanceof BridgeError && retryError.code === 'REVISION_CONFLICT')
                throw new BridgeError('INVALID_INPUT', 'Данные обновляются. Повторите действие после завершения очереди.');
              throw retryError;
            }
          }
          accept(uiAction, delta);
          return delta;
        } catch (e) {
          if (!(e instanceof BridgeError && e.code === "INVALID_INPUT"))
            failure.current = { request, action: uiAction };
          throw e;
        }
      });
      tail.current = work.then(
        () => {},
        (e) => {
          if (e instanceof BridgeError && e.code === "INVALID_INPUT") {
            if (!["source_save", "source_deactivate"].includes(uiAction.type))
              publish(
                reducer(confirmed.current, {
                  type: "message",
                  message: e.message,
                  kind: "error",
                }),
              );
            return;
          }
          if (mounted.current)
            setError(
              e instanceof Error ? e.message : "Запись не подтверждена.",
            );
        },
      ).finally(() => {
        pending.current--;
        updatePending();
      });
      return work;
    },
    [accept, updatePending, publish],
  );
  const flushNotes = useCallback(() => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    if (failure.current) return;
    for (const [id, value] of notes.current) {
      if (queuedNotes.current.get(id) === value) continue;
      queuedNotes.current.set(id, value);
      void enqueue({ type: "note", id, notes: value })
        .catch(() => {})
        .finally(() => {
          if (queuedNotes.current.get(id) === value)
            queuedNotes.current.delete(id);
        });
    }
  }, [enqueue]);
  const dispatch = useCallback(
    (action: Action) => {
      if (action.type === "message" || action.type === "dismiss_notification") {
        publish(reducer(confirmed.current, action));
        return;
      }
      if (action.type === "reset") {
        setError(
          "Сброс SQLite-профиля отключён: пользовательские данные сохраняются.",
        );
        return;
      }
      if (
        action.type === "undo" &&
        action.notificationId !== undefined &&
        confirmed.current.notification?.id !== action.notificationId
      )
        return;
      if (action.type === "note") {
        notes.current.set(action.id, action.notes);
        updatePending();
        setState((s) => ({
          ...s,
          items: s.items.map((x) =>
            x.id === action.id ? { ...x, notes: action.notes } : x,
          ),
        }));
        if (timer.current) clearTimeout(timer.current);
        timer.current = setTimeout(flushNotes, 350);
        return;
      }
      if (
        action.type === "patch" &&
        action.patch.digestSelected &&
        confirmed.current.processedIds.includes(action.id)
      ) {
        publish(reducer(confirmed.current, action));
        return;
      }
      flushNotes();
      const dataAction: DataAction =
        action.type === "undo" ? { type: "undo" } : action;
      void enqueue(dataAction, action).catch(() => {});
    },
    [enqueue, flushNotes, publish, updatePending],
  );
  const retry = useCallback(() => {
    if (!ready) {
      void load();
      return;
    }
    const failed = failure.current;
    if (!failed) {
      flushNotes();
      return;
    }
    pending.current++;
    updatePending();
    tail.current = tail.current.then(async () => {
      try {
        const delta = await adapter.current!.execute(failed.request);
        accept(failed.action, delta);
        failure.current = null;
        setError(null);
        flushNotes();
      } catch (e) {
        setError(e instanceof Error ? e.message : "Запись не подтверждена.");
      } finally {
        pending.current--;
        updatePending();
      }
    });
  }, [accept, flushNotes, load, ready, updatePending]);
  const discard = useCallback(() => {
    if (pending.current) return;
    if (timer.current) clearTimeout(timer.current);
    notes.current.clear();
    queuedNotes.current.clear();
    failure.current = null;
    setError(null);
    updatePending();
    void load();
  }, [load, updatePending]);
  useEffect(() => {
    const resume = () => {
      setClosing(false);
      document.querySelector(".app")?.removeAttribute("inert");
    };
    window.__tgCancelClose = resume;
    window.__tgPrepareClose = async () => {
      setClosing(true);
      document.querySelector(".app")?.setAttribute("inert", "");
      (document.activeElement as HTMLElement | null)?.blur();
      flushNotes();
      let current: Promise<void>;
      do {
        current = tail.current;
        await current;
      } while (current !== tail.current);
      const clean =
        !failure.current && notes.current.size === 0 && pending.current === 0;
      if (!clean) resume();
      return clean;
    };
    return () => {
      delete window.__tgPrepareClose;
      delete window.__tgCancelClose;
    };
  }, [flushNotes]);
  const sourcesApi: SourcesApi = {
    start: async (request) => {
      flushNotes();
      await tail.current;
      if (failure.current)
        throw new Error("Сначала подтвердите сохранение изменений.");
      if (!adapter.current?.startScan)
        throw new Error("Сбор источников недоступен в этой версии bridge.");
      return adapter.current.startScan(request);
    },
    poll: async (runId) => {
      if (!adapter.current?.pollScan)
        throw new Error("Bridge прогресса недоступен.");
      const reply = await adapter.current.pollScan(
        runId,
        confirmed.current.data.revision,
      );
      if (reply.delta) accept(null, reply.delta);
      return reply.progress;
    },
    cancel: async (runId) => {
      if (!adapter.current?.cancelScan)
        throw new Error("Bridge отмены недоступен.");
      return adapter.current.cancelScan(runId);
    },
  };
  const t = (message: string) => translate(state.preferences.language ?? "ru", message);
  if (!ready)
    return (
      <main className="data-loading" aria-busy={!error}>
        <h1>TG Radar</h1>
        <p role={error ? "alert" : "status"}>
          {t(error ?? "Открываем локальное хранилище…")}
        </p>
        {error && <button onClick={retry}>{t("Повторить загрузку")}</button>}
      </main>
    );
  return (
    <Store.Provider
      value={{
        state,
        dispatch,
        storage: "sqlite",
        saving,
        error,
        flushNotes,
        retry,
        discard,
        runScanPhase: async (runId, phase) => {
          flushNotes();
          const result = await enqueue({ type: "scan_step", runId, phase });
          return result.processed ?? 0;
        },
        cancelScan: (runId) => {
          void enqueue({ type: "scan_cancel", runId }).catch(() => {});
        },
        sourceCommand: async (action) => {
          flushNotes();
          await enqueue(action);
        },
        sourcesApi,
        reloadData: async()=>{flushNotes();await tail.current;await load();},
        refreshData: async (id) => {
          flushNotes();
          await tail.current;
          if (id && adapter.current?.item) {
            const delta=await adapter.current.item(id);
            if(!delta.items.some(x=>x.id===id))throw new Error('Публикация удалена из приложения.');
            accept(null,delta);
          }
          else if (adapter.current) accept(null, await adapter.current.snapshot());
        },
        collectionPage: async (collection, offset) => {
          if (!adapter.current?.page) return offset;
          flushNotes();
          await tail.current;
          const delta = await adapter.current.page(offset, 100, collection);
          accept(null, delta);
          return delta.nextOffset ?? offset;
        },
        loadMore: async () => {
          if (!adapter.current?.page) return;
          flushNotes();
          await tail.current;
          const delta = await adapter.current.page(pageOffset.current, 100);
          pageOffset.current = delta.nextOffset ?? pageOffset.current;
          accept(null, delta);
        },
      }}
    >
      {children}
      {closing && (
        <div className="data-closing" role="status">
          {t("Завершаем сохранение перед закрытием…")}
        </div>
      )}
      {error && (
        <div className="data-error" role="alert">
          <span>{t(error)} {t("Запись не подтверждена.")}</span>
          <button onClick={retry}>{t("Повторить запись")}</button>
          <button onClick={discard}>{t("Отменить несохранённые изменения")}</button>
        </div>
      )}
    </Store.Provider>
  );
}
