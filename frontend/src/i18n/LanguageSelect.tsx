import { Select, SelectOption } from "@/components/ui/select";
import { useStore } from "@/app/store";
import { useLocale } from "./locale";

export function LanguageSelect() {
  const { dispatch } = useStore();
  const { language, t } = useLocale();
  const label = t("Язык интерфейса");
  return <label>
    {label}
    <Select aria-label={label} value={language} onChange={event => {
      const value = event.target.value;
      if (value === "ru" || value === "en") dispatch({ type: "prefs", patch: { language: value } });
    }}>
      <SelectOption value="ru">Русский</SelectOption>
      <SelectOption value="en">English</SelectOption>
    </Select>
  </label>;
}
