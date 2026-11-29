from dataclasses import dataclass
from datetime import datetime, timezone, timedelta

from .network import Transport, Response, SourceError, check_cancel, retry_time
from .parsers import Entry, parse_feed, parse_releases


@dataclass
class FetchResult:
    response: Response
    entries: list[Entry]
    warning: str = ''
    checkpoint: dict | None = None


def fetch_source(source, checkpoint, transport:Transport, cancel, phase):
    validators={}
    if not checkpoint.get('pending'):
        if checkpoint.get('etag'):validators['If-None-Match']=checkpoint['etag']
        if checkpoint.get('lastModified'):validators['If-Modified-Since']=checkpoint['lastModified']
    phase('fetching',source['name'])
    if source['kind']=='rss':
        response=transport.get(source['url'],validators,cancel)
        if response.status==304:return FetchResult(response,[])
        phase('parsing',source['name'])
        return FetchResult(response,parse_feed(response.body,response.url,response.headers.get('content-type','')))
    settings=source['settings']
    size=settings.get('pageSize',5)
    max_pages=3 if size==1 else 2
    records=[]
    first=None
    cutoff=checkpoint.get('cutoff') or (datetime.now(timezone.utc)-timedelta(days=7)).isoformat()
    for page in range(1,max_pages+1):
        check_cancel(cancel)
        phase('fetching',source['name'])
        endpoint=f"https://api.github.com/repos/{settings['repository']}/releases?per_page={size}&page={page}"
        response=transport.get(endpoint,validators if page==1 else {},cancel,github_only=True)
        first=response if first is None else first
        if response.status==304:return FetchResult(response,[])
        phase('parsing',source['name'])
        parsed=parse_releases(response.body,settings['repository'])
        records.extend(parsed)
        pause=retry_time(response.headers)
        if pause:
            if page<max_pages and len(parsed)==size and not all(x.published and x.published<cutoff for x in parsed):
                raise SourceError('rate_limit','Лимит GitHub исчерпан; checkpoint не продвинут.',200,pause)
            # Preserve first-page validators, but carry the last response's quota state.
            quota={k:v for k,v in response.headers.items() if k in {'retry-after','x-ratelimit-remaining','x-ratelimit-reset'}}
            first=Response(first.status,{**first.headers,**quota},first.body,first.url)
            break
        # The first page's validators are authoritative only for the bounded newest-release window.
        if len(parsed)<size or not parsed or all(x.published and x.published<cutoff for x in parsed):break
    return FetchResult(first,records,f"GitHub: просмотрено не более {size*max_pages} последних релизов.")
