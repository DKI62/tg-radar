import { useLocale } from "@/i18n/locale";
import { useEffect, useState, type FormEvent } from 'react';
import { Send, RefreshCw, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { SourceLink } from '@/components/common/SourceLink';
import { useStore } from '@/app/store';
import { telegramApi, type TelegramAction, type TelegramState } from '@/bridge/telegram';

export function TelegramSettings() {
  const { t } = useLocale();
  const {storage,refreshData}=useStore();
  const [state,setState]=useState<TelegramState|null>(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [query,setQuery]=useState('');
  useEffect(()=>{let active=true;if(storage==='sqlite')void telegramApi().then(a=>a.state()).then(s=>{if(active)setState(s);}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[storage]);
  const run=async(action:TelegramAction)=>{
    setBusy(true);setError('');
    try {const api=await telegramApi();let next=await api.action(action);if((action.action==='connect'||action.action==='sign_in'||action.action==='password')&&next.phase==='connected')next=await api.action({action:'channels'});setState(next);await refreshData?.();}
    catch(e){setError(e instanceof Error?e.message:'Не удалось подключить Telegram.');}
    finally{setBusy(false);}
  };
  const credentials=(e:FormEvent<HTMLFormElement>)=>{
    e.preventDefault();const form=e.currentTarget;const data=new FormData(form);
    const action:TelegramAction={action:'send_code',apiId:Number(data.get('apiId')),apiHash:String(data.get('apiHash')),phone:String(data.get('phone'))};
    form.reset();void run(action);
  };
  return <section className="settings-group telegram-settings" aria-label={t("Подключение Telegram")}>
    <div className="telegram-heading"><Send size={22}/><div><h2>Telegram</h2><p>{t("Ваши каналы. Полный доступный текст — прямо в Reader.")}</p></div><span className="status-pill">{state?.phase==='connected'?t("Подключён"):state?.savedSession?t("Сессия сохранена"):!state && storage==='sqlite' && !error?t("Проверка состояния"):t("Не подключён")}</span></div>
    <p className="muted">{t("TG Radar — неофициальный клиент Telegram API. Читает только выбранные доступные каналы, не подписывается и не отправляет сообщения.")}</p>
    {storage!=='sqlite'?<p>{t("Подключение аккаунта доступно в Windows desktop-приложении.")}</p>:<>
      {error&&<p role="alert" className="source-error">{t(error)}</p>}
      {busy&&<p role="status">{t("Ожидаем Telegram…")}</p>}
      {state&&!state.available&&<p role="alert">{t("Требуется Telethon 1.45.0. Установите зависимости проекта и перезапустите приложение.")}</p>}
      {state?.phase==='connected'?<>
        <p><ShieldCheck size={16}/> {state.account?.name}{state.account?.username?` · @${state.account.username}`:''}{t(". Сессия защищена Windows DPAPI.")}</p>
        <div className="ai-actions"><Button disabled={busy} onClick={()=>void run({action:'channels'})}><RefreshCw size={16}/>{t("Обновить каналы")}</Button><Button disabled={busy} onClick={()=>void run({action:'disconnect'})}>{t("Отключить аккаунт")}</Button></div>
        <label>{t("Найти канал")}<input value={query} onChange={e=>setQuery(e.target.value)} placeholder={t("Название или username")}/></label>
        <div className="telegram-channels">{state.channels.filter(c=>(c.title+' '+(c.username??'')).toLowerCase().includes(query.toLowerCase())).map(c=><div className="telegram-channel" key={c.id}>
          <label><input type="checkbox" disabled={busy} checked={c.selected} onChange={e=>void run({action:'select',channelId:c.id,enabled:e.target.checked,aiAllowed:c.aiAllowed})}/><span><strong>{c.title}</strong><small>{c.username?`@${c.username} · `:''}ID {c.id}</small></span></label>
          {c.selected&&<label className="telegram-permission"><input type="checkbox" disabled={busy} checked={c.aiAllowed} onChange={e=>void run({action:'select',channelId:c.id,enabled:true,aiAllowed:e.target.checked})}/>{t("Подтверждено разрешение авторов на AI-обработку этого канала")}</label>}
        </div>)}</div>
        {!state.channels.length&&<p>{t("Доступных каналов нет. Подпишитесь на нужные каналы в официальном клиенте и обновите список.")}</p>}
        <p className="muted">{t("Без разрешения на AI исходные посты доступны для чтения и ручного обзора. Защищённые и пересланные публикации анализу не передаются.")}</p>
      </>:state?.phase==='code'?<form onSubmit={e=>{e.preventDefault();const f=e.currentTarget;const code=String(new FormData(f).get('code'));f.reset();void run({action:'sign_in',code});}}><label>{t("Код Telegram")}<input name="code" inputMode="numeric" autoComplete="one-time-code" required autoFocus/></label><Button type="submit" disabled={busy}>{t("Подтвердить код")}</Button></form>:state?.phase==='password'?<form onSubmit={e=>{e.preventDefault();const f=e.currentTarget;const password=String(new FormData(f).get('password'));f.reset();void run({action:'password',password});}}><label>{t("Пароль двухэтапной проверки")}<input name="password" type="password" autoComplete="off" required autoFocus/></label><Button type="submit" disabled={busy}>{t("Войти с 2FA")}</Button></form>:<>
        {state?.savedSession&&<Button disabled={busy} onClick={()=>void run({action:'connect'})}>{t("Восстановить подключение")}</Button>}
        <p>{t("Получите собственные API ID и API Hash в разделе API development tools на") + " "}<SourceLink href="https://my.telegram.org" text="my.telegram.org"/>{t(". Вводите данные только здесь, не в чате.")}</p>
        <form onSubmit={credentials} autoComplete="off"><div className="telegram-fields"><label>API ID<input name="apiId" type="number" min="1" required/></label><label>API Hash<input name="apiHash" type="password" minLength={32} maxLength={32} autoComplete="off" required/></label><label>{t("Номер телефона")}<input name="phone" type="tel" placeholder="+7…" autoComplete="off" required/></label></div><Button type="submit" disabled={busy||!state?.available}>{t("Получить код")}</Button></form>
      </>}
      {(state?.phase==='code'||state?.phase==='password')&&<Button disabled={busy} onClick={()=>void run({action:'cancel_login'})}>{t("Начать вход заново")}</Button>}
    </>}
  </section>;
}
