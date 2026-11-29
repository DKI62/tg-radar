import { useLocale } from "@/i18n/locale";
import type { Discovery } from '@/types/domain';
import { SourceLink } from '@/components/common/SourceLink';
export function TelegramPost({item}:{item:Discovery}) {
  const { language, t } = useLocale();
  const post=item.telegram;
  if(!post)return null;
  return <section className="telegram-post" aria-label={t("Содержимое Telegram-публикации")}>
    <h3>{post.groupedId?`Альбом · ${post.messageIds.length} сообщений`:t("Исходная публикация")}</h3>
    {post.linkOnly&&<p className="amber-text">{t("Пост содержит только ссылку. Текст внешней статьи не получен; ссылка не считается содержимым статьи.")}</p>}
    {post.messages.map(message=><div className="telegram-message" key={message.id}>
      {message.mediaType&&<p className="muted">{message.mediaType==='MessageMediaPhoto'?t("Изображение"):message.mediaType==='MessageMediaDocument'?t("Медиафайл"):t("Вложение")} {t("· файл не скачивался")}</p>}
      {!!message.forward&&<p className="muted">{t("Пересланная публикация")}</p>}
      {message.text?<div className="telegram-text">{message.text}</div>:<p className="muted">{t("Сообщение без текста и подписи.")}</p>}
      {message.editedAt&&<p className="muted">{t("Изменено") + " "}{new Date(message.editedAt).toLocaleString(language)}</p>}
    </div>)}
    {!post.aiAllowed&&<p className="muted">{t("Режим чтения исходного текста. AI-анализ для этой публикации не выполняется.")}</p>}
    {item.originalUrl&&<SourceLink href={item.originalUrl} text={t("Первоисточник в Telegram")}/>}
  </section>;
}
