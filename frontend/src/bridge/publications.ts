import {resolveBridge} from './adapter';
import type {Discovery} from '@/types/domain';
import type {DataSnapshot} from './data';
export type PublicationScope='all'|'review'|'archive'|'selected';
export type PublicationOperation='preview'|'delete'|'archive'|'restore'|'reset'|'export';
export interface PublicationRequest {scope:PublicationScope;operation:PublicationOperation;ids?:string[];token?:string;confirm?:boolean;days?:number;offset?:number;limit?:number}
export interface PublicationReply {count:number;protected:number;analyses:number;jobs:number;notes:number;token:string;backup?:string;snapshot?:DataSnapshot;items?:Discovery[];nextOffset?:number|null}
export async function managePublications(request:PublicationRequest):Promise<PublicationReply>{
  await resolveBridge(10000);const api=window.pywebview?.api;
  if(!api?.manage_publications)throw new Error('Обновите desktop-приложение для управления публикациями.');
  const reply=await api.manage_publications(request);if(!reply.ok)throw new Error(reply.error.message);return reply.data;
}
