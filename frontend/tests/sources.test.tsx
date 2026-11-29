import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
beforeAll(() => { window.HTMLElement.prototype.scrollIntoView = vi.fn(); });
import { StoreProvider, initialState, useStore } from "@/app/store";
import { Sources } from "@/features/sources/Sources";
import { RealScanDialog } from "@/features/scanning/RealScanDialog";
import { Reader } from "@/features/reader/Reader";
import { makeBatch, batchMarkdown } from "@/features/digest/export";
import type {
  DataAdapter,
  DataSnapshot,
  SourceRecord,
  SourceScanProgress,
} from "@/bridge/data";
import { BridgeError } from "@/bridge/data";
import { StrictMode } from "react";

const source: SourceRecord = {
  id: "public-fixture",
  name: "Public feed",
  kind: "rss",
  url: "https://example.org/feed",
  type: "RSS",
  enabled: 1,
  interval: "manual",
  settings: { category: "Python", positive: ["Python"], negative: [] },
};
function snapshot(): DataSnapshot {
  const base = initialState();
  return {
    contractVersion: 1,
    ...base.data,
    items: base.items,
    preferences: base.preferences,
    sources: [source],
  };
}
const realItem = () => ({
  ...initialState().items[0],
  id: "real-fixture",
  isDemo: false,
  sourceName: "Public feed",
  sourceId: source.id,
  sourceType: "RSS" as const,
  title: "Python real publication",
  summary: "Brief source excerpt",
  publishedAt: "",
  article: [],
  tags: ["Python"],
  relevance: { score: 1, positive: ["Python"], negative: [] },
});
const progress = (status = "running"): SourceScanProgress => ({
  runId: "run-fixture",
  status,
  phase: status === "running" ? "fetching" : status,
  currentSource: "Public feed",
  checked: status === "running" ? 0 : 1,
  total: 1,
  fetched: 1,
  newCount: status === "running" ? 0 : 1,
  known: 0,
  errors: status === "partial" ? 1 : 0,
  skipped: 0,
  results:
    status === "running"
      ? []
      : [
          {
            sourceId: source.id,
            name: source.name,
            status: "success",
            fetched: 1,
            newCount: 1,
            known: 0,
          },
        ],
});
afterEach(cleanup);

describe("public-source UI", () => {
  it("adds and disables a browser-session source without making a real scan available", async () => {
    render(
      <StoreProvider>
        <Sources />
      </StoreProvider>,
    );
    fireEvent.click(screen.getByText("Добавить источник"));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Название"), {
      target: { value: "Local configured feed" },
    });
    fireEvent.change(within(dialog).getByLabelText("Адрес RSS / Atom"), {
      target: { value: "https://example.org/feed" },
    });
    fireEvent.click(within(dialog).getByText("Сохранить источник"));
    const card = await screen.findByRole("region", {
      name: "Local configured feed",
    });
    expect(within(card).getByText("Тест соединения")).toBeDisabled();
    const toggle = within(card).getByRole("switch");
    expect(toggle).toBeChecked();
    fireEvent.click(toggle);
    await waitFor(() => expect(toggle).not.toBeChecked());
    expect(screen.getByText("Подключение аккаунта доступно в Windows desktop-приложении.")).toBeInTheDocument();
  });
  it("keeps invalid source form open and focuses its error", async () => {
    render(
      <StoreProvider>
        <Sources />
      </StoreProvider>,
    );
    fireEvent.click(screen.getByText("Добавить источник"));
    fireEvent.click(screen.getByText("Сохранить источник"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Укажите название",
    );
    await waitFor(() => expect(screen.getByRole("alert")).toHaveFocus());
    fireEvent.change(screen.getByLabelText("Название"), {
      target: { value: "Feed" },
    });
    fireEvent.change(screen.getByLabelText("Адрес RSS / Atom"), {
      target: { value: "http://example.org/feed" },
    });
    fireEvent.click(screen.getByText("Сохранить источник"));
    expect(await screen.findByRole("alert")).toHaveTextContent("HTTPS");
  });
  it("edits a GitHub repository and removes configuration with explicit history-preservation confirmation", async () => {
    render(
      <StoreProvider>
        <Sources />
      </StoreProvider>,
    );
    fireEvent.click(screen.getByText("Добавить источник"));
    fireEvent.change(screen.getByLabelText("Название"), {
      target: { value: "Repo" },
    });
    fireEvent.click(screen.getByRole("combobox", { name: "Тип источника" }));
    fireEvent.click(
      await screen.findByRole("option", { name: "GitHub Releases" }),
    );
    fireEvent.change(screen.getByLabelText("GitHub repository"), {
      target: { value: "org/repo" },
    });
    fireEvent.click(screen.getByText("Сохранить источник"));
    const card = await screen.findByRole("region", { name: "Repo" });
    fireEvent.click(within(card).getByText("Изменить"));
    fireEvent.change(screen.getByLabelText("Название"), {
      target: { value: "Repo renamed" },
    });
    fireEvent.click(screen.getByText("Сохранить источник"));
    fireEvent.click(await screen.findByText("Деактивировать"));
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "заметки, коллекции и история останутся",
    );
    fireEvent.click(screen.getByText("Подтвердить деактивацию"));
    await waitFor(() =>
      expect(
        screen.queryByRole("region", { name: "Repo renamed" }),
      ).not.toBeInTheDocument(),
    );
  });
  it("shows failed source status, request timing, counts and delegates manual connection test", async () => {
    const scan = vi.fn();
    const data = snapshot();
    data.sources = [
      {
        ...source,
        status: "error",
        error: "Rate limited",
        http_status: 429,
        next_allowed_at: "2026-11-03T00:00:00Z",
        fetched_count: 4,
        new_count: 2,
      },
    ];
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute: vi.fn() }}>
        <Sources onScan={scan} />
      </StoreProvider>,
    );
    expect(await screen.findByText("Rate limited")).toBeInTheDocument();
    expect(screen.getByText("4 / 2 / 0")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Тест соединения"));
    expect(scan).toHaveBeenCalledWith({
      sourceIds: [source.id],
      testOnly: true,
    });
  });
  it("does not latch a definitely rejected validation action and can resubmit", async () => {
    const data = snapshot();
    const execute = vi
      .fn<DataAdapter["execute"]>()
      .mockRejectedValueOnce(new BridgeError("INVALID_INPUT", "Already exists"))
      .mockResolvedValue({ ...data, revision: 1, items: [] });
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute }}>
        <Sources />
      </StoreProvider>,
    );
    fireEvent.click(await screen.findByText("Добавить источник"));
    fireEvent.change(screen.getByLabelText("Название"), {
      target: { value: "Other feed" },
    });
    fireEvent.change(screen.getByLabelText("Адрес RSS / Atom"), {
      target: { value: "https://example.org/other" },
    });
    fireEvent.click(screen.getByText("Сохранить источник"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Already exists",
    );
    fireEvent.click(screen.getByText("Сохранить источник"));
    await waitFor(() => expect(execute).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });
});

function Imported() {
  const { state } = useStore();
  return (
    <div data-testid="imported">
      {state.items
        .filter((x) => x.isDemo === false)
        .map((x) => (
          <span key={x.id}>{x.title}</span>
        ))}
    </div>
  );
}
function UndoImportProbe() {
  const { state, dispatch, sourcesApi } = useStore();
  return (
    <>
      <button
        onClick={() =>
          dispatch({ type: "patch", id: "demo-001", patch: { favorite: true } })
        }
      >
        Classify old
      </button>
      <button
        onClick={() => {
          void sourcesApi!.poll("run-fixture");
        }}
      >
        Merge import
      </button>
      <button onClick={() => dispatch({ type: "undo" })}>Undo old</button>
      <div data-testid="identities">
        {state.items.map((x) => x.id).join(",")}
      </div>
      <span data-testid="old-favorite">
        {String(state.items.find((x) => x.id === "demo-001")?.favorite)}
      </span>
    </>
  );
}
describe("real scan orchestration", () => {
  it("undo of a previous classification retains publications imported afterwards", async () => {
    const data = snapshot();
    let revision = 0;
    const execute: DataAdapter["execute"] = async (request) => ({
      ...data,
      revision: ++revision,
      items: [{ ...data.items[0], favorite: request.action.type === "patch" }],
    });
    render(
      <StoreProvider
        adapter={{
          snapshot: async () => data,
          execute,
          pollScan: async () => ({
            progress: progress("completed"),
            delta: { ...data, revision: ++revision, items: [realItem()] },
          }),
        }}
      >
        <UndoImportProbe />
      </StoreProvider>,
    );
    fireEvent.click(await screen.findByText("Classify old"));
    await waitFor(() =>
      expect(screen.getByTestId("old-favorite")).toHaveTextContent("true"),
    );
    fireEvent.click(screen.getByText("Merge import"));
    await waitFor(() =>
      expect(screen.getByTestId("identities")).toHaveTextContent(
        "real-fixture",
      ),
    );
    fireEvent.click(screen.getByText("Undo old"));
    await waitFor(() =>
      expect(screen.getByTestId("old-favorite")).toHaveTextContent("false"),
    );
    expect(screen.getByTestId("identities")).toHaveTextContent("real-fixture");
  });
  it("starts once in StrictMode, merges new identities and reaches completion from actual bridge progress", async () => {
    const data = snapshot();
    const start = vi.fn(async () => progress());
    const poll = vi.fn(async () => ({
      progress: progress("completed"),
      delta: { ...data, revision: 2, items: [realItem()] },
    }));
    render(
      <StrictMode>
        <StoreProvider
          adapter={{
            snapshot: async () => data,
            execute: vi.fn(),
            startScan: start,
            pollScan: poll,
          }}
        >
          <RealScanDialog
            request={{ runId: "run-fixture" }}
            onClose={vi.fn()}
            onResults={vi.fn()}
          />
          <Imported />
        </StoreProvider>
      </StrictMode>,
    );
    expect(await screen.findByText("К находкам")).toBeInTheDocument();
    expect(start).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("imported")).toHaveTextContent(
      "Python real publication",
    );
    expect(screen.getByTestId("real-optical-scanner")).toHaveAttribute(
      "data-status",
      "completed",
    );
    expect(document.querySelector(".optical-beam")).toBeNull();
  });
  it("shows partial failure and individual errors while retaining success", async () => {
    const data = snapshot();
    const partial = progress("partial");
    partial.results.push({
      sourceId: "bad",
      name: "Unavailable feed",
      status: "error",
      fetched: 0,
      newCount: 0,
      known: 0,
      error: "HTTP 404",
    });
    render(
      <StoreProvider
        adapter={{
          snapshot: async () => data,
          execute: vi.fn(),
          startScan: async () => progress(),
          pollScan: async () => ({ progress: partial }),
        }}
      >
        <RealScanDialog
          request={{ runId: "run-fixture" }}
          onClose={vi.fn()}
          onResults={vi.fn()}
        />
      </StoreProvider>,
    );
    expect(await screen.findByText("HTTP 404")).toBeInTheDocument();
    expect(screen.getByTestId("real-optical-scanner")).toHaveAttribute(
      "data-status",
      "partial",
    );
    expect(screen.getByText("К находкам")).toBeEnabled();
  });
  it("cancel keeps modal open until worker acknowledges terminal cancellation", async () => {
    let stopped = false;
    const close = vi.fn();
    const data = snapshot();
    const cancel = vi.fn(async () => {
      stopped = true;
      return { ...progress(), phase: "cancelling" };
    });
    render(
      <StoreProvider
        adapter={{
          snapshot: async () => data,
          execute: vi.fn(),
          startScan: async () => progress(),
          pollScan: async () => ({
            progress: stopped ? progress("cancelled") : progress(),
          }),
          cancelScan: cancel,
        }}
      >
        <RealScanDialog
          request={{ runId: "run-fixture" }}
          onClose={close}
          onResults={vi.fn()}
        />
      </StoreProvider>,
    );
    fireEvent.click(await screen.findByText("Отменить проверку"));
    await waitFor(() => expect(cancel).toHaveBeenCalledTimes(1));
    expect(close).not.toHaveBeenCalled();
    expect(
      await screen.findByText("Закрыть", { exact: true }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("real-optical-scanner")).toHaveAttribute(
      "data-status",
      "cancelled",
    );
  });
  it("reports polling failure without declaring completion or hiding worker", async () => {
    const data = snapshot();
    render(
      <StoreProvider
        adapter={{
          snapshot: async () => data,
          execute: vi.fn(),
          startScan: async () => progress(),
          pollScan: async () => {
            throw new Error("Bridge unavailable");
          },
        }}
      >
        <RealScanDialog
          request={{ runId: "run-fixture" }}
          onClose={vi.fn()}
          onResults={vi.fn()}
        />
      </StoreProvider>,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Bridge unavailable",
    );
    expect(screen.queryByText("К находкам")).not.toBeInTheDocument();
    expect(
      screen.getByText("Повторить получение состояния"),
    ).toBeInTheDocument();
  });
  it("real Reader uses source excerpt and honest full-text empty state; export separates demo and public data", async () => {
    const item = realItem();
    const data = snapshot();
    data.items = [item];
    render(
      <StoreProvider adapter={{ snapshot: async () => data, execute: vi.fn() }}>
        <Reader item={item} focus={false} setFocus={vi.fn()} onBack={vi.fn()} />
      </StoreProvider>,
    );
    expect(
      await screen.findByText("Кратко из источника"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Метаданные публикации")).not.toBeInTheDocument();
    expect(screen.queryByText("Оценка AI")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Читать" }));
    expect(screen.getByText("Полный текст не загружен")).toBeInTheDocument();
    expect(screen.queryByText("Синтетическая статья")).not.toBeInTheDocument();
    const batch = makeBatch([item], 1);
    expect(batch.mode).toBe("public_sources");
    expect(batch.items[0]).toMatchObject({
      is_demo: false,
      source_name: "Public feed",
      published_at: null,
    });
    expect(batchMarkdown(batch)).not.toContain("Материалы синтетические");
    expect(makeBatch([item, ...initialState().items], 1).mode).toBe("public_sources");
  });
});
