import { useLocale } from "@/i18n/locale";
import { Check, SlidersHorizontal, Minus, Plus } from "lucide-react";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Button } from "@/components/ui/button";
import { useStore } from "@/app/store";
import type { Preferences } from "@/types/domain";
export const readingSizes = [15, 17, 19, 21] as const;
export const readingWidths: {
  id: Preferences["readingWidth"];
  label: string;
  px: number;
}[] = [
  { id: "narrow", label: "Узкая", px: 640 },
  { id: "comfortable", label: "Комфортная", px: 760 },
  { id: "wide", label: "Широкая", px: 920 },
];
export function ReadingSettings() {
  const { t } = useLocale();
  const { state, dispatch } = useStore();
  return (
    <Menu label={t("Настройки чтения")} icon={<SlidersHorizontal size={17} />}>
      <div className="menu-heading">{t("Размер текста")}</div>
      {readingSizes.map((size, i) => (
        <MenuItem
          key={size}
          onSelect={() =>
            dispatch({ type: "prefs", patch: { fontSize: size } })
          }
        >
          {size === state.preferences.fontSize ? (
            <Check size={14} />
          ) : (
            <span className="check-space" />
          )}
          {["S", "M", "L", "XL"][i]} · {size} px
        </MenuItem>
      ))}
      <div className="menu-heading">{t("Ширина текста")}</div>
      {readingWidths.map((w) => (
        <MenuItem
          key={w.id}
          onSelect={() =>
            dispatch({ type: "prefs", patch: { readingWidth: w.id } })
          }
        >
          {state.preferences.readingWidth === w.id ? (
            <Check size={14} />
          ) : (
            <span className="check-space" />
          )}
          {w.label} · {w.px} px
        </MenuItem>
      ))}
    </Menu>
  );
}
export function FontControls() {
  const { t } = useLocale();
  const { state, dispatch } = useStore();
  const index = readingSizes.indexOf(
    state.preferences.fontSize as (typeof readingSizes)[number],
  );
  const move = (offset: number) =>
    dispatch({
      type: "prefs",
      patch: {
        fontSize: readingSizes[Math.max(0, Math.min(3, index + offset))],
      },
    });
  return (
    <div className="font-controls">
      <Button
        size="icon"
        variant="ghost"
        aria-label={t("Уменьшить текст")}
        disabled={index <= 0}
        onClick={() => move(-1)}
      >
        <Minus size={15} />
      </Button>
      <span aria-live="polite">{state.preferences.fontSize} px</span>
      <Button
        size="icon"
        variant="ghost"
        aria-label={t("Увеличить текст")}
        disabled={index >= 3}
        onClick={() => move(1)}
      >
        <Plus size={15} />
      </Button>
    </div>
  );
}
