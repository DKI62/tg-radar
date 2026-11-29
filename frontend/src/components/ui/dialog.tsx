import { useLocale } from "@/i18n/locale";
import * as D from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./button";
export function Modal({
  open,
  onOpenChange,
  title,
  description,
  children,
  className = "",
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  children: ReactNode;
  className?: string;
}) {
  const { t } = useLocale();
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="modal-overlay" />
        <D.Content className={`modal-content ${className}`}>
          <D.Title>{title}</D.Title>
          <D.Description>{description}</D.Description>
          <D.Close asChild>
            <Button
              className="modal-close"
              size="icon"
              variant="ghost"
              aria-label={t("Закрыть диалог")}
            >
              <X size={18} />
            </Button>
          </D.Close>
          {children}
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}
