import { createContext, useContext, useEffect, useMemo, type ReactNode } from "react";
import type { Language } from "@/types/domain";
import english from "./en.json";

const messages: Readonly<Record<string, string>> = english;

type Values = Readonly<Record<string, string | number>>;

// Legacy bridge messages carry formatted text. Match only known system templates.
const serviceDiagnostics = [
  [/^Telegram просит подождать (?<seconds>\d+) с\. Повторите позже\.$/, "Telegram просит подождать {seconds} с. Повторите позже."],
  [/^Ответ модели не соответствует схеме AI Analyst (?<version>\d+)\.$/, "Ответ модели не соответствует схеме AI Analyst {version}."],
] as const;

export function translate(language: Language, source: string, values?: Values): string {
  if (language === "en" && !values && !Object.hasOwn(messages, source)) {
    for (const [pattern, key] of serviceDiagnostics) {
      const fields = pattern.exec(source)?.groups;
      if (fields) return translate(language, key, fields);
    }
  }
  const template = language === "en" && Object.hasOwn(messages, source) ? messages[source] : source;
  return values ? template.replace(/\{(\w+)\}/g, (placeholder, key: string) => {
    if (!Object.hasOwn(values, key)) return placeholder;
    const value = values[key];
    return typeof value === "number" ? value.toLocaleString(language) : value;
  }) : template;
}

const Locale = createContext({
  language: "ru" as Language,
  t: (source: string, values?: Values) => translate("ru", source, values),
});

export function LocaleProvider({ language, children }: { language: Language; children: ReactNode }) {
  const value = useMemo(() => ({ language, t: (source: string, values?: Values) => translate(language, source, values) }), [language]);
  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);
  return <Locale.Provider value={value}>{children}</Locale.Provider>;
}

export function useLocale() {
  return useContext(Locale);
}
