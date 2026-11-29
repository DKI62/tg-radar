import appIcon from "@/assets/tg-radar.png";
import { LanguageSelect } from "@/i18n/LanguageSelect";
import { useLocale } from "@/i18n/locale";
import { useState } from "react";
import { CircleHelp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import type { Screen, WelcomeStep } from "@/types/domain";

const steps = ["start", "telegram", "interests", "ai", "finish"] as const;
const lessons = {
  start: ["Добро пожаловать в TG Radar", "Публикации, настройки и ключи хранятся локально. Можно настроить свои источники или познакомиться с отдельной офлайн-подборкой через Offline demo.cmd рядом с приложением."],
  telegram: ["Telegram", "В «Источниках» подключите аккаунт и выберите каналы. Подключение можно настроить позже."],
  interests: ["Интересы", "Опишите темы обычными словами. Откройте редактор, чтобы выбрать редактируемый шаблон и посмотреть локальные примеры."],
  ai: ["AI", "Ollama работает через отдельный локальный сервис. OmniRoute подключается к внешнему шлюзу, который может обращаться к облаку. Проверка подключения отличается от анализа публикации, который расходует квоту."],
  finish: ["Готово к первому обзору", "Сбор, интересы и AI можно настроить независимо. Для первой проверки соберите новости и запустите анализ небольшой партии вручную."],
} as const;

export function Welcome({ step, open, onOpen, onStep, onVisit, onFinish }: {
  step: WelcomeStep; open: boolean; onOpen: (open: boolean) => void;
  onStep: (step: WelcomeStep) => void; onVisit: (screen: Screen, interests?: boolean) => void;
  onFinish: () => void;
}) {
  const { t } = useLocale();
  if (step === "done") return null;
  const index = steps.indexOf(step);
  const [title, description] = lessons[step];
  const visit = step === "telegram" ? ["sources", "Открыть источники"] as const
    : step === "interests" ? ["settings", "Открыть интересы"] as const
    : step === "ai" ? ["analyzer", "Открыть AI Control Center"] as const : null;
  return <Modal open={open} onOpenChange={onOpen} title={t(title)} description={t(description)}>
    {step === "start" && <><img src={appIcon} width={64} height={64} alt="" /><LanguageSelect /></>}
    <p className="muted">{t("Шаг") + " "}{index + 1} {t("из") + " "}{steps.length}</p>
    <div className="welcome-actions">
      {index > 0 && <Button onClick={() => onStep(steps[index - 1])}>{t("Назад")}</Button>}
      {visit && <Button onClick={() => { onOpen(false); onVisit(visit[0], step === "interests"); }}>{t(visit[1])}</Button>}
      <Button variant="default" onClick={step === "finish" ? onFinish : () => onStep(steps[index + 1])}>
        {step === "finish" ? t("Открыть обзор") : t("Продолжить")}
      </Button>
    </div>
    <div className="welcome-actions">
      <Button variant="ghost" onClick={() => onOpen(false)}>{t("Вернуться позже")}</Button>
      <Button variant="ghost" onClick={() => { onStep("done"); onOpen(false); }}>{t("Пропустить обучение")}</Button>
    </div>
  </Modal>;
}

const tips: Partial<Record<Screen, string[]>> = {
  overview: ["Откройте публикацию, чтобы прочитать оригинал.", "Сохраните нужный материал в коллекцию."],
  review: ["Примите решение по спорным публикациям.", "Ошибки AI доступны в истории обработки."],
  collections: ["Собирайте материалы по темам.", "Одна публикация может входить в несколько коллекций."],
  digest: ["Скопируйте краткую подборку или полный контекст.", "Завершение обзора требует отдельного подтверждения."],
  sources: ["Выберите Telegram-каналы и период сбора.", "Анализ запускается отдельно после сбора."],
  analyzer: ["Выберите маршрут и проверьте подключение.", "Запускайте небольшие партии и смотрите результат в истории."],
};

export function ScreenHelp({ screen, reader }: { screen: Screen; reader: boolean }) {
  const { t } = useLocale();
  const [open, setOpen] = useState(false);
  const entries = tips[screen];
  if (!entries) return null;
  return <>
    <Button size="icon" variant="ghost" aria-label={t("Подсказки экрана")} onClick={() => setOpen(true)}><CircleHelp size={17} /></Button>
    <Modal open={open} onOpenChange={setOpen} title={t("Подсказки экрана")} description={t("Короткая справка по текущему разделу.")}>
      <ul>{entries.map(entry => <li key={entry}>{t(entry)}</li>)}
        {reader && <li>{t("В Reader доступны краткое содержание, оригинал, анализ и источники.")}</li>}
      </ul>
      <Button onClick={() => setOpen(false)}>{t("Закрыть")}</Button>
    </Modal>
  </>;
}
