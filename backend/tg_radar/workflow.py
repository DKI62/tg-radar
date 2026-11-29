"""Shared local triage and routing policy. No provider calls or destructive cleanup."""
import hashlib
import json
import re
from .content import source_text

ROUTING_POLICY = 8


def triage(item, excluded=()):
    body = str((item.get('content') or {}).get('normalized') or item.get('summary') or '')
    text = (item.get('title', '') + ' ' + body).casefold()
    technical = bool(re.search(r'\b(?:ai|agents?|mcp|codex|claude|openclaw|hermes|llm|python|sdk|api|github|security|cve|breaking|release|model|ollama)\b|нейросет|модел[ьи]|агент|уязвим|обновлен|автоматизац', text))
    # Specific changes, code or implementation detail protect sponsored technical posts.
    substance = bool(re.search(r'\b(?:sdk|api|mcp|cve-\d|breaking|inference|benchmark|aiogram|github\.com|pip install|uv add)\b|лайвкод|обрабатыва.{0,12}команд|поддержк|интеграц|исходн.{0,12}код|исправл|уязвим|верси[яи]|контекст.{0,10}(?:окн|токен)', body, re.I))
    explicit = next((s for s in excluded if s.casefold() in text), None)
    spam = re.search(r'купить рекламу|продаж[аи] реклам|рекламны[ех] размещени|размещени[ея] рекламы|прайс на рекламу|buy ad space|advertis(?:ing|ement) slots|реферальн.{0,20}(?:бонус|ссылк)|реферал.{0,15}(?:заработ|доход)|referral (?:spam|bonus)', text)
    contest = re.search(r'розыгрыш|конкурс|giveaway|win prizes|студенческ', text) and re.search(r'приз|подар|победител|розыгрыш|мтс|mts|giveaway|prizes', text)
    ad = re.search(r'#реклама|реклама\b|промокод|скидк|sponsored|advertisement', text)
    course = re.search(r'\b(?:вебинар\w*|марафон\w*|фотосесси\w*|курс(?:ы|ов|а|е|у|ом)?|webinar|bootcamp)\b',(item.get('title','')+' '+body[:450]).casefold()) and re.search(r'регистр|запис[ьи]|промокод|приглаша|скидк|заброни|билет|купить|join|sign up',text)
    scheduled_webinar = re.search(r'\b(?:вебинар\w*|webinar)\b', text) and re.search(r'\b\d{1,2}:\d{2}\b', text)
    # A channel subscription footer cannot invalidate a substantive article.
    announcement = re.search(r'^\W*(?:подпиш|проголос|ваканси|набираем|ищем.{0,25}(?:разработчик|сотрудник)|job openings)',body.casefold())
    change = re.search(r'\b(?:cve-\d|v\d+\.\d+|breaking|changelog)\b|добавил|исправил|вышел.{0,20}релиз|устран.{0,15}уязвим',body,re.I)
    words = re.findall(r'[^\W_]{2,}', re.sub(r'https?://\S+', '', body))
    media = any(m.get('mediaType') for m in (item.get('telegram') or {}).get('messages',[]))
    generic_caption = bool(re.fullmatch(
        r'\s*(?:(?:подпись (?:к|для)|caption for)\s+)?(?:фото|изображени\w*|видео|картинк\w*|image|photo|video)[\W_]*',
        body,re.I))
    decision, reason = 'candidate', 'Потенциально полезный материал; окончательная оценка после AI.'
    if explicit:
        decision, reason = 'archive', 'Явное пользовательское правило исключения: ' + explicit
    elif (course or scheduled_webinar or announcement) and not change:
        decision, reason = 'archive', 'Реклама обучения, призыв или объявление без технической новости.'
    elif (spam or contest or ad) and not (technical and substance):
        decision, reason = 'archive', 'Реклама, размещение или конкурс без существенных технических сведений.'
    elif media and (not words or generic_caption):
        decision, reason = 'archive', 'Медиа без содержательного текста'
    elif not words and re.search(r'https?://',body,re.I):
        decision, reason = 'review', 'Пост содержит только ссылку; текст внешней статьи не получен.'
    elif not words and item.get('release'):
        decision, reason = 'review', 'Уведомление о релизе без описания; сохранено для просмотра.'
    elif not words:
        decision, reason = 'archive', 'Нет содержательного текста; исходная запись сохранена.'
    elif len(words)<5 and not technical and re.search(r'\b(?:лол|смешно|ахах\w*|haha|lol)\W*$',body,re.I):
        decision, reason = 'archive', 'Нет содержательной новости; исходная запись сохранена.'
    elif len(body.strip()) < 100 and not (
            item.get('sourceType')=='Telegram' and change and len(words)>=7):
        decision, reason = 'review', 'Недостаточно описания; сохранено для просмотра без AI.'
    return {'decision': decision, 'reason': reason,
            'fingerprint': hashlib.sha256(json.dumps([item.get('title'), body, list(excluded)], ensure_ascii=False).encode()).hexdigest()}


def route_result(item, result):
    """Utility is calculated by Python; uncertain evidence never disappears."""
    quality = result['quality']
    score = quality['routing_score']
    content = source_text(item)
    signal = bool(re.search(r'\b(?:security\s*:|security update|security advisory|critical vulnerability|cve-\d|breaking changes?|deprecat(?:ed|ion)|end.of.life)\b|уязвим|прекращени.{0,12}поддержк', content, re.I))
    grounding = result['grounding']
    if result.get('analysis_version') == 5:
        if not quality['summary_allowed']:
            return 'review', 'Подтверждений недостаточно для автоматического отбора. Исходник сохранён.'
        uncertainties = result['uncertainties']
        material = any(isinstance(entry, str) or entry['kind'] == 'material' for entry in uncertainties)
        if score is None or result['scores']['relevance'] is None or material:
            return 'review', 'Есть существенная неопределённость. Исходник сохранён.'
        if result['proposed_route'] == 'review' and not uncertainties:
            return 'review', 'Модель рекомендует ручную проверку. Исходник сохранён.'
        if signal and score < 60:
            return 'review', 'Важный сигнал источника сохранён для проверки.'
        if score >= 60 and result['scores']['relevance'] >= 2 and result['scores']['practical_value'] is not None:
            if result.get('interest_id') is None:
                return 'review', 'Высокая оценка без выбранного интереса. Проверьте соответствие.'
            return 'digest', f'Полезность {score}/100. Опорный фрагмент найден.'
        if score < 35 and result['scores']['relevance']==0 and result['proposed_route']=='archive':
            return 'archive', f'Низкое соответствие интересам ({score}/100). Запись можно восстановить.'
        return 'watch', 'Материал сохранён для дальнейшего изучения.'
    incomplete = (len(content.strip()) < 100 or result.get('verdict') == 'insufficient_information'
                  or result.get('source_completeness') == 'insufficient'
                  or grounding.get('content_availability') in ('metadata_only', 'link_only'))
    critical = result.get('contradictions') or any(re.search(r'contradict|противореч',str(w),re.I) for w in grounding.get('warnings',[]))
    claims=grounding.get('claims',[])
    if claims and not any(c.get('quote_present') for c in claims):
        return 'review', 'Ни одна цитата не подтверждена в переданных фрагментах. Проверьте оригинал.'
    if incomplete or critical or result.get('confidence') == 'low':
        return 'review', 'Недостаточно сведений или противоречивый анализ; нужен просмотр.'
    if signal and score < 60:
        return 'review', 'Важный security/breaking/deprecation сигнал: сохранён для проверки.'
    if score >= 60:
        return 'digest', ('Главное' if score >= 80 else 'Интересное') + f': полезность {score}/100.'
    if score < 35 and result.get('verdict') == 'low_relevance' and result.get('proposed_route') == 'archive':
        return 'archive', f'Низкая релевантность: полезность {score}/100; запись можно восстановить.'
    return 'watch', 'Содержательный материал средней полезности: отложено для дальнейшего изучения.'


def same_event(a,b):
    """Require overlapping body text and event anchors, never title keywords alone."""
    def features(x):
        body=str((x.get('content') or {}).get('normalized') or x.get('summary') or '').casefold()
        words=re.findall(r'[\w.-]+',body)
        shingles={tuple(words[n:n+4]) for n in range(len(words)-3)}
        anchors=set(re.findall(r'github\.com/[\w.-]+/[\w.-]+|\b(?:v?\d+\.\d+(?:\.\d+)?|cve-\d+-\d+)\b',body))
        return body,shingles,anchors
    x,xs,xa=features(a);y,ys,ya=features(b)
    if min(len(x),len(y))<180 or not xs or not ys:return False
    versions=lambda s:{v for v in s if not v.startswith('github.com/')}
    if versions(xa)!=versions(ya):return False
    from datetime import datetime
    from urllib.parse import urlsplit
    from .sources.parsers import canonical
    from .sources.network import SourceError
    try:
        if abs((datetime.fromisoformat(a['publishedAt'].replace('Z','+00:00'))-datetime.fromisoformat(b['publishedAt'].replace('Z','+00:00'))).total_seconds())>7*86400:return False
    except (KeyError,TypeError,ValueError):pass
    def article_urls(item,body):
        urls=set()
        original=str((item.get('content') or {}).get('normalized') or item.get('summary') or '')
        for raw in [item.get('canonicalUrl'),item.get('originalUrl'),*re.findall(r'https?://[^\s<>\]\)"\u00bb]+',original,re.I)]:
            try:
                url=canonical(raw.rstrip('.,;') if raw else raw)
                if not url:continue
                parts=urlsplit(url)
                if parts.hostname in ('t.me','telegram.me','github.com','www.github.com'):continue
                if len(parts.path.strip('/'))>=12:urls.add(url)
            except (ValueError,TypeError,SourceError):pass
        return urls
    if x==y or article_urls(a,x)&article_urls(b,y):return True
    similarity=len(xs&ys)/max(len(xs),len(ys))
    return bool(xa&ya) and similarity>=.82
