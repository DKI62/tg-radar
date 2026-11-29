import { useLocale } from "@/i18n/locale";
import { useState, type FormEvent } from "react";
import { ArrowUpRight, Folder, Plus } from "lucide-react";
import type { CollectionRecord } from "@/bridge/data";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { Menu, MenuItem } from "@/components/ui/menu";
import { useStore } from "@/app/store";

export function Collections({ rows, open }: { rows: CollectionRecord[]; open: (id: string) => void }) {
  const { t } = useLocale();
  const { dispatch, saving } = useStore();
  const [editor, setEditor] = useState<CollectionRecord | "new" | null>(null);
  const [name, setName] = useState("");
  const [remove, setRemove] = useState<CollectionRecord | null>(null);
  function edit(row: CollectionRecord | "new") {
    setName(row === "new" ? "" : row.name);
    setEditor(row);
  }
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editor || !name.trim() || saving) return;
    dispatch({ type: "collection_save", collection: editor === "new" ? undefined : editor.id, name: name.trim() });
    setEditor(null);
  }
  return <main className="page-scroll product-page collection-library">
    <header className="product-heading">
      <h1>{t("Коллекции")}</h1>
      <Button variant="default" onClick={() => edit("new")} disabled={saving}><Plus size={17}/>{t("Создать коллекцию")}</Button>
    </header>
    {rows.length ? <ul className="library-rows">
      {rows.map(row => <li key={row.id}>
        <button className="library-open" onClick={() => open(row.id)}>
          <Folder size={19} aria-hidden="true"/><strong>{row.name}</strong>
          <span>{row.realCount} {t("публ.")}</span><ArrowUpRight size={16} aria-hidden="true"/>
        </button>
        <Menu label={t("Действия коллекции ") + row.name}>
          <MenuItem onSelect={() => edit(row)}>{t("Переименовать")}</MenuItem>
          <MenuItem onSelect={() => setRemove(row)}>{t("Удалить коллекцию")}</MenuItem>
        </Menu>
      </li>)}
    </ul> : <section className="library-empty">
      <Folder size={28} aria-hidden="true"/><h2>{t("Коллекций пока нет")}</h2>
      <p>{t("Создайте коллекцию и сохраняйте в неё публикации из Reader.")}</p>
    </section>}
    <Modal open={editor !== null} onOpenChange={open => { if (!open) setEditor(null); }}
      title={editor === "new" ? t("Новая коллекция") : t("Переименовать коллекцию")} description={t("Укажите название для списка коллекций.")}>
      <form onSubmit={save}>
        <label>{t("Название")}<input autoFocus value={name} maxLength={80} required onChange={event => setName(event.target.value)}/></label>
        <div className="dialog-actions">
          <Button type="button" onClick={() => setEditor(null)}>{t("Отмена")}</Button>
          <Button type="submit" variant="default" disabled={!name.trim() || saving}>{t("Сохранить")}</Button>
        </div>
      </form>
    </Modal>
    <Modal open={remove !== null} onOpenChange={open => { if (!open) setRemove(null); }}
      title={t("Удалить коллекцию?")} description={t("Публикации, заметки и связи с другими коллекциями сохранятся.")}>
      {remove && <p>{remove.name} · {remove.realCount} {t("публ.")}</p>}
      <div className="dialog-actions">
        <Button onClick={() => setRemove(null)}>{t("Отмена")}</Button>
        <Button variant="destructive" disabled={saving} onClick={() => {
          if (!remove) return;
          dispatch({ type: "collection_delete", collection: remove.id });
          setRemove(null);
        }}>{t("Удалить коллекцию")}</Button>
      </div>
    </Modal>
  </main>;
}
