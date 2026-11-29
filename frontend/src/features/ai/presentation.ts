import type { Discovery, Language } from '@/types/domain';
import { translate } from '@/i18n/locale';
import type { SavedAnalysis } from '@/bridge/ai';
export const scoreLabels = [['relevance','Релевантность'],['practicality','Практичность'],['novelty','Новизна'],['substance','Содержательность'],['project_value','Польза проектам']] as const;
export const routeLabels:Record<string,string>={digest:'В дайджесте',review:'На проверку',watch:'Отложено',archive:'В архиве'};
export function selectedForDigest(x:Discovery) {
  return !x.processed&&x.digestSelected&&!['exclude','review','later'].includes(x.digestDecision??'')&&!['archived','rejected','needs_review','deferred'].includes(x.reviewStatus);
}
export function utilityScore(x:Discovery) {
  return x.pipeline?.stale_input?undefined:x.pipeline?.provenance?.quality?.routing_score??x.pipeline?.provenance?.utility?.score??undefined;
}
export function publicationStatus(x:Discovery,jobStatus=x.pipeline?.status) {
  if(['archived','rejected'].includes(x.reviewStatus)||x.digestDecision==='exclude')return 'В архиве';
  if(jobStatus==='waiting_for_route')return 'Требуется AI-маршрут';
  if(['analyzing','validating','enriching'].includes(jobStatus??''))return 'Анализируется';
  if(jobStatus==='failed'||x.aiError)return 'Ошибка AI · Исходник сохранён';
  if(selectedForDigest(x))return 'В дайджесте';
  if(['queued','paused'].includes(jobStatus??''))return 'В очереди';
  if(x.reviewStatus==='deferred'||x.digestDecision==='later')return 'Отложено';
  if(x.reviewStatus==='needs_review'||x.digestDecision==='review')return 'На проверку';
  if(x.pipeline?.provenance?.utility&&!x.pipeline.stale_input)return 'Ответ AI · выводы не проверены';
  return 'Новая';
}
export function compactSummary(item:Discovery,saved?:SavedAnalysis|null,language:Language="ru") {
  const current=saved&&!saved.stale&&!item.pipeline?.stale_input&&saved.schema_version>=4;
  const result=current?saved.result:null;
  const provenance=!item.pipeline?.stale_input?item.pipeline?.provenance:undefined;
  const restricted=!!item.telegram&&!item.telegram.aiAllowed;
  const allowed=!restricted&&(result?result.quality?.summary_allowed:provenance?.quality?.summary_allowed);
  const ai=result??provenance?.ai_interpretation;
  const interpretationAllowed=result?result.quality?.interpretation_allowed??!result.assumptions:!!ai?.why_it_matters;
  const excerpt=(item.telegram?.linkOnly?'Пост содержит только ссылку. Текст внешней статьи не получен.':item.content?.normalized||item.summary||'Текст отсутствует. Откройте первоисточник.').replace(/\s+/g,' ').trim();
  const demo=!!item.isDemo && !!ai?.demo_summary_en;
  const why=(result?.analysis_version===5?result.reason:ai?.why_it_matters)??'';
  return {isAI:!!(allowed&&ai?.summary_ru),
    text:allowed&&ai?.summary_ru?(demo&&language==='en'?ai.demo_summary_en!:ai.summary_ru):excerpt.slice(0,600)+(excerpt.length>600?'…':''),
    why:allowed&&interpretationAllowed?(demo?translate(language,why):why):'',
    checks:allowed&&interpretationAllowed?ai?.verification_needed?.slice(0,2)??[]:[]};
}
