import { resolveBridge } from './adapter';
export interface TelegramChannel { id:number;title:string;username:string|null;selected:boolean;aiAllowed:boolean }
export interface TelegramState { phase:string;account:{name:string;username:string|null}|null;channels:TelegramChannel[];available:boolean;savedSession:boolean }
export type TelegramAction = {action:'connect'|'channels'|'disconnect'|'cancel_login'} | {action:'send_code';apiId:number;apiHash:string;phone:string} | {action:'sign_in';code:string} | {action:'password';password:string} | {action:'select';channelId:number;enabled:boolean;aiAllowed:boolean;backfillDays?:number};
export async function telegramApi() {
  await resolveBridge();
  const api=window.pywebview?.api;
  if(!api?.get_telegram_state || !api.telegram_action) throw new Error('Telegram доступен в desktop-приложении. Перезапустите TG Radar после обновления.');
  return {
    state:async()=>{const r=await api.get_telegram_state!();if(!r.ok)throw new Error(r.error.message);return r.data;},
    action:async(request:TelegramAction)=>{const r=await api.telegram_action!(request);if(!r.ok)throw new Error(r.error.message);return r.data;},
  };
}
