"""One explicit, cancellable worker per bridge. Network never holds a SQLite transaction."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import copy
import hashlib
import json
import re
import threading
import time

from ..database import DataError
from ..service import DataService, now, encode, require
from .adapters import fetch_source
from .configuration import relevance
from .network import Transport, SourceError, Cancelled, check_cancel, retry_time

TERMINAL = {'completed','partial','cancelled','error'}


def source_record(row):
    result=dict(row)
    result['settings']=json.loads(result['settings'])
    return result


class SourceCollector:
    def __init__(self, service:DataService, transport=None, telegram=None):
        self.service, self.transport = service, transport or Transport()
        self.telegram = telegram
        self._lock=threading.RLock()
        self._runs={}
        self._active=None
        self._thread=None
        self._cancel=threading.Event()

    def start(self, request):
        require(isinstance(request,dict) and set(request)<={'runId','sourceIds','testOnly','telegramDays'})
        days=request.get('telegramDays',0)
        require(type(days) is int and days in (0,1,3,7,14,30))
        run_id=request.get('runId')
        require(isinstance(run_id,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,100}',run_id) is not None)
        ids=request.get('sourceIds')
        require(ids is None or isinstance(ids,list) and 0<len(ids)<=20 and all(isinstance(x,str) and 0<len(x)<=200 for x in ids))
        require(type(request.get('testOnly',False)) is bool)
        test_only=request.get('testOnly',False)
        require(not test_only or ids is not None and len(ids)==1)
        with self._lock:
            if run_id in self._runs:
                return self.progress({'runId':run_id,'revision':-1})
            if self._thread and self._thread.is_alive():
                raise DataError('SCAN_BUSY','Дождитесь завершения или отмены текущей проверки.')
            with self.service.database.connection(write=True) as conn:
                query="SELECT * FROM sources WHERE kind<>'demo' AND removed=0"
                query+=' AND id IN ('+','.join('?' for _ in ids)+')' if ids else ' AND enabled=1'
                rows=conn.execute(query+' ORDER BY name LIMIT 21',ids or []).fetchall()
                require(len(rows)<=20,'За одну проверку можно выбрать до 20 источников.')
                require(ids is None or len(rows)==len(set(ids)),'Источник недоступен или деактивирован.')
                require(conn.execute('SELECT 1 FROM scan_runs WHERE id=?',(run_id,)).fetchone() is None,'Этот запуск уже существует.')
                sources=[source_record(row) for row in rows]
                for source in sources: source['telegramDays']=days
                conn.execute('INSERT INTO scan_runs(id,started_at,status,kind) VALUES(?,?,?,?)',(run_id,now(),'running','connection_test' if test_only else 'real'))
                self._revision(conn)
            self._cancel=threading.Event()
            self._active=run_id
            self._runs[run_id]={'runId':run_id,'status':'preparing','phase':'preparing','currentSource':'',
                                'checked':0,'total':len(sources),'fetched':0,'newCount':0,'known':0,'errors':0,'skipped':0,'filtered':0,
                                'results':[],'testOnly':test_only,'changedIds':[],'started':time.monotonic()}
            for old in list(self._runs):
                if len(self._runs)>10 and old!=run_id and self._runs[old]['status'] in TERMINAL:
                    del self._runs[old]
            self._thread=threading.Thread(target=self._run,args=(run_id,sources,test_only,self._cancel),name='TG-Radar-manual-source-scan',daemon=False)
            self._thread.start()
            return self.progress({'runId':run_id,'revision':-1})

    def _revision(self,conn):
        self.service._meta(conn,'revision',self.service._get(conn,'revision')+1)

    def _phase(self,run_id,phase,source=''):
        with self._lock:
            state=self._runs[run_id]
            state['phase']=phase
            state['currentSource']=source
            if state['status'] not in TERMINAL:
                state['status']='running'

    def _run(self,run_id,sources,test_only,cancel):
        final='completed'
        try:
            for source in sources:
                check_cancel(cancel)
                self._phase(run_id,'preparing',source['name'])
                fetched=None
                try:
                    with self.service.database.connection(write=True) as conn:
                        conn.execute("UPDATE sources SET last_attempt_at=?,status='checking',error=NULL WHERE id=?",(now(),source['id']))
                        row=conn.execute('SELECT cursor FROM source_checkpoints WHERE source_id=?',(source['id'],)).fetchone()
                        checkpoint=json.loads(row[0]) if row and row[0] else {}
                        latest=conn.execute('SELECT next_allowed_at,http_status FROM sources WHERE id=?',(source['id'],)).fetchone()
                        self._revision(conn)
                    if latest['next_allowed_at'] and latest['next_allowed_at']>now():
                        raise SourceError('rate_limit','Источник временно ограничил запросы. Дождитесь указанного времени.',latest['http_status'],latest['next_allowed_at'])
                    if source['kind']=='telegram':
                        require(self.telegram is not None, 'Подключите Telegram в настройках приложения.')
                        fetched=self.telegram.fetch(source,checkpoint,cancel,lambda phase,name:self._phase(run_id,phase,name))
                    else:
                        fetched=fetch_source(source,checkpoint,self.transport,cancel,lambda phase,name:self._phase(run_id,phase,name))
                    check_cancel(cancel)
                    self._phase(run_id,'deduplicating',source['name'])
                    result,changed=self._save(run_id,source,checkpoint,fetched,test_only,cancel)
                except Cancelled:
                    result=self._failure(run_id,source,'cancelled',None,len(fetched.entries) if fetched else 0)
                    self._append(run_id,result,[])
                    raise
                except (SourceError,DataError) as exc:
                    result=self._failure(run_id,source,'error',str(exc),len(fetched.entries) if fetched else 0,
                                         getattr(exc,'status',None),getattr(exc,'retry_at',None))
                    changed=[]
                except Exception:
                    result=self._failure(run_id,source,'error','Не удалось обработать источник. Существующие данные сохранены.',0)
                    changed=[]
                self._append(run_id,result,changed)
            with self._lock:
                state=self._runs[run_id]
                if state['errors']:
                    final='error' if state['errors']==state['total'] and state['total'] else 'partial'
                elif any(r['status']=='partial' for r in state['results']):
                    final='partial'
            if cancel.is_set():final='cancelled'
        except Cancelled:
            final='cancelled'
        except Exception:
            final='error'
        try:
            with self.service.database.connection(write=True) as conn:
                with self._lock:
                    summary=encode(self._runs[run_id]['results'])
                conn.execute('UPDATE scan_runs SET status=?,completed_at=?,summary=? WHERE id=?',(final,now(),summary,run_id))
                self._revision(conn)
        except DataError:
            final='error'
            with self._lock:
                self._runs[run_id]['error']='Итог запуска не подтверждён SQLite. Уже завершённые транзакции сохранены.'
        with self._lock:
            self._runs[run_id].update(status=final,phase=final)
            self._runs[run_id]['durationSeconds']=round(time.monotonic()-self._runs[run_id]['started'],3)

    def _save(self,run_id,source,checkpoint,fetched,test_only,cancel):
        response=fetched.response
        if response.status==304 and not checkpoint:
            raise SourceError('unexpected_304','Источник вернул 304 без сохранённого checkpoint.')
        cutoff=checkpoint.get('cutoff') or (datetime.now(timezone.utc)-timedelta(days=7)).isoformat()
        counts={'fetched':sum(len(r.metadata.get('messageIds',[])) for r in fetched.entries) if source['kind']=='telegram' else len(fetched.entries),'newCount':0,'known':0,'skipped':0,'filtered':0}
        changed=[]
        pending=False
        undated=0
        self._phase(run_id,'saving',source['name'])
        with self.service.database.connection(write=True) as conn:
            current=conn.execute('SELECT * FROM sources WHERE id=?',(source['id'],)).fetchone()
            require(current and not current['removed'] and current['url']==source['url'] and current['kind']==source['kind'] and json.loads(current['settings'])==source['settings'],
                    'Настройки источника изменились. Повторите проверку.')
            if not test_only and response.status!=304:
                for record in fetched.entries:
                    check_cancel(cancel)
                    published=record.published or record.updated
                    if source['kind']!='telegram' and published and published<cutoff:
                        counts['skipped']+=1
                        continue
                    if not published:
                        undated+=1
                        if undated>10:
                            counts['skipped']+=1
                            continue
                    existing=conn.execute('SELECT discovery_id FROM known_identities WHERE source_id=? AND identity_key=?',(source['id'],record.identity)).fetchone()
                    predecessor=conn.execute('SELECT predecessor FROM source_aliases WHERE source_id=?',(source['id'],)).fetchone()
                    if not existing and predecessor and record.url:
                        existing=conn.execute('SELECT id FROM discoveries WHERE canonical_url=? AND source_id IN (?,?) LIMIT 1',
                                              (record.url,source['id'],predecessor[0])).fetchone()
                        if existing:
                            conn.execute('INSERT OR IGNORE INTO known_identities VALUES(?,?,?,?,NULL)',
                                         (source['id'],record.identity,existing[0],hashlib.sha256(record.url.encode()).hexdigest()))
                    if existing:
                        counts['known']+=1
                        # Refresh source metadata only; review/notes/memberships remain authoritative in their tables.
                        stored=conn.execute('SELECT payload FROM discoveries WHERE id=?',(existing[0],)).fetchone()
                        if stored:
                            original=json.loads(stored[0])
                            if source['kind']=='telegram':
                                from ..telegram_content import merge_album
                                record=merge_album(record,original,source['settings'])
                            if not predecessor or original.get('sourceId')==source['id']:
                                refreshed={**original,**self._publication(source,record,existing[0]),'discoveredAt':original.get('discoveredAt')}
                                conn.execute('UPDATE discoveries SET payload=?,updated_at=? WHERE id=?',(encode(refreshed),now(),existing[0]))
                                changed.append(existing[0])
                                self._telegram_identities(conn,source,record,existing[0])
                        continue
                    if source['kind']!='telegram' and counts['newCount']>=50:
                        pending=True
                        counts['skipped']+=1
                        continue
                    identity=hashlib.sha256((source['id']+'\0'+record.identity).encode()).hexdigest()
                    discovery_id='real-'+identity[:32]
                    item=self._publication(source,record,discovery_id)
                    fingerprint=hashlib.sha256(encode([record.title,record.summary,record.published]).encode()).hexdigest()
                    conn.execute('INSERT INTO discoveries VALUES(?,?,?,?,?,?,?,?,?)',(discovery_id,source['id'],record.identity,record.url,fingerprint,encode(item),0,now(),now()))
                    conn.execute('INSERT INTO known_identities VALUES(?,?,?,?,NULL)',(source['id'],record.identity,discovery_id,fingerprint))
                    self._telegram_identities(conn,source,record,discovery_id)
                    self.service._write_item(conn,item)
                    settings_row=conn.execute("SELECT value FROM pipeline_control WHERE key='settings'").fetchone()
                    excluded=json.loads(settings_row[0]).get('excludeKeywords',[]) if settings_row else []
                    decision=self.service.apply_prefilter(conn,self.service._items(conn,[discovery_id])[0],excluded)
                    counts['filtered']+=int(bool(decision and decision['decision']=='archive' and not decision['protected']))
                    counts['newCount']+=1
                    changed.append(discovery_id)
                check_cancel(cancel)
                cursor={'cutoff':cutoff,'pending':pending,'etag':None if pending else response.headers.get('etag'),
                        'lastModified':None if pending else response.headers.get('last-modified')}
                if source['kind']=='telegram':
                    require(not pending, 'Пакет Telegram превышает лимит; checkpoint сохранён без изменений.')
                    cursor=fetched.checkpoint
                    require(isinstance(cursor,dict), 'Не получен checkpoint Telegram.')
                    pending=bool(cursor.get('pending'))
                conn.execute('INSERT INTO source_checkpoints VALUES(?,?,?) ON CONFLICT(source_id) DO UPDATE SET cursor=excluded.cursor,updated_at=excluded.updated_at',
                             (source['id'],encode(cursor),now()))
            status='not_modified' if response.status==304 else 'partial' if pending else 'success'
            warning=(fetched.warning if source['kind']=='telegram' else 'Есть ещё новые записи; checkpoint не продвинут, повторите проверку.') if pending else fetched.warning
            result={'sourceId':source['id'],'name':source['name'],'status':status,'error':None,'warning':warning,**counts}
            conn.execute('''UPDATE sources SET last_success_at=?,status=?,error=NULL,fetched_count=?,new_count=?,known_count=?,http_status=?,next_allowed_at=? WHERE id=?''',
                         (now(),status,counts['fetched'],counts['newCount'],counts['known'],response.status,retry_time(response.headers),source['id']))
            if source['kind']=='github' and retry_time(response.headers):
                conn.execute("UPDATE sources SET next_allowed_at=? WHERE kind='github'",(retry_time(response.headers),))
            self._record_result(conn,run_id,result)
            self._revision(conn)
        return result,changed

    @staticmethod
    def _telegram_identities(conn,source,record,discovery_id):
        if source['kind']=='telegram':
            for message_id in record.metadata['messageIds']:
                conn.execute('INSERT OR IGNORE INTO known_identities VALUES(?,?,?,?,NULL)',
                    (source['id'],f"telegram:{record.metadata['channelId']}:{message_id}",discovery_id,'telegram'))

    @staticmethod
    def _publication(source,record,discovery_id):
        rating=relevance(record.title,record.summary,source['settings'])
        return {'id':discovery_id,'isDemo':False,'title':record.title,'summary':record.summary,'sourceId':source['id'],
                'sourceName':source['name'],'sourceType':source['type'],'publishedAt':record.published or '',
                'sourceUpdatedAt':record.updated,'author':record.author,'tags':list(record.tags),
                **({'telegram':record.metadata} if source.get('kind')=='telegram' else {'release':record.metadata}),
                'discoveredAt':now(),'content':{**record.content,'publisher_url':source['url']},'category':source['settings'].get('category','Developer Tools'),
                'priority':'high' if rating['score']>=2 else 'medium' if rating['matched'] else 'low',
                'relevance':rating,'reviewStatus':'new','collections':[],'interesting':False,'favorite':False,
                'digestSelected':False,'verified':False,'notes':'','article':[],
                'why':'Метаданные публичного источника. Локальное сопоставление ключевых слов, не AI-оценка.',
                **({'originalUrl':record.url} if record.url else {})}

    def _failure(self,run_id,source,status,error,fetched,http_status=None,retry_at=None):
        result={'sourceId':source['id'],'name':source['name'],'status':status,'error':error,'warning':'','fetched':fetched,'newCount':0,'known':0,'skipped':0}
        if http_status in {403,429} and not retry_at:
            retry_at=(datetime.now(timezone.utc)+timedelta(seconds=60)).isoformat()
        with self.service.database.connection(write=True) as conn:
            conn.execute('UPDATE sources SET status=?,error=?,fetched_count=?,new_count=0,known_count=0,http_status=?,next_allowed_at=? WHERE id=?',
                         (status,error,fetched,http_status,retry_at,source['id']))
            if retry_at and source['kind']=='github':
                conn.execute("UPDATE sources SET next_allowed_at=? WHERE kind='github'",(retry_at,))
            self._record_result(conn,run_id,result)
            self._revision(conn)
        return result

    @staticmethod
    def _record_result(conn,run_id,result):
        conn.execute('INSERT INTO scan_source_results VALUES(?,?,?,?,?,?,?,?)',
                     (run_id,result['sourceId'],result['status'],result['fetched'],result['newCount'],result['known'],result['skipped'],result['error']))
        conn.execute('UPDATE scan_runs SET processed=processed+?,new_count=new_count+?,duplicate_count=duplicate_count+? WHERE id=?',
                     (result['fetched'],result['newCount'],result['known'],run_id))

    def _append(self,run_id,result,changed):
        with self._lock:
            state=self._runs[run_id]
            state['results'].append(result)
            state['checked']+=1
            for key in ('fetched','newCount','known','skipped'):state[key]+=result[key]
            state['filtered']+=result.get('filtered',0)
            state['errors']+=int(result['status']=='error')
            state['changedIds']=list(dict.fromkeys([*state['changedIds'],*changed]))

    def progress(self,request):
        require(isinstance(request,dict) and set(request)=={'runId','revision'} and isinstance(request['runId'],str) and type(request['revision']) is int)
        with self._lock:
            require(request['runId'] in self._runs,'Запуск не найден в текущем окне.')
            state=copy.deepcopy(self._runs[request['runId']])
        ids=state.pop('changedIds')
        state.pop('started')
        with self.service.database.connection() as conn:
            revision=self.service._get(conn,'revision')
            delta=None
            if revision!=request['revision']:
                delta={'contractVersion':1,'items':self.service._items(conn,ids),**self.service._metadata(conn)}
        return {'progress':state,'delta':delta}

    def cancel(self,run_id):
        require(isinstance(run_id,str) and run_id in self._runs,'Запуск не найден.')
        with self._lock:
            if self._active==run_id and self._runs[run_id]['status'] not in TERMINAL:
                self._cancel.set()
                self._runs[run_id]['phase']='cancelling'
        return self.progress({'runId':run_id,'revision':-1})

    def shutdown(self):
        with self._lock:
            self._cancel.set()
            thread=self._thread
        if thread and thread.is_alive():
            thread.join(timeout=65)
            if thread.is_alive():
                raise DataError('SCAN_BUSY','Сетевой запрос ещё завершается. Дождитесь отмены и повторите закрытие.')
