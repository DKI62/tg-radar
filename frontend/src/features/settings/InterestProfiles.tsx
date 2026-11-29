import { useLocale } from "@/i18n/locale";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Select, SelectOption } from "@/components/ui/select";
import type { InterestPreview, InterestProfile } from "@/bridge/pipeline";
import { useAI } from "@/features/ai/context";
import { usePipeline } from "@/features/ai/pipeline-context";
import "./interest-profiles.css";

const maxProfiles = 20;
const maxLines = 6;
const blank: InterestProfile = { name: "", description: "", enabled: true, priority: "medium" };
const templates = [
  { name: "Искусственный интеллект", description: "Релизы моделей, локальные нейросети, инструменты и проверенные способы их применения." },
  { name: "Программирование", description: "Инструменты разработки, практические руководства, релизы библиотек и разборы архитектуры." },
  { name: "Технологии", description: "Заметные изменения в устройствах, сервисах, связи и цифровой инфраструктуре." },
  { name: "Автомобили", description: "Новые модели, безопасность, обслуживание, тесты и изменения на авторынке." },
];
const steps = ["Тема", "Что интересно", "Что исключить", "Примеры и понятия", "Предпросмотр", "Сохранение"];
const fields = {
  exclusions: { label: "Что исключить", max: 200, placeholder: "Реклама курсов\nПовтор одного анонса" },
  concepts: { label: "Ключевые понятия", max: 64, placeholder: "Например, электромобили\nОбслуживание" },
  positiveExamples: { label: "Подходящие примеры", max: 200, placeholder: "Как проверить состояние батареи перед покупкой" },
  negativeExamples: { label: "Неподходящие примеры", max: 200, placeholder: "Дилерская акция без технических сведений" },
} as const;
type ListField = keyof typeof fields;
const listFields: ListField[] = ["exclusions", "concepts", "positiveExamples", "negativeExamples"];
const lines = (value: string) => [...new Set(value.split("\n").map(line => line.trim()).filter(Boolean))];
type Editing = { profile: InterestProfile; index: number };

export function InterestProfiles() {
  const { t } = useLocale();
  const pipeline = usePipeline();
  const saved = pipeline.state?.settings?.interestProfiles;
  const [editing, setEditing] = useState<Editing | null>(null);
  const [deleting, setDeleting] = useState<Editing | null>(null);
  const [conflict, setConflict] = useState("");
  const create = useRef<HTMLButtonElement>(null);
  const trigger = useRef<HTMLElement>(null);
  const busy = pipeline.busy || !!pipeline.state?.running;

  function restoreFocus() {
    requestAnimationFrame(() => {
      const target = trigger.current;
      if (target?.isConnected && !target.matches(":disabled")) target.focus();
      else create.current?.focus();
    });
  }

  if (!saved) return (
    <section aria-label={t("Интересы")}>
      {pipeline.error ? <>
        <p role="alert">{t(pipeline.error)}</p>
        <Button disabled={pipeline.busy} onClick={() => void pipeline.refresh()}>{t("Обновить")}</Button>
      </> : <p role="status">{t("Загружаем интересы…")}</p>}
    </section>
  );
  const profiles = saved;
  function currentIndex(target: Editing) {
    return target.profile.id ? profiles.findIndex(row => row.id === target.profile.id)
      : profiles[target.index]?.name === target.profile.name ? target.index : -1;
  }
  function dismiss() {
    setEditing(null);
    setDeleting(null);
    setConflict("");
    restoreFocus();
  }
  function reportConflict() {
    setConflict("Этот интерес изменился. Закройте окно и откройте актуальную версию.");
    return false;
  }
  async function save(profile: InterestProfile) {
    if (!editing || busy) return false;
    let next: InterestProfile[];
    if (editing.index === -1) {
      if (profiles.length >= maxProfiles) return reportConflict();
      next = [...profiles, profile];
    } else {
      const index = currentIndex(editing);
      if (index < 0 || profiles[index].version !== editing.profile.version) return reportConflict();
      next = profiles.map((row, i) => i === index ? profile : row);
    }
    return pipeline.configure({ interestProfiles: next });
  }
  async function remove() {
    if (!deleting || busy) return;
    const index = currentIndex(deleting);
    if (index < 0 || profiles[index].version !== deleting.profile.version) {
      reportConflict();
      return;
    }
    if (await pipeline.configure({ interestProfiles: profiles.filter((_, i) => i !== index) })) dismiss();
  }
  return (
    <section className="interest-manager" aria-label={t("Редактор интересов")}>
      <header className="interest-manager-header">
        <div><h2>{t("Мои интересы")}</h2><p>{t("Опишите, какие публикации стоит отбирать для вас.")}</p></div>
        <Button ref={create} variant="default" disabled={busy || profiles.length >= maxProfiles}
          onClick={event => { trigger.current = event.currentTarget; setEditing({ profile: blank, index: -1 }); }}>
          <Plus size={16} aria-hidden="true" /> {t("Новый интерес")}</Button>
      </header>
      {!profiles.length && <div className="interest-empty">
        <h3>{t("Интересов пока нет")}</h3><p>{t("Откройте новый интерес и выберите тему, о которой хотите читать.")}</p>
      </div>}
      {profiles.length >= maxProfiles && <p role="status">{t("Доступно до") + " "}{maxProfiles} {t("интересов.")}</p>}
      {!!profiles.length && <ul className="interest-list" aria-label={t("Список интересов")}>
        {profiles.map((profile, index) => (
          <li className="interest-row" key={profile.id ?? index}>
            <div className="interest-row-copy">
              <h3>{profile.name}</h3>
              <p title={profile.description}>{profile.description}</p>
              <span className={profile.enabled ? "interest-enabled" : ""}>
                {profile.enabled ? t("Активен") : t("Отключён")}
              </span>
            </div>
            <div className="interest-row-actions">
              <Button size="sm" aria-label={t("Редактировать ") + profile.name} disabled={busy}
                onClick={event => { trigger.current = event.currentTarget; setEditing({ profile, index }); }}>
                {t("Редактировать")}</Button>
              <Menu label={t("Управление интересом ") + profile.name}>
                <MenuItem disabled={busy} onSelect={() => void pipeline.configure({
                  interestProfiles: profiles.map((row, i) => i === index ? { ...row, enabled: !row.enabled } : row),
                })}>{profile.enabled ? t("Отключить") : t("Включить")}</MenuItem>
                <MenuItem disabled={busy} onSelect={() => { trigger.current = document.activeElement instanceof HTMLElement
                  ? document.activeElement : null; setDeleting({ profile, index }); }}>{t("Удалить интерес")}</MenuItem>
              </Menu>
            </div>
          </li>
        ))}
      </ul>}
      {busy && !editing && !deleting && <p role="status">
        {pipeline.state?.running ? t("Редактирование доступно после остановки обработки.") : t("Сохраняем изменения…")}
      </p>}
      {pipeline.error && !editing && !deleting && <p role="alert">{t(pipeline.error)}</p>}
      {editing && <InterestWizard profile={editing.profile} isNew={editing.index === -1}
        busy={busy} error={conflict || pipeline.error} onClose={dismiss} onSave={save} />}
      {deleting && <Modal open onOpenChange={open => { if (!open && !pipeline.busy) dismiss(); }}
        title={t("Удалить интерес «") + deleting.profile.name + "»?"}
        description={t("Публикации, сохранённые анализы и ручные решения останутся доступны.")}>
        {(conflict || pipeline.error) && <p role="alert">{t(conflict || pipeline.error || "")}</p>}
        <div className="dialog-actions">
          <Button disabled={pipeline.busy} onClick={dismiss}>{t("Отмена")}</Button>
          <Button variant="destructive" disabled={busy} onClick={() => void remove()}>{t("Удалить")}</Button>
        </div>
      </Modal>}
    </section>
  );
}

export function InterestWizard({ profile, isNew, busy, error, onClose, onSave }: {
  profile: InterestProfile;
  isNew: boolean;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onSave: (profile: InterestProfile) => Promise<boolean>;
}) {
  const { t } = useLocale();
  const pipeline = usePipeline();
  const ai = useAI();
  const [step, setStep] = useState(0);
  const [draft, setDraft] = useState(profile);
  const [template, setTemplate] = useState("custom");
  const [contents, setContents] = useState(() => ({
    exclusions: profile.exclusions?.join("\n") ?? "",
    concepts: profile.concepts?.join("\n") ?? "",
    positiveExamples: profile.positiveExamples?.join("\n") ?? "",
    negativeExamples: profile.negativeExamples?.join("\n") ?? "",
  }));
  const [preview, setPreview] = useState<InterestPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [publication, setPublication] = useState("");
  const [previewJob, setPreviewJob] = useState<string | null>(null);
  const [launchError, setLaunchError] = useState(false);
  const [saving, setSaving] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (step > 0) heading.current?.focus(); }, [step]);

  const interest: InterestProfile = {
    ...draft, name: draft.name.trim(), description: draft.description.trim(),
    exclusions: lines(contents.exclusions), concepts: lines(contents.concepts),
    positiveExamples: lines(contents.positiveExamples), negativeExamples: lines(contents.negativeExamples),
  };
  function listError(key: ListField) {
    const list = interest[key] ?? [];
    if (list.length > maxLines) return t("Добавьте до ") + maxLines + t(" строк.");
    if (list.some(line => line.length > fields[key].max)) return t("В каждой строке до ") + fields[key].max + t(" символов.");
    return "";
  }
  const valid = step === 0 ? !!interest.name : step === 1 ? !!interest.description
    : step === 2 ? !listError("exclusions")
      : step === 3 ? listFields.slice(1).every(key => !listError(key)) : true;
  const done = step === steps.length - 1;
  const activeJob = previewJob && ai.state?.job?.id === previewJob ? ai.state.job : null;
  const aiRunning = ai.state?.job?.status === "running";
  const modelUnavailable = !ai.api || ai.state?.routeReady === false;

  function clearPreview() {
    setPreview(null);
    setPreviewError("");
    setPublication("");
    setPreviewJob(null);
    setLaunchError(false);
  }
  function update(patch: Partial<InterestProfile>) {
    setDraft(current => ({ ...current, ...patch }));
    clearPreview();
  }
  function changeText(key: ListField, value: string) {
    setContents(current => ({ ...current, [key]: value }));
    clearPreview();
  }
  async function loadPreview() {
    if (!pipeline.previewInterest) return;
    clearPreview();
    setPreviewBusy(true);
    try {
      setPreview(await pipeline.previewInterest(interest));
    } catch (cause) {
      setPreviewError(cause instanceof Error ? cause.message : "Не удалось подобрать примеры. Попробуйте ещё раз.");
    } finally { setPreviewBusy(false); }
  }
  async function runPreview() {
    setLaunchError(false);
    setPreviewJob(null);
    let id: string | undefined;
    const started = await ai.update(async adapter => {
      const next = await adapter.start([publication], true, undefined, interest);
      id = next.job?.id;
      return next;
    });
    if (started && id) setPreviewJob(id);
    else setLaunchError(true);
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!valid || saving || previewBusy || ai.busy) return;
    if (!done) {
      setStep(step + 1);
      return;
    }
    if (busy) return;
    setSaving(true);
    try { if (await onSave(interest)) onClose(); }
    finally { setSaving(false); }
  }
  function renderListField(key: ListField) {
    const field = fields[key];
    const issue = listError(key);
    return (
      <div key={key} className="interest-wizard-field">
        <label htmlFor={"interest-" + key}>{t(field.label)}</label>
        <textarea id={"interest-" + key} rows={2} value={contents[key]}
          placeholder={field.placeholder.split("\n").map(line => t(line)).join("\n")} maxLength={maxLines * (field.max + 1)}
          aria-invalid={!!issue} aria-describedby={issue ? "interest-error-" + key : undefined}
          onChange={event => changeText(key, event.target.value)} />
        {issue && <span className="interest-error" id={"interest-error-" + key}>{issue}</span>}
      </div>
    );
  }
  return (
    <Modal open onOpenChange={open => { if (!open && !saving) onClose(); }} className="interest-wizard"
      title={isNew ? t("Новый интерес") : t("Изменить интерес")}
      description={t("Укажите тему и примеры материалов, которые хотите видеть в подборке.")}>
      <form onSubmit={event => void submit(event)}>
        <div className="interest-progress">
          <span>{t("Шаг") + " "}{step + 1} {t("из") + " "}{steps.length}</span>
          <progress value={step + 1} max={steps.length} aria-label={t("Шаг мастера интересов")} />
        </div>
        <h3 ref={heading} tabIndex={-1}>{t(steps[step])}</h3>
        {step === 0 && <div className="interest-stage">
          {isNew && <div className="interest-wizard-field">
            <label htmlFor="interest-template">{t("Шаблон темы")}</label>
            <Select id="interest-template" aria-label={t("Шаблон темы")} value={template}
              onChange={event => {
                const value = event.target.value;
                setTemplate(value);
                const selected = templates.find(row => row.name === value);
                if (selected) update({ name: t(selected.name), description: t(selected.description) });
              }}>
              <SelectOption value="custom">{t("Собственная тема")}</SelectOption>
              {templates.map(item => <SelectOption value={item.name} key={item.name}>{t(item.name)}</SelectOption>)}
            </Select>
          </div>}
          <div className="interest-wizard-field">
            <label htmlFor="interest-name">{t("Название интереса")}</label>
            <input id="interest-name" maxLength={80} required value={draft.name} placeholder={t("Например, ремонт и обслуживание автомобилей")}
              onChange={event => update({ name: event.target.value })} />
          </div>
        </div>}
        {step === 1 && <div className="interest-stage">
          <p>{t("Какие новости важны? Что хочется изучать и сохранять?")}</p>
          <div className="interest-wizard-field">
            <label htmlFor="interest-description">{t("Описание интереса")}</label>
            <textarea id="interest-description" rows={5} maxLength={500} required value={draft.description}
              placeholder={t("Хочу узнавать о новых моделях и способах их запуска дома.")}
              onChange={event => update({ description: event.target.value })} />
          </div>
        </div>}
        {step === 2 && <div className="interest-stage">
          <p>{t("Укажите темы или ситуации, которые стоит пропускать. Одна фраза на строку.")}</p>
          {renderListField("exclusions")}
        </div>}
        {step === 3 && <div className="interest-stage">
          <p>Необязательные примеры помогают уточнить границы интереса. По одному на строку.</p>
          {renderListField("concepts")}
          {renderListField("positiveExamples")}
          {renderListField("negativeExamples")}
        </div>}
        {step === 4 && <div className="interest-stage" aria-busy={previewBusy}>
          <p>{t("Поиск примеров использует текст уже собранных публикаций и работает локально.")}</p>
          {!pipeline.previewInterest ? <p role="status">{t("Предпросмотр публикаций сейчас недоступен.")}</p> :
            <Button type="button" disabled={previewBusy || ai.busy} onClick={() => void loadPreview()}>
              {previewBusy ? t("Подбираем примеры…") : t("Посмотреть примеры")}
            </Button>}
          {previewError && <p role="alert" className="interest-error">{previewError}</p>}
          {preview && !preview.sampled && <p role="status">{t("Публикаций пока нет. Можно сохранить интерес и проверить его после сбора.")}</p>}
          {preview && preview.sampled > 0 && <>
            <p role="status">{t("Публикаций в выборке ·") + " "}{preview.sampled}</p>
            <div className="interest-preview-groups">
              {[
                { label: t("Ближе по тексту"), publications: preview.stronger, empty: t("Явных совпадений по тексту нет.") },
                { label: t("Слабые совпадения"), publications: preview.weaker, empty: t("Слабых совпадений в выборке нет.") },
              ].map(group => <fieldset key={group.label}>
                <legend>{group.label}</legend>
                {group.publications.length === 0 && <p>{group.empty}</p>}
                {group.publications.map(item => <label className="interest-preview-item" key={item.id}>
                  <input type="radio" name="interest-ai-preview" value={item.id}
                    disabled={item.aiAllowed === false || aiRunning || ai.busy}
                    checked={publication === item.id}
                    onChange={() => { setPublication(item.id); setPreviewJob(null); setLaunchError(false); }} />
                  <span>{item.title}{item.aiAllowed === false && <small>{t("Доступно для чтения")}</small>}</span>
                </label>)}
              </fieldset>)}
            </div>
            <div className="interest-ai-preview">
              <p>{modelUnavailable ? t("AI-маршрут недоступен. Проверьте подключение в AI Control Center.")
                : t("Можно проверить одну публикацию через AI. Действуют текущие разрешения и лимиты.")}</p>
              {!modelUnavailable && ai.state?.settings.mode !== "ollama" && (
                <p>{t("При облачном анализе провайдер может получить текст публикации и черновик интереса.")}</p>
              )}
              <Button type="button" disabled={!publication || modelUnavailable || ai.busy || !!aiRunning || busy}
                onClick={() => void runPreview()}>{t("Проверить через AI")}</Button>
              {launchError && <p role="alert" className="interest-error">{ai.error || t("Не удалось запустить проверку.")}</p>}
              {activeJob?.status === "running" && <p role="status">{t("AI проверяет публикацию…")}</p>}
              {activeJob?.status === "waiting" && <p role="status">{activeJob.error || t("Проверка ожидает маршрут.")}</p>}
              {activeJob?.error && activeJob.status !== "waiting" && <p role="alert" className="interest-error">{t(activeJob.error)}</p>}
              {activeJob?.preview && <div role="status" className="interest-preview-result">
                <strong>{t("Оценка AI")}{activeJob.preview.score == null ? "" : " · " + activeJob.preview.score + "/100"}</strong>
                {activeJob.preview.interestName && <p>{t("Интерес ·") + " "}{activeJob.preview.interestName}</p>}
                {activeJob.preview.safe ? <><p>{activeJob.preview.summary}</p><p>{activeJob.preview.reason}</p></> :
                  <p>{t("Модель не смогла обосновать оценку по доступному тексту.")}</p>}
              </div>}
            </div>
          </>}
        </div>}
        {done && <div className="interest-stage">
          <div className="interest-recap"><strong>{interest.name}</strong><p>{interest.description}</p></div>
          <label className="interest-wizard-check"><input type="checkbox" checked={draft.enabled}
            onChange={event => update({ enabled: event.target.checked })} /> {t("Включить интерес")}</label>
          <div className="interest-wizard-field">
            <label htmlFor="interest-priority">{t("Важность")}</label>
            <Select id="interest-priority" aria-label={t("Важность")} value={draft.priority}
              onChange={event => update({ priority: event.target.value as InterestProfile["priority"] })}>
              <SelectOption value="low">{t("Низкая")}</SelectOption>
              <SelectOption value="medium">{t("Обычная")}</SelectOption>
              <SelectOption value="high">{t("Высокая")}</SelectOption>
            </Select>
          </div>
          <p>{t("Интерес будет учитываться в следующих анализах. Для собранных публикаций можно запустить повторную оценку вручную.")}</p>
          {error && <p role="alert" className="interest-error">{t(error)}</p>}
        </div>}
        <footer className="interest-wizard-actions">
          <Button type="button" variant="ghost" disabled={saving} onClick={onClose}>{t("Отмена")}</Button>
          <div>
            {step > 0 && <Button type="button" disabled={saving || previewBusy || ai.busy}
              onClick={() => setStep(step - 1)}>{t("Назад")}</Button>}
            <Button type="submit" variant="default"
              disabled={!valid || saving || previewBusy || ai.busy || (done && busy)}>
              {done ? (saving ? t("Сохраняем…") : t("Сохранить интерес")) : t("Далее")}
            </Button>
          </div>
        </footer>
      </form>
    </Modal>
  );
}
