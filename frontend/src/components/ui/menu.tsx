import * as M from "@radix-ui/react-dropdown-menu";
import { MoreHorizontal } from "lucide-react";
import type { ReactNode } from "react";
import { useLocale } from "@/i18n/locale";
import { Button } from "./button";
export function Menu({
  label,
  children,
  icon,
}: {
  label?: string;
  children: ReactNode;
  icon?: ReactNode;
}) {
  const { t } = useLocale();
  const name = label ?? t("Действия");
  return (
    <M.Root>
      <M.Trigger asChild>
        <Button variant="ghost" size="icon" aria-label={name} title={name}>
          {icon || <MoreHorizontal size={19} />}
        </Button>
      </M.Trigger>
      <M.Portal>
        <M.Content className="menu-content" align="end" sideOffset={5}>
          {children}
        </M.Content>
      </M.Portal>
    </M.Root>
  );
}
export function MenuItem({
  children,
  onSelect,
  disabled,
}: {
  children: ReactNode;
  onSelect: () => void;
  disabled?: boolean;
}) {
  return (
    <M.Item className="menu-item" disabled={disabled} onSelect={onSelect}>
      {children}
    </M.Item>
  );
}
