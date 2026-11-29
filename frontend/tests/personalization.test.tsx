import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { initialState } from "@/app/store";
import type { InterestProfile } from "@/bridge/pipeline";
import { PipelineContext } from "@/features/ai/pipeline-context";
import { digestStories, makeBatch, orderedDigestItems } from "@/features/digest/export";
import { InterestWizard } from "@/features/settings/InterestProfiles";
import type { Discovery } from "@/types/domain";

const profile: InterestProfile = {
  id: "legacy-01", version: 1, enabled: true, name: "Локальный транспорт",
  description: "Изменения городского транспорта", priority: "medium",
};

it("previews a draft locally and keeps the saved interest untouched on cancel", async () => {
  const previewInterest = vi.fn(async () => ({ sampled: 0, stronger: [], weaker: [] }));
  const onSave = vi.fn(async () => true);
  const onClose = vi.fn();
  const pipeline = { state: null, error: null, busy: false, previewInterest, configure: vi.fn(), command: vi.fn(),
    refresh: vi.fn(), page: vi.fn() };
  render(<PipelineContext.Provider value={pipeline}>
    <InterestWizard profile={profile} isNew={false} error={null} busy={false} onClose={onClose} onSave={onSave} />
  </PipelineContext.Provider>);
  const dialog = within(screen.getByRole("dialog"));
  fireEvent.change(dialog.getByLabelText("Название интереса"), { target: { value: "Маршруты автобусов" } });
  for (let i = 0; i < 4; i++) fireEvent.click(dialog.getByRole("button", { name: "Далее" }));
  fireEvent.click(dialog.getByRole("button", { name: "Посмотреть примеры" }));
  expect(await dialog.findByText(/Публикаций пока нет/)).toBeInTheDocument();
  expect(previewInterest).toHaveBeenCalledWith(expect.objectContaining({ name: "Маршруты автобусов", version: 1 }));
  fireEvent.click(dialog.getByRole("button", { name: "Отмена" }));
  expect(onClose).toHaveBeenCalledOnce();
  expect(onSave).not.toHaveBeenCalled();
  expect(profile.name).toBe("Локальный транспорт");
});

describe("personal digest", () => {
  const item = (id: string, score: number, interest: string, patch?: Partial<Discovery>): Discovery => ({
    ...initialState().items[0], id, isDemo: false, processed: false, digestSelected: true,
    publishedAt: "2026-11-24T12:00:00Z", reviewStatus: "new",
    pipeline: { provenance: {
      source_authenticity: "unknown_source", verification_status: "unverified",
      evidence_completeness: "partial", ai_confidence: null, user_override: false,
      automatically_proposed: true, utility: { score, weights: {}, algorithm_version: 2,
        actual_model: "test", assessed_at: "2026-11-24T12:00:00Z" },
      ai_interpretation: { summary_ru: "Синтетический пример", interest_id: interest, interest_name: interest },
    } }, ...patch,
  });
  it("shows a related story once, prioritizes another interest and keeps full export", () => {
    const primary = item("primary", 91, "Транспорт", { relatedSources: [{ id: "related", name: "Fixture", url: null }] });
    const related = item("related", 90, "Транспорт");
    const other = item("other", 78, "Энергия");
    const sameTopic = item("same-topic", 89, "Транспорт");
    const pinned = item("pin", 20, "Сад", { digestDecision: "keep" });
    const excluded = item("excluded", 95, "Сад", { digestDecision: "exclude" });
    const old = item("historic", 80, "Сад", { publishedAt: "2026-10-01T12:00:00Z" });
    const input = [primary, related, other, sameTopic, pinned, excluded, old];
    const viewed = digestStories(orderedDigestItems(input), 7, Date.parse("2026-11-26T12:00:00Z"));
    expect(viewed.map(group => group.map(x => x.id))).toEqual([["pin"], ["primary", "related"], ["other"], ["same-topic"]]);
    expect(makeBatch(input, 1).items.map(x => x.id)).toEqual(expect.arrayContaining(["historic", "related", "pin"]));
    expect(makeBatch(input, 1).items.map(x => x.id)).not.toContain("excluded");
  });
});
