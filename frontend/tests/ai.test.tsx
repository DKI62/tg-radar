import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { StoreProvider } from "@/app/store";
import { AIProvider } from "@/features/ai/AIProvider";
import { AISettingsPanel } from "@/features/ai/AISettings";
import { Analysis } from "@/features/ai/Analysis";
import type { AIAdapter, AIState, AISettings, AIProviderId, AnalysisView, SavedAnalysis } from "@/bridge/ai";
beforeAll(() => { window.HTMLElement.prototype.scrollIntoView = vi.fn(); });

function fixture() {
  let state: AIState = {
    settings: { mode: "ollama", ollamaModel: "fixture:4b", openrouterModel: "fixture/free:free", consent: false, fallback: false, dailyBudget: 30 },
    configured: false, models: { openrouter: [], ollama: [] }, connections: { openrouter: "not_checked", ollama: "not_checked" },
    accounting: { used: 0, day: "2026-11-02", cooldownUntil: 0 }, job: null,
  };
  const saved: SavedAnalysis = {
    discovery_id: "demo-001", provider: "ollama", model: "fixture:4b", actual_model: "fixture:4b", prompt_version: 1, schema_version: 1,
    fingerprint: "fixture", created_at: "2026-11-02T12:00:00Z", updated_at: "2026-11-02T12:00:00Z", duration_ms: 1500, usage: {}, fallback: false,
    result: { summary_ru: "Полезный результат на русском", relevance_score: 77, verdict: "worth_testing", why_it_matters: "Объяснение ценности", nova_relevance: "Гипотеза интеграции", practical_use: "Проверить пример", verification_needed: ["Лицензия"], limitations: ["Не тестировалось"], suggested_categories: ["Python"], confidence: "medium" },
  };
  let view: AnalysisView = { cached: null, latest: null, attempt: null, prefilter: { score: 65, keywords: ["python"], alreadyAnalyzed: false } };
  const api: AIAdapter = {
    state: vi.fn(async () => structuredClone(state)),
    configure: vi.fn(async (patch: Partial<AISettings>) => { state = { ...state, settings: { ...state.settings, ...patch } }; return structuredClone(state); }),
    discover: vi.fn(async (provider: AIProviderId) => {
      state.models[provider] = [{ id: provider === "ollama" ? "fixture:4b" : "fixture/free:free", name: "Discovered fixture", context: 8192, size: 2e9, parameters: ["max_tokens"] }];
      state.connections[provider] = "available"; return structuredClone(state);
    }),
    result: vi.fn(async () => structuredClone(view)),
    preview: vi.fn(async () => ({ candidates: [{ id: "demo-001", title: "Preview Python publication", score: 65, keywords: ["python"], alreadyAnalyzed: false }], requests: 1, remote: false, scope: "Локальные правила" })),
    start: vi.fn(async (ids: string[], force: boolean) => {
      state.job = { id: "job", status: "completed", currentId: null, total: ids.length, completed: ids.length, provider: "ollama", model: "fixture:4b", results: ids.map((id) => ({ id, status: "success" })) };
      view = { ...view, cached: { ...saved, result: { ...saved.result, summary_ru: force ? "Повторный результат" : saved.result.summary_ru } }, latest: saved }; return structuredClone(state);
    }),
    cancel: vi.fn(async () => { if (state.job) state.job.status = "cancelled"; return structuredClone(state); }),
  };
  return { api, saved, setView: (v: AnalysisView) => { view = v; }, setState: (s: Partial<AIState>) => { state = { ...state, ...s }; } };
}
function mount(api: AIAdapter, node = <AISettingsPanel />) {
  return render(<StoreProvider><AIProvider adapter={api}>{node}</AIProvider></StoreProvider>);
}
afterEach(cleanup);
describe("AI workflow", () => {
  it("loads settings without automatically discovering or analyzing", async () => {
    const f = fixture(); mount(f.api);
    expect(await screen.findByRole("tab", { name: "Обзор" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "Провайдеры" }));
    expect(screen.getByRole("heading", { name: "Подключения" })).toBeVisible();
    expect(screen.queryByLabelText("API-ключ OpenRouter")).not.toBeInTheDocument();
    expect(screen.getAllByText("Не настроен")).toHaveLength(4);
    expect(screen.queryByRole("heading", { name: "AgentRouter" })).not.toBeInTheDocument();
    expect(f.api.discover).not.toHaveBeenCalled(); expect(f.api.start).not.toHaveBeenCalled();
  });
  it("keeps the AgentRouter settings visible for an existing connection", async () => {
    const f = fixture();
    const settings = (await f.api.state()).settings;
    f.setState({settings: {...settings, agentrouterModel: "fixture/legacy-route"}});
    mount(f.api);
    fireEvent.click(await screen.findByRole("tab", { name: "Провайдеры" }));
    expect(screen.getByRole("heading", {name: "AgentRouter"})).toBeVisible();
  });
  it("clears credential input and delegates save, verify and remove to the bridge", async () => {
    const f = fixture();
    const state = await f.api.state();
    const credentials = { openrouter: "missing", groq: "stored", gemini: "missing", omniroute: "missing" } as const;
    f.api.saveCredential = vi.fn(async () => ({ ...state, credentials }));
    f.api.checkProvider = vi.fn(async () => ({ ...state, credentials,
      connections: { ...state.connections, groq: "available" } }));
    mount(f.api);
    fireEvent.click(await screen.findByRole("tab", { name: "Провайдеры" }));
    fireEvent.click(within(screen.getByRole("heading", { name: "Groq" }).closest(".ai-cloud-provider") as HTMLElement)
      .getByRole("button", { name: "Настроить" }));
    const secret = await screen.findByLabelText("API-ключ Groq");
    expect(secret).toHaveAttribute("type", "password");
    fireEvent.change(secret, { target: { value: "synthetic-credential" } });
    fireEvent.submit(secret.closest("form")!);
    await waitFor(() => expect(f.api.saveCredential).toHaveBeenCalledWith("groq", "synthetic-credential"));
    expect(secret).toHaveValue("");
    fireEvent.click(await screen.findByRole("button", { name: "Проверить Groq и модели" }));
    expect(await screen.findByText("Подключён")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Удалить ключ" }));
    await waitFor(() => expect(f.api.saveCredential).toHaveBeenCalledWith("groq", null));
  });
  it("discovers installed models and exposes connection state", async () => {
    const f = fixture(); mount(f.api);
    fireEvent.click(await screen.findByRole("tab", { name: "Провайдеры" }));
    fireEvent.click(screen.getByRole("button", { name: "Настроить Ollama" }));
    fireEvent.click(await screen.findByText("Проверить Ollama и модели"));
    expect(await screen.findByText(/127.0.0.1:11434 · Доступен/)).toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: "Обзор" }));
    fireEvent.click(screen.getByRole("combobox", { name: "Локальная модель" }));
    expect(await screen.findByRole("option", { name: /Discovered fixture/ })).toBeVisible();
    expect(f.api.discover).toHaveBeenCalledWith("ollama");
  });
  it("changes provider using acknowledged settings", async () => {
    const f = fixture(); mount(f.api);
    fireEvent.click(await screen.findByRole("combobox", { name: "Режим анализа" }));
    fireEvent.click(await screen.findByRole("option", { name: /Ручной облачный/ }));
    await waitFor(() => expect(f.api.configure).toHaveBeenCalledWith({ mode: "manual" }));
  });
  it("requires explicit confirmation before saving cloud consent", async () => {
    const f = fixture(); mount(f.api);
    fireEvent.click(await screen.findByRole("tab", { name: "Провайдеры" }));
    fireEvent.click(screen.getByText("Разрешения и лимиты"));
    fireEvent.click(await screen.findByText("Разрешить передачу публичных фрагментов"));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/Лимиты запросов и разрешения расходов задаются отдельно/)).toBeVisible();
    expect(f.api.configure).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByText("Подтверждаю передачу"));
    await waitFor(() => expect(f.api.configure).toHaveBeenCalledWith({ consent: true }));
  });
  it("shows provider error without fabricating models", async () => {
    const f = fixture(); vi.mocked(f.api.discover).mockRejectedValue(new Error("Ollama недоступна")); mount(f.api);
    fireEvent.click(await screen.findByRole("tab", { name: "Провайдеры" }));
    fireEvent.click(screen.getByRole("button", { name: "Настроить Ollama" }));
    fireEvent.click(await screen.findByText("Проверить Ollama и модели"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ollama недоступна");
  });
  it("navigates tabs by keyboard and filters the grouped catalog", async () => {
    const f = fixture();
    f.setState({ catalog: { sources: {}, quotas: {}, models: [
      { id: "test-a:free", name: "Synthetic Alpha", provider: "openrouter", freeAccess: "zero_price",
        price: { prompt: "0", completion: "0" }, fresh: true, available: true, checkedAt: 123, grade: "A", policy: {} },
      { id: "test-c", name: "Synthetic Gamma", provider: "omniroute", freeAccess: "gateway_unverified",
        price: null, fresh: false, available: false, reason: "Каталог устарел", checkedAt: 123, grade: "C", policy: {} },
    ] } });
    mount(f.api);
    const home = await screen.findByRole("tab", { name: "Обзор" });
    fireEvent.keyDown(home, { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: "Провайдеры" })).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(screen.getByRole("tab", { name: "Провайдеры" }), { key: "ArrowRight" });
    fireEvent.click(screen.getByText("Каталог и приоритеты моделей",{selector:"summary"}));
    expect(screen.getByText("Synthetic Gamma")).toBeVisible();
    fireEvent.click(screen.getByRole("combobox", { name: "Доступ моделей" }));
    fireEvent.click(await screen.findByRole("option", {name:"Нулевая цена или локальная"}));
    expect(screen.queryByText("Synthetic Gamma")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Поиск моделей"), { target: { value: "missing" } });
    expect(screen.getByText(/Подходящих моделей нет/)).toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: "Провайдеры" }));
    expect(screen.queryByLabelText("API-ключ Groq")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Настроить Ollama" }));
    expect(screen.queryByLabelText("Локальная модель")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Обзор" }));
    expect(screen.getByLabelText("Локальная модель")).toBeVisible();
  });
  it("analyzes manually and displays structured fields", async () => {
    const f = fixture(); mount(f.api, <Analysis id="demo-001" />);
    const analyze = await screen.findByText("Анализировать материал");
    await waitFor(() => expect(analyze).toBeEnabled()); fireEvent.click(analyze);
    expect(await screen.findByTestId("ai-result")).toHaveTextContent("Полезность");
    expect(screen.getByText("Технические детали анализа").closest("details")).not.toHaveAttribute("open");fireEvent.click(screen.getByText("Технические детали анализа"));
    expect(screen.getByText(/Что проверить: Лицензия/)).toBeVisible();
    expect(f.api.start).toHaveBeenCalledWith(["demo-001"], false);
  });
  it.each([4, 5] as const)("reads a saved v%s result without launching inference", async version => {
    const f = fixture();
    const result = { ...f.saved.result, analysis_version: version, topic: "Локальная автоматизация",
      interest_name: "Python", reason: "Описано практическое обновление.",
      scores: version === 5 ? {relevance:4, practical_value:3, information_gain:2}
        : {relevance:90, practicality:80, novelty:70, substance:80, project_value:80},
      quality: {summary_allowed:true, interpretation_allowed:true, safe_fallback:false, routing_score:82,
        adjusted_scores:{}, reasons:[], score_support:"unverified", semantic_verification:"unverified"},
      uncertainties: version === 5 ? [{kind:"missing_detail",text:"Нет полного списка платформ."}] : [],
    } as SavedAnalysis["result"];
    const saved = {...f.saved, schema_version:version, prompt_version:version, result};
    f.setView({ cached:saved, latest:saved, attempt:null, prefilter:{score:12,keywords:[],alreadyAnalyzed:true} });
    mount(f.api, <Analysis id="demo-001" />);
    const card = await screen.findByTestId("ai-result");
    expect(card).toHaveTextContent("82/100");
    expect(card).toHaveTextContent(version === 5 ? "Локальная автоматизация" : "Объяснение ценности");
    expect(card).not.toHaveTextContent("Нет полного списка платформ.");
    const details = screen.getByText("Технические детали анализа").closest("details")!;
    expect(details).not.toHaveAttribute("open");
    expect(details).toHaveTextContent("Контракт " + version);
    expect(f.api.start).not.toHaveBeenCalled();
  });
  it("loads persisted result without an inference and supports explicit reanalysis", async () => {
    const f = fixture(); f.setView({ cached: f.saved, latest: f.saved, attempt: null, prefilter: { score: 0, keywords: [], alreadyAnalyzed: true } });
    mount(f.api, <Analysis id="demo-001" />);
    expect(await screen.findByTestId("ai-result")).toHaveTextContent("Полезность");
    expect(f.api.start).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Проанализировать заново"));
    await waitFor(()=>expect(f.api.result).toHaveBeenCalled());
    expect(f.api.start).toHaveBeenCalledWith(["demo-001"], true);
  });
  it("shows the actual error and keeps the previous result on failed reanalysis", async () => {
    const f = fixture();
    f.setView({ cached: f.saved, latest: f.saved,
      attempt: { status: "error", code: "AI_INVALID_OUTPUT", error: "Некорректный JSON" },
      prefilter: { score: 0, keywords: [], alreadyAnalyzed: true } });
    mount(f.api, <Analysis id="demo-001" />);
    expect(await screen.findByRole("heading", { name: "Предыдущий анализ" })).toBeVisible();
    expect(screen.getByTestId("ai-result")).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent("Некорректный JSON");
    expect(screen.getByRole("alert")).toHaveTextContent("Публикация сохранена.");
    expect(screen.getByRole("button", { name: "Повторить анализ" })).toBeEnabled();
  });
  it("previews exact candidate count and does not start until confirmed", async () => {
    const f = fixture(); mount(f.api);
    fireEvent.click(await screen.findByRole("tab", { name: "Обработка" }));
    fireEvent.click(await screen.findByText("Пакетный анализ"));
    fireEvent.click(await screen.findByRole("tab", { name: "Обработка" }));
    fireEvent.click(await screen.findByText("Предпросмотр до 5 материалов"));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Preview Python publication/)).toBeVisible();
    expect(within(dialog).getByText(/Материалов к анализу: 1/)).toBeVisible(); expect(f.api.start).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByText("Запустить подтверждённый пакет"));
    await waitFor(() => expect(f.api.start).toHaveBeenCalledWith(["demo-001"], false));
  });
  it("cancels remaining queue while keeping completed records", async () => {
    const f = fixture(); f.setState({ job: { id: "job", status: "running", currentId: "demo-002", total: 5, completed: 1, provider: "ollama", model: "fixture:4b", results: [{ id: "demo-001", status: "success" }] } });
    mount(f.api);
    fireEvent.click(await screen.findByRole("tab", { name: "Обработка" }));
    fireEvent.click(await screen.findByText("Пакетный анализ"));
    fireEvent.click(await screen.findByText("Приостановить анализ"));
    expect(await screen.findByText(/Отменён · сохранено 1\/5/)).toBeVisible();
    expect((await f.api.state()).job?.results).toContainEqual({id:"demo-001",status:"success"});
  });
});
