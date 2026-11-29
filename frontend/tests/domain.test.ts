import { beforeEach, describe, expect, it, vi } from "vitest";
import { initialState, preferenceKey, reducer } from "@/app/store";
import { makeBatch, batchMarkdown } from "@/features/digest/export";
import { mockBridge, resolveBridge } from "@/bridge/adapter";
import { demoProvider } from "@/bridge/providers";
import { safeSourceUrl } from "@/lib/urls";
it("rejects executable protocols and credential-bearing source links", () => {
  expect(safeSourceUrl("javascript:alert(1)")).toBeNull();
  expect(safeSourceUrl("file:///secret")).toBeNull();
  expect(safeSourceUrl("https://name:password@example.com")).toBeNull();
  expect(safeSourceUrl("https://github.com/")).toBe("https://github.com/");
});
describe("classification and digest safety", () => {
  beforeEach(() => localStorage.clear());
  it("keeps multiple collections independent from review and interest", () => {
    let s = initialState();
    s = reducer(s, {
      type: "patch",
      id: "demo-001",
      patch: {
        collections: ["windows_automation", "mcp_skills"],
        reviewStatus: "needs_review",
        interesting: true,
      },
    });
    expect(s.items[0]).toMatchObject({
      collections: ["windows_automation", "mcp_skills"],
      reviewStatus: "needs_review",
      interesting: true,
    });
  });
  it("undoes the latest classification while preserving subsequent notes", () => {
    let s = initialState();
    s = reducer(s, {
      type: "patch",
      id: "demo-001",
      patch: { reviewStatus: "rejected" },
    });
    s = reducer(s, {
      type: "note",
      id: "demo-001",
      notes: "Keep this evidence",
    });
    s = reducer(s, { type: "undo" });
    expect(s.items[0].reviewStatus).toBe("new");
    expect(s.items[0].notes).toBe("Keep this evidence");
  });
  it("exports current selections and optional links with stable IDs", () => {
    let s = initialState();
    s = reducer(s, {
      type: "patch",
      id: "demo-002",
      patch: { digestSelected: true, notes: "My note" },
    });
    const before = JSON.stringify(s);
    const batch = makeBatch(s.items, 2, "2026-10-29T00:00:00Z");
    expect(batch.items).toHaveLength(3);
    expect(batch.items[1].id).toBe("demo-002");
    expect(batch.items[1]).not.toHaveProperty("github_url");
    expect(batchMarkdown(batch)).toContain("My note");
    expect(JSON.stringify(s)).toBe(before);
  });
  it("finishes without cleanup while preserving identities and records", () => {
    const s = initialState();
    const next = reducer(s, { type: "finish", cleanup: false });
    expect(next.items).toHaveLength(s.items.length);
    expect(next.items.every((x) => !x.digestSelected)).toBe(true);
    expect(next.processedIds).toEqual(["demo-001", "demo-004"]);
    expect(next.batch).toBe(2);
  });
  it("archives only unprotected temporary selected records", () => {
    let s = initialState();
    s = reducer(s, {
      type: "patch",
      id: "demo-002",
      patch: { digestSelected: true, favorite: true },
    });
    s = reducer(s, {
      type: "patch",
      id: "demo-003",
      patch: { digestSelected: true, notes: "preserve" },
    });
    s = reducer(s, {
      type: "patch",
      id: "demo-004",
      patch: { collections: [] },
    });
    const next = reducer(s, { type: "finish", cleanup: true });
    expect(next.items.find((x) => x.id === "demo-004")?.reviewStatus).toBe(
      "archived",
    );
    expect(next.items[0].collections).toEqual(["windows_automation", "python_dev"]);
    expect(next.items[1].favorite).toBe(true);
    expect(next.items[1].reviewStatus).toBe("new");
    expect(next.items[2].notes).toBe("preserve");
    expect(next.items[2].reviewStatus).toBe("needs_review");
    expect(next.processedIds).toHaveLength(4);
  });
  it("explicit reset restores demo set and processed memory", () => {
    const s = reducer(
      reducer(initialState(), { type: "finish", cleanup: true }),
      { type: "reset" },
    );
    expect(s.processedIds).toEqual([]);
    expect(s.items).toHaveLength(12);
    expect(s.batch).toBe(1);
  });
  it("invalid local preferences cannot set extreme layout values", () => {
    localStorage.setItem(
      preferenceKey,
      JSON.stringify({
        fontSize: 900,
        split: -4,
        provider: "invalid",
        density: "invalid",
      }),
    );
    expect(initialState().preferences).toMatchObject({
      fontSize: 21,
      split: 40,
      provider: "rules",
      density: "comfortable",
    });
  });
  it("handles corrupted storage", () => {
    localStorage.setItem(preferenceKey, "broken");
    expect(initialState().preferences.fontSize).toBe(17);
  });
  it("migrates the old 16px preference to the readable 17px preset", () => {
    localStorage.setItem(preferenceKey, JSON.stringify({ fontSize: 16 }));
    expect(initialState().preferences.fontSize).toBe(17);
  });
});
describe("bridge boundary", () => {
  it("falls back without native globals", async () => {
    delete window.pywebview;
    expect(await resolveBridge(0)).toBe(mockBridge);
    expect(await mockBridge.getRuntimeStatus()).toMatchObject({
      integrations: "disconnected",
    });
  });
  it("waits for pywebviewready and delegates typed calls", async () => {
    const ready = resolveBridge(200);
    window.pywebview = {
      api: {
        get_app_info: vi
          .fn()
          .mockResolvedValue({ name: "native", version: "0.1", mode: "demo" }),
        get_runtime_status: vi.fn().mockResolvedValue({
          engine: "WebView2",
          integrations: "disconnected",
        }),
      },
    };
    window.dispatchEvent(new Event("pywebviewready"));
    expect(await (await ready).getAppInfo()).toMatchObject({ name: "native" });
    delete window.pywebview;
  });
  it("propagates bridge errors for the UI fallback", async () => {
    window.pywebview = {
      api: {
        get_app_info: vi.fn().mockRejectedValue(new Error("unavailable")),
        get_runtime_status: vi.fn().mockRejectedValue(new Error("unavailable")),
      },
    };
    await expect((await resolveBridge()).getRuntimeStatus()).rejects.toThrow(
      "unavailable",
    );
    delete window.pywebview;
  });
  it("future provider adapter is local and explicit", async () => {
    const provider = demoProvider("ollama");
    expect(provider.connected).toBe(false);
    expect(await provider.analyze(initialState().items.slice(0, 1))).toEqual({
      mode: "demo",
      ids: ["demo-001"],
    });
  });
});
