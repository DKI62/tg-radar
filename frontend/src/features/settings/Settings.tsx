import { LanguageSelect } from "@/i18n/LanguageSelect";
import { useLocale } from "@/i18n/locale";
import { Select, SelectOption } from "@/components/ui/select";
import { useEffect, useRef, useState } from "react";
import { ShieldCheck, RotateCcw } from "lucide-react";
import { useStore } from "@/app/store";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { FontControls } from "@/features/reader/Reader";
import { resolveBridge } from "@/bridge/adapter";
import type { Preferences } from "@/types/domain";
import { AISettingsPanel } from "@/features/ai/AISettings";
import { QueueWorkspace } from "@/features/ai/ProcessingScreen";
import { InterestProfiles } from "./InterestProfiles";
import { ViewTabs } from '@/components/ui/view-tabs';
import {PublicationActions} from './PublicationActions';
export function Toggle({
  label,
  checked,
  onChange,
  hint,
}: {
  label: string;
  checked: boolean;
  onChange: (s: boolean) => void;
  hint?: string;
}) {
  return (
    <label className="toggle-row">
      <span>
        <strong>{label}</strong>
        {hint && <small>{hint}</small>}
      </span>
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
    </label>
  );
}
export function SplitControl({ value, onCommit }: { value: number; onCommit: (value: number) => void }) {
  const { t } = useLocale();
  const [draft, setDraft] = useState(value);
  const latest = useRef(value);
  const persisted = useRef(value);
  const commit = useRef(onCommit);
  commit.current = onCommit;
  useEffect(() => {
    if (persisted.current !== value) {
      persisted.current = value;
      latest.current = value;
      setDraft(value);
    }
  }, [value]);
  const save = () => {
    if (latest.current !== persisted.current) {
      persisted.current = latest.current;
      commit.current(latest.current);
    }
  };
  useEffect(() => () => {
    if (latest.current !== persisted.current) commit.current(latest.current);
  }, []);
  return <label>{t("Доля списка:") + " "}{Math.round(draft)}%<input aria-label={t("Пропорции панелей")} type="range" min={40} max={66} value={draft}
    onChange={e => { latest.current = Number(e.target.value); setDraft(latest.current); }}
    onPointerUp={save} onPointerCancel={save} onKeyUp={save} onBlur={save}/></label>;
}
const settingsTabs = ["Основные", "Интересы", "Хранилище", "Помощь"] as const;

export function Settings({ analyzer = false, onOpenAnalysis, onDigest, onCollect, queueOpen, initialTab = "Основные", onWelcome }: {
  initialTab?: typeof settingsTabs[number]; onWelcome?: () => void;
  analyzer?: boolean; queueOpen?: boolean; onOpenAnalysis?:(id:string)=>void; onDigest?:()=>void; onCollect?:()=>void;
}) {
  const { t, language } = useLocale();
  const { state, dispatch, storage } = useStore();
  const p = state.preferences;
  const [reset, setReset] = useState(false);
  const [tab, setTab] = useState<typeof settingsTabs[number]>(initialTab);
  const [runtime, setRuntime] = useState("Проверка оболочки…");
  useEffect(() => {
    if (analyzer || tab !== "Помощь") return;
    let active = true;
    void resolveBridge()
      .then((b) => b.getRuntimeStatus())
      .then((s) => {
        if (active) setRuntime(s.engine);
      })
      .catch(() => {
        if (active) setRuntime("Мост недоступен · браузерный режим работает");
      });
    return () => {
      active = false;
    };
  }, [analyzer, tab]);
  const update = (patch: Partial<Preferences>) =>
    dispatch({ type: "prefs", patch });
  return (
    <div className="settings-screen page-scroll product-page">
      {!(analyzer && storage === "sqlite") && <header className="product-heading">
        <h1>{analyzer ? "AI Control Center" : t("Настройки")}</h1>
      </header>}
      {analyzer && storage === "sqlite" ? <AISettingsPanel queueOpen={queueOpen} queue={<QueueWorkspace onRead={id=>onOpenAnalysis?.(id)} onDigest={()=>onDigest?.()} onCollect={()=>onCollect?.()} />} /> : analyzer ? (
        <>
          <div className="notice">
            <ShieldCheck size={22} />
            <div>
              <strong>{t("Провайдеры не подключены")}</strong>
              <p>
                {t("Модели не загружены. Квоты не проверялись. Реальных AI-запросов нет.")}</p>
            </div>
          </div>
          <section className="settings-group">
            <h2>{t("Провайдер анализа")}</h2>
            <label>
              {t("Основной провайдер")}<Select
                aria-label={t("Основной провайдер")}
                value={p.provider}
                onChange={(e) =>
                  update({
                    provider: e.target.value as Preferences["provider"],
                    rulesOnly: e.target.value === "rules",
                  })
                }
              >
                <SelectOption value="rules">Rules Only</SelectOption>
                <SelectOption value="openrouter">OpenRouter Free</SelectOption>
                <SelectOption value="ollama">Ollama Local</SelectOption>
              </Select>
            </label>
            <p className="muted">
              {t("Локальные демонстрационные предпочтения. Подключение появится в следующих спринтах.")}</p>
            <Toggle
              label={t("Локальный fallback")}
              checked={p.fallback}
              onChange={(fallback) => update({ fallback })}
            />
            <Toggle
              label={t("Только локальные правила")}
              checked={p.rulesOnly}
              onChange={(rulesOnly) => update({ rulesOnly })}
            />
            <Toggle
              label={t("Пакетный анализ")}
              checked={p.batchAnalysis}
              onChange={(batchAnalysis) => update({ batchAnalysis })}
            />
            <Toggle
              label={t("Разрешить облачную обработку")}
              checked={p.cloudPermission}
              onChange={(cloudPermission) => update({ cloudPermission })}
              hint={t("Демо-предпочтение. Никакие данные не отправляются.")}
            />
          </section>
          <section className="settings-group">
            <h2>{t("Сохранность материалов")}</h2>
            <Toggle
              label={t("Спрашивать перед очисткой")}
              checked={p.askCleanup}
              onChange={(askCleanup) => update({ askCleanup })}
              hint={t("В этом спринте подтверждение обязательно при любом значении.")}
            />
            <Toggle
              label={t("Помнить обработанные материалы")}
              checked={p.preserveMemory}
              onChange={(preserveMemory) => update({ preserveMemory })}
              hint={t("В демо ID всегда сохраняются до сброса сессии.")}
            />
          </section>
        </>
      ) : (
        <ViewTabs tabs={settingsTabs} active={tab} onChange={setTab} label={t("Раздел настроек")} className="product-tab-panel">
          {tab === "Основные" && <section className="settings-group">
            <h2>{t("Рабочее пространство")}</h2>
            <LanguageSelect />
            <Toggle
              label={t("Свёрнутая боковая панель")}
              checked={p.sidebarCollapsed}
              onChange={(sidebarCollapsed) =>
                update({ sidebarCollapsed, sidebarAuto: false })
              }
            />
            <Toggle
              label={t("Автосворачивание меню")}
              checked={p.sidebarAuto}
              onChange={(sidebarAuto) =>
                update({ sidebarAuto, sidebarCollapsed: false })
              }
              hint={t("Сохраняет ширину reader в среднем и узком окне.")}
            />
            <label className="settings-line">
              {t("Размер текста для чтения")}<FontControls />
            </label>
            <label>
              {t("Плотность списка")}<Select
                aria-label={t("Плотность списка")}
                value={p.density}
                onChange={(e) =>
                  update({ density: e.target.value as Preferences["density"] })
                }
              >
                <SelectOption value="comfortable">{t("Комфортная")}</SelectOption>
                <SelectOption value="compact">{t("Компактная")}</SelectOption>
              </Select>
            </label>
            <SplitControl value={p.split} onCommit={split => update({ split })} />
            <Toggle
              label={t("Уменьшить движение")}
              checked={p.reducedMotion}
              onChange={(reducedMotion) => update({ reducedMotion })}
            />
          </section>
          }
          {tab === "Интересы" && <section className="settings-group">
            {storage === "sqlite" ? <InterestProfiles/> : <p>{t("Профили интересов доступны в desktop-приложении.")}</p>}
          </section>}
          {tab === "Хранилище" && <>
            {storage === "sqlite" && <section className="settings-group"><h2>{t("Данные публикаций")}</h2><PublicationActions scope="all"/></section>}
          <section className="settings-group">
            <h2>{storage==='sqlite'?t("Локальные данные"):t("Демонстрационные данные")}</h2>
            <p>
              {storage === "sqlite" ? (
                <>{t("Папка") + " "}<code>data/</code> {t("рядом с приложением содержит базу SQLite, настройки и защищённые данные.")}</>
              ) : (
                <>
                  {t("Находки и заметки хранятся в памяти текущей сессии. Локально сохраняются только настройки интерфейса. Перезапуск восстанавливает учебный набор.")}</>
              )}
            </p>
            {storage==='browser'&&<Button
              onClick={() => setReset(true)}
            >
              <RotateCcw size={16} />
              {t("Сбросить демо-данные")}</Button>}
          </section>
          {storage === "sqlite" && (
            <section className="settings-group">
              <h2>{t("История действий")}</h2>
              <p>
                {t("Подборок:") + " "}{state.data.digestHistory.length} {t("· проверок:")}{" "}
                {state.data.scanHistory.length}
              </p>
              <ul>
                {state.data.activity.slice(0, 10).map((x) => (
                  <li key={x.id}>
                    {new Date(x.created_at).toLocaleString(language)} ·{" "}
                    {(
                      {
                        patch: t("Классификация"),
                        note: t("Заметка"),
                        prefs: t("Настройки"),
                        finish: t("Завершение подборки"),
                        undo: t("Отмена"),
                        source: t("Демо-план"),
                        digest_event: t("Подготовка / экспорт"),
                        scan_step: t("Этап проверки"),
                        scan_cancel: t("Отмена проверки"),
                      } as Record<string, string>
                    )[x.kind] ?? x.kind}{" "}
                    {x.discovery_id}
                  </li>
                ))}
              </ul>
            </section>
          )}
          </>}
          {tab === "Помощь" && <section className="settings-group">
            <h2>{t("О TG Radar")}</h2>
            <p>{t("Выберите каналы в «Источниках», соберите новости и запустите анализ из AI Control Center. Сохранённые публикации доступны в «Коллекциях».")}</p>
            <p data-testid="runtime-status">{t(runtime)}</p>
            {onWelcome && <Button onClick={onWelcome}>{t("Пройти обучение снова")}</Button>}
          </section>}
        </ViewTabs>
      )}
      <Modal
        open={reset}
        onOpenChange={setReset}
        title={t("Сбросить демо-данные?")}
        description={t("Учебный набор восстановится. Заметки и классификация текущей сессии будут сброшены; настройки интерфейса останутся.")}
      >
        <div className="dialog-actions">
          <Button onClick={() => setReset(false)}>{t("Отмена")}</Button>
          <Button
            variant="destructive"
            onClick={() => {
              dispatch({ type: "reset" });
              setReset(false);
            }}
          >
            {t("Сбросить")}</Button>
        </div>
      </Modal>
    </div>
  );
}
