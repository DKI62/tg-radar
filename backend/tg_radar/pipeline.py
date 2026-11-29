"""Persistent evening workflow with bounded recovery of explicitly approved free queues."""
import ctypes
import hashlib
import json
import os
import re
import threading
import time
import uuid
from .service import now, encode, require, text
from .database import DataError
from .content import evidence, source_text, grounded_evidence, ai_permitted
from .ai.contracts import fingerprint, prefilter
from .ai.providers import AIError, inference_lease_seconds
from .ai.service import PRIMARY_MODEL
from .ai.intelligence_contract import DEFAULT_PROFILES
from .workflow import route_result, ROUTING_POLICY
from .interests import normalize_profiles, profile_key

ACTIVE = ('enriching','waiting_for_model','analyzing','validating')
DONE = ('completed','needs_review','canceled')
DEFAULTS = {'showDemo':False,'cloudEnabled':False,'cloudMaxPerRun':5,'excludeKeywords':[], 'interestProfiles': DEFAULT_PROFILES, 'profilesCloudConsent': False,'autoResume':True,'batchSize':12,'requestDelay':4,'newOnly':False}

# Use the same collection after pause, even if a newer collection has since completed.
NEW_SCOPE = """(? IS NULL OR EXISTS (SELECT 1 FROM pipeline_runs r JOIN discoveries d ON d.id=pipeline_jobs.discovery_id
    WHERE r.id=? AND pipeline_jobs.run_id=r.id AND d.created_at>=r.created_at))"""

RESUME_SCOPE = '(? IS NULL OR id IN (SELECT value FROM json_each(?)))'
RESUMABLE = "('queued','paused','waiting_for_route','waiting_for_model')"
JOB_ORDER = """(priority>=100) DESC, CASE WHEN priority>=100 THEN priority ELSE priority +
              MIN(100, MAX(0, (unixepoch()-unixepoch(created_at))/600)) END DESC,created_at,id"""


def special_priority_signal(content):
    # A source-provided section heading is a signal for triage, not proof of severity.
    return bool(re.search(r'\b(?:security\s*:|(?:security update|security advisory|critical vulnerability|breaking changes?|deprecat(?:ed|ion))\b)', content, re.I))


def alive(pid):
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000,False,int(pid))
        if not handle: return ctypes.get_last_error() == 5
        code = ctypes.c_ulong()
        try: return bool(kernel.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value == 259
        finally: kernel.CloseHandle(handle)
    try: os.kill(int(pid),0); return True
    except ProcessLookupError: return False
    except PermissionError: return True


class Pipeline:
    def __init__(self,data,ai,collector):
        self.data,self.db,self.ai,self.collector = data,data.database,ai,collector
        self.guard = threading.RLock()
        self.thread = None
        self._retry_timer = None
        self.event = threading.Event()
        self.intent = 'pause'
        self.owner = 'pipeline:'+uuid.uuid4().hex
        self.closed = False
        self.stop_after_current = False
        self.batch_limit = None
        self.target_ids = None
        self.batch_processed = self.batch_total = 0
        self.ai.pipeline=self
        with self.db.connection() as c:
            owner = self._get(c, 'owner')
        if owner and alive(owner['pid']):
            self._arm_free_retry()
            return
        with self.db.connection(write=True) as c:
            settings={**DEFAULTS,**(self._get(c,'settings') or {})}
            settings['interestProfiles']=normalize_profiles(settings['interestProfiles'])
            self._set(c,'settings',settings)
            owner = self._get(c,'owner')
            if owner and not alive(owner['pid']):
                c.execute("UPDATE pipeline_jobs SET status='paused',error_code='INTERRUPTED',error=? WHERE status IN ('enriching','waiting_for_model','analyzing','validating') AND completed_at IS NULL",('Предыдущий процесс завершился; задание можно возобновить.',))
                c.execute("UPDATE pipeline_runs SET status='paused',phase='interrupted' WHERE status='running'")
                lease = self.ai._control(c,'lease')
                if lease and lease['owner'] == owner['id']: c.execute("DELETE FROM ai_control WHERE key='lease'")
                self._set(c,'owner',None)
                self._set(c,'paused',True)

            if not owner or not alive(owner['pid']):
                c.execute("""UPDATE pipeline_jobs SET status='canceled',completed_at=?,error_code='INTERRUPTED',
                    error='Запустите проверку интереса заново.' WHERE origin='interest_preview' AND completed_at IS NULL""", (now(),))
                preview=self._get(c,'interest_preview')
                if preview and 'draft' in preview:
                    self._set(c,'interest_preview',None)

        self._arm_free_retry()

    def _arm_free_retry(self):
        with self.guard:
            if self.closed:
                return
            with self.db.connection() as c:
                scheduled=self._get(c,'free_retry')
            if not scheduled:
                return
            if self._retry_timer:
                self._retry_timer.cancel()
            self._retry_timer=threading.Timer(max(1,scheduled['at']-time.time()),self._retry_free)
            self._retry_timer.daemon=True
            self._retry_timer.start()

    def _retry_free(self):
        try:
            self.command({'requestId':'free-resume-'+uuid.uuid4().hex,'action':'resume'},automatic=True)
        except DataError:
            # Defer a wake-up when another window or manual analysis holds the queue.
            with self.guard,self.db.connection(write=True) as c:
                scheduled=self._get(c,'free_retry')
                if self.closed or not scheduled:
                    return
                self._set(c,'free_retry',{**scheduled,'at':time.time()+30})
            self._arm_free_retry()

    @staticmethod
    def _get(c,key):
        row=c.execute('SELECT value FROM pipeline_control WHERE key=?',(key,)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _set(c,key,value):
        c.execute('INSERT INTO pipeline_control VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,encode(value)))

    @staticmethod
    def _latest_collection(c):
        row=c.execute("SELECT id FROM pipeline_runs WHERE scan_id IS NOT NULL ORDER BY created_at DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def state(self,offset=0,job_filter='all'):
        require(type(offset) is int and 0<=offset<=1000000)
        require(isinstance(job_filter,str) and job_filter in (*ACTIVE,*DONE,'queued','paused','failed','waiting_for_route','all','active','quota'))
        scope=(" AND ( ?='all' OR (?='active' AND j.status IN ('enriching','waiting_for_model','analyzing','validating'))"
               " OR (?='quota' AND j.status='paused' AND j.error_code IN ('AI_RATE_LIMIT','AI_BUDGET')) OR j.status=? )")
        filters=(job_filter,)*4
        with self.db.connection() as c:
            filtered_total=c.execute("SELECT COUNT(*) FROM pipeline_jobs j WHERE j.schema_version=4 AND j.origin<>'interest_preview'"+scope,filters).fetchone()[0]
            jobs=[dict(r) for r in c.execute('''SELECT j.*,json_extract(d.payload,'$.title') AS title,
                json_extract(d.payload,'$.sourceName') AS source_name, coalesce(p.route,'') AS route,coalesce(p.reason,'') AS reason,r.actual_model FROM pipeline_jobs j
                JOIN discoveries d ON d.id=j.discovery_id LEFT JOIN pipeline_decisions p ON p.job_id=j.id LEFT JOIN ai_results r ON r.rowid=j.result_ref WHERE j.schema_version=4 AND j.origin!='interest_preview'
                '''+scope+'''
                ORDER BY CASE WHEN j.status IN ('analyzing','validating','enriching','waiting_for_model') THEN 0
                WHEN j.status='failed' THEN 1 WHEN j.status='queued' THEN 2 ELSE 3 END,j.priority DESC,j.created_at,j.id LIMIT 100 OFFSET ?''',(*filters,offset))]
            counts={r[0]:r[1] for r in c.execute("SELECT status,COUNT(*) FROM pipeline_jobs WHERE schema_version=4 AND origin<>'interest_preview' GROUP BY status")}
            wc=self.data._workflow_counts(c,real_only=True)
            routes={key:wc[key] for key in ('digest','review','watch','archive')}
            current=next((j for j in jobs if j['status'] in ACTIVE and j['completed_at'] is None),None)
            if current is None:
                row=c.execute("SELECT j.*,json_extract(d.payload,'$.title') AS title,'' AS route,'' AS reason FROM pipeline_jobs j JOIN discoveries d ON d.id=j.discovery_id WHERE j.status IN ('enriching','waiting_for_model','analyzing','validating') AND j.completed_at IS NULL ORDER BY j.started_at DESC LIMIT 1").fetchone()
                if row: current=dict(row)
            owner=self._get(c,'owner')
            if not owner or not alive(owner['pid']):
                current=None
            active_route=self.ai._routing if self.ai._pipeline_active else None
            if current:
                current={**current,'actual_model':None,'provider':'','model':''}
            if current and active_route and current['discovery_id']==active_route['itemId']:
                current={**current,'provider':active_route['provider'],'model':active_route['model']}
            else:
                active_route=None
            run=dict(c.execute('SELECT * FROM pipeline_runs ORDER BY created_at DESC LIMIT 1').fetchone() or {})
            collection=None
            if run.get('scan_id'):
                with self.collector._lock:
                    live=self.collector._runs.get(run['scan_id'])
                    if live: collection={**{k:live[k] for k in ('phase','currentSource','checked','total','newCount','known','fetched','status','filtered','errors')},'warnings':[r['warning'] for r in live['results'] if r.get('warning')]}
                if collection is None:
                    row=c.execute('SELECT status,processed,new_count,duplicate_count FROM scan_runs WHERE id=?',(run['scan_id'],)).fetchone()
                    if row: collection={'status':row['status'],'fetched':row['processed'],'newCount':row['new_count'],'known':row['duplicate_count']}
            if collection is not None:
                collection['queueAdded']=c.execute('SELECT COUNT(*) FROM pipeline_jobs WHERE run_id=?',(run.get('id'),)).fetchone()[0]
            mode = self.ai._settings(c)['mode']
            schedule = self._get(c, 'free_retry') or {}
            if schedule.get('mode', mode) != mode:
                schedule = {}
            resume_plan=self._get(c,'resume_plan')
            resume_count=(c.execute(
                f"SELECT COUNT(*) FROM pipeline_jobs WHERE origin<>'interest_preview' AND status IN {RESUMABLE} AND {RESUME_SCOPE}",
                (encode(resume_plan['ids']),)*2).fetchone()[0] if resume_plan else c.execute(
                "SELECT COUNT(*) FROM pipeline_jobs WHERE schema_version=4 AND origin<>'interest_preview' AND status IN ('paused','waiting_for_route')").fetchone()[0])
            latest_collection=self._latest_collection(c)
            new_queued=c.execute(
                f"SELECT COUNT(*) FROM pipeline_jobs WHERE schema_version=4 AND status='queued' AND {NEW_SCOPE}",
                (latest_collection,latest_collection)).fetchone()[0] if latest_collection else 0
            blocked=c.execute("""SELECT error_code AS code,error AS message FROM pipeline_jobs
                WHERE schema_version=4 AND origin<>'interest_preview' AND error IS NOT NULL AND status IN ('waiting_for_route','paused')
                AND error_code IN ('AI_FREE_WAIT','AI_RATE_LIMIT','AI_MODEL_BLOCKED','AI_UNAVAILABLE',
                                  'AI_AUTH','AI_KEY_MISSING','AI_CONSENT','AI_BILLING','AI_BUDGET','CLOUD_RUN_LIMIT','AI_MONEY_LIMIT')
                AND (? IN ('auto','budget') OR error_code <> 'AI_FREE_WAIT')
                ORDER BY CASE WHEN error_code IN ('AI_AUTH','AI_KEY_MISSING','AI_BILLING','AI_CONSENT','AI_MONEY_LIMIT')
                              THEN 0 ELSE 1 END,coalesce(completed_at,started_at,created_at) DESC LIMIT 1""", (mode,)).fetchone()
            return {'settings':self._get(c,'settings'),'paused':bool(self._get(c,'paused')),'current':current,
                'running':bool(owner and alive(owner['pid'])), 'aiRoute':active_route,
                'routeAttempts':self.ai._control(c,'catalog:history') or [],
                'nextRetryAt':schedule.get('at'), 'retryBusy':bool(schedule.get('busy')),
                'pausedByUser':self._get(c,'paused_by_user'), 'resumeCount':resume_count, 'blockingJob':dict(blocked) if blocked else None,
                'waitingCount':c.execute("SELECT COUNT(*) FROM pipeline_jobs WHERE schema_version=4 AND status='paused' AND error_code IN ('AI_FREE_WAIT','AI_RATE_LIMIT','AI_BUDGET')").fetchone()[0],
                'successfulCount':c.execute("SELECT COUNT(*) FROM pipeline_jobs WHERE schema_version=4 AND status IN ('completed','needs_review') AND result_ref IS NOT NULL").fetchone()[0],
                'revision':self.data._get(c,'revision'),
                'jobs':jobs,'counts':counts,'routes':routes,'total':sum(counts.values()),'offset':offset,
                'jobFilter':job_filter,'filteredTotal':filtered_total,'newQueued':new_queued,
                'batch':{'processed':self.batch_processed,'total':self.batch_total,'limit':self.batch_limit},
                'recentResults':[{**dict(r),'analysis_checks':json.loads(r['analysis_checks']) if r['analysis_checks'] else None} for r in c.execute("SELECT j.*,json_extract(d.payload,'$.title') AS title,coalesce(p.route,'') AS route,coalesce(p.reason,'') AS reason,r.actual_model,CASE WHEN json_valid(r.usage) THEN r.usage END AS analysis_checks FROM pipeline_jobs j JOIN discoveries d ON d.id=j.discovery_id LEFT JOIN pipeline_decisions p ON p.job_id=j.id LEFT JOIN ai_results r ON r.rowid=j.result_ref WHERE j.schema_version=4 AND j.origin<>'interest_preview' AND j.status IN ('completed','needs_review','failed') AND j.completed_at IS NOT NULL ORDER BY j.completed_at DESC,coalesce(j.result_ref,0) DESC,j.id DESC LIMIT 10")],
                'run':run,'collection':collection,'history':self._history(c,offset),
                'demo':{**self._demo(c),'removed':self.data._get(c,'demo_removed') or 0},
                'cachedRoutingAvailable':c.execute('SELECT COUNT(DISTINCT discovery_id) FROM ai_results WHERE schema_version IN (4,5)').fetchone()[0],
                'legacyJobs':c.execute('SELECT COUNT(*) FROM pipeline_jobs WHERE schema_version<4').fetchone()[0],
                'simonReplacementAvailable':bool(c.execute("SELECT 1 FROM sources WHERE id='public-simon' AND url='https://simonwillison.net/atom/everything/' AND removed=0").fetchone())}

    def _history(self,c,offset):
        query="FROM pipeline_jobs j JOIN discoveries d ON d.id=j.discovery_id WHERE j.schema_version=4 AND j.origin<>'interest_preview' AND j.status IN ('completed','needs_review','failed') AND j.completed_at IS NOT NULL AND NOT EXISTS(SELECT 1 FROM pipeline_history_hidden h WHERE h.job_id=j.id AND h.completed_at=j.completed_at)"
        total=c.execute('SELECT COUNT(*) '+query).fetchone()[0]
        position=min(offset//10*10,max(0,(total-1)//10*10))
        rows=[dict(r) for r in c.execute('SELECT j.*,json_extract(d.payload,\'$.title\') AS title '+query+' ORDER BY j.completed_at,coalesce(j.result_ref,(SELECT a.rowid FROM ai_attempts a WHERE a.discovery_id=j.discovery_id AND a.provider=j.provider AND a.model=j.model ORDER BY a.updated_at DESC,a.rowid DESC LIMIT 1),0),j.id LIMIT 10 OFFSET ?',(position,))]
        items={x['id']:x for x in self.data._items(c,[r['discovery_id'] for r in rows])} if rows else {}
        for row in rows:
            item=items[row['discovery_id']]
            row['publication']=self.data._public_item(item)
            row['route']='archive' if item['reviewStatus'] in ('archived','rejected') else 'watch' if item['reviewStatus']=='deferred' else 'review' if item['reviewStatus']=='needs_review' else 'digest' if item['digestSelected'] else ''
        return {'items':rows,'total':total,'offset':position,'pages':max(1,(total+9)//10)}

    @staticmethod
    def _demo(c):
        return {'total':c.execute('SELECT COUNT(*) FROM discoveries WHERE demo=1').fetchone()[0],
            'notes':c.execute("SELECT COUNT(*) FROM notes n JOIN discoveries d ON d.id=n.discovery_id WHERE d.demo=1 AND length(trim(n.body))>0").fetchone()[0],
            'collections':c.execute('SELECT COUNT(DISTINCT x.discovery_id) FROM discovery_collections x JOIN discoveries d ON d.id=x.discovery_id WHERE d.demo=1').fetchone()[0],
            'digests':c.execute('SELECT COUNT(DISTINCT x.discovery_id) FROM digest_members x JOIN discoveries d ON d.id=x.discovery_id WHERE d.demo=1').fetchone()[0]}

    def configure(self,patch):
        require(isinstance(patch,dict) and bool(patch) and set(patch)<=set(DEFAULTS) | {'interestFeedback'})
        feedback=patch.get('interestFeedback')
        if 'interestFeedback' in patch:
            require(len(patch)==1 and isinstance(feedback,dict) and set(feedback)=={'profileId','itemId','value'}
                    and isinstance(feedback['profileId'],str) and isinstance(feedback['itemId'],str)
                    and feedback['value'] in ('useful','uninteresting'))
        for k,v in patch.items():
            if k in ('showDemo','cloudEnabled','profilesCloudConsent','autoResume','newOnly'): require(type(v) is bool)
            elif k=='cloudMaxPerRun': require(type(v) is int and 1<=v<=5)
            elif k=='batchSize': require(type(v) is int and 1<=v<=1000)
            elif k=='requestDelay': require(type(v) is int and 0<=v<=60)
            elif k=='excludeKeywords': require(isinstance(v,list) and len(v)<=20 and all(isinstance(s,str) and 3<=len(s)<=80 for s in v))
        with self.guard,self.db.connection(write=True) as c:
            require(not self.thread or not self.thread.is_alive() or patch == {'profilesCloudConsent':False},'Остановите очередь перед изменением режима.')
            if patch.get('cloudEnabled') or patch.get('profilesCloudConsent'):
                require(self.ai._settings(c)['consent'],'Сначала подтвердите категории передаваемых данных в настройках OpenRouter.')
            settings=self._get(c,'settings')
            previous=settings['interestProfiles']
            if feedback:
                title=self.ai._item(c,text(feedback['itemId'],160))['title'].strip()[:200]
                selected=next((p for p in previous if p['id']==feedback['profileId'] and p['enabled']),None)
                require(selected is not None,'Интерес недоступен. Откройте настройки интересов.')
                target='positiveExamples' if feedback['value']=='useful' else 'negativeExamples'
                changed={**selected}
                for field in ('positiveExamples','negativeExamples'):
                    changed[field]=[v for v in selected[field] if v.casefold()!=title.casefold()]
                require(len(changed[target])<6,'В интересе уже 6 примеров. Освободите место в настройках.')
                changed[target].append(title)
                patch={'interestProfiles':[changed if p is selected else p for p in previous]}
            if 'interestProfiles' in patch:
                profiles=normalize_profiles(patch['interestProfiles'],previous)
                if profile_key(previous)!=profile_key(profiles):
                    self._rebase_priorities(c,profiles)
                    self.data._meta(c,'revision',self.data._get(c,'revision')+1)
                patch={**patch,'interestProfiles':profiles}
            self._set(c,'settings',{**settings,**patch})
            if patch.get('profilesCloudConsent') is False or patch.get('autoResume') is False:
                self._set(c,'free_retry',None)
                if self._retry_timer:
                    self._retry_timer.cancel()
        return self.state()

    def _rebase_priorities(self,c,profiles):
        # Preserve completed analyses and migrate pre-v13 jobs against the profile they used.
        jobs=c.execute("""SELECT id,discovery_id,fingerprint,source_fingerprint,status,priority FROM pipeline_jobs
            WHERE schema_version=4 AND origin<>'interest_preview' AND status<>'canceled'
              AND (source_fingerprint IS NULL OR status IN ('queued','paused','waiting_for_route'))""").fetchall()
        ids=list(dict.fromkeys(row['discovery_id'] for row in jobs))
        items={item['id']:item for start in range(0,len(ids),100)
               for item in self.data._items(c,ids[start:start+100],limit=100)}
        for job in jobs:
            item=items.get(job['discovery_id'])
            if not item:
                continue
            if not item['isDemo']:
                item['_pipeline']=True
            if not job['source_fingerprint'] and fingerprint(item)==job['fingerprint']:
                c.execute('UPDATE pipeline_jobs SET source_fingerprint=? WHERE id=?',
                          (fingerprint(item,source_only=True),job['id']))
            if job['priority']<100 and job['status'] in ('queued','paused','waiting_for_route'):
                priority=prefilter({**item,'_interest_profiles':profiles})['score']
                c.execute('UPDATE pipeline_jobs SET priority=? WHERE id=?',(priority,job['id']))

    @staticmethod
    def _draft(profile):
        require(isinstance(profile,dict))
        return normalize_profiles([{**{k:v for k,v in profile.items() if k not in ('id','version')},'enabled':True}])[0]

    def preview_interest(self, profile):
        draft=self._draft(profile)
        with self.db.connection() as c:
            items=self.data._items(c,limit=120)
        from .workflow import triage
        rows=[]
        for item in items:
            if item['isDemo']:
                continue
            match=prefilter({**item,'_interest_profiles':[draft]})
            candidate=triage(item)['decision']=='candidate'
            rows.append({'id':item['id'],'title':item['title'],
                         'score':match['score'] if candidate and match['interestId'] else 0,
                         'aiAllowed':candidate and ai_permitted(item),'interestName':match['interestName']})
        strong=sorted((row for row in rows if row['score'] >= 20),key=lambda row:-row['score'])[:3]
        weak=sorted((row for row in rows if row['score'] < 20),key=lambda row:row['score'])[:3]
        return {'sampled':len(rows),'stronger':strong,'weaker':weak}

    def command(self,request,automatic=False):
        require(isinstance(request,dict) and set(request)<={'requestId','action','jobId','limit','telegramDays'} and {'requestId','action'}<=set(request))
        days=request.get('telegramDays',0)
        require(type(days) is int and days in (0,1,3,7,14,30) and ('telegramDays' not in request or request['action']=='collect'))
        request_id=text(request['requestId'],100); action=request['action']
        require(action in ('collect','enqueue','analyze','analyze_new','finish_current','pause','resume','stop','retry_failed','priority','skip','remove','retry','hide_demo','cleanup_demo','reapply_routes','replace_simon','use_primary_model','hide_history'))
        limit=request.get('limit',0)
        require(type(limit) is int and 0<=limit<=1000)
        explicit_only=False
        new_run=None
        resume_ids=None
        target_ids=None
        with self.guard:
            with self.db.connection(write=True) as c:
                if automatic:
                    schedule=self._get(c,'free_retry')
                    if self.closed or not schedule or schedule['at']>time.time():
                        return
                    policy=self._get(c,'settings')
                    settings=self.ai._settings(c)
                    if (not policy['autoResume'] or not schedule.get('busy') and (not policy['profilesCloudConsent'] or settings['mode']=='ollama' or not settings['consent'])
                            or schedule.get('mode',settings['mode'])!=settings['mode'] or not c.execute(
                                "SELECT 1 FROM pipeline_jobs WHERE status='paused' AND error_code IN ('AI_FREE_WAIT','AI_RATE_LIMIT','AI_BUDGET')").fetchone()):
                        self._set(c,'free_retry',None)
                        return
                    require(not self.ai._busy(),'AI занят другой задачей.')
                    limit=schedule['limit']
                    explicit_only=schedule.get('explicitOnly',False)
                    new_run=schedule.get('newRun')
                previous=c.execute('SELECT 1 FROM pipeline_commands WHERE id=?',(request_id,)).fetchone()
                if previous: return self.state()
                if action in ('pause','stop','analyze','analyze_new','enqueue','resume','retry_failed','use_primary_model'):
                    self._set(c,'free_retry',None)
                c.execute('INSERT INTO pipeline_commands VALUES(?,?)',(request_id,now()))
                if action in ('collect','enqueue','analyze','analyze_new','resume','retry_failed'):
                    require(not self.closed,'Приложение завершает работу.')
                    require(not self.thread or not self.thread.is_alive(),'Очередь уже выполняется.')
                    owner=self._get(c,'owner')
                    require(not owner or owner['id']==self.owner or not alive(owner['pid']),'Конвейер работает в другом окне.')
                    self._set(c,'owner',{'id':self.owner,'pid':os.getpid()})
                    self._set(c,'paused',False)
                    self._set(c,'paused_by_user',False)
                    self.batch_limit=limit or None
                    self.stop_after_current=False
                    self.collection_days=days
                    self.batch_processed=self.batch_total=0
                    if action=='analyze_new':
                        new_run=self._latest_collection(c)
                        require(new_run is not None,'Сначала соберите новости.')
                    elif action=='resume' and not automatic:
                        new_run=self._get(c,'batch_new_run')
                    if action!='collect':
                        self._set(c,'batch_new_run',new_run)
                    if action=='resume':
                        plan=self._get(c,'resume_plan')
                        if plan:
                            resume_ids=encode(plan['ids'])
                            new_run=plan.get('newRun')
                            explicit_only=plan.get('explicitOnly',False)
                            if plan.get('explicit'):
                                target_ids=tuple(plan['ids'])
                        elif not automatic:
                            legacy=c.execute("SELECT id FROM pipeline_jobs WHERE schema_version=4 AND origin<>'interest_preview' AND status IN ('paused','waiting_for_route')").fetchall()
                            resume_ids=encode([row['id'] for row in legacy])
                        if not automatic:
                            require(resume_ids and c.execute(
                                f"SELECT 1 FROM pipeline_jobs WHERE origin<>'interest_preview' AND status IN {RESUMABLE} AND {RESUME_SCOPE}",
                                (resume_ids,resume_ids)).fetchone(),'Нет остановленной партии. Запустите новую партию явно.')
                    elif action=='retry_failed':
                        failed=c.execute('''SELECT id FROM pipeline_jobs WHERE schema_version=4 AND origin<>'interest_preview' AND status='failed'
                            ORDER BY priority DESC,created_at,id LIMIT ?''',(limit or 1000,)).fetchall()
                        require(bool(failed),'Нет ошибок для повторного анализа.')
                        resume_ids=encode([row['id'] for row in failed])
                    elif action!='collect':
                        self._set(c,'resume_plan',None)
                    if automatic:
                        c.execute(f"""UPDATE pipeline_jobs SET status='queued',error=NULL,error_code=NULL
                            WHERE schema_version=4 AND status='paused' AND error_code IN ('AI_FREE_WAIT','AI_RATE_LIMIT','AI_BUDGET')
                              AND (?=0 OR origin<>'queue') AND {NEW_SCOPE} AND {RESUME_SCOPE}""",
                                  (int(explicit_only),new_run,new_run,resume_ids,resume_ids))
                    elif action in ('resume','retry_failed'):
                        c.execute(f"""UPDATE pipeline_jobs SET status='queued',error=NULL,error_code=NULL,completed_at=NULL
                            WHERE schema_version=4 AND origin<>'interest_preview' AND status IN {RESUMABLE if action=='resume' else "('failed')"}
                            AND {NEW_SCOPE} AND {RESUME_SCOPE}""",(new_run,new_run,resume_ids,resume_ids))
                    if action in ('collect','enqueue'):
                        c.execute('INSERT INTO pipeline_runs VALUES(?,?,?,?,?,?,?)',(request_id,'running','collecting' if action=='collect' else 'prefilter',None,now(),None,None))
                elif action=='hide_history':
                    job_id=text(request.get('jobId'),100)
                    job=c.execute("SELECT completed_at FROM pipeline_jobs WHERE id=? AND status IN ('completed','needs_review','failed') AND completed_at IS NOT NULL",(job_id,)).fetchone()
                    require(bool(job),'Запись истории больше недоступна.')
                    c.execute('INSERT OR IGNORE INTO pipeline_history_hidden(job_id,completed_at) VALUES(?,?)',(job_id,job['completed_at']))
                elif action=='finish_current':
                    self.stop_after_current=True
                elif action in ('pause','stop'):
                    self.intent='cancel' if action=='stop' else 'pause'; self.event.set(); self._set(c,'paused',True)
                    self._set(c,'paused_by_user',action=='pause')
                    if action=='stop':
                        self._set(c,'resume_plan',None)
                        c.execute("UPDATE pipeline_jobs SET status='canceled',completed_at=? WHERE status IN ('queued','paused','failed','waiting_for_model','waiting_for_route')",(now(),))
                elif action in ('priority','skip','remove','retry'):
                    job_id=text(request.get('jobId'))
                    job=c.execute('SELECT * FROM pipeline_jobs WHERE id=?',(job_id,)).fetchone(); require(job is not None and job['origin']!='interest_preview','Задание не найдено.')
                    if action=='priority': c.execute('UPDATE pipeline_jobs SET priority=100 WHERE id=?',(job_id,))
                    elif action=='retry':
                        require(job['schema_version']==4,'Старая версия анализа. Создайте новую очередь для повторной обработки.')
                        require(job['status'] in ('failed','paused','canceled','waiting_for_model','waiting_for_route'),'Это задание не требует повторной попытки.')
                        c.execute("UPDATE pipeline_jobs SET status='queued',error=NULL,error_code=NULL,completed_at=NULL WHERE id=?",(job_id,))
                    elif job['status'] in ACTIVE:
                        self.intent='skip'; self.event.set()
                    else: c.execute("UPDATE pipeline_jobs SET status='canceled',completed_at=? WHERE id=?",(now(),job_id))
                elif action=='use_primary_model':
                    require(not self.thread or not self.thread.is_alive(),'Приостановите очередь и дождитесь остановки.')
                    ai_settings=self.ai._settings(c)
                    ai_settings.update(mode='ollama',ollamaModel=PRIMARY_MODEL)
                    c.execute('UPDATE ai_settings SET value=? WHERE id=1',(encode(ai_settings),))
                elif action=='hide_demo':
                    self._set(c,'settings',{**self._get(c,'settings'),'showDemo':False})
                elif action in ('cleanup_demo','reapply_routes'):
                    owner=self._get(c,'owner')
                    require(not owner or not alive(owner['pid']),'Приостановите очередь и дождитесь остановки.')
                    if action=='cleanup_demo': self._cleanup_demo(c)
                    else: self._reapply_routes(c)
                elif action=='replace_simon': self._replace_simon(c)
            if action in ('pause','stop'):
                run=self.state()['run']
                if run and run['phase']=='collecting' and run.get('scan_id'):
                    self.collector.cancel(run['scan_id'])
            if action in ('collect','enqueue','analyze','analyze_new','resume','retry_failed'):
                self.event=threading.Event(); self.intent='pause'
                last=self.state()['run'].get('id')
                self._launch(request_id if action in ('collect','enqueue') else last,
                             collect=action=='collect',prepare=action in ('collect','enqueue'),
                             automatic=automatic,explicit_only=explicit_only,target_ids=target_ids,new_run=new_run,resume_ids=resume_ids)
            if action in ('pause','stop') and self._retry_timer:
                self._retry_timer.cancel()
        return self.state()

    def _replace_simon(self,c):
        row=c.execute("SELECT * FROM sources WHERE id='public-simon' AND url='https://simonwillison.net/atom/everything/' AND removed=0").fetchone()
        require(row is not None,'Замена не требуется.')
        new_id='public-simon-entries-v1'
        c.execute('''INSERT OR IGNORE INTO sources(id,type,name,url,enabled,interval,created_at,updated_at,kind,settings)
            VALUES(?,?,?,?,?,?,?,?,?,?)''',(new_id,row['type'],'Simon Willison · technical entries','https://simonwillison.net/atom/entries/',row['enabled'],row['interval'],now(),now(),row['kind'],row['settings']))
        c.execute('INSERT OR IGNORE INTO source_aliases VALUES(?,?)',(new_id,row['id']))
        old=c.execute('SELECT cursor FROM source_checkpoints WHERE source_id=?',(row['id'],)).fetchone()
        if old:
            cutoff=json.loads(old[0]).get('cutoff')
            if cutoff: c.execute('INSERT OR IGNORE INTO source_checkpoints VALUES(?,?,?)',(new_id,encode({'cutoff':cutoff}),now()))
        c.execute('UPDATE sources SET enabled=0,updated_at=? WHERE id=?',(now(),row['id']))
        self.data._meta(c,'revision',self.data._get(c,'revision')+1)

    def _cleanup_demo(self,c):
        # Explicit action: only untouched, explicitly flagged demo records without user links/history.
        removed=0
        for row in c.execute('SELECT id,payload FROM discoveries WHERE demo=1').fetchall():
            key=row['id']; original=json.loads(row['payload'])
            state=c.execute('SELECT * FROM review_state WHERE discovery_id=?',(key,)).fetchone()
            protected=c.execute('''SELECT 1 WHERE EXISTS(SELECT 1 FROM notes WHERE discovery_id=? AND length(trim(body))>0)
                OR EXISTS(SELECT 1 FROM discovery_collections WHERE discovery_id=?)
                OR EXISTS(SELECT 1 FROM user_overrides WHERE discovery_id=?)
                OR EXISTS(SELECT 1 FROM digest_members WHERE discovery_id=?)
                OR EXISTS(SELECT 1 FROM ai_results WHERE discovery_id=?)
                OR EXISTS(SELECT 1 FROM pipeline_jobs WHERE discovery_id=?)
                OR EXISTS(SELECT 1 FROM ai_attempts WHERE discovery_id=?)
                OR EXISTS(SELECT 1 FROM activity WHERE discovery_id=? AND kind IN ('patch','note'))
                OR EXISTS(SELECT 1 FROM known_identities WHERE discovery_id=? AND processed_at IS NOT NULL)''',(key,)*9).fetchone()
            untouched=state and all(state[k]==original.get(v) for k,v in (('status','reviewStatus'),('category','category'),('priority','priority'),('review_reason','reviewReason')))
            if protected or not untouched or state['favorite'] or state['interesting'] or state['digest_selected']: continue
            for table in ('digest_choices','prefilter_decisions','notes','review_state','known_identities'):
                c.execute(f'DELETE FROM {table} WHERE discovery_id=?',(key,))
            c.execute('DELETE FROM discoveries WHERE id=? AND demo=1',(key,)); removed+=1
        self.data._meta(c,'demo_removed',(self.data._get(c,'demo_removed') or 0)+removed)
        self._set(c,'settings',{**self._get(c,'settings'),'showDemo':False})
        self.data._meta(c,'revision',self.data._get(c,'revision')+1)

    def _reapply_routes(self,c):
        settings=self._get(c,'settings'); applied=0
        for item in self.data._items(c,limit=1000):
            if item.get('isDemo') or item.get('processed'): continue
            pf=self.data.apply_prefilter(c,item,settings['excludeKeywords'])
            if pf and pf['decision'] in ('archive','review') and not pf['protected']:
                c.execute("UPDATE pipeline_jobs SET status='canceled',error_code='PREFILTER',error=?,completed_at=? WHERE discovery_id=? AND status IN ('queued','paused','waiting_for_model','failed')",(pf['reason'],now(),item['id']))
                if pf['decision']=='archive': continue
            item['_pipeline']=True
            job=c.execute('SELECT * FROM pipeline_jobs WHERE discovery_id=? AND fingerprint=? AND schema_version=4 ORDER BY completed_at DESC LIMIT 1',(item['id'],fingerprint(item))).fetchone()
            if not job or not ai_permitted(item): continue
            saved=self.ai._read_saved(c.execute('SELECT * FROM ai_results WHERE rowid=?',(job['result_ref'],)).fetchone(),item)
            saved=saved or self.ai._cached(c,item,job['provider'],job['model'])
            if not saved: continue
            route,reason=route_result(item,saved['result'])
            self._route(c,job,item,route,reason,saved['result'])
            c.execute('UPDATE pipeline_jobs SET status=?,completed_at=?,error=NULL,error_code=NULL WHERE id=?',
                ('needs_review' if route=='review' else 'completed',now(),job['id']))
            applied+=1
        self._set(c,'last_reapplied',applied)
        self.data._sync_members(c)
        self.data._meta(c,'revision',self.data._get(c,'revision')+1)

    def _launch(self,run_id=None,*,collect=False,prepare=False,automatic=False,explicit_only=False,target_ids=None,new_run=None,resume_ids=None):
        self.target_ids=target_ids if target_ids is not None else json.loads(resume_ids) if resume_ids is not None else None
        self.thread=threading.Thread(target=self._work,args=(run_id,collect,prepare,automatic,explicit_only,target_ids,new_run,resume_ids),
                                     daemon=False,name='TG-Radar-pipeline')
        self.thread.start()

    def submit(self,request):
        require(isinstance(request,dict) and {'ids','force'}<=set(request)<={'ids','force','depth','interestPreview'})
        require(request.get('depth','ordinary') in ('ordinary','detailed'))
        ids=request['ids']
        require(isinstance(ids,list) and 1<=len(ids)<=5 and all(isinstance(x,str) for x in ids)
                and len(set(ids))==len(ids) and type(request['force']) is bool)
        force=request['force']
        detailed=request.get('depth')=='detailed'
        require(not detailed or (force and len(ids)==1),'Подробный анализ запускается явно для одной публикации.')
        preview='interestPreview' in request
        require(not preview or (force and not detailed and len(ids)==1))
        draft=self._draft(request['interestPreview']) if preview else None
        origin='interest_preview' if preview else 'detailed' if detailed else 'reanalyze' if force else 'reader' if len(ids)==1 else 'batch'
        group_id=uuid.uuid4().hex
        with self.guard:
            with self.db.connection() as c:
                owner=self._get(c,'owner')
            require(not owner or owner['id']==self.owner or not alive(owner['pid']),
                    'Очередь работает в другом окне.')
            with self.db.connection(write=True) as c:
                require(not self.closed,'Приложение завершает работу.')
                owner=self._get(c,'owner')
                require(not owner or owner['id']==self.owner or not alive(owner['pid']),
                        'Очередь работает в другом окне.')
                running=bool(owner and owner['id']==self.owner and self.thread and self.thread.is_alive())
                require(not running or not self.event.is_set(),'Очередь останавливается. Повторите после остановки.')
                require(not preview or (not running and not self.ai._busy()),'Дождитесь завершения текущей очереди.')
                if preview:
                    c.execute("DELETE FROM pipeline_jobs WHERE origin='interest_preview' AND completed_at IS NOT NULL")
                jobs=[]
                for index,item_id in enumerate(ids):
                    item=self.ai._item(c,item_id)
                    if not item.get('isDemo'):
                        item['_pipeline']=True
                    if preview:
                        require(not item['isDemo'] and ai_permitted(item),'Этот материал недоступен для AI-проверки.')
                        item.update(_interest_profiles=[draft],_interest_preview=group_id)
                    fp=fingerprint(item)
                    src_fp=fingerprint(item,source_only=True)
                    existing=c.execute("""SELECT id,status,origin,completed_at FROM pipeline_jobs
                        WHERE discovery_id=? AND schema_version=4 AND (fingerprint=? OR
                            (?=0 AND origin<>'interest_preview' AND source_fingerprint=? AND status IN ('queued','paused','waiting_for_route')))
                        ORDER BY CASE WHEN fingerprint=? THEN 0 ELSE 1 END,
                                 CASE WHEN status IN ('enriching','waiting_for_model','analyzing','validating','queued')
                                      AND completed_at IS NULL THEN 0 ELSE 1 END,completed_at DESC LIMIT 1""",
                        (item_id,fp,int(preview),src_fp,fp)).fetchone()
                    job_id=existing['id'] if existing else hashlib.sha256(encode([item_id,fp,4,4]).encode()).hexdigest()
                    require(not running or self.target_ids is None or job_id in self.target_ids,
                            'Дождитесь завершения текущего ручного анализа.')
                    if not existing:
                        c.execute("""INSERT INTO pipeline_jobs(id,discovery_id,priority,fingerprint,provider,model,
                            prompt_version,schema_version,status,created_at,origin,force,source_fingerprint)
                            VALUES(?,?,?,?,'','',4,4,'queued',?,?,?,?)""",
                            (job_id,item_id,205-index,fp,now(),origin,int(force),src_fp))
                    elif existing['status'] in ACTIVE and existing['completed_at'] is None:
                        require(not force,'Материал уже анализируется.')
                    elif not (existing['status']=='queued' and existing['origin']!='queue' and not force):
                        c.execute("""UPDATE pipeline_jobs SET priority=?,origin=?,force=?,fingerprint=?,
                            source_fingerprint=?,status='queued',attempts=0,error=NULL,error_code=NULL,
                            completed_at=NULL WHERE id=?""",
                            (205-index,origin,int(force),fp,src_fp,job_id))
                    jobs.append(job_id)
                self._set(c,'interactive',{'id':group_id,'jobs':jobs,'preview':preview})
                self._set(c,'interest_preview',{'id':group_id,'jobId':jobs[0],'draft':draft} if preview else None)
                if not running:
                    self._set(c,'owner',{'id':self.owner,'pid':os.getpid()})
            if not running:
                self.event=threading.Event()
                self.intent='pause'
                self.stop_after_current=False
                self.batch_limit=None
                self.batch_processed=self.batch_total=0
                self._launch(target_ids=tuple(jobs))

    def interactive_state(self,c):
        group=self._get(c,'interactive')
        if not group:
            return None
        records={row['id']:row for row in c.execute(
            """SELECT j.*,r.actual_model,r.fallback FROM pipeline_jobs j LEFT JOIN ai_results r ON r.rowid=j.result_ref
               WHERE j.id IN (%s)""" % ','.join('?' for _ in group['jobs']),group['jobs'])}
        rows=[records[key] for key in group['jobs'] if key in records]
        if not rows:
            return None
        owner=self._get(c,'owner')
        current=next((row for row in rows if row['status'] in ACTIVE and not row['completed_at']),None)
        queued=any(row['status']=='queued' for row in rows)
        active=bool(owner and alive(owner['pid']) and (current or queued))
        waiting=any(row['status'] in ('queued','paused','waiting_for_route') for row in rows)
        failure=next((row for row in rows if row['error'] and row['status'] not in ('completed','needs_review')),None)
        preview=self._get(c,'interest_preview') if group.get('preview') else None
        preview_result=preview.get('result') if preview and preview['id']==group['id'] else None
        results=[]
        for row in rows:
            if row['status'] in ('completed','needs_review') and (row['result_ref'] or preview_result):
                status='cached' if row['reused'] else 'success'
            elif row['status'] in ('failed','canceled','waiting_for_route','paused') and row['error_code']!='INTERRUPTED':
                status='cancelled' if row['status']=='canceled' else 'waiting' if row['status'] in ('waiting_for_route','paused') else 'error'
            else:
                continue
            results.append({'id':row['discovery_id'],'status':status,'provider':row['provider'] or None,
                            'model':row['actual_model'] or row['model'],'code':row['error_code'],
                            'error':row['error'],'fallback':bool(row['fallback']) if status in ('success','cached') else False})
        succeeded=sum(row['status'] in ('success','cached') for row in results)
        status=('running' if active else 'waiting' if waiting else 'cancelled' if any(r['status']=='cancelled' for r in results)
                else 'failed' if failure else 'completed')
        route=self.ai._routing
        display=current or rows[-1]
        live=route if current and route and route['itemId']==current['discovery_id'] else None
        return {'id':group['id'],'status':status,'total':len(rows),'completed':succeeded,
                'currentId':current['discovery_id'] if active and current else None,
                'pendingIds':[row['discovery_id'] for row in rows if row['status']=='queued'] if active else [],
                'provider':live['provider'] if live else None if active else display['provider'] or None,
                'model':live['model'] if live else None if active else display['actual_model'] or display['model'],
                'results':results,'error':failure['error'] if failure and not active else None,
                **({'kind':'interest_preview','preview':preview_result} if group.get('preview') else {})}

    def _enqueue(self,c,run_id,since=None):
        settings=self._get(c,'settings')
        query='SELECT id FROM discoveries WHERE demo=0'+(' AND (created_at>=? OR updated_at>=?)' if since else '')+' ORDER BY created_at DESC'
        ids=[r[0] for r in c.execute(query, (since,since) if since else ())]
        for item in (item for offset in range(0,len(ids),100) for item in self.data._items(c,ids[offset:offset+100],limit=100)):
            if item['processed']: continue
            if item['reviewStatus'] in ('archived','rejected') or item.get('digestDecision')=='exclude': continue
            pf=self.data.apply_prefilter(c,item,settings['excludeKeywords'])
            if pf and pf['decision']=='archive' and not pf['protected']: continue
            if not ai_permitted(item) or (pf and pf['decision']=='review'):
                continue
            item['_pipeline']=True
            fp=fingerprint(item)
            source=fingerprint(item,source_only=True)
            if c.execute("""SELECT 1 FROM pipeline_jobs WHERE discovery_id=? AND schema_version=4
                AND origin<>'interest_preview' AND status<>'canceled'
                AND (fingerprint=? OR source_fingerprint=?)""",(item['id'],fp,source)).fetchone():
                continue
            job_id=hashlib.sha256(encode([item['id'],fp,4,4]).encode()).hexdigest()
            c.execute("""INSERT OR IGNORE INTO pipeline_jobs(id,run_id,discovery_id,priority,fingerprint,
                provider,model,prompt_version,schema_version,status,created_at,source_fingerprint)
                VALUES(?,?,?,?,?,'','',4,4,'queued',?,?)""",(job_id,run_id,item['id'],pf['score'] if pf else prefilter(item)['score'],fp,now(),source))
            c.execute('''UPDATE pipeline_jobs SET status='queued',error=NULL,error_code=NULL,completed_at=NULL WHERE id=? AND status='canceled'
                AND EXISTS(SELECT 1 FROM user_overrides u WHERE u.discovery_id=pipeline_jobs.discovery_id AND u.created_at>pipeline_jobs.completed_at)''',(job_id,))

    def _phase(self,job_id,phase):
        with self.db.connection(write=True) as c:
            if self.event.is_set(): raise DataError('AI_CANCELLED','Операция остановлена пользователем.')
            c.execute('UPDATE pipeline_jobs SET status=? WHERE id=?',(phase,job_id))
            self.ai._set(c,'lease',{'owner':self.owner,'until':time.time()+inference_lease_seconds()})

    def _protected(self,c,item):
        return bool(item['notes'].strip() or item['collections'] or item['favorite'] or item['interesting'] or item['digestSelected'] or
                    c.execute('SELECT 1 FROM user_overrides WHERE discovery_id=?',(item['id'],)).fetchone() or
                    c.execute('SELECT 1 FROM known_identities WHERE discovery_id=? AND processed_at IS NOT NULL',(item['id'],)).fetchone())

    def _route(self,c,job,item,route,reason,result=None):
        # Reload authoritative user state immediately before routing; an in-flight edit wins.
        item=self.data._items(c,[item['id']])[0]
        previous=c.execute('''SELECT p.provenance,j.schema_version FROM pipeline_decisions p JOIN pipeline_jobs j ON j.id=p.job_id
            WHERE p.discovery_id=? ORDER BY p.created_at DESC LIMIT 1''',(item['id'],)).fetchone()
        prior=json.loads(previous['provenance']) if previous else {}
        override=c.execute('SELECT kind FROM user_overrides WHERE discovery_id=?',(item['id'],)).fetchone()
        auto_preserved=bool(item['digestSelected'] and previous and prior.get('automatically_proposed') and not prior.get('user_override') and not override)
        legacy_auto=bool(auto_preserved and previous['schema_version']<4)
        protected=bool(override or item.get('digestDecision') or item['notes'].strip() or item['collections'] or item['favorite'] or item['interesting'] or
            (item['digestSelected'] and not auto_preserved) or item.get('processed'))
        signal=special_priority_signal(source_text(item))
        lean=bool(result and result.get('analysis_version')==5)
        if lean:
            interpretation={'summary_ru':result['summary_ru']}
            if result.get('interest_profile_id') and result.get('interest_name'):
                interpretation.update(interest_id=result['interest_profile_id'],interest_name=result['interest_name'])
            if result['quality']['interpretation_allowed']:
                interpretation['why_it_matters']=result['reason']
        else:
            interpretation=({k:(([] if k in ('limitations','verification_needed') else '') if not result.get('quality',{}).get(
                'interpretation_allowed',not result.get('assumptions')) and k in (
                'why_it_matters','nova_relevance','practical_use','limitations','verification_needed') else result[k])
                for k in ('summary_ru','why_it_matters','nova_relevance','practical_use','limitations','verification_needed','uncertainty')}
                if result else None)
        provenance={**evidence(item),'decision_origin':'deterministic' if result is None else 'AI + deterministic evidence gate',
                    'ai_confidence':result.get('confidence') if result else None,'user_override':protected and not auto_preserved,'legacy_auto_preserved':legacy_auto and protected,
                    'automatically_proposed':route=='digest','policy_version':ROUTING_POLICY, 'utility':result.get('utility') if result else None,'quality':result.get('quality') if result else None,'special_priority_signal':signal,
                    'grounding':result.get('grounding') if result else grounded_evidence(item),
                    'ai_interpretation':interpretation if result and result['quality']['summary_allowed'] else None}
        if protected:
            reason+=(' Предыдущее автоматическое включение сохранено; проверьте его при необходимости.' if auto_preserved else ' Защищённые решения сохранены; автоматическое изменение не применено.')
        else:
            status={'digest':'new','watch':'deferred','review':'needs_review','archive':'archived'}[route]
            c.execute('UPDATE review_state SET status=?,digest_selected=?,updated_at=? WHERE discovery_id=?',(status,int(route=='digest'),now(),item['id']))
        self.data._meta(c,'revision',self.data._get(c,'revision')+1)
        c.execute('INSERT OR REPLACE INTO pipeline_decisions VALUES(?,?,?,?,?,?)',(job['id'],item['id'],route,reason,encode(provenance),now()))
        c.execute("UPDATE pipeline_jobs SET status=?,completed_at=? WHERE id=? AND error_code IS NULL AND status IN ('enriching','waiting_for_model','analyzing','validating')",
            ('needs_review' if route=='review' else 'completed',now(),job['id']))
        self.data._sync_members(c,item['id'])

    def _process(self,job):
        with self.db.connection() as c: item=self.data._items(c,[job['discovery_id']])[0]; settings=self._get(c,'settings')
        explicit=job['origin']!='queue'
        preview=job['origin']=='interest_preview'
        if preview:
            with self.db.connection() as c:
                draft=self._get(c,'interest_preview')
            require(draft and draft['jobId']==job['id'] and 'draft' in draft,'Запустите проверку интереса заново.')
            item.update(_interest_profiles=[draft['draft']],_interest_preview=draft['id'])
        if item.get('processed') and not explicit:
            with self.db.connection(write=True) as c:
                c.execute("UPDATE pipeline_jobs SET status='canceled',completed_at=?,error='Публикация уже завершена в обзоре.' WHERE id=?",(now(),job['id']))
            return
        if not explicit and (item['reviewStatus'] in ('archived','rejected') or item.get('digestDecision')=='exclude'):
            with self.db.connection(write=True) as c:
                c.execute("UPDATE pipeline_jobs SET status='canceled',completed_at=?,error='Материал исключён; исходник сохранён.' WHERE id=?",(now(),job['id']))
            return
        if not item.get('isDemo'):
            item['_pipeline']=True
            item['_detailed']=job['origin']=='detailed'
            item['_lean']=not item['_detailed']
        with self.db.connection(write=True) as c:
            pf=None if explicit else self.data.apply_prefilter(c,item,settings['excludeKeywords'])
            if pf and pf['decision']=='archive' and not pf['protected']:
                self._route(c,job,item,'archive',pf['reason'])
                c.execute("UPDATE pipeline_jobs SET status='completed',completed_at=? WHERE id=?",(now(),job['id']))
                return
        current_fingerprint=fingerprint(item)
        if current_fingerprint!=job['fingerprint']:
            if preview or fingerprint(item,source_only=True)!=job['source_fingerprint']:
                raise DataError('STALE_INPUT','Содержимое изменилось; создайте очередь заново.')
            with self.db.connection(write=True) as c:
                c.execute('UPDATE pipeline_jobs SET fingerprint=? WHERE id=?',(current_fingerprint,job['id']))
            job={**job,'fingerprint':current_fingerprint}
        content=source_text(item)
        if not ai_permitted(item):
            if explicit:
                raise DataError('AI_SOURCE_RESTRICTED','Для этой публикации доступно чтение оригинала без AI.')
            with self.db.connection(write=True) as c:
                self._route(c,job,item,'review','Исходная Telegram-публикация доступна в Reader. AI не разрешён для этого материала; пересказ не создавался.')
                c.execute("UPDATE pipeline_jobs SET status='needs_review',completed_at=? WHERE id=?",(now(),job['id']))
            return
        excluded=next((s for s in settings['excludeKeywords'] if s.casefold() in (item['title']+' '+content).casefold()),None) if not (pf and pf['protected']) else None
        thin=len(content.strip())<100 and not (item['sourceType']=='Telegram' and pf and pf['decision']=='candidate')
        if not explicit and (thin or (excluded and len(content)>=200)):
            group=None; route='archive' if excluded and len(content)>=200 else 'watch'
            reason='Явное пользовательское правило исключения.' if route=='archive' else 'Недостаточно исходных сведений; сохранено для наблюдения без AI-вызова.'
            release=item.get('release') or {}
            # Only content-free prerelease notifications from the same repository form a noise group.
            generic=re.sub(r'v?\d+(?:\.\d+)+(?:[-.][\w.-]+)?','',content.lower()).strip(' .:-\n')
            title_generic=re.sub(r'v?\d+(?:\.\d+)+(?:[-.][\w.-]+)?','',item['title'].lower()).strip(' .:-\n')
            if thin and release.get('prerelease') and generic in ('','release','alpha','prerelease') and title_generic in ('','release','alpha','prerelease'):
                with self.db.connection() as c:
                    previous_rows=c.execute('''SELECT d.id,d.payload FROM discoveries d JOIN pipeline_decisions p ON p.discovery_id=d.id
                        WHERE json_extract(d.payload,'$.release.repository')=? AND d.id<>? AND
                        json_extract(d.payload,'$.release.prerelease')=1 AND length(coalesce(json_extract(d.payload,'$.content.normalized'),''))<100
                        ORDER BY p.created_at LIMIT 100''',(release.get('repository'),item['id'])).fetchall()
                    previous=next((r for r in previous_rows if re.sub(r'v?\d+(?:\.\d+)+(?:[-.][\w.-]+)?','',json.loads(r['payload'])['title'].lower()).strip(' .:-\n') in ('','release','alpha','prerelease')),None)
                if previous: group=previous[0]; route='archive'; reason='Однотипное пустое prerelease-уведомление. Оригинальная версия сохранена в группе.'
            with self.db.connection(write=True) as c:
                self._route(c,job,item,route,reason)
                c.execute('UPDATE pipeline_jobs SET status=?,completed_at=?,group_with=? WHERE id=?',('needs_review' if route=='review' else 'completed',now(),group,job['id']))
            return
        self._phase(job['id'],'waiting_for_model')
        item['_phase_callback']=lambda phase:self._phase(job['id'],phase)
        def quota(conn):
            policy=self._get(conn,'settings')
            if item.get('_pipeline') and not policy['profilesCloudConsent']:
                raise DataError('AI_CONSENT','Требуется разрешение внешнего AI для очереди.')
            sent=self._get(conn,'session_remote') or 0
            if sent>=policy['cloudMaxPerRun']:
                raise DataError('CLOUD_RUN_LIMIT','Лимит этой очереди достигнут; продолжение требует явного Resume.')
            self._set(conn,'session_remote',sent+1)

        item.update(_cloud_quota=quota,_job_id=job['id'],_origin=job['origin'])
        with self.db.connection(write=True) as c:
            ai_settings={**self.ai._settings(c),'_reuse_any':True}
            c.execute('UPDATE pipeline_jobs SET attempts=attempts+1,started_at=? WHERE id=?',(now(),job['id']))
        response=self.ai._analyze(self.owner,item,ai_settings,bool(job['force']),
                                  save=lambda c,answer:self._finish_analysis(c,job,item,answer))
        if response['status']=='waiting':
            due=response.get('retryAt')
            raise AIError(response['code'],response['error'],retry_after=max(0,due-time.time()) if due else 0)
        if response['status'] not in ('cached','success'):
            raise DataError(response.get('code','AI_ERROR'),response.get('error','Анализ не завершён.'))

    def _finish_analysis(self,c,job,item,response):
        fresh=self.ai._item(c,item['id'])
        if item.get('_pipeline'):
            fresh['_pipeline']=True
        if job['origin']=='interest_preview':
            fresh.update(_interest_preview=item['_interest_preview'],_interest_profiles=item['_interest_profiles'])
        if fingerprint(fresh)!=job['fingerprint']:
            raise DataError('STALE_INPUT','Материал изменился во время анализа. Запустите анализ новой версии.')
        if self.event.is_set():
            raise DataError('AI_CANCELLED','Операция остановлена пользователем.')
        job={**job,'provider':response['provider'],'model':response['requestedModel']}
        if job['origin']=='interest_preview':
            self._set(c,'interest_preview',{'id':item['_interest_preview'],'jobId':job['id'],'result':response['preview']})
            c.execute("""UPDATE pipeline_jobs SET status='completed',completed_at=?,provider=?,model=?,
                error=NULL,error_code=NULL,force=0 WHERE id=?""",(now(),job['provider'],job['model'],job['id']))
            return
        result_ref=response['resultRef']
        cached=self.ai._read_saved(c.execute('SELECT * FROM ai_results WHERE rowid=?',(result_ref,)).fetchone(),item)
        require(cached and cached['fingerprint']==job['fingerprint'],'Результат не подтверждён хранилищем.')
        route='watch'
        if item.get('_pipeline') and not fresh.get('processed'):
            route,reason=route_result(item,cached['result'])
            self._route(c,job,item,route,reason,cached['result'])
        c.execute("""UPDATE pipeline_jobs SET status=?,completed_at=?,result_ref=?,provider=?,model=?,
            error=NULL,error_code=NULL,force=0,reused=? WHERE id=?""",
            ('needs_review' if route=='review' else 'completed',now(),result_ref,job['provider'],job['model'],
             int(response['status']=='cached'),job['id']))

    def _work(self,run_id,collect,prepare=True,automatic=False,explicit_only=False,target_ids=None,new_run=None,resume_ids=None):
        encoded_targets=resume_ids if resume_ids is not None else encode(target_ids) if target_ids is not None else None
        claimed=False
        processed=0
        try:
            if run_id and prepare:
                if collect:
                    scan_id='pipeline-'+run_id[:60]
                    with self.db.connection(write=True) as c: c.execute('UPDATE pipeline_runs SET scan_id=? WHERE id=?',(scan_id,run_id))
                    self.collector.start({'runId':scan_id,'telegramDays':self.collection_days})
                    while True:
                        progress=self.collector.progress({'runId':scan_id,'revision':-1})['progress']
                        if progress['status'] in ('completed','partial','cancelled','error'): break
                        if self.event.wait(.3): self.collector.cancel(scan_id)
                        if self.event.is_set(): time.sleep(.2)
                    if progress['errors']:
                        with self.db.connection(write=True) as c: c.execute('UPDATE pipeline_runs SET error=? WHERE id=?',('Часть источников недоступна. Уже сохранённые публикации обработаны независимо.',run_id))
                with self.db.connection(write=True) as c:
                    run=c.execute('SELECT * FROM pipeline_runs WHERE id=?',(run_id,)).fetchone()
                    self._enqueue(c,run_id,run['created_at'] if collect else None)
                    c.execute("UPDATE pipeline_runs SET phase='queue' WHERE id=?",(run_id,))
                    if collect:
                        filtered=c.execute("SELECT COUNT(*) FROM discoveries d JOIN prefilter_decisions p ON p.discovery_id=d.id JOIN review_state r ON r.discovery_id=d.id WHERE d.created_at>=? AND p.decision='archive' AND r.status='archived' AND d.source_id IN (SELECT source_id FROM scan_source_results WHERE run_id=?)",(run['created_at'],scan_id)).fetchone()[0]
                        with self.collector._lock:self.collector._runs[scan_id]['filtered']=filtered
                    if self.event.is_set() and self.intent=='cancel': c.execute("UPDATE pipeline_jobs SET status='canceled',completed_at=? WHERE run_id=? AND status='queued'",(now(),run_id))
                if collect:
                    if self.event.is_set():
                        return
                    # Manual requests accepted during collection belong to the same queue.
                    with self.db.connection() as c:
                        explicit_only=bool(c.execute("SELECT 1 FROM pipeline_jobs WHERE status='queued' AND origin<>'queue'").fetchone())
                    if not explicit_only:
                        return
            with self.db.connection(write=True) as c:
                planned=c.execute(f"""SELECT id FROM pipeline_jobs WHERE schema_version=4 AND status='queued'
                    AND (?=0 OR origin<>'queue') AND (origin<>'interest_preview' OR ? IS NOT NULL)
                    AND {NEW_SCOPE} AND {RESUME_SCOPE} ORDER BY {JOB_ORDER} LIMIT ?""",
                    (int(explicit_only),encoded_targets,new_run,new_run,encoded_targets,encoded_targets,self.batch_limit or -1)).fetchall()
                ids=[row['id'] for row in planned]
                encoded_targets=encode(ids)
                if ids and not c.execute("SELECT 1 FROM pipeline_jobs WHERE origin='interest_preview' AND id=?",(ids[0],)).fetchone():
                    self._set(c,'resume_plan',{'ids':ids,'explicit':target_ids is not None,'newRun':new_run,'explicitOnly':explicit_only})
                self.batch_total=len(ids)
            if self.event.is_set():
                return
            with self.ai._guard:
                require(not self.ai._busy(),'Дождитесь завершения проверки AI-провайдера.')
                with self.db.connection(write=True) as c:
                    lease=self.ai._control(c,'lease'); require(not lease or lease['until']<time.time(),'AI занят в другом окне.')
                    self.ai._set(c,'lease',{'owner':self.owner,'until':time.time()+inference_lease_seconds()})
                    if not automatic:
                        self._set(c,'session_remote',0)
                self.ai._pipeline_active=True; self.ai._event=self.event; claimed=True
            while not self.event.is_set():
                if self.stop_after_current or self.batch_limit and processed>=self.batch_limit: break
                with self.guard:
                    with self.db.connection() as c:
                        row=c.execute(f"""SELECT * FROM pipeline_jobs WHERE status='queued' AND schema_version=4
                            AND (?=0 OR origin<>'queue')
                            AND (? IS NULL OR id IN (SELECT value FROM json_each(?))) AND {NEW_SCOPE}
                            ORDER BY {JOB_ORDER} LIMIT 1""",
                            (int(explicit_only),encoded_targets,encoded_targets,new_run,new_run)).fetchone()
                    if not row:
                        break
                    job=dict(row)
                    if self.event.is_set():
                        break
                    with self.ai._guard:
                        self.ai._routing=None
                    self._phase(job['id'],'enriching')
                try: self._process(job)
                except Exception as exc:
                    code=exc.code if isinstance(exc,DataError) else 'PIPELINE_ERROR'
                    message=str(exc) if isinstance(exc,DataError) else 'Задание не выполнено. Существующие данные сохранены.'
                    status=('canceled' if self.intent in ('cancel','skip') else 'paused') if self.event.is_set() else (
                        'waiting_for_route' if code in ('AI_UNAVAILABLE','AI_MODEL_BLOCKED','AI_KEY_MISSING','AI_CONSENT',
                                                        'AI_AUTH','AI_BILLING','CLOUD_RUN_LIMIT','AI_BUDGET','AI_MONEY_LIMIT') else 'failed')
                    if target_ids is not None and code in ('AI_FREE_WAIT','AI_RATE_LIMIT') and not self.event.is_set():
                        status='waiting_for_route'
                    if target_ids is None and code in ('AI_FREE_WAIT','AI_RATE_LIMIT','AI_BUDGET') and not self.event.is_set():
                        delay=getattr(exc,'retry_after',0)
                        if delay and job['attempts']>=7:
                            message+=' Лимит автоматических повторов исчерпан. Возобновите анализ вручную.'
                        with self.db.connection(write=True) as c:
                            route=self.ai._routing or {}
                            c.execute("""UPDATE pipeline_jobs SET status='paused',error_code=?,error=?,completed_at=NULL,
                                provider=coalesce(?,provider),model=coalesce(?,model) WHERE id=?""",
                                (code,message,route.get('provider') if not job['result_ref'] else None,
                                 route.get('model') if not job['result_ref'] else None,job['id']))
                            if delay and job['attempts']<7 and self._get(c,'settings')['autoResume']:
                                self._set(c,'free_retry',{'at':time.time()+max(1,delay),
                                    'limit':self.batch_limit-processed if self.batch_limit else 0,
                                    'mode':self.ai._settings(c)['mode'],'explicitOnly':explicit_only,'newRun':new_run})
                            self.data._meta(c,'revision',self.data._get(c,'revision')+1)
                        self.event.set()
                        break
                    if job['origin']=='interest_preview' and status=='paused':
                        status='canceled'
                    with self.db.connection(write=True) as c:
                        if job['origin']=='interest_preview':
                            self._set(c,'interest_preview',None)
                        route=self.ai._routing
                        route=route if route and route['itemId']==job['discovery_id'] else None
                        c.execute('''UPDATE pipeline_jobs SET status=?,error_code=?,error=?,completed_at=?,
                            provider=coalesce(?,provider),model=coalesce(?,model) WHERE id=?''',
                            (status,code,message,now(),route['provider'] if route and not job['result_ref'] else None,
                             route['model'] if route and not job['result_ref'] else None,job['id']))
                        self.data._meta(c,'revision',self.data._get(c,'revision')+1)
                    if status=='waiting_for_route':
                        self.event.set(); self.intent='pause'
                processed+=1
                self.batch_processed=processed
                if self.event.is_set() and self.intent=='skip': self.event.clear(); self.intent='pause'
        except Exception as exc:
            with self.db.connection(write=True) as c:
                if run_id: c.execute('UPDATE pipeline_runs SET error=? WHERE id=?',(str(exc) if isinstance(exc,DataError) else 'Конвейер остановлен; подтвердённые данные сохранены.',run_id))
                self.event.set()
                if not claimed and target_ids is not None and not self.closed and not self.stop_after_current:
                    c.execute("""UPDATE pipeline_jobs SET status='waiting_for_route',error_code='AI_BUSY',error=?
                        WHERE status='queued' AND id IN (SELECT value FROM json_each(?))""",
                        (str(exc) if isinstance(exc,DataError) else 'Не удалось запустить анализ.',encoded_targets))
                elif (not claimed and not self.closed and not self.stop_after_current and isinstance(exc,DataError)
                        and (automatic or explicit_only) and self._get(c,'settings')['autoResume']):
                    c.execute(f"""UPDATE pipeline_jobs SET status='paused',error_code='AI_FREE_WAIT'
                        WHERE schema_version=4 AND status='queued' AND (?=0 OR origin<>'queue') AND {NEW_SCOPE} AND {RESUME_SCOPE}""",
                        (int(explicit_only),new_run,new_run,encoded_targets,encoded_targets))
                    self._set(c,'free_retry',{'at':time.time()+30,'limit':self.batch_limit or 0,
                                              'explicitOnly':explicit_only,'mode':self.ai._settings(c)['mode'],'busy':True,'newRun':new_run})
        finally:
            if claimed:
                with self.ai._guard:
                    self.ai._pipeline_active=False
                    self.ai._routing=None
                    with self.db.connection(write=True) as c:
                        lease=self.ai._control(c,'lease')
                        if lease and lease['owner']==self.owner: c.execute("DELETE FROM ai_control WHERE key='lease'")
            with self.guard:
                with self.db.connection(write=True) as c:
                    waiting_explicit=target_ids is None and resume_ids is None and c.execute(
                        "SELECT 1 FROM pipeline_jobs WHERE status='queued' AND origin<>'queue'").fetchone()
                    handoff=bool(waiting_explicit and not self.event.is_set() and not self.stop_after_current
                                 and not self.closed)
                    if not handoff:
                        self._set(c,'owner',None)
                    if target_ids is None:
                        self._set(c,'paused',self.event.is_set())
                    if run_id:
                        status='paused' if self.event.is_set() else 'completed'
                        c.execute('UPDATE pipeline_runs SET status=?,phase=?,completed_at=? WHERE id=?',
                                  (status,status,now(),run_id))
                if handoff:
                    self.batch_limit=None
                    self.batch_processed=self.batch_total=0
                    self._launch(automatic=True,explicit_only=True)
                else:
                    self.target_ids=None
                    self._arm_free_retry()

    def shutdown(self):
        with self.guard:
            self.closed=True
            self.intent='pause'
            self.event.set()
            if self._retry_timer:
                self._retry_timer.cancel()
            worker=self.thread
        run=self.state()['run']
        if run and run['phase']=='collecting' and run.get('scan_id'):
            try: self.collector.cancel(run['scan_id'])
            except DataError: pass
        if worker and worker.is_alive(): worker.join(12)
        if worker and worker.is_alive(): raise DataError('PIPELINE_BUSY','Конвейер завершает отмену. Повторите закрытие после остановки.')
