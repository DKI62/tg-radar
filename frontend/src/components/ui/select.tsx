import * as S from "@radix-ui/react-select";
import { Check, ChevronDown, ChevronUp } from "lucide-react";
import { Children, Fragment, isValidElement, type ReactNode } from "react";
type OptionProps = {
  value?: string | number;
  children: ReactNode;
  disabled?: boolean;
};
export function SelectOption({ children }: OptionProps) {
  return <>{children}</>;
}
function options(children: ReactNode): OptionProps[] {
  return Children.toArray(children).flatMap((child) => {
    if (!isValidElement<OptionProps>(child)) return [];
    if (child.type === Fragment) return options(child.props.children);
    return [child.props];
  });
}
export function Select({
  value,
  onChange,
  children,
  disabled,
  title,
  className,
  optionClassName,
  ...aria
}: {
  value: string | number;
  onChange?: (event: { target: { value: string } }) => void;
  children: ReactNode;
  disabled?: boolean;
  title?: string;
  className?: string;
  optionClassName?: string;
  "aria-label"?: string;
  id?: string;
}) {
  return (
    <S.Root
      value={String(value)}
      onValueChange={(v) => onChange?.({ target: { value: v } })}
      disabled={disabled}
    >
      <S.Trigger
        {...aria}
        title={title}
        className={`select-trigger ${className || ""}`}
      >
        <S.Value />
        <S.Icon>
          <ChevronDown size={14} />
        </S.Icon>
      </S.Trigger>
      <S.Portal>
        <S.Content
          className="select-content"
          position="popper"
          sideOffset={6}
          collisionPadding={12}
        >
          <S.ScrollUpButton className="select-scroll">
            <ChevronUp size={14} />
          </S.ScrollUpButton>
          <S.Viewport>
            {options(children).map((option, i) => {
              const v = String(option.value ?? option.children);
              return (
                <S.Item
                  value={v}
                  data-value={v}
                  key={`${v}-${i}`}
                  disabled={option.disabled}
                  className={["select-option", optionClassName].filter(Boolean).join(" ")}
                >
                  <S.ItemText>{option.children}</S.ItemText>
                  <S.ItemIndicator>
                    <Check size={14} />
                  </S.ItemIndicator>
                </S.Item>
              );
            })}
          </S.Viewport>
          <S.ScrollDownButton className="select-scroll">
            <ChevronDown size={14} />
          </S.ScrollDownButton>
        </S.Content>
      </S.Portal>
    </S.Root>
  );
}
