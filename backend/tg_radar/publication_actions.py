"""Confirmed publication maintenance; identities survive ordinary deletion."""
from contextlib import closing
import hashlib
import json
import sqlite3
import time
from .database import DataError
from .service import now, encode, require, create_digest


def manage(data, request):
    require(isinstance(request, dict) and set(request) <= {'scope','operation','ids','token','confirm','days','offset','limit'})
    scope, operation = request.get('scope'), request.get('operation')
    require(scope in ('all','review','archive','selected'))
    require(operation in ('preview','delete','archive','restore','reset','export'))
    require((operation != 'reset' or scope == 'all') and (scope != 'all' or operation in ('preview','reset')))
    ids=request.get('ids')
    require(scope!='all' or ids is None)
    require(ids is None or isinstance(ids,list) and len(ids)<=1000 and all(isinstance(x,str) for x in ids))
    days=request.get('days',3)
    require(type(days) is int and 1<=days<=30)
    require(operation=='export' or not ({'offset','limit'} & set(request)))
    offset=request.get('offset',0);limit=request.get('limit')
    require(type(offset) is int and offset>=0 and (limit is None or type(limit) is int and 1<=limit<=100) and (offset==0 or limit is not None))
    with data.database.connection() as c:
        where={'all':'1=1','review':"r.status='needs_review'",'archive':"r.status IN ('archived','rejected')",'selected':'1=1'}[scope]
        if scope in ('review','archive'):where+=' AND d.demo=0'
        if scope=='review':where+=' AND NOT EXISTS(SELECT 1 FROM known_identities k WHERE k.discovery_id=d.id AND k.processed_at IS NOT NULL)'
        require(scope!='selected' or bool(ids))
        if ids is not None:
            where+=' AND d.id IN ('+','.join('?' for _ in ids)+')'
        rows=c.execute('SELECT d.id FROM discoveries d JOIN review_state r ON r.discovery_id=d.id WHERE '+where,ids or []).fetchall()
        keys=sorted(r[0] for r in rows)
        token=hashlib.sha256(encode([scope,keys]).encode()).hexdigest()
        result={'count':len(keys),'token':token,'protected':0,'analyses':0,'jobs':0,'notes':0}
        for key in keys:
            result['protected']+=int(bool(c.execute('SELECT 1 FROM review_state r WHERE discovery_id=? AND (favorite=1 OR interesting=1) UNION SELECT 1 FROM notes WHERE discovery_id=? AND trim(body)<>\'\' UNION SELECT 1 FROM discovery_collections WHERE discovery_id=? UNION SELECT 1 FROM user_overrides WHERE discovery_id=?',(key,)*4).fetchone()))
            for table,field in (('ai_results','analyses'),('pipeline_jobs','jobs'),('notes','notes')):
                result[field]+=c.execute(f'SELECT COUNT(*) FROM {table} WHERE discovery_id=?'+(" AND trim(body)<>''" if table=='notes' else ''),(key,)).fetchone()[0]
        if operation=='export':
            if request.get('token') is not None:
                require(request['token']==token,'Список изменился во время подготовки. Повторите копирование.')
            page=keys[offset:offset+limit] if limit is not None else keys
            # Reuse the shared profile/schema lookup for each bounded batch.
            # Keep the previously stable id ordering and avoid SQLite parameter limits.
            items={item['id']:item for start in range(0,len(page),200)
                   for item in data._items(c,page[start:start+200],limit=200)}
            return {**result,'items':[items[key] for key in page if key in items],
                    'nextOffset':offset+len(page) if limit is not None and offset+len(page)<len(keys) else None}
    if operation=='preview':return result
    require(request.get('confirm') is True and request.get('token')==token,'Список изменился. Откройте подтверждение заново.')
    backup=None
    with data.database.connection(write=True) as c:
        lease=c.execute("SELECT value FROM ai_control WHERE key='lease'").fetchone()
        require(not lease or json.loads(lease[0])['until']<time.time(),'AI ещё работает в другом окне; очистка отменена.')
        current=sorted(r[0] for r in c.execute('SELECT d.id FROM discoveries d JOIN review_state r ON r.discovery_id=d.id WHERE '+where,ids or []))
        require(current==keys,'Список изменился; данные не удалены. Повторите подтверждение.')
        if operation in ('reset','delete'):
            # Hold the writer lock so the backup includes the latest committed notes/decisions.
            backup=data.database.path.with_name(f'tg-radar.before-{operation}-{time.time_ns()}.sqlite3')
            with closing(sqlite3.connect(data.database.path)) as source,closing(sqlite3.connect(backup)) as destination:
                source.backup(destination)
                require(destination.execute('PRAGMA integrity_check').fetchone()[0]=='ok','Резервная копия не прошла проверку.')
        for key in keys:
            if operation in ('delete','reset'):
                c.execute('DELETE FROM publication_groups WHERE member_id=? OR primary_id=?',(key,key))
                for table in ('pipeline_decisions','pipeline_jobs','ai_results','ai_attempts','digest_choices','digest_members','prefilter_decisions','notes','discovery_collections','user_overrides','review_state'):
                    c.execute(f'DELETE FROM {table} WHERE discovery_id=?',(key,))
                c.execute('DELETE FROM activity WHERE discovery_id=?',(key,))
                if operation=='delete':
                    # No FK to discoveries by design: minimal source identities are tombstones.
                    c.execute('UPDATE known_identities SET processed_at=coalesce(processed_at,?) WHERE discovery_id=?',(now(),key))
                c.execute('DELETE FROM discoveries WHERE id=?',(key,))
            else:
                c.execute('UPDATE review_state SET status=?,digest_selected=0,updated_at=? WHERE discovery_id=?',('archived' if operation=='archive' else 'new',now(),key))
                data._digest_choice(c,key,'exclude' if operation=='archive' else None)
                c.execute('INSERT OR REPLACE INTO user_overrides VALUES(?,?,?)',(key,'manual_'+operation,now()))
                if operation=='restore':c.execute('UPDATE known_identities SET processed_at=NULL WHERE discovery_id=?',(key,))
        if operation=='reset':
            for table in ('known_identities','source_checkpoints','digest_choices','digest_members','digest_exports','digest_batches','scan_source_results','scan_runs','pipeline_decisions','pipeline_jobs','pipeline_runs','pipeline_commands','ai_requests','activity','commands'):
                c.execute(f'DELETE FROM {table}')
            c.execute('DELETE FROM ai_control')
            c.execute("DELETE FROM pipeline_control WHERE key NOT IN ('settings','primary_qwen_v1')")
            for source in c.execute("SELECT id,settings FROM sources WHERE kind='telegram'").fetchall():
                settings=json.loads(source['settings']);settings['backfillDays']=days
                c.execute('UPDATE sources SET settings=? WHERE id=?',(encode(settings),source['id']))
            c.execute("UPDATE sources SET last_attempt_at=NULL,last_success_at=NULL,status='idle',error=NULL,fetched_count=0,new_count=0,known_count=0,http_status=NULL,next_allowed_at=NULL")
            create_digest(c,1)
            data._meta(c,'batch',1)
            data._meta(c,'scan',None)
        data._meta(c,'undo',None)
        data._sync_members(c)
        data._meta(c,'revision',data._get(c,'revision')+1)
        if c.execute('PRAGMA foreign_key_check').fetchone() or c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
            raise DataError('INTEGRITY_ERROR','Проверка связей не пройдена; операция отменена.')
    return {**result,'backup':backup.name if backup else None,'snapshot':data.snapshot()}
