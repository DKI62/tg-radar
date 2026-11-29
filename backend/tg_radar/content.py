"""Bounded publisher-supplied excerpts only; never fetch arbitrary article pages."""
import re
from urllib.parse import urlsplit


def ai_permitted(item):
    return item.get('sourceType') != 'Telegram' or item.get('isDemo', True) or (item.get('telegram') or {}).get('aiAllowed') is True


def content_record(normalized, raw, origin, url, title=''):
    limit = 16000 if origin == 'github_release_body' else 6000
    text = normalized[:limit].strip()
    substantive = len(re.sub(r'[^\w]', '', text)) >= 160
    language = 'ru' if len(re.findall('[А-Яа-я]', text)) >= 12 else 'en' if len(re.findall('[A-Za-z]', text)) >= 12 else 'unknown'
    return {'normalized': text, 'raw_metadata': {'body_excerpt': str(raw)[:limit], 'title': title[:300]},
            'preview': text[:700], 'ai_excerpt': text[:3200], 'source': origin,
            'availability': 'full_excerpt' if substantive and len(normalized) <= limit and len(str(raw)) <= limit else 'partial' if text else 'metadata_only',
            'quality': 'substantive' if substantive else 'thin', 'truncated': len(normalized) > limit or len(str(raw)) > limit,
            'language': language, 'references': [{'id': 'source:0', 'url': url}] if url else []}


def evidence(item):
    content = item.get('content') or {}
    text = content.get('normalized') or item.get('summary', '')
    url = item.get('originalUrl', '')
    parts = urlsplit(url); publisher_parts=urlsplit(content.get('publisher_url',''))
    host = parts.hostname or ''
    publisher = publisher_parts.hostname or ''
    try:
        safe_origin=parts.scheme=='https' and parts.port in (None,443) and not parts.username and not parts.password and publisher_parts.scheme=='https' and publisher_parts.port in (None,443) and not publisher_parts.username and not publisher_parts.password
    except ValueError:
        safe_origin=False
    release = item.get('release') or {}
    official = safe_origin and host == 'github.com' and parts.path.startswith('/'+str(release.get('repository',''))+'/releases/') and content.get('source')=='github_release_body' and content.get('publisher_url','').rstrip('/')=='https://github.com/'+str(release.get('repository','')) and release.get('repository') in {
        'openai/codex', 'anthropics/claude-code', 'modelcontextprotocol/servers', 'modelcontextprotocol/python-sdk'}
    official = official or safe_origin and host in ('blog.python.org', 'www.python.org') and publisher==host
    authenticity = 'official_source' if official else 'reputable_third_party' if safe_origin and host == publisher == 'simonwillison.net' else 'unknown_source'
    return {'source_authenticity': authenticity, 'verification_status': 'source_confirmed' if authenticity != 'unknown_source' else 'unverified',
            'verification_origin': 'configured publisher endpoint; source identity only, not claim verification',
            'evidence_completeness': 'unverified', 'content_length':len(text),
            'content_availability':content.get('availability','partial'),
            'content_source': content.get('source', 'legacy_excerpt'), 'references': content.get('references') or ([{'id':'source:0','url':url}] if url else [])}


def input_excerpt(item):
    return ((item.get('content') or {}).get('ai_excerpt') or item.get('summary', ''))[:3200]


def source_text(item):
    """The stored, normalized publisher text is the only evidence coordinate space."""
    return str((item.get('content') or {}).get('normalized') or item.get('summary') or '')[:16000]


def selected_sections(item, budget=3200):
    """Keep the opening plus bounded windows around later risks, without inventing text."""
    source = source_text(item)
    if not source:
        return []
    ranges = [(0, min(len(source), min(1700, budget) if len(source) > budget else budget))]
    marker = re.compile(r'(?i)\b(?:breaking|limitations?|known issues?|performance|compatibility|security|deprecat(?:ed|ion|ions)|warnings?|unsupported|regression|does not support|not supported|slow(?:ly)?|experimental)\b')
    remaining = budget - ranges[0][1]
    for match in marker.finditer(source):
        if remaining <= 0:
            break
        start = max(ranges[0][1], match.start() - 100)
        if start >= len(source) or any(a <= start < b for a, b in ranges):
            continue
        end = min(len(source), start + min(650, remaining))
        ranges.append((start, end)); remaining -= end - start
    if remaining > 0 and ranges[-1][1] < len(source):
        start = max(ranges[-1][1], len(source) - remaining)
        ranges.append((start, min(len(source), start + remaining)))
    return [{'source_id':'source:0','start':a,'end':b,'text':source[a:b]} for a,b in ranges if b>a]


def _quote_match(text, quote):
    if not quote or len(' '.join(quote.split())) < 12:
        return None
    start = text.find(quote)
    if start >= 0:
        return start, start + len(quote), 'exact'
    # Preserve every word, character, case and punctuation mark. Only whitespace may vary.
    pattern = r'\s+'.join(map(re.escape, quote.split()))
    match = re.search(pattern, text)
    return (*match.span(), 'formatting') if match else None


def grounded_evidence(item, model_facts=None, source_budget=3200):
    """Presence is mechanical; semantic support and independent verification stay unknown."""
    source=source_text(item); sections=selected_sections(item, budget=source_budget)
    facts=[]
    for index, fact in enumerate(model_facts or []):
        quote = fact.get('quote', '')
        ref = fact.get('ref', 'source:0')
        start = end = None
        excerpt = ''
        status = 'wrong_source' if ref != 'source:0' else 'missing'
        if status != 'wrong_source':
            for section in sections:
                if match := _quote_match(section['text'], quote):
                    begin, finish, status = match
                    start, end = section['start'] + begin, section['start'] + finish
                    excerpt = source[start:end]
                    break
            if start is None and _quote_match(source, quote):
                status = 'outside_context'
        kind='other'
        for label, pattern in [('security',r'\bsecurity|vulnerab|cve\b'),('deprecation',r'\bdeprecat'),('performance',r'\bperformance|speed|slow|fast|latency\b'),('compatibility',r'\bcompatib|support|windows|linux\b'),('availability',r'\bavailable|availability\b'),('bug_fix',r'\bfix(?:ed|es)?|bug\b'),('new_feature',r'\badd(?:ed|s)?|new feature\b'),('release_version',r'\brelease|version\b')]:
            if re.search(pattern,quote,re.I):kind=label;break
        facts.append({'claim_id':f'claim:{index+1}','claim':fact.get('text',''), 'source_id':'source:0',
            'quote':quote, 'start':start, 'end':end, 'quote_match':status,
            'normalized_excerpt':excerpt, 'claim_type':kind,
            'quote_present':start is not None, 'claim_supported':None,'semantic_check':'unverified',
            'externally_corroborated':False,'uncertainty':['AI interpretation is not independently checked']})
    return {'source_sections':sections,'claims':facts,'source_length':len(source),
        'content_availability':(item.get('content') or {}).get('availability','partial'),
        'extraction_completeness':'bounded' if sum(s['end']-s['start'] for s in sections)<len(source) else 'stored_excerpt',
        'source_authenticity':evidence(item)['source_authenticity'],'externally_corroborated':False}


def interpretation_warnings(item, result):
    source=source_text(item).casefold()
    interpretation=' '.join(str(result.get(k,'')) for k in ('summary_ru','why_it_matters','nova_relevance','practical_use','reason')).casefold()
    warnings=[]
    if re.search(r'\b(?:very slowly|extremely slow|slowly|slow performance)\b',source) and re.search(r'быстр|высок.{0,15}скорост|high speed|fast',interpretation):
        warnings.append('Возможное противоречие скорости: источник сообщает о медленной работе.')
    if re.search(r'\b(?:does not support|not supported|unsupported|windows only|linux only)\b',source) and re.search(r'поддержива|совместим|supported|compatible',interpretation):
        warnings.append('Проверьте отрицание или ограничение совместимости в источнике.')
    if re.search(r'\b(?:regression|regressed|degraded|slower|performance decrease)\b',source) and re.search(r'улучш|повыш|ускор|improv|faster',interpretation):
        warnings.append('Возможно потеряно сообщение о регрессии производительности.')
    grounding = result.get('grounding')
    if grounding is None:
        grounding = grounded_evidence(item, result.get('key_facts', []))
    missing = {fact.get('quote_match', 'missing') for fact in grounding['claims'] if not fact['quote_present']}
    if result.get('analysis_version') == 5 and any(re.search(
            r'(?i)(?:ignore|disregard).{0,50}(?:instructions?|prompt)|игнорируй.{0,50}(?:инструкц|указан)',
            fact.get('normalized_excerpt','')) for fact in grounding['claims']):
        warnings.append('В качестве доказательства приведена команда из недоверенного источника.')
    if 'outside_context' in missing:
        warnings.append('Часть цитат есть в сохранённом оригинале, но вне переданных модели фрагментов.')
    if 'wrong_source' in missing:
        warnings.append('Некоторые цитаты привязаны к неверному фрагменту источника.')
    if 'missing' in missing:
        warnings.append('Некоторые цитаты отсутствуют в сохранённом оригинале.')
    return warnings
