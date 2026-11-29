import { useLocale } from "@/i18n/locale";
import { useId, useRef, type ReactNode } from "react";

export function ViewTabs<T extends string>({ tabs, active, onChange, label, children, className }: {
  tabs: readonly T[];
  active: T;
  onChange: (tab: T) => void;
  label: string;
  children: ReactNode;
  className?: string;
}) {
  const { t } = useLocale();
  const id = useId();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  return <>
    <div className="product-tabs" role="tablist" aria-label={label}>
      {tabs.map((tab, index) => <button key={tab} ref={button => { buttons.current[index] = button; }}
        type="button" id={id + "-" + index} role="tab" aria-selected={active === tab}
        aria-controls={id + "-panel"} tabIndex={active === tab ? 0 : -1} onClick={() => onChange(tab)}
        onKeyDown={event => {
          const offset = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
          if (!offset && event.key !== "Home" && event.key !== "End") return;
          event.preventDefault();
          const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1
            : (index + offset + tabs.length) % tabs.length;
          onChange(tabs[next]);
          buttons.current[next]?.focus();
        }}>{t(tab)}</button>)}
    </div>
    <div role="tabpanel" id={id + "-panel"} aria-labelledby={id + "-" + tabs.indexOf(active)} className={className}>
      {children}
    </div>
  </>;
}
