import seed from "../../../backend/tg_radar/demo_seed.json";
import type {
  Category,
  CollectionId,
  Discovery,
  ReviewReason,
} from "@/types/domain";
export const collections: { id: CollectionId; name: string }[] = [
  { id: "windows_automation", name: "Автоматизация Windows" },
  { id: "agent_tools", name: "Codex / Claude / Cursor" },
  { id: "mcp_skills", name: "MCP & Skills" },
  { id: "python_dev", name: "Python / Dev" },
  { id: "general_ai", name: "Общее AI" },
];
export const categories: Category[] = [
  "AI Agents",
  "MCP",
  "Developer Tools",
  "LLM",
  "Python",
  "Research",
];
export const reasons: Record<ReviewReason, string> = {
  "Needs official source": "Нужен официальный источник",
  "Possible duplicate": "Возможный дубликат",
  "Possible advertisement": "Возможная реклама",
  "AI uncertain": "AI не уверен",
  "Missing documentation": "Нет документации",
  "Technical verification required": "Нужна техническая проверка",
};
export const statusLabels = {
  new: "Новое",
  needs_review: "На проверку",
  reviewed: "Проверено",
  deferred: "Отложено",
  rejected: "Отклонено",
  archived: "В архиве",
};
export function makeDemo(): Discovery[] {
  return seed.items.map(({ articleLinks, ...item }) => ({
    ...structuredClone(item),
    article: [
      ...seed.articleTemplate.map((block) =>
        typeof block.text === "string"
          ? { ...block, text: block.text.replace("{title}", item.title) }
          : structuredClone(block),
      ),
      ...articleLinks,
    ],
  })) as Discovery[];
}
