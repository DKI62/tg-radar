import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  cleanup,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StoreProvider, initialState, useStore } from "@/app/store";
import type { DataAdapter, DataDelta, DataSnapshot } from "@/bridge/data";
import { nativeDataAdapter } from "@/bridge/data";

function snapshot(): DataSnapshot {
  const state = initialState();
  return {
    contractVersion: 1,
    ...state.data,
    items: state.items,
    preferences: state.preferences,
  };
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((a, b) => {
    resolve = a;
    reject = b;
  });
  return { promise, resolve, reject };
}
function Probe() {
  const { state, dispatch, storage, saving, flushNotes } = useStore();
  const item = state.items[0];
  return (
    <>
      <span>{storage}</span>
      <p data-testid="title">{item.title}</p>
      <p data-testid="favorite">{String(item.favorite)}</p>
      <p data-testid="status">{saving ? "saving" : "saved"}</p>
      <textarea
        aria-label="note"
        value={item.notes}
        onChange={(e) =>
          dispatch({ type: "note", id: item.id, notes: e.target.value })
        }
        onBlur={flushNotes}
      />
      <button
        onClick={() =>
          dispatch({
            type: "patch",
            id: item.id,
            patch: { favorite: true, collections: ["general_ai"] },
          })
        }
      >
        Classify
      </button>
      <button onClick={() => dispatch({ type: "undo" })}>Undo</button>
      <button onClick={() => dispatch({ type: "finish", cleanup: true })}>
        Finish
      </button>
      <span data-testid="batch">{state.batch}</span>
    </>
  );
}
afterEach(() => {
  cleanup();
  delete window.pywebview;
  document.documentElement.dataset.dataPending = "false";
});

describe("native persistence orchestration", () => {
  it("flushes a buffered note before deciding whether the window may close", async () => {
    const gate = deferred<DataDelta>();
    const data = snapshot();
    const execute = vi.fn(() => gate.promise);
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <div className="app"><Probe /></div>
      </StoreProvider>,
    );
    await screen.findByLabelText("note");
    fireEvent.change(screen.getByLabelText("note"), { target: { value: "Close-time note" } });
    let decision: Promise<boolean> | undefined;
    await act(async () => { decision = window.__tgPrepareClose?.(); });
    expect(execute).toHaveBeenCalledOnce();
    expect(document.querySelector(".app")).toHaveAttribute("inert");

    await act(async () => gate.reject(new Error("SQLite is busy")));
    expect(await decision).toBe(false);
    expect(screen.getByRole("alert")).toHaveTextContent("SQLite is busy");
    expect(screen.getByLabelText("note")).toHaveValue("Close-time note");
    expect(document.querySelector(".app")).not.toHaveAttribute("inert");

    const note = { ...data.items[0], notes: "Close-time note" };
    execute.mockResolvedValueOnce({ ...data, revision: data.revision + 1, items: [note] });
    fireEvent.click(screen.getByRole("button", { name: "Повторить запись" }));
    await act(async () => { decision = window.__tgPrepareClose?.(); });
    expect(await decision).toBe(true);
    expect(execute).toHaveBeenCalledTimes(2);
  });
  it("shows loading, hydrates authoritative SQLite data and never renders the seed before load", async () => {
    const gate = deferred<DataSnapshot>();
    const data = snapshot();
    data.items[0].title = "Persisted article";
    render(
      <StoreProvider
        adapter={{ snapshot: () => gate.promise, execute: vi.fn() }}
      >
        <Probe />
      </StoreProvider>,
    );
    expect(
      screen.getByText("Открываем локальное хранилище…"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("title")).not.toBeInTheDocument();
    await act(async () => gate.resolve(data));
    expect(screen.getByTestId("title")).toHaveTextContent("Persisted article");
    expect(screen.getByText("sqlite")).toBeInTheDocument();
  });
  it("reports startup failure and retries without browser fallback", async () => {
    const load = vi
      .fn()
      .mockRejectedValueOnce(new Error("database busy"))
      .mockResolvedValue(snapshot());
    render(
      <StoreProvider adapter={{ snapshot: load, execute: vi.fn() }}>
        <Probe />
      </StoreProvider>,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("database busy");
    fireEvent.click(screen.getByText("Повторить загрузку"));
    expect(await screen.findByText("sqlite")).toBeInTheDocument();
    expect(load).toHaveBeenCalledTimes(2);
  });
  it("waits for backend confirmation before showing classification or collections", async () => {
    const data = snapshot();
    const gate = deferred<DataDelta>();
    const execute = vi.fn(() => gate.promise);
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <Probe />
      </StoreProvider>,
    );
    await screen.findByText("sqlite");
    fireEvent.click(screen.getByText("Classify"));
    expect(screen.getByTestId("favorite")).toHaveTextContent("false");
    await waitFor(() => expect(execute).toHaveBeenCalledTimes(1));
    const updated = {
      ...data.items[0],
      favorite: true,
      collections: ["general_ai" as const],
    };
    await act(async () =>
      gate.resolve({ ...data, revision: 1, items: [updated] }),
    );
    expect(screen.getByTestId("favorite")).toHaveTextContent("true");
  });
  it("coalesces notes, flushes on blur and blocks close until acknowledgement", async () => {
    const data = snapshot();
    const gate = deferred<DataDelta>();
    const execute = vi.fn(() => gate.promise);
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <Probe />
      </StoreProvider>,
    );
    await screen.findByText("sqlite");
    fireEvent.change(screen.getByLabelText("note"), {
      target: { value: "latest note" },
    });
    expect(execute).not.toHaveBeenCalled();
    expect(document.documentElement.dataset.dataPending).toBe("true");
    fireEvent.blur(screen.getByLabelText("note"));
    await waitFor(() => expect(execute).toHaveBeenCalledTimes(1));
    expect(execute.mock.calls[0]).toBeDefined();
    await act(async () =>
      gate.resolve({
        ...data,
        revision: 1,
        items: [{ ...data.items[0], notes: "latest note" }],
      }),
    );
    await waitFor(() =>
      expect(document.documentElement.dataset.dataPending).toBe("false"),
    );
    expect(screen.getByLabelText("note")).toHaveValue("latest note");
  });
  it("keeps confirmed state on failure and retries exactly the same request identity", async () => {
    const data = snapshot();
    const execute = vi
      .fn<DataAdapter["execute"]>()
      .mockRejectedValueOnce(new Error("disk unavailable"))
      .mockResolvedValue({
        ...data,
        revision: 1,
        items: [{ ...data.items[0], favorite: true }],
      });
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <Probe />
      </StoreProvider>,
    );
    await screen.findByText("sqlite");
    fireEvent.click(screen.getByText("Classify"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "disk unavailable",
    );
    expect(screen.getByTestId("favorite")).toHaveTextContent("false");
    fireEvent.click(screen.getByText("Повторить запись"));
    await waitFor(() =>
      expect(screen.getByTestId("favorite")).toHaveTextContent("true"),
    );
    expect(execute.mock.calls[0][0]).toEqual(execute.mock.calls[1][0]);
  });
  it("persists undo and digest completion via functional requests", async () => {
    const data = snapshot();
    let revision = 0;
    const execute = vi
      .fn<DataAdapter["execute"]>()
      .mockImplementation(async (request) => {
        revision++;
        return {
          ...data,
          revision,
          batch: request.action.type === "finish" ? 2 : 1,
          items: [],
        };
      });
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <Probe />
      </StoreProvider>,
    );
    await screen.findByText("sqlite");
    fireEvent.click(screen.getByText("Undo"));
    await waitFor(() => expect(execute).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByText("Finish"));
    await waitFor(() =>
      expect(screen.getByTestId("batch")).toHaveTextContent("2"),
    );
    expect(execute.mock.calls.map((x) => x[0].action.type)).toEqual([
      "undo",
      "finish",
    ]);
    expect(execute.mock.calls[1][0].revision).toBe(1);
  });
  it("uses explicit browser demo when no native host is present", () => {
    render(
      <StoreProvider>
        <Probe />
      </StoreProvider>,
    );
    expect(screen.getByText("browser")).toBeInTheDocument();
    expect(
      screen.queryByText("Открываем локальное хранилище…"),
    ).not.toBeInTheDocument();
  });
  it("flushes the last note before approving ordinary native close", async () => {
    const data = snapshot();
    const gate = deferred<DataDelta>();
    const execute = vi.fn(() => gate.promise);
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <Probe />
      </StoreProvider>,
    );
    await screen.findByText("sqlite");
    fireEvent.change(screen.getByLabelText("note"), {
      target: { value: "last edit" },
    });
    let close!: Promise<boolean>;
    act(() => {
      close = window.__tgPrepareClose!();
    });
    expect(
      screen.getByText("Завершаем сохранение перед закрытием…"),
    ).toBeInTheDocument();
    await waitFor(() => expect(execute).toHaveBeenCalledTimes(1));
    await act(async () =>
      gate.resolve({
        ...data,
        revision: 1,
        items: [{ ...data.items[0], notes: "last edit" }],
      }),
    );
    await expect(close).resolves.toBe(true);
  });
  it("rejects native close when a note write fails and keeps the draft", async () => {
    const data = snapshot();
    const execute = vi
      .fn<DataAdapter["execute"]>()
      .mockRejectedValue(new Error("write failed"));
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <Probe />
      </StoreProvider>,
    );
    await screen.findByText("sqlite");
    fireEvent.change(screen.getByLabelText("note"), {
      target: { value: "keep draft" },
    });
    let result = true;
    await act(async () => {
      result = await window.__tgPrepareClose!();
    });
    expect(result).toBe(false);
    expect(screen.getByLabelText("note")).toHaveValue("keep draft");
    expect(document.documentElement.dataset.dataPending).toBe("true");
  });
  it("unwraps the restricted native bridge and propagates structured errors", async () => {
    window.pywebview = {
      api: {
        get_app_info: vi.fn(),
        get_runtime_status: vi.fn(),
        get_data_snapshot: async () => ({ ok: true, data: snapshot() }),
        apply_data_action: async () => ({
          ok: false,
          error: { code: "DATABASE_BUSY", message: "busy" },
        }),
      },
    };
    const adapter = await nativeDataAdapter();
    expect((await adapter.snapshot()).contractVersion).toBe(1);
    await expect(
      adapter.execute({
        contractVersion: 1,
        revision: 0,
        requestId: "test",
        action: { type: "undo" },
      }),
    ).rejects.toThrow("busy");
  });
});
