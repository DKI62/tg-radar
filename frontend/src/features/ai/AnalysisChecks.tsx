import { useLocale } from "@/i18n/locale";
import type { AIOutputDiagnostics } from "@/bridge/ai";

export function quoteStatus(coverage: AIOutputDiagnostics["quoteCoverage"]) {
  if (!coverage) return "Проверка недоступна";
  if (!coverage.total) return "Модель не привела цитат";
  if (!coverage.matched) return "Не подтверждены";
  return coverage.matched === coverage.total ? "Подтверждены в источнике" : "Частично подтверждены";
}

const checks = {valid:"Корректен", invalid:"Ошибка", not_checked:"Без проверки"};
const rules: Record<string,string> = {
  required:"обязательное поле отсутствует", type:"неверный тип", enum:"значение вне допустимого списка",
  additionalProperties:"лишнее поле", minLength:"строка слишком короткая", maxLength:"строка слишком длинная",
  pattern:"строка без содержимого", maxItems:"слишком много элементов", minimum:"меньше минимума", maximum:"больше максимума",
};

export function AnalysisChecks({diagnostics}: {diagnostics: AIOutputDiagnostics}) {
  const { t } = useLocale();
  const issue = diagnostics.schemaIssue;
  return <div aria-label={t("Проверки ответа")}>
    <p>{t("Ответ") + " "}{diagnostics.responseReceived || diagnostics.json && diagnostics.json !== "not_checked" ? t("получен") : t("не подтверждён")}
      {" · JSON: "}{t(checks[diagnostics.json ?? "not_checked"])}{t(" · Схема: ")}{t(checks[diagnostics.schema ?? "not_checked"])}</p>
    {issue && <p><code>{issue.path}</code> · {t(rules[issue.rule] ?? issue.rule)} {t("· ожидалось") + " "}{issue.expected}{t(", получено") + " "}{issue.received}</p>}
    {diagnostics.quoteCoverage && <p>{t("Цитаты ·") + " "}{t(quoteStatus(diagnostics.quoteCoverage))} ({diagnostics.quoteCoverage.matched}/{diagnostics.quoteCoverage.total}).</p>}
    {diagnostics.scoresAdjusted !== undefined && <p>{t("Оценки ·") + " "}{diagnostics.scoresAdjusted ? t("применены защитные ограничения") : t("рассчитаны без понижения")}{t(". Смысловая проверка не проводилась.")}</p>}
  </div>;
}
