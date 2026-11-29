from __future__ import annotations

import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .network import SourceError, safe_url

DEFAULT_POSITIVE = ['AI agents','Codex','Claude Code','Cursor','MCP','skills','open-source','Python','developer','Windows','automation']
DEFAULT_NEGATIVE = ['sponsored','advertisement']
CATEGORIES = {'AI Agents','MCP','Developer Tools','LLM','Python','Research'}
CATALOG = json.loads(Path(__file__).resolve().parents[1].joinpath('source_catalog.json').read_text(encoding='utf-8'))


def configuration(raw):
    if not isinstance(raw,dict) or set(raw)-{'id','name','kind','url','enabled','category','positive','negative','pageSize'}:
        raise SourceError('invalid_source','Некорректные поля источника.')
    source_id,name,kind,url = raw.get('id'),raw.get('name'),raw.get('kind'),raw.get('url')
    if not isinstance(source_id,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',source_id):
        raise SourceError('invalid_source','Некорректный ID источника.')
    if not isinstance(name,str) or not 1 <= len(name.strip()) <= 120 or kind not in {'rss','github'}:
        raise SourceError('invalid_source','Укажите название и тип источника.')
    if not isinstance(url,str):
        raise SourceError('invalid_source','Укажите адрес источника.')
    if kind=='github':
        if url.startswith('https://github.com/'):
            parsed=urlsplit(safe_url(url))
            url=parsed.path.strip('/')
            if parsed.query:
                raise SourceError('invalid_source','Укажите owner/repository без параметров.')
        if not re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,38})/[a-zA-Z0-9_.-]{1,100}',url) or url.split('/')[1] in {'.','..'}:
            raise SourceError('invalid_repository','Укажите публичный GitHub repository в формате owner/repository.')
        repository=url.lower()
        url='https://github.com/'+repository
    else:
        repository=None
        url=safe_url(url)
    category=raw.get('category','Developer Tools')
    if category not in CATEGORIES or type(raw.get('enabled',True)) is not bool:
        raise SourceError('invalid_source','Некорректная категория или состояние источника.')
    settings={'category':category,'repository':repository,'backfillDays':7,'pageSize':raw.get('pageSize',1 if repository=='openai/codex' else 5)}
    if type(settings['pageSize']) is not int or settings['pageSize'] not in {1,5}:
        raise SourceError('invalid_source','Размер страницы GitHub: 1 или 5.')
    for key,default in [('positive',DEFAULT_POSITIVE),('negative',DEFAULT_NEGATIVE)]:
        terms=raw.get(key,default)
        if not isinstance(terms,list) or len(terms)>30 or any(not isinstance(x,str) or not 1<=len(x.strip())<=60 for x in terms):
            raise SourceError('invalid_source','Не больше 30 ключевых слов по 60 символов.')
        settings[key]=list(dict.fromkeys(x.strip() for x in terms))
    return {'id':source_id,'name':name.strip(),'kind':kind,'url':url,'type':'GitHub' if kind=='github' else 'RSS','enabled':int(raw.get('enabled',True)),'settings':settings}


def relevance(title,summary,settings):
    haystack=(title+' '+summary).casefold()
    positive=[word for word in settings.get('positive',DEFAULT_POSITIVE) if word.casefold() in haystack]
    negative=[word for word in settings.get('negative',DEFAULT_NEGATIVE) if word.casefold() in haystack]
    return {'score':max(-10,min(10,len(positive)-3*len(negative))),'matched':bool(positive) and not negative,
            'positive':positive,'negative':negative}
