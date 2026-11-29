import type { Preferences, ProviderAdapter } from "@/types/domain";
export function demoProvider(id: Preferences["provider"]): ProviderAdapter {
  return {
    id,
    connected: false,
    async analyze(items) {
      return { mode: "demo", ids: items.map((x) => x.id) };
    },
  };
}
