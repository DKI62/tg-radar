"""Conservative signals, never a claim of semantic verification."""
import re
from ..content import source_text
from .intelligence_contract import LEAN_VERSION, LEAN_WEIGHTS, WEIGHTS, calculate, lean_utility

POLICY_VERSION = 4


def assess(item, result):
    source = source_text(item).casefold()
    lean = result.get('analysis_version') == LEAN_VERSION
    interpretation = ' '.join(str(result.get(k, '')) for k in ('summary_ru','why_it_matters','nova_relevance','practical_use','practical_actions','key_facts','score_reasons','reason')).casefold()
    reasons = []
    adjusted = dict(result['scores'])
    score_limits = {}

    def cap(key, maximum, reason):
        if adjusted[key] > maximum:
            adjusted[key] = maximum
            score_limits.setdefault(key, []).append(reason)
    claims = result['grounding']['claims']
    warnings = result['grounding'].get('warnings', [])
    missing_citation = not any(c['quote_present'] for c in claims)
    if lean:
        if missing_citation:
            reasons.append('В переданном фрагменте нет подтверждённой цитаты.')
    else:
        sections = result['grounding'].get('source_sections')
        score_source = source if sections is None else ' '.join(s['text'] for s in sections).casefold()
        source_terms = set(re.findall(r'[a-zа-яё0-9_.-]{5,}', score_source))
        unsupported_scores = []
        for key, value in adjusted.items():
            reason_terms = set(re.findall(r'[a-zа-яё0-9_.-]{5,}', result['score_reasons'][key].casefold()))
            if value >= 85 and not (reason_terms & source_terms):
                cap(key, 70, 'Обоснование высокой оценки не привязано к исходному тексту.')
                unsupported_scores.append(key)
        if unsupported_scores:
            reasons.append('Высокие оценки без конкретной привязки объяснения к исходному тексту ограничены для маршрутизации: '+', '.join(unsupported_scores)+'.')
        if missing_citation:
            reasons.append('Высокие оценки не сопровождаются найденной цитатой; смысловая связь не проверена.')
            for key in adjusted:
                cap(key, 70, 'Ни одна цитата не подтверждена в переданных фрагментах.')
    risky_lockfile = bool(re.search(r'\b(?:delete|remove|удал\w*)\b.{0,100}\b(?:uv\.lock|lockfile|lock file)\b|\b(?:uv\.lock|lockfile|lock file)\b.{0,100}\b(?:delete|remove|удал\w*)\b', source + ' ' + interpretation, re.I))
    if risky_lockfile:
        reasons.append('Удаление lock-файла — контекстное действие с риском; безопасность и условия применения не подтверждены.')
        if not lean:
            cap('practicality', 50, 'Условия безопасного удаления lock-файла не подтверждены.')
    ultrathink = 'claude_code_disable_ultrathink' in source
    invented_ultrathink = ultrathink and bool(re.search(r'ускор|быстр|сниж\w*\s+задерж|оптимизац|латентност|speed|faster|latency|optimi[sz]', interpretation, re.I))
    if invented_ultrathink:
        reasons.append('Возможное неподтверждённое объяснение ULTRATHINK: источник описывает отключение ключевого слова.')
    summary = result.get('summary_ru', '').casefold()
    identifiers = {s.rstrip('._-') for s in re.findall(r'[a-z0-9][a-z0-9_.-]{2,}', summary)}
    source_identifiers = {s.rstrip('._-') for s in re.findall(r'[a-z0-9][a-z0-9_.-]{2,}', source)}
    summary_anchor = bool((identifiers & source_identifiers) - {'the','and','for','with','from','this','that','www','http','https','com'})
    missing_tokens = bool(re.search(r'токен|\btokens?\b', summary) and not re.search(r'токен|\btokens?\b', source))
    unsupported_reciprocity = bool(re.search(r'взаимн|\bmutual|\breciprocal', summary) and not re.search(r'\bmutual|\breciprocal|взаимн', source))
    if not summary_anchor:
        reasons.append('В пересказе нет идентификатора, который можно сопоставить с исходным фрагментом.')
    if missing_tokens:
        reasons.append('Упоминание токенов в пересказе отсутствует в исходном фрагменте.')
    if unsupported_reciprocity:
        reasons.append('Взаимное предоставление не подтверждено исходным фрагментом.')
    speed_conflict = bool(re.search(r'\b(?:very slowly|extremely slow|slowly|slow performance)\b',source) and re.search(r'быстр|высок.{0,15}скорост|\b(?:fast|faster|high speed)\b',interpretation))
    if speed_conflict:
        reasons.append('Возможная инверсия низкой скорости; требуется проверка источника.')
    reasons.extend(warnings)
    incomplete = len(source.strip()) < (1 if lean else 100) or result.get('source_completeness') == 'insufficient' or result.get('verdict') == 'insufficient_information'
    incomplete = incomplete or (lean and result['grounding'].get('content_availability') in ('metadata_only','link_only'))
    if incomplete:
        reasons.append('Исходных сведений недостаточно для надёжного пересказа.')
        if not lean:
            for key in adjusted:
                cap(key, 50, 'Недостаточно исходных сведений.')
    # Advice and summary are separate surfaces. A risky recommendation does not
    # invalidate a neutral source summary; a risk inside the summary still does.
    summary_risk = bool(re.search(r'удал\w*.{0,100}(?:uv\.lock|lock.?file)|(?:uv\.lock|lock.?file).{0,100}удал',summary))
    summary_speed = speed_conflict and bool(re.search(r'быстр|высок.{0,15}скорост|\bfast',summary))
    summary_ultrathink = invented_ultrathink and bool(re.search(r'ускор|быстр|латентност|оптимизац|speed|latency',summary))
    summary_allowed = not (summary_risk or summary_ultrathink or summary_speed or missing_tokens or unsupported_reciprocity or missing_citation or result.get('contradictions') or result.get('source_only_fallback') or incomplete)
    if lean and (risky_lockfile or invented_ultrathink or speed_conflict or warnings):
        summary_allowed = False
    interpretation_allowed=summary_allowed and not (risky_lockfile or invented_ultrathink or speed_conflict or warnings or result.get('assumptions'))
    if result.get('assumptions'):
        reasons.append('Модель указала наличие предположений; отдельная практическая интерпретация скрыта.')
    if not summary_allowed and not reasons:
        reasons.append('AI сообщает о предположениях или необходимости показа исходного материала.')
    # This gate catches a limited set of risks, not arbitrary hallucinations.
    return {'policy_version': POLICY_VERSION, 'semantic_verification':'unverified',
            'summary_allowed':summary_allowed, 'interpretation_allowed':interpretation_allowed, 'safe_fallback':not summary_allowed,
            'reasons':reasons, 'adjusted_scores':adjusted, 'routing_score':lean_utility(adjusted) if lean else calculate(adjusted),
            'score_support':'unverified', 'score_limits':score_limits, 'weights':LEAN_WEIGHTS if lean else WEIGHTS}
