"""Versioned user interests and inexpensive ranking of collected publications."""
import re
from uuid import uuid4

from .content import source_text
from .database import DataError


FIELDS = ('name', 'description', 'priority', 'enabled')
DETAILS = {'concepts': 64, 'exclusions': 200, 'positiveExamples': 200, 'negativeExamples': 200}
PRIORITY = {'low': 0, 'medium': 4, 'high': 8}
WORDS = re.compile(r'[a-zа-я0-9]+', re.I)
ENDING = re.compile(r'(?:иями|ами|ями|ого|ему|ими|ыми|ая|яя|ое|ее|ый|ий|ов|ев|ам|ям|ом|ем|ах|ях|ы|и|а|я|у|ю)$')
STOP = frozenset('интересно интересуют хочу узнавать новости новый новые новая полезные полезный хочу про для или это как что при также the for with and about tool tools'.split())


def normalized(value):
    return ' '.join(value.casefold().replace('ё', 'е').split())


def semantic(profile):
    return (normalized(profile['name']), normalized(profile['description']), profile['priority'],
            profile['enabled'], *(tuple(sorted({normalized(v) for v in profile.get(key, [])}))
                                  for key in DETAILS))


def require(condition, message='Некорректный профиль интереса.'):
    if not condition:
        raise DataError('VALIDATION', message)


def normalize_profiles(incoming, previous=None):
    require(isinstance(incoming, list) and len(incoming) <= 20)
    existing = {p['id']: p for p in previous or []}
    by_name = {p['name'].casefold(): p for p in previous or []}
    profiles, names, ids = [], set(), set()
    for index, draft in enumerate(incoming, 1):
        require(isinstance(draft, dict) and set(FIELDS) <= set(draft) <= set(FIELDS) | set(DETAILS) | {'id', 'version'})
        p = {key: draft[key] for key in FIELDS}
        for key, limit in (('name', 80), ('description', 500)):
            v = p[key]
            require(isinstance(v, str) and 1 <= len(v.strip()) <= limit)
        require(type(p['enabled']) is bool and isinstance(p['priority'], str) and p['priority'] in PRIORITY)
        name = p['name'].casefold()
        require(name not in names, 'Имена интересов должны быть уникальными.')
        names.add(name)
        for key, limit in DETAILS.items():
            values = draft.get(key, [])
            require(isinstance(values, list) and len(values) <= 6)
            require(all(isinstance(v, str) and 1 <= len(v.strip()) <= limit for v in values))
            p[key] = list({normalized(v): v.strip() for v in values}.values())
        key = draft.get('id')
        require(key is None or isinstance(key, str) and bool(re.fullmatch(r'legacy-[0-9]{2}|[a-f0-9]{32}', key)))
        version = draft.get('version', 1)
        require(type(version) is int and version >= 1)
        if previous is None:
            p.update(id=key or f'legacy-{index:02}', version=version)
        else:
            old = existing.get(key) if key else by_name.get(name)
            require(key is None or old is not None, 'Интерес изменён или удалён. Обновите настройки.')
            if old is not None:
                require('version' not in draft or version == old['version'], 'Интерес уже изменён. Обновите настройки.')
                changed = semantic(p) != semantic(old)
                p.update(id=old['id'], version=old['version'] + int(changed))
            else:
                p.update(id=uuid4().hex, version=1)
        require(p['id'] not in ids)
        ids.add(p['id'])
        profiles.append(p)
    return profiles


def profile_key(profiles):
    if not all('id' in p for p in profiles):
        return profiles
    ordered = sorted(profiles, key=lambda p: p['id'])
    if all(p['id'].startswith('legacy-') and p['version'] == 1 and
           not any(p.get(k) for k in DETAILS) for p in ordered):
        return [{key: p[key] for key in FIELDS} for p in ordered]
    return [[p['id'], p['version'], semantic(p)] for p in ordered if p['enabled']]


def stems(value):
    result = set()
    for word in WORDS.findall(normalized(value)[:3600]):
        if len(word) < 3 or word in STOP or word.isdecimal():
            continue
        if re.search('[а-я]', word):
            base = ENDING.sub('', word)
            word = base if len(base) >= 4 else word
        elif len(word) >= 5 and word.endswith('s') and not word.endswith('ss'):
            word = word[:-1]
        result.add(word)
    return result


def match_profiles(item, profiles):
    title = stems(str(item.get('title', '')))
    body = stems(source_text(item))
    # A short title and topic metadata are hints; the source body is the main evidence.
    metadata = stems(' '.join([str(item.get('category', '')), *map(str, item.get('tags', []))]))
    text = ' ' + ' '.join(WORDS.findall(normalized(str(item.get('title', '')) + ' ' + source_text(item)[:3600]))) + ' '
    matches = []
    for p in profiles:
        if not p['enabled']:
            continue
        profile_terms = stems(p['name'] + ' ' + p['description'])
        concepts = p.get('concepts', [])
        concept_terms = stems(' '.join(concepts))
        terms = (title | body | metadata) & (profile_terms | concept_terms)
        phrases = sum(bool(phrase := ' '.join(WORDS.findall(normalized(value)))) and
                      ' ' + phrase + ' ' in text for value in concepts)
        score = min(45, 9 * len(title & profile_terms) + 5 * len(body & profile_terms) +
                    2 * len(metadata & profile_terms))
        score += min(20, 5 * len(terms & concept_terms) + 5 * phrases)
        for key, weight in (('positiveExamples', 4), ('negativeExamples', -4), ('exclusions', -8)):
            for value in p.get(key, []):
                words = stems(value)
                if len(words & (title | body)) >= max(2, len(words) * 0.7):
                    score += weight
        if score > 0:
            score += PRIORITY[p['priority']]
        matches.append({'score': max(0, min(score, 75)), 'profile': p, 'terms': sorted(terms)[:10]})
    return sorted(matches, key=lambda m: (-m['score'], -PRIORITY[m['profile']['priority']],
                                          m['profile'].get('id', normalized(m['profile']['name']))))
