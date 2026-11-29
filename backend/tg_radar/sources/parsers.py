"""RSS/Atom/release metadata only. Never retain or render untrusted HTML."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import codecs
import hashlib
import json
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
import xml.etree.ElementTree as ET

from .network import SourceError, safe_url, MAX_BYTES
from ..content import content_record


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.blocked = [], 0

    def handle_starttag(self, tag, attrs):
        tag=tag.rsplit(':',1)[-1]
        if tag in {'script','style','iframe','object','svg','math'}:
            self.blocked += 1
        if not self.blocked:
            self.parts.append(' ')

    def handle_endtag(self, tag):
        tag=tag.rsplit(':',1)[-1]
        if tag in {'script','style','iframe','object','svg','math'}:
            self.blocked = max(0, self.blocked - 1)
        if not self.blocked:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.blocked:
            self.parts.append(data)


def plain(value: str, limit=700, words=90) -> str:
    parser = PlainText()
    parser.feed(str(value)[:200000])
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]', '', ''.join(parser.parts))
    result = ' '.join(cleaned.split()[:words])
    return result[:limit] + ('…' if len(result) > limit else '')


def date(value: str | None) -> str | None:
    if not isinstance(value,str) or not value or len(value) > 200:
        return None
    try:
        try:
            parsed = datetime.fromisoformat(value.strip().replace('Z','+00:00'))
        except ValueError:
            parsed = parsedate_to_datetime(value)
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def canonical(value: str | None) -> str | None:
    try:
        normalized = safe_url(value or '')
        parts = urlsplit(normalized)
        query = urlencode([(k,v) for k,v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid'}])
        return urlunsplit((parts.scheme,parts.netloc,parts.path,query,''))
    except SourceError:
        return None


@dataclass(frozen=True)
class Entry:
    identity: str
    title: str
    url: str | None
    summary: str
    published: str | None
    updated: str | None = None
    author: str = ''
    tags: tuple[str,...] = ()
    metadata: dict = field(default_factory=dict)
    content: dict = field(default_factory=dict)


def entry(external, title, url, summary, published=None, updated=None, author='', tags=(), metadata=None, content=None):
    raw = content if content is not None else summary or ''
    normalized = plain(raw, 20000, 5000)
    title, summary = plain(title or '', 300, 50), plain(summary or '')
    if not title:
        return None
    url = canonical(url)
    external = re.sub(r'[\x00-\x1f\x7f]', '', str(external or '')).strip()
    # Bound index size without merging distinct IDs that share a long prefix.
    if len(external)>1000:
        external='sha256:'+hashlib.sha256(external.encode()).hexdigest()
    published, updated = date(published), date(updated)
    identity = 'external:' + external if external else 'url:' + url if url else 'fingerprint:' + hashlib.sha256(json.dumps([title,summary,published],ensure_ascii=False).encode()).hexdigest()
    return Entry(identity,title,url,summary,published,updated,plain(author,120,20),tuple(plain(t,60,10) for t in list(tags)[:15]),metadata or {},
                 content_record(normalized,raw,'github_release_body' if metadata and 'repository' in metadata else 'feed_entry',url,title))


def xml_root(data: bytes, content_type=''):
    if len(data) > MAX_BYTES:
        raise SourceError('xml_size','XML превышает допустимый размер.')
    prefix = data[:300].replace(b'\0',b'').decode('ascii',errors='ignore')
    declared = re.search(r'encoding=[\"\']([^\"\']+)', prefix, re.I)
    header = re.search(r'charset=([^;\s]+)', content_type,re.I)
    encoding = 'utf-16' if data.startswith((codecs.BOM_UTF16_LE,codecs.BOM_UTF16_BE)) else declared.group(1) if declared else header.group(1).strip('"\'') if header else 'utf-8-sig'
    try:
        if codecs.lookup(encoding).name not in {'utf-8','utf-8-sig','utf-16','utf-16-le','utf-16-be','ascii','iso8859-1','cp1251','koi8-r'}:
            raise LookupError()
        text = data.decode(encoding)
    except (LookupError, UnicodeError):
        raise SourceError('xml_encoding','Не поддерживается кодировка XML.') from None
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b',text,re.I):
        raise SourceError('unsafe_xml','DTD и XML entities запрещены.')
    parser = ET.XMLPullParser(events=('start','end'))
    root, depth, nodes = None, 0, 0
    try:
        for offset in range(0,len(text),4096):
            parser.feed(text[offset:offset+4096])
            for event, element in parser.read_events():
                if event == 'start':
                    root = element if root is None else root
                    depth += 1
                    nodes += 1
                    if depth > 32 or nodes > 20000:
                        raise SourceError('xml_complexity','Слишком сложный XML-документ.')
                else:
                    depth -= 1
        parser.close()
    except ET.ParseError:
        raise SourceError('invalid_xml','Источник вернул некорректный XML.') from None
    if root is None:
        raise SourceError('invalid_xml','Пустой XML-документ.')
    return root


def local(tag):
    return tag.rsplit('}',1)[-1]


def child(element, names):
    return next((node for node in element if local(node.tag) in names),None)


def value(element, names):
    node = child(element,names)
    if node is None:
        return ''
    return ((node.text or '')+''.join(ET.tostring(x,encoding='unicode') for x in node)).strip()


def parse_feed(data: bytes, base_url: str, content_type='') -> list[Entry]:
    root = xml_root(data,content_type)
    kind = local(root.tag)
    if kind not in {'rss','feed'}:
        raise SourceError('feed_type','Ожидался RSS 2.0 или Atom feed.')
    records = [node for node in root.iter() if local(node.tag) == ('item' if kind=='rss' else 'entry')]
    if len(records) > 500:
        raise SourceError('entry_limit','В feed больше 500 записей; нужен ограниченный источник.')
    result = []
    for node in records:
        if kind == 'rss':
            url = value(node,{'link'})
            summary = value(node,{'description'}) or value(node,{'encoded'})
            external = value(node,{'guid'})
        else:
            link = next((x for x in node if local(x.tag)=='link' and x.get('rel','alternate')=='alternate'),None)
            url = link.get('href','') if link is not None else ''
            summary = value(node,{'summary'}) or value(node,{'content'})
            external = value(node,{'id'})
        tags = [x.get('term') or ''.join(x.itertext()) for x in node if local(x.tag)=='category']
        author = child(node,{'author'})
        record = entry(external, value(node,{'title'}), urljoin(base_url,url) if url else None, summary,
                       value(node,{'pubDate','published','date'}),value(node,{'updated'}),
                       value(author,{'name'}) if author is not None and len(author) else value(node,{'author','creator'}),tags,
                       content=value(node,{'encoded','content'}) or summary)
        if record:
            result.append(record)
    return result


def parse_releases(data: bytes, repository: str) -> list[Entry]:
    try:
        rows = json.loads(data)
    except (ValueError, UnicodeError):
        raise SourceError('invalid_json','GitHub вернул некорректный JSON.') from None
    if not isinstance(rows,list) or len(rows)>100:
        raise SourceError('invalid_json','Неожиданный ответ GitHub Releases.')
    result = []
    for row in rows:
        if not isinstance(row,dict) or row.get('draft'):
            continue
        if type(row.get('id')) is not int or not isinstance(row.get('tag_name'),str):
            continue
        author=row.get('author')
        record = entry(str(row['id']),row.get('name') or row['tag_name'],row.get('html_url'),row.get('body') or '',
                       row.get('published_at'),row.get('updated_at'),author.get('login','') if isinstance(author,dict) else '',
                       [row['tag_name']],{'repository':repository,'releaseId':row['id'],'tag':plain(row['tag_name'],200,30),'prerelease':bool(row.get('prerelease'))})
        if record:
            result.append(record)
    return result
