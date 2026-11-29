import { useLocale } from "@/i18n/locale";
import { useStore } from "@/app/store";
import { safeSourceUrl } from "@/lib/urls";
export function SourceLink({ href, text }: { href: string; text: string }) {
  const { t } = useLocale();
  const { dispatch } = useStore();
  const url = safeSourceUrl(href);
  if (!url) return <span>{t("Недопустимый адрес источника")}</span>;
  return (
    <a
      href={url}
      title={t("Скопировать адрес для обычного браузера")}
      onClick={async (e) => {
        e.preventDefault();
        try {
          await navigator.clipboard.writeText(url);
          dispatch({
            type: "message",
            message: "Ссылка скопирована. Откройте её в обычном браузере.",
          });
        } catch {
          dispatch({
            type: "message",
            message: `Копирование недоступно. Адрес: ${url}`,
            kind: "warning",
          });
        }
      }}
    >
      {text} {t("· скопировать ссылку")}</a>
  );
}
