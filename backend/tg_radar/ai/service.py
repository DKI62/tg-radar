"""Bounded, serial, user-triggered analysis with durable cache and accounting."""
import copy
import json
import re
import hashlib
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
from ..database import DataError
from ..service import encode, now, require, text
from .contracts import fingerprint, prefilter, versions
from .catalog import (TTL, REFRESH_INTERVAL, LEVELS, METRICS, active_hold, level,
                      midnight_utc, model_key, rank_models, verified_zero, priced_route, usd_amount)
from .providers import Providers, AIError, Transport, cancelled, inference_lease_seconds, CLOUD, provider_endpoint
from ..secure_store import SecretStore
from ..content import ai_permitted, evidence, source_text

AUTO_MODES = ('auto','budget')
PRIMARY_MODEL = 'qwen3.5:2b-q4_K_M'
DEFAULTS = {'mode': 'ollama', 'openrouterModel': '', 'ollamaModel': PRIMARY_MODEL, 'dailyBudget': 30,
            'consent': False, 'fallback': False, 'enabledCloud': [], 'approvedCloud': [], 'manualProvider': 'openrouter',
            'groqModel': '', 'geminiModel': '', 'omnirouteModel': '', 'openrouterFallback': '',
            'localFirst': False, 'allowUnverifiedCost': False, 'minimumQuality':'B', 'modelPolicy':{},
            'agentrouterModel':'','customModel':'','customName':'','customEndpoint':'','omnirouteEndpoint':'',
            'customContext':0,'customOutput':0,'gatewayUpstream':'none','paidOpenRouter':False,
            'moneyPerDay':0,'moneyTotal':0,'moneyPerItem':0,'priorityPreset':'quality'}


def routes(settings):
    mode=settings['mode']
    if mode in AUTO_MODES:
        return []  # Auto Free candidates come exclusively from the verified catalog.
    provider=settings['manualProvider'] if mode=='manual' else 'ollama'
    if mode=='manual' and (provider not in settings['enabledCloud'] or
                          (provider!='openrouter' and not settings['allowUnverifiedCost'])):
        return []
    model=settings[provider+'Model']
    return [(provider,model)] if model else []


def normalize_mode(settings,mode):
    if mode in ('openrouter','prefer_openrouter'):
        enabled=list(dict.fromkeys([*settings['enabledCloud'],'openrouter']))
        return {**settings,'mode':'manual' if mode=='openrouter' else 'auto',
                'manualProvider':'openrouter','enabledCloud':enabled}
    return settings


class AIService:
    def __init__(self, service, providers=None):
        self.data = service
        self.db = service.database
        self.providers = providers or Providers(vault=SecretStore(self.db.path.parent, cloud=True))
        self._guard = threading.RLock()
        self._event = threading.Event()
        self.pipeline = None
        self._discovery = False
        self._models = {provider: [] for provider in (*CLOUD,'ollama')}
        self._connections = dict.fromkeys(self._models,'not_checked')
        self._routing = None
        self._pipeline_active = False
        self._ollama_server = {'status': 'not_checked', 'error': None}
        self._ollama_process = None
        with self.db.connection() as conn:
            if conn.execute('SELECT 1 FROM ai_settings WHERE id=1').fetchone():
                self.providers.config=self._settings(conn)
                return
        with self.db.connection(write=True) as conn:
            conn.execute('INSERT OR IGNORE INTO ai_settings VALUES(1,?)', (encode(DEFAULTS),))
            self.providers.config=self._settings(conn)

    def _settings(self, conn):
        settings={**copy.deepcopy(DEFAULTS),**json.loads(conn.execute('SELECT value FROM ai_settings WHERE id=1').fetchone()[0])}
        return normalize_mode(settings,settings['mode'])

    @staticmethod
    def _control(conn, key):
        row = conn.execute('SELECT value FROM ai_control WHERE key=?', (key,)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0])
        except (ValueError,TypeError):
            if key.startswith('catalog:'):
                return None
            raise

    @staticmethod
    def _set(conn, key, value):
        conn.execute('INSERT INTO ai_control VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, encode(value)))

    def _accounting(self, conn):
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        day=datetime.now(timezone.utc).date().isoformat()
        money=self._control(conn,'money:summary') or {}
        return {'used': conn.execute('SELECT COUNT(*) FROM ai_requests WHERE sent_at>=?', (start,)).fetchone()[0],
                'day': day, 'cooldownUntil': self._control(conn, 'cooldown') or 0,
                'moneyToday':float(money.get('daily',0)) if money.get('day')==day else 0,
                'moneyTotal':float(money.get('total',0))}

    def state(self):
        with self._guard, self.db.connection() as conn:
            credentials=self.providers.key_state()
            settings=self._settings(conn)
            catalog=self._catalog_view(conn)
            policy=rank_models(catalog['models'],settings,self._health(conn),time.time()) if settings['mode'] in AUTO_MODES else routes(settings)
            route_ready=any(self._connections[provider]=='available' and any(row['id']==model for row in self._models[provider])
                and (provider=='ollama' or settings['consent'] and
                     (provider=='openrouter' or provider in settings['approvedCloud'])) for provider,model in policy)
            if settings['mode'] in AUTO_MODES and self._eligible_local(settings,self._health(conn),time.time()):
                route_ready=route_ready or self._connections['ollama']=='available'
            if (settings['mode'] in AUTO_MODES and policy and credentials['openrouter'] in ('stored','environment')
                    and any(row['available'] and verified_zero(row) and ('openrouter',row['id']) in policy for row in catalog['models'])):
                route_ready=True
            return {'settings': settings, 'configured': credentials['openrouter'] in ('stored','environment'),
                    'routeReady':route_ready,
                    'models': copy.deepcopy(self._models), 'connections': dict(self._connections),
                    'credentials': credentials, 'routing': copy.deepcopy(self._routing),
                    'catalog': catalog,
                    'routeHistory': self._control(conn,'catalog:history') or [],
                    'cooldowns': {p:self._control(conn,'cooldown:'+p) or 0 for p in CLOUD},
                    'accounting': self._accounting(conn), 'job': self.pipeline.interactive_state(conn) if self.pipeline else None,
                    'ollamaServer': dict(self._ollama_server),
                    'ollamaOwned': self._ollama_process is not None and self._ollama_process.poll() is None}

    def configure(self, patch):
        if patch == {'action': 'start_ollama'}:
            return self._start_ollama()
        if patch == {'action': 'stop_ollama'}:
            return self._stop_ollama()
        if patch == {'action': 'refresh_catalog'}:
            return self.refresh_catalog()
        if isinstance(patch,dict) and patch.get('action')=='model_policy':
            return self.configure_model(patch)
        if isinstance(patch,dict) and patch.get('action')=='credential':
            require(set(patch)=={'action','provider','key'} and isinstance(patch['provider'],str) and patch['provider'] in CLOUD and self.providers.vault)
            key=patch['key']
            require(key is None or (isinstance(key,str) and 8<=len(key)<=512 and
                    all(c.isascii() and (c.isalnum() or c in '-_.=') for c in key)), 'Недопустимый формат API-ключа.')
            with self._guard:
                require(not self._busy(), 'Дождитесь завершения AI.')
                with self.db.connection(write=True) as conn:
                    self._require_idle_queue(conn)
                    provider=patch['provider']
                    settings=self._settings(conn)
                    if provider=='custom' and key:
                        require(bool(settings['customEndpoint']),'Сначала сохраните Base URL.')
                    self.providers.save_key(provider,key or '')
                    if key is None:
                        settings['enabledCloud']=[entry for entry in settings['enabledCloud'] if entry!=provider]
                        settings['approvedCloud']=[entry for entry in settings['approvedCloud'] if entry!=provider]
                    if provider=='openrouter':
                        settings['paidOpenRouter']=False
                    conn.execute('UPDATE ai_settings SET value=? WHERE id=1',(encode(settings),))
                    conn.execute("DELETE FROM pipeline_control WHERE key='free_retry'")
                    health=self._health(conn)
                    health={k:v for k,v in health.items() if k.rsplit(':',1)[-1]!=provider
                            and not k.startswith('model:'+provider+':')}
                    self._set(conn,'catalog:health',health)
                    self._set(conn,'catalog:'+provider,{})
                    self._set(conn,'catalog:retry:'+provider,0)
                    self._set(conn,'cooldown:'+provider,0)
                self.providers.config=settings
                self._models[patch['provider']]=[]
                self._connections[patch['provider']]='not_checked'
            return self.state()
        if isinstance(patch,dict) and patch.get('action')=='check_provider':
            require(set(patch)=={'action','provider'} and isinstance(patch['provider'],str) and patch['provider'] in CLOUD)
            return self.discover(patch['provider'],verify=True)
        require(isinstance(patch, dict) and bool(patch) and set(patch) <= set(DEFAULTS))
        for key, value in patch.items():
            if key == 'mode':
                require(value in ('openrouter', 'ollama', 'prefer_openrouter', *AUTO_MODES, 'manual'))
            elif key=='minimumQuality':
                require(value in LEVELS)
            elif key=='modelPolicy':
                require(False,'Изменяйте правила по одной модели.')
            elif key in ('enabledCloud','approvedCloud'):
                require(isinstance(value,list) and len(value)<=len(CLOUD) and
                        all(isinstance(p,str) and p in CLOUD for p in value) and len(set(value))==len(value))
            elif key == 'manualProvider':
                require(isinstance(value,str) and value in CLOUD)
            elif key in ('consent', 'fallback','allowUnverifiedCost','localFirst','paidOpenRouter'):
                require(type(value) is bool)
            elif key in ('customEndpoint','omnirouteEndpoint'):
                if value!='':
                    provider_endpoint(value,'custom' if key=='customEndpoint' else 'omniroute')
            elif key in ('moneyPerDay','moneyTotal','moneyPerItem'):
                require(type(value) is int and 0<=value<=100000)
            elif key in ('customContext','customOutput'):
                require(type(value) is int and 0<=value<=2000000)
            elif key=='gatewayUpstream':
                require(value in ('none','groq','agentrouter'))
            elif key=='priorityPreset':
                require(value in ('quality','balance','economy'))
            elif key=='customModel':
                require(isinstance(value,str) and len(value)<=200 and all(33<=ord(c)<=126 for c in value))
            elif key == 'dailyBudget':
                require(type(value) is int and 0 <= value <= 30, 'Локальный лимит: от 0 до 30 запросов в сутки UTC.')
            else:
                require(isinstance(value, str) and len(value) <= 200 and not any(c in value for c in '\r\n'))
        with self._guard:
            require(not self._busy() or patch == {'consent':False}, 'Дождитесь завершения или отмены анализа.')
            with self.db.connection(write=True) as conn:
                if patch != {'consent':False}:
                    self._require_idle_queue(conn)
                previous=self._settings(conn)
                settings = {**previous, **patch}
                if 'mode' in patch:
                    settings=normalize_mode(settings,patch['mode'])
                manual_changed=(settings['manualProvider']!=previous['manualProvider'] or
                                settings[settings['manualProvider']+'Model']!=previous[settings['manualProvider']+'Model'])
                for provider in ('custom','omniroute'):
                    field=provider+'Endpoint'
                    if previous[field]!=settings[field]:
                        require(self.providers.key_state()[provider] not in ('stored','locked'),
                                'Удалите прежний ключ перед сменой адреса провайдера.')
                        self._set(conn,'catalog:'+provider,{})
                        self._set(conn,'catalog:retry:'+provider,0)
                        self._set(conn,'catalog:error:'+provider,None)
                        self._set(conn,'catalog:quota:'+provider,None)
                        self._models[provider]=[]
                        self._connections[provider]='not_checked'
                        if settings['manualProvider']==provider:
                            manual_changed=True
                if manual_changed:
                    settings['allowUnverifiedCost']=False
                conn.execute('UPDATE ai_settings SET value=? WHERE id=1', (encode(settings),))
                if previous!=settings:
                    conn.execute("DELETE FROM pipeline_control WHERE key='free_retry'")
            self.providers.config=settings
        return self.state()

    @staticmethod
    def _require_idle_queue(conn):
        from ..pipeline import Pipeline, alive
        owner=Pipeline._get(conn,'owner')
        require(not owner or not alive(owner['pid']),'Дождитесь завершения активной очереди.')

    def _stop_ollama(self):
        with self._guard:
            require(not self._busy() and self._ollama_server['status']!='starting',
                    'Завершите текущую операцию Ollama.')
            process=self._ollama_process
            require(process is not None and process.poll() is None,
                    'Внешний процесс Ollama остановите самостоятельно.')
            process.terminate()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                raise AIError('AI_UNAVAILABLE','Ollama ещё завершает работу.') from None
            self._ollama_process=None
            self._ollama_server={'status':'not_checked','error':None}
            self._connections['ollama']='not_checked'
        return self.state()

    def _health(self,conn):
        raw=self._control(conn,'catalog:health')
        return {key:entry for key,entry in raw.items() if isinstance(entry,dict) and
                (entry.get('until') is None or type(entry['until']) in (int,float))} if isinstance(raw,dict) else {}

    def _catalog_view(self,conn):
        now_ts=time.time()
        health=self._health(conn)
        settings=self._settings(conn)
        recent=self._control(conn,'catalog:history') or []
        observed={(entry.get('provider'),(entry.get('diagnostics') or {}).get('requestedModel',entry.get('model'))):
                    {'lastDurationMs':entry.get('duration'),'lastProfile':(entry.get('diagnostics') or {}).get('profile')}
                  for entry in recent if isinstance(entry,dict) and entry.get('status')=='success'
                  and type(entry.get('duration')) is int} if isinstance(recent,list) else {}
        models=[]
        sources={}
        for provider in (*CLOUD,'ollama'):
            saved=self._control(conn,'catalog:'+provider)
            saved=saved if isinstance(saved,dict) else {}
            checked=saved.get('checkedAt')
            fresh=type(checked) in (int,float) and 0<=now_ts-checked<TTL
            error=self._control(conn,'catalog:error:'+provider)
            sources[provider]={'checkedAt':checked if fresh or type(checked) in (float,int) else None,
                               'fresh':fresh,'error':error if isinstance(error,str) else None}
            rows=saved.get('models')
            if not isinstance(rows,list):
                continue
            for row in rows[:500]:
                if (not isinstance(row,dict) or not isinstance(row.get('id'),str)
                    or not 0<len(row['id'])<=200 or any(ord(c)<33 or ord(c)>126 for c in row['id'])
                    or not isinstance(row.get('name'),str) or not 0<len(row['name'])<=200
                    or row.get('freeAccess') not in ('zero_price','paid','unverified','local','account_unverified','gateway_unverified')
                    or not isinstance(row.get('parameters',[]),list)
                    or (row.get('context') is not None and type(row['context']) is not int)):
                    continue
                model=row['id']
                policy=settings['modelPolicy'].get(model_key(provider,model),{})
                holds=active_hold(health,provider,model,now_ts)
                if row['freeAccess']=='zero_price' and not verified_zero(row):
                    row={**row,'freeAccess':'unverified'}
                reason=holds[0].get('reason') if holds else 'Каталог устарел' if not fresh else error
                next_at=max((hold['until'] or 0 for hold in holds),default=0)
                models.append({**row,'provider':provider,'fresh':fresh,'checkedAt':checked,
                    'grade':level(policy),'policy':policy,'reason':reason,'nextRetryAt':next_at or None,
                    'available':fresh and not holds and not error,**observed.get((provider,model),{})})
        quotas={p:self._control(conn,'catalog:quota:'+p) for p in CLOUD}
        return {'models':models,'sources':sources,'quotas':quotas}

    def configure_model(self,patch):
        require(set(patch)=={'action','provider','model','policy'} and
                isinstance(patch['provider'],str) and patch['provider'] in (*CLOUD,'ollama') and
                isinstance(patch['model'],str) and 0<len(patch['model'])<=200 and
                not any(ord(c)<33 or ord(c)>126 for c in patch['model']))
        policy=patch['policy']
        require(isinstance(policy,dict) and set(policy)<={'level','excluded','pinned','scores'})
        require(policy.get('level') is None or policy['level'] in LEVELS)
        require(all(type(policy.get(field,False)) is bool for field in ('excluded','pinned')))
        scores=policy.get('scores',{})
        require(isinstance(scores,dict) and (not scores or set(scores)==set(METRICS)) and
                all(type(score) is int and 0<=score<=100 for score in scores.values()))
        with self._guard,self.db.connection(write=True) as conn:
            require(not self._busy(),'Остановите анализ перед настройкой моделей.')
            settings=self._settings(conn)
            key=model_key(patch['provider'],patch['model'])
            require(key in settings['modelPolicy'] or any(m['provider']==patch['provider'] and m['id']==patch['model']
                    for m in self._catalog_view(conn)['models']),'Модель отсутствует в каталоге.')
            require(len(settings['modelPolicy'])<500 or key in settings['modelPolicy'])
            if policy:
                settings['modelPolicy'][key]=policy
            else:
                settings['modelPolicy'].pop(key,None)
            conn.execute('UPDATE ai_settings SET value=? WHERE id=1',(encode(settings),))
        return self.state()

    def refresh_catalog(self):
        with self._guard:
            require(not self._busy(),'Дождитесь завершения анализа.')
            self._discovery=True
            self._event=threading.Event()
        try:
            with self.db.connection() as conn:
                enabled=self._settings(conn)['enabledCloud']
            keys=self.providers.key_state()
            for provider in (*enabled,'ollama'):
                cancelled(self._event)
                if provider in ('ollama','omniroute') or provider=='custom' and self.providers.config.get('customEndpoint') or keys[provider] in ('stored','environment'):
                    self._refresh_provider(provider,force=True)
        finally:
            with self._guard:
                self._discovery=False
        return self.state()

    def _refresh_provider(self,provider,force=False):
        timestamp=time.time()
        with self.db.connection(write=True) as conn:
            view=self._catalog_view(conn)
            if not force and view['sources'][provider]['fresh']:
                return
            due=self._control(conn,'catalog:retry:'+provider)
            if type(due) in (int,float) and due>timestamp:
                return
            if not force and any(x.get('until') is None or x['until']>timestamp
                                 for x in (self._health(conn).get('connection:'+provider),) if x):
                return
            self._set(conn,'catalog:retry:'+provider,timestamp+REFRESH_INTERVAL)
        try:
            models,remaining=self.providers.catalog(provider,self._event)
            self._accept_catalog(provider,models,remaining)
        except DataError as exc:
            if exc.code=='AI_CANCELLED':
                raise
            with self.db.connection(write=True) as conn:
                self._set(conn,'catalog:error:'+provider,str(exc))
            self._record_health(provider,'',exc)

    def _accept_catalog(self,provider,models,remaining):
        checked=time.time()
        with self.db.connection(write=True) as conn:
            self._set(conn,'catalog:'+provider,{'checkedAt':checked,'models':models})
            self._set(conn,'catalog:error:'+provider,None)
            self._set(conn,'catalog:retry:'+provider,checked+REFRESH_INTERVAL)
            health=self._health(conn)
            for scope in ('connection:','provider:'):
                health.pop(scope+provider,None)
            if remaining is not None:
                quota={'remaining':remaining,'resetAt':midnight_utc(checked),'observedAt':checked}
                self._set(conn,'catalog:quota:'+provider,quota)
                if not remaining:
                    health['quota:'+provider]={'reason':'Суточная квота бесплатных моделей исчерпана.',
                                               'until':quota['resetAt']}
            self._set(conn,'catalog:health',health)
        with self._guard:
            self._models[provider]=[m for m in models if provider!='openrouter' or m['freeAccess']=='zero_price']
            self._connections[provider]=('catalog' if provider=='custom' and not self.providers.custom_catalog_verified
                                         else 'available') if models else 'no_models'

    def _record_health(self,provider,model,error=None):
        timestamp=time.time()
        telemetry=getattr(self.providers.transport,'telemetry',None)
        quota=getattr(error,'quota',{}) if error else getattr(telemetry,'quota',{})
        with self.db.connection(write=True) as conn:
            health=self._health(conn)
            if quota:
                self._set(conn,'catalog:quota:'+provider,quota)
            scope=None
            until=None
            if error:
                if error.code in ('AI_AUTH','AI_KEY_MISSING','AI_BILLING'):
                    scope='connection:'+provider
                elif error.code=='AI_RATE_LIMIT':
                    scope=('model:'+model_key(provider,model) if model and getattr(error,'model_limit',False)
                           else 'quota:'+provider)
                    until=max(timestamp+max(1,getattr(error,'retry_after',0) or 60),quota.get('resetAt') or 0)
                elif error.code in ('AI_INVALID_OUTPUT','AI_MODEL_BLOCKED') and model:
                    scope='model:'+model_key(provider,model)
                    until=timestamp+300
                elif getattr(error,'transient',False):
                    scope='provider:'+provider if error.code=='AI_UNAVAILABLE' or not model else 'model:'+model_key(provider,model)
                    until=timestamp+60
                if scope:
                    health[scope]={'reason':str(error),'until':until,'code':error.code}
                    upstream=self._settings(conn)['gatewayUpstream']
                    if error.code=='AI_RATE_LIMIT' and upstream!='none' and provider in ('omniroute',upstream):
                        for shared in ('omniroute',upstream):
                            health['quota:'+shared]=health[scope]
            elif quota.get('remaining')==0:
                health['quota:'+provider]={'reason':'Провайдер сообщил об исчерпании квоты.',
                    'until':quota.get('resetAt') or timestamp+60}
            if not error:
                health.pop('model:'+model_key(provider,model),None)
            # Keep permanent authentication blocks and bounded live cooldowns.
            health={k:v for k,v in health.items() if v['until'] is None or v['until']>timestamp}
            self._set(conn,'catalog:health',dict(list(health.items())[-1000:]))

    @staticmethod
    def _eligible_local(settings,health,timestamp):
        model=settings['ollamaModel']
        policy=settings['modelPolicy'].get(model_key('ollama',model),{})
        return (settings['fallback'] and model and not policy.get('excluded')
                and LEVELS.index(level(policy))<=LEVELS.index(settings['minimumQuality'])
                and not active_hold(health,'ollama',model,timestamp))

    def _auto_routes(self,settings):
        cloud_enabled=settings['consent'] and 'openrouter' in settings['enabledCloud']
        cloud_enabled=cloud_enabled and self.providers.key_state()['openrouter'] in ('stored','environment')
        if cloud_enabled:
            self._refresh_provider('openrouter')
        timestamp=time.time()
        with self.db.connection() as conn:
            view=self._catalog_view(conn)
            health=self._health(conn)
            remote=rank_models(view['models'],settings,health,timestamp) if cloud_enabled else []
            local=[('ollama',settings['ollamaModel'])] if self._eligible_local(settings,health,timestamp) else []
            waits=[entry['until'] for key,entry in health.items() if entry['until'] and entry['until']>timestamp
                   and ('openrouter' in key and cloud_enabled or 'ollama' in key and settings['fallback'])]
            refresh_at=self._control(conn,'catalog:retry:openrouter')
            if cloud_enabled and not view['sources']['openrouter']['fresh'] and type(refresh_at) in (int,float) and refresh_at>timestamp:
                waits.append(refresh_at)
            return (local+remote if settings['localFirst'] else remote+local), min(waits,default=None)

    def _history(self,conn,item_id,provider,model,reason,status,**details):
        history=self._control(conn,'catalog:history')
        history=history if isinstance(history,list) else []
        record={'at':time.time(),'itemId':item_id,'provider':provider,'model':model,'reason':reason,'status':status,**details}
        previous=history[-1] if history else {}
        if (status in ('blocked','cancelled') and isinstance(previous,dict) and previous.get('status')=='error'
                and record.get('attemptId') and all(record.get(key)==previous.get(key)
                    for key in ('attemptId','attempt','provider','model','code'))):
            history[-1]={**previous,**record,'stage':previous.get('stage',record.get('stage'))}
        else:
            history.append(record)
        self._set(conn,'catalog:history',history[-40:])

    @staticmethod
    def _ollama_ready():
        try:
            response = Transport().request('ollama', '/api/version', None, threading.Event(), timeout=1)
            return isinstance(response, dict) and isinstance(response.get('version'), str)
        except AIError:
            return False

    def _start_ollama(self):
        with self._guard:
            if self._ollama_server['status'] == 'starting':
                return self.state()
            self._ollama_server = {'status': 'starting', 'error': None}
        threading.Thread(target=self._start_ollama_worker, daemon=True, name='ollama-start').start()
        return self.state()

    def _start_ollama_worker(self):
        status, error = 'error', None
        try:
            if self._ollama_ready():
                status = 'external'
            else:
                process = self._ollama_process
                local = os.environ.get('LOCALAPPDATA')
                program = os.environ.get('ProgramFiles')
                paths = ([Path(local) / 'Programs' / 'Ollama' / 'ollama.exe'] if local else []) + ([Path(program) / 'Ollama' / 'ollama.exe'] if program else [])
                executable = next((path for path in paths if path.is_file()), None)
                if process is not None and process.poll() is None:
                    pass  # A previous start is still running; wait for it, never spawn a second one.
                elif executable is None:
                    error = 'Ollama не найдена в стандартном расположении.'
                elif self._ollama_ready():
                    status = 'external'
                else:
                    process = subprocess.Popen([str(executable), 'serve'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    self._ollama_process = process
                if process is not None and status != 'external' and error is None:
                    for _ in range(60):
                        if self._ollama_ready():
                            status = 'ready' if process.poll() is None else 'external'
                            break
                        if process.poll() is not None:
                            error = 'Процесс Ollama завершился до готовности сервера.'
                            break
                        time.sleep(0.5)
                    else:
                        error = 'Сервер Ollama не ответил за 30 секунд.'
        except OSError:
            error = 'Не удалось запустить Ollama. Проверьте установку.'
        with self._guard:
            self._ollama_server = {'status': status, 'error': error}

    def _busy(self):
        return self._pipeline_active or self._discovery

    def discover(self, provider, verify=False):
        require(isinstance(provider,str) and provider in self._models)
        with self._guard:
            require(not self._busy(), 'Операция AI уже выполняется.')
            self._discovery = True
            self._connections[provider]='checking'
            self._event = threading.Event()
        try:
            if verify or provider=='ollama':
                models,remaining=self.providers.catalog(provider,self._event)
                self._accept_catalog(provider,models,remaining)
            else:
                models=self.providers.discover(provider,self._event)
                with self._guard:
                    self._models[provider]=models
                    self._connections[provider]='catalog' if models else 'no_models'
        except DataError as exc:
            if exc.code!='AI_CANCELLED':
                self._record_health(provider,'',exc)
            with self._guard:
                self._models[provider] = []
                self._connections[provider] = {'AI_AUTH':'error','AI_RATE_LIMIT':'quota',
                                               'AI_KEY_MISSING':'not_checked','AI_BILLING':'billing'}.get(exc.code,'unavailable')
            raise
        finally:
            with self._guard:
                self._discovery = False
        return self.state()

    def _item(self, conn, item_id):
        items = self.data._items(conn, [text(item_id)])
        require(bool(items), 'Материал не найден.')
        return items[0]

    @staticmethod
    def _read_saved(row, item):
        if row is None:
            return None
        saved = dict(row)
        saved['result'] = json.loads(saved['result'])
        if saved['schema_version']==4:
            from .quality_gate import assess
            saved['result']['quality']=assess(item,saved['result'])
        saved['usage'] = json.loads(saved['usage'])
        saved['fallback'] = bool(saved['fallback'])
        return saved

    @staticmethod
    def _cached(conn, item, provider, model):
        return AIService._read_saved(conn.execute('SELECT * FROM ai_results WHERE discovery_id=? AND provider=? AND model=? '
            'AND prompt_version=? AND schema_version=? AND fingerprint=?',
            (item['id'], provider, model, *versions(item), fingerprint(item))).fetchone(), item)

    def _resolved_cache(self, conn, item, settings):
        if not ai_permitted(item):
            return None
        candidates = [(item, (versions(item)[1],))]
        if not item.get('isDemo') or item.get('_pipeline'):
            candidates.insert(0, ({**item,'_pipeline':True}, (4,5) if not item.get('_detailed') else (4,)))
        for candidate, accepted in candidates:
            where = ('SELECT rowid AS result_ref,* FROM ai_results WHERE discovery_id=? AND fingerprint=? '
                     'AND (prompt_version=schema_version OR (prompt_version=5 AND schema_version=4)) '
                     'AND schema_version IN ('+','.join('?' for _ in accepted)+')')
            params = (candidate['id'], fingerprint(candidate), *accepted)
            order = ' ORDER BY updated_at DESC,rowid DESC LIMIT 1'
            if settings['mode'] in AUTO_MODES or settings.get('_reuse_any'):
                row=conn.execute(where+order,params).fetchone()
                if row:
                    return self._read_saved(row,item)
            for provider,model in routes(settings):
                row=conn.execute(where+' AND provider=? AND model=?'+order,(*params,provider,model)).fetchone()
                if row:
                    return self._read_saved(row,item)

    def result(self, item_id):
        with self.db.connection() as conn:
            item = self._item(conn, item_id)
            cached = self._resolved_cache(conn, item, self._settings(conn))
            latest = conn.execute('SELECT * FROM ai_results WHERE discovery_id=? ORDER BY updated_at DESC,rowid DESC LIMIT 1', (item_id,)).fetchone()
            latest = self._read_saved(latest,item)
            if latest:
                latest['stale'] = (latest['prompt_version'] in (2,3) or latest['fingerprint'] !=
                    fingerprint({**item,'_pipeline':True} if latest['prompt_version']>=4 else item))
            if cached:
                cached.pop('result_ref',None)
            if not ai_permitted(item): latest=None
            attempt = conn.execute('SELECT * FROM ai_attempts WHERE discovery_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1', (item_id,)).fetchone()
            attempt = dict(attempt) if attempt else None
            last=None
            if attempt:
                history=self._control(conn,'catalog:history') or []
                last=next((row for row in reversed(history) if row.get('attemptId')==attempt['id']
                           and row.get('diagnostics')),None)
                if last:
                    attempt['diagnostics']=last['diagnostics']
            if attempt and attempt['status'] == 'running':
                lease = self._control(conn, 'lease')
                if not lease or lease['until'] < time.time():
                    attempt['status'] = 'interrupted'
                    attempt['error'] = 'Анализ был прерван. Сохранённый результат остаётся доступен.'
            job=conn.execute("""SELECT id,origin,status,error_code,error,created_at,completed_at FROM pipeline_jobs
                WHERE discovery_id=? AND fingerprint=? AND schema_version=4
                ORDER BY created_at DESC,rowid DESC LIMIT 1""",
                (item_id,fingerprint(item if item.get('isDemo') else {**item,'_pipeline':True}))).fetchone()
            if job and job['error']:
                same_job = last and last.get('job_id') == job['id']
                if same_job or not attempt or job['created_at'] > attempt['created_at']:
                    attempt = {**(attempt if same_job else {}), 'status': job['status'],
                               'error': job['error'], 'code': job['error_code'], 'jobId': job['id'],
                               'origin': job['origin'], 'created_at': job['created_at'],
                               'updated_at': job['completed_at']}
            return {'cached': cached, 'latest': latest, 'attempt': attempt,
                    'prefilter': prefilter(item, bool(cached))}

    def preview(self, limit=5, force=False):
        require(type(limit) is int and 1 <= limit <= 5 and type(force) is bool)
        with self.db.connection() as conn:
            settings = self._settings(conn)
            settings['_reuse_any']=True
            candidates = []
            # Bounded local selection, no network and no loading the entire database.
            for item in self.data._items(conn, limit=200):
                score = prefilter(item, bool(self._resolved_cache(conn, item, settings)))
                if ai_permitted(item) and (score['alreadyAnalyzed'] if force else score['score'] > 0 and not score['alreadyAnalyzed']):
                    candidates.append({'id': item['id'], 'title': item['title'], **score})
            candidates.sort(key=lambda x: (-x['score'], x['id']))
            candidates = candidates[:limit]
            return {'candidates': candidates, 'requests': len(candidates), 'remote': (settings['mode'] in AUTO_MODES and 'openrouter' in settings['enabledCloud']) or any(p in CLOUD for p,_ in routes(settings)),
                    'scope': 'До 200 последних материалов; локальные правила, не мнение AI.'}

    def start(self, request):
        require(self.pipeline is not None, 'Очередь AI не инициализирована.')
        self.pipeline.submit(request)
        return self.state()

    def _cooldown_key(self,settings,provider):
        upstream=settings.get('gatewayUpstream','none')
        return 'cooldown:'+(upstream if provider=='omniroute' and upstream!='none' else provider) if settings['mode'] in (*AUTO_MODES,'manual') else 'cooldown'

    def _reserve(self, settings, provider, model, item, quote=None):
        with self.db.connection(write=True) as conn:
            live=self._settings(conn)
            if not live['consent'] or (provider!='openrouter' and provider not in live['approvedCloud']):
                raise AIError('AI_CONSENT','Разрешение передачи публикаций отозвано.')
            allowed=routes(live)
            if settings['mode'] in AUTO_MODES:
                allowed=rank_models(self._catalog_view(conn)['models'],live,self._health(conn),time.time()) if live['mode']==settings['mode'] else []
            endpoint=provider+'Endpoint'
            if settings['mode']!=live['mode'] or settings.get(endpoint)!=live.get(endpoint):
                raise AIError('AI_MODEL_BLOCKED','Настройки маршрута изменились.')
            if settings['mode'] in (*AUTO_MODES,'manual') and (provider,model) not in allowed:
                raise AIError('AI_MODEL_BLOCKED','Выбранный маршрут изменился до отправки.')
            accounting = self._accounting(conn)
            if quote is not None:
                amount=usd_amount(quote)
                require(live['mode']=='budget' and provider=='openrouter' and live['paidOpenRouter'] and amount is not None)
                money=self._control(conn,'money:summary') or {}
                today=Decimal(money.get('daily','0')) if money.get('day')==accounting['day'] else Decimal(0)
                total=Decimal(money.get('total','0'))
                key='money:item:'+item['id']
                per_item=Decimal(self._control(conn,key) or '0')
                balances=(today+amount,total+amount,per_item+amount)
                if any(value>Decimal(live[cap])/100 for value,cap in zip(balances,('moneyPerDay','moneyTotal','moneyPerItem'))):
                    raise AIError('AI_MONEY_LIMIT','Денежный лимит TG Radar достигнут. Платный запрос не отправлен.')
                self._set(conn,'money:summary',{'day':accounting['day'],'daily':str(balances[0]),'total':str(balances[1])})
                self._set(conn,key,str(balances[2]))
            if accounting['used'] >= live['dailyBudget']:
                raise AIError('AI_BUDGET', 'Локальный суточный бюджет исчерпан. Он обновится в 00:00 UTC.')
            if not ai_permitted(self._item(conn,item['id'])):
                raise AIError('AI_SOURCE_RESTRICTED','Разрешение источника на AI-обработку отозвано.')
            quota=item.get('_cloud_quota')
            if quota:
                quota(conn)
            cooldown=self._cooldown_key(settings,provider)
            delay=(self._control(conn,cooldown) or 0)-time.time()
            if delay > 0:
                raise AIError('AI_RATE_LIMIT','Активна пауза после удалённого запроса.',True,delay)
            # Persist before sending; failed/time-out/cancelled sends count conservatively.
            conn.execute('DELETE FROM ai_requests WHERE sent_at<?', (time.time() - 31 * 86400,))
            conn.execute('INSERT INTO ai_requests(sent_at) VALUES(?)', (time.time(),))
            row=conn.execute("SELECT value FROM pipeline_control WHERE key='settings'").fetchone()
            request_delay=json.loads(row[0]).get('requestDelay',4) if row else 4
            self._set(conn,cooldown,time.time()+request_delay)

    @staticmethod
    def _reuse_key(item):
        # Limit reuse to unabridged inputs with the same evidence level and effective interests.
        body=source_text(item)
        if not item.get('_lean') or item.get('_interest_preview') or not 100<=len(body)<=1000:
            return None
        from .intelligence_contract import prompt_interests
        from ..interests import profile_key
        from .intelligence_contract import DEFAULT_PROFILES
        origin=evidence(item)
        release=item.get('release') or {}
        release_identity=[release.get(field) for field in ('repository','tag','prerelease')]
        return hashlib.sha256(encode([5,item['title'],body,item['sourceType'],release_identity,origin['source_authenticity'],
            origin['content_availability'],prompt_interests(item),
            profile_key(item.get('_interest_profiles',DEFAULT_PROFILES))]).encode()).hexdigest()

    def _reuse_duplicate(self,item,options,key,save):
        with self.db.connection(write=True) as conn:
            rows=conn.execute("""SELECT * FROM ai_results WHERE schema_version=5 AND prompt_version=5
                AND json_extract(usage,'$.reuseKey')=? AND discovery_id<>?
                ORDER BY updated_at DESC LIMIT 20""",(key,item['id'])).fetchall()
            for row in rows:
                if (row['provider'],row['model']) not in options:
                    continue
                original=self.data._items(conn,[row['discovery_id']])
                if not original or not ai_permitted(original[0]) or self._reuse_key({**original[0],'_lean':True})!=key:
                    continue
                current=self._item(conn,item['id'])
                if not ai_permitted(current) or self._reuse_key({**current,'_lean':True})!=key:
                    return None
                usage=json.loads(row['usage'])
                usage['reused']=True
                result=conn.execute("""INSERT INTO ai_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(discovery_id,provider,model,prompt_version,schema_version,fingerprint)
                    DO NOTHING RETURNING rowid""",
                    (item['id'],row['provider'],row['model'],5,5,fingerprint(item),row['actual_model'],
                     row['result'],now(),now(),0,encode(usage),row['fallback'])).fetchone()
                if not result:
                    return None
                response={'id':item['id'],'status':'cached','provider':row['provider'],'model':row['actual_model'],
                          'requestedModel':row['model'],'fallback':bool(row['fallback']),'resultRef':result[0]}
                save(conn,response)
                return response

    def _analyze(self, run_id, item, settings, force, save=None):
        if not ai_permitted(item):
            return {'id':item['id'],'status':'error','code':'AI_SOURCE_RESTRICTED','error':'Для этой Telegram-публикации доступно чтение оригинала без AI-обработки.'}
        options=routes(settings)
        with self.db.connection() as conn:
            cached = None if force else self._resolved_cache(conn, item, settings)
        if cached:
            response={'id':item['id'],'status':'cached','provider':cached['provider'],'model':cached['actual_model'],
                      'requestedModel':cached['model'],'fallback':cached['fallback'],'resultRef':cached['result_ref']}
            if save:
                with self.db.connection(write=True) as conn:
                    save(conn,response)
            return response
        if settings['mode'] in AUTO_MODES:
            options,retry_at=self._auto_routes(settings)
            if not options:
                with self.db.connection(write=True) as conn:
                    holds=active_hold(self._health(conn),'openrouter','',time.time())
                    reason=holds[0]['reason'] if holds and 'openrouter' in settings['enabledCloud'] else (
                        'Нет подтверждённого доступного бесплатного маршрута. Проверьте каталог, согласие и уровень моделей.')
                    self._history(conn,item['id'],None,'',reason,'blocked',code='AI_FREE_WAIT',
                                  job_id=item.get('_job_id'),origin=item.get('_origin'),mode=settings['mode'],
                                  stage='selection',retryable=retry_at is not None,attempt=0,duration=0)
                return {'id':item['id'],'status':'waiting','code':'AI_FREE_WAIT','retryAt':retry_at,'error':reason}
        if not options:
            message='Выберите локальную модель во вкладке Ollama.'
            if settings['mode']=='manual':
                provider=settings['manualProvider']
                message=('Выберите провайдера и модель на главной AI Engine.' if not settings[provider+'Model']
                         else 'Разрешите выбранный маршрут на главной AI Engine.')
            return {'id':item['id'],'status':'error','code':'AI_MODEL_BLOCKED','error':message}
        reuse_key=self._reuse_key(item)
        if reuse_key and not force and save:
            reused=self._reuse_duplicate(item,options,reuse_key,save)
            if reused:
                return reused
        preview=bool(item.get('_interest_preview'))
        provider,model=options[0]
        attempt_id = uuid.uuid4().hex
        started = time.monotonic()
        item={**item,'_attempt_id':attempt_id}
        with self.db.connection(write=True) as conn:
            if item.get('_pipeline'):
                item['_output_history']=self._control(conn,'catalog:history') or []
                # The recent routing log is shared and bounded. Successful article
                # results keep their budget even after that log rolls over.
                item['_output_saved'] = [
                    {'provider': row['provider'], 'itemId': item['id'], 'status': 'success',
                     'diagnostics': {**json.loads(row['usage']), 'requestedModel': row['model']}}
                    for row in conn.execute(
                        'SELECT provider,model,usage FROM ai_results WHERE discovery_id=? AND schema_version IN (4,5)',
                        (item['id'],))
                ]
            if not preview:
                conn.execute('INSERT INTO ai_attempts VALUES(?,?,?,?,?,?,?,?,?)',
                             (attempt_id, item['id'], provider, model, 'running', None, now(), now(), 0))
        used_fallback = False
        stage='selecting'
        attempted=0
        last_error=None
        budget_error=None
        single_remote=sum(p in CLOUD for p,_ in options)==1
        try:
            reason = 'Ранжирование по качеству и доступности' if settings['mode'] in AUTO_MODES else 'Выбранный маршрут'
            for provider,model in options:
                if budget_error and provider in CLOUD:
                    continue
                with self.db.connection() as conn:
                    holds = active_hold(self._health(conn),provider,model,time.time())
                if holds and settings['mode'] in (*AUTO_MODES,'manual'):
                    if settings['mode']=='manual':
                        hold=holds[0]
                        delay=max((entry['until'] or 0 for entry in holds), default=0)-time.time()
                        raise AIError(hold.get('code','AI_RATE_LIMIT' if delay>0 else 'AI_AUTH'),
                                      hold['reason'],delay>0,max(0,delay))
                    continue
                with self._guard:
                    self._routing={'provider':provider,'model':model,'reason':reason,'itemId':item['id'],
                                   'phase':'retrying' if attempted else 'selecting'}
                try:
                    stage='provider'
                    attempted+=1
                    result,actual,usage=self._infer(provider,model,item,settings,
                                                   single_remote=single_remote)
                    self._record_health(provider,model)
                    with self._guard:
                        self._connections[provider]='available'
                        self._routing={**self._routing,'model':actual,'phase':'validating'}
                    used_fallback=attempted>1
                    break
                except DataError as exc:
                    reason=str(exc)
                    if settings['mode'] in AUTO_MODES or provider in CLOUD:
                        self._record_health(provider,model,exc)
                        with self.db.connection(write=True) as conn:
                            self._history(conn,item['id'],provider,model,reason,'error',
                                          code=exc.code,http_status=getattr(exc,'http_status',None),
                                          stage=getattr(exc,'stage','provider'),mode=settings['mode'],
                                          job_id=item.get('_job_id'),origin=item.get('_origin'),
                                          retryable=bool(getattr(exc,'transient',False)),attempt=attempted,
                                          attemptId=attempt_id,diagnostics=getattr(exc,'diagnostics',None),
                                          duration=round((time.monotonic()-started)*1000))
                    with self._guard:
                        self._routing={**self._routing,'reason':reason}
                        if exc.code in ('AI_AUTH','AI_RATE_LIMIT','AI_UNAVAILABLE','AI_BILLING'):
                            self._connections[provider]={'AI_AUTH':'error','AI_RATE_LIMIT':'quota',
                                                         'AI_UNAVAILABLE':'unavailable','AI_BILLING':'billing'}[exc.code]
                    eligible = getattr(exc,'transient',False) or (settings['mode'] in AUTO_MODES and
                               exc.code in ('AI_AUTH','AI_KEY_MISSING','AI_MODEL_BLOCKED','AI_INVALID_OUTPUT',
                                            'AI_BILLING','AI_BUDGET','CLOUD_RUN_LIMIT','AI_CONSENT',
                                            'AI_OUTPUT_TRUNCATED','AI_OUTPUT_EMPTY','AI_OUTPUT_JSON','AI_OUTPUT_SCHEMA',
                                            'AI_OUTPUT_FINISH','AI_OUTPUT_CONTEXT','AI_OUTPUT_UNSUPPORTED','AI_MONEY_LIMIT'))
                    if not eligible or self._event.is_set() or settings['mode']=='manual':
                        raise
                    if settings['mode'] not in AUTO_MODES and (provider,model)==options[-1]:
                        raise
                    last_error=exc
                    if exc.code in ('AI_BUDGET','CLOUD_RUN_LIMIT'):
                        budget_error=exc
            else:
                if budget_error:
                    raise budget_error
                if last_error and (last_error.code in ('AI_CONSENT','AI_MONEY_LIMIT') or last_error.code.startswith('AI_OUTPUT_')):
                    raise last_error
                _,retry_at=self._auto_routes(settings)
                raise AIError('AI_FREE_WAIT',reason,
                              retry_after=max(0,retry_at-time.time()) if retry_at else 0)
            cancelled(self._event)
            stage='validation'
            if item.get('_pipeline'):
                from ..content import grounded_evidence, interpretation_warnings
                from .intelligence_contract import calculate, WEIGHTS, ALGORITHM_VERSION, LEAN_WEIGHTS, interests
                lean = bool(item.get('_lean'))
                if lean:
                    interest = interests(item).get(result['interest_id'])
                    result['interest_name'] = interest['name'] if interest else None
                    result['interest_profile_id'] = interest.get('id') if interest else None
                    if not interest:
                        result['interest_id'] = None
                    if re.fullmatch(r'p[1-9][0-9]?', result['topic'].strip(), re.IGNORECASE):
                        result['topic'] = item['title'][:80]
                    for fact in result['key_facts']:
                        fact['text'] = result['summary_ru']
                result['grounding']=grounded_evidence(item,result.get('key_facts',[]),usage.get('sourceBudget',3200))
                result['grounding']['warnings']=interpretation_warnings(item,result)
                weights = LEAN_WEIGHTS if lean else WEIGHTS
                from .quality_gate import assess
                result['quality']=assess(item,result)
                score = result['quality']['routing_score'] if lean else calculate(result['scores'])
                result['utility']={'score':score,'weights':weights,
                                   'algorithm_version':2 if lean else ALGORITHM_VERSION,'actual_model':actual,'assessed_at':now()}
                claims=result['grounding']['claims']
                usage.update(quoteCoverage={'matched':sum(claim['quote_present'] for claim in claims),'total':len(claims)},
                             scoresAdjusted=bool(result['quality']['score_limits']))
            if reuse_key and usage.get('sourceBudget',0)>=len(source_text(item)):
                usage['reuseKey']=reuse_key
            duration = round((time.monotonic() - started) * 1000)
            stage='saving'
            response={'id':item['id'],'status':'success','provider':provider,'model':actual,
                      'requestedModel':model,'fallback':used_fallback}
            with self.db.connection(write=True) as conn:
                cancelled(self._event)
                if not ai_permitted(self._item(conn,item['id'])):
                    raise AIError('AI_SOURCE_RESTRICTED','Разрешение на AI-обработку отозвано; результат не сохранён.')
                if preview:
                    quality=result['quality']
                    response['preview']={
                        'summary':result['summary_ru'] if quality['summary_allowed'] else '',
                        'score':quality['routing_score'], 'interestName':result.get('interest_name'),
                        'reason':result['reason'] if quality['interpretation_allowed'] else '',
                        'safe':quality['summary_allowed'],
                    }
                else:
                    saved_row=conn.execute('''INSERT INTO ai_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT
                        (discovery_id,provider,model,prompt_version,schema_version,fingerprint) DO UPDATE SET
                        actual_model=excluded.actual_model,result=excluded.result,updated_at=excluded.updated_at,
                        duration_ms=excluded.duration_ms,usage=excluded.usage,fallback=excluded.fallback RETURNING rowid''',
                        (item['id'], provider, model, *versions(item), fingerprint(item), actual,
                         encode(result), now(), now(), duration, encode(usage), int(used_fallback))).fetchone()
                    response['resultRef']=saved_row[0]
                    conn.execute("UPDATE ai_attempts SET provider=?,model=?,status='success',updated_at=?,duration_ms=? WHERE id=?",
                                 (provider, actual, now(), duration, attempt_id))
                if save:
                    save(conn,response)
                self._history(conn,item['id'],provider,actual,reason,'success',
                              job_id=item.get('_job_id'),origin=item.get('_origin'),mode=settings['mode'],
                              stage=stage,attempt=attempted,duration=duration,attemptId=attempt_id,diagnostics=usage)
            return response
        except Exception as exc:
            code = exc.code if isinstance(exc, DataError) else 'AI_SAVE' if stage=='saving' else 'AI_INTERNAL'
            message = str(exc) if isinstance(exc, DataError) else (
                'Результат AI не удалось записать. Предыдущие данные сохранены.' if stage=='saving'
                else 'Не удалось выполнить анализ. Повторите вручную.')
            # Only controlled application errors, never provider response bodies or exception traces.
            with self.db.connection(write=True) as conn:
                duration=round((time.monotonic()-started)*1000)
                stopped=self._event.is_set()
                conn.execute('UPDATE ai_attempts SET provider=?,model=?,status=?,error=?,updated_at=?,duration_ms=? WHERE id=?',
                             (provider,model,'cancelled' if stopped else 'error',message,now(),duration,attempt_id))
                self._history(conn,item['id'],provider,model,message,'cancelled' if stopped else 'blocked',
                              job_id=item.get('_job_id'),origin=item.get('_origin'),mode=settings['mode'],stage=stage,
                              code=code,retryable=bool(getattr(exc,'transient',False)),attempt=attempted,duration=duration,
                              attemptId=attempt_id,diagnostics=getattr(exc,'diagnostics',None))
            result={'id':item['id'],'status':'cancelled' if self._event.is_set() else 'error','error':message,'code':code}
            if code in ('AI_FREE_WAIT','AI_RATE_LIMIT') and not self._event.is_set():
                delay=getattr(exc,'retry_after',0)
                result.update(status='waiting',retryAt=time.time()+delay if delay else None)
            if code=='AI_BUDGET' and settings['dailyBudget'] and not self._event.is_set():
                result.update(status='waiting',retryAt=midnight_utc(time.time()))
            return result

    def _infer(self,provider,model,item,settings,single_remote=True):
        self.providers.config=settings
        remote=provider in CLOUD
        if remote and (not settings['consent'] or
                       (provider!='openrouter' and provider not in settings['approvedCloud'])):
            raise AIError('AI_CONSENT','Подтвердите передачу публикаций выбранному провайдеру.')
        if remote and item.get('_pipeline'):
            with self.db.connection() as conn:
                row=conn.execute("SELECT value FROM pipeline_control WHERE key='settings'").fetchone()
                if row is None or json.loads(row[0]).get('profilesCloudConsent') is not True:
                    raise AIError('AI_CONSENT','Подтвердите передачу профилей интересов для облачного анализа.')

        def before_send(quote=None):
            cancelled(self._event)
            try:
                if remote:
                    if item.get('_paid_route') and quote is None:
                        raise AIError('AI_MONEY_LIMIT','Стоимость запроса не подтверждена.')
                    self._reserve(settings,provider,model,item,quote)
                if item.get('_phase_callback'):
                    item['_phase_callback']('analyzing')
            except DataError as exc:
                exc.stage='before_send'
                raise
            with self._guard:
                self._routing={**self._routing,'phase':'analyzing'}

        if remote:
            with self.db.connection() as conn:
                delay=(self._control(conn,self._cooldown_key(settings,provider)) or 0)-time.time()
            if delay>60:
                raise AIError('AI_RATE_LIMIT','Действует пауза провайдера.',True,delay)
            if delay>0 and self._event.wait(delay+.05):
                cancelled(self._event)

        if provider=='openrouter' and settings['mode'] in AUTO_MODES:
            with self.db.connection() as conn:
                entry=next((row for row in self._catalog_view(conn)['models'] if row['provider']==provider
                            and row['id']==model and row['fresh'] and
                            (verified_zero(row) or settings['mode']=='budget' and priced_route(row))),None)
            if not entry:
                raise AIError('AI_MODEL_BLOCKED','Цена модели больше не подтверждена.')
            item={**item,'_catalog_model':entry}
            if not verified_zero(entry):
                item['_paid_route']=settings['moneyTotal']
        elif provider=='openrouter' and settings['mode']=='manual' and self._connections[provider]!='available':
            self.providers.verify_openrouter_key(self._event)

        from .output import observed_budgets
        recent_full = next((row for row in reversed(item.get('_output_history', []))
                            if row.get('provider') == provider and row.get('itemId') == item['id']
                            and row.get('status') != 'retry'
                            and (row.get('diagnostics') or {}).get('requestedModel') == model
                            and row['diagnostics'].get('profile') == 'full'), {})
        item = {**item, '_output_previous': {
            'budgets': observed_budgets(model, provider, item),
            'preferCompact': not item.get('_detailed') and recent_full.get('code') in (
                'AI_OUTPUT_JSON', 'AI_OUTPUT_SCHEMA', 'AI_OUTPUT_TRUNCATED'),
        }}
        def announce_plan(plan):
            with self._guard:
                self._routing={**(self._routing or {}),'profile':plan['profile']}
        item['_output_plan']=announce_plan
        can_repeat=(not remote or provider=='openrouter' and single_remote or
                    settings['mode'] in AUTO_MODES and single_remote and not item.get('_paid_route'))
        transient_retry=can_repeat and not item.get('_paid_route') and settings['mode']!='manual'
        attempts=2 if can_repeat else 1
        for index in range(attempts):
            try:
                return self.providers.analyze(provider,model,item,self._event,before_send)
            except DataError as exc:
                diagnostic=getattr(exc,'diagnostics',{})
                if exc.code=='AI_OUTPUT_TRUNCATED' and diagnostic and index+1==attempts:
                    diagnostic['retryDecision']='route_policy' if not can_repeat else 'attempt_limit'
                if exc.code=='AI_OUTPUT_TRUNCATED' and index+1<attempts and diagnostic:
                    cancelled(self._event)
                    ceiling=min(diagnostic.get('maxModelOutput') or 6144,6144 if remote else 3072)
                    if diagnostic['outputBudget']>=ceiling and diagnostic['profile']!='full':
                        diagnostic['retryDecision']='output_limit'
                        raise
                    diagnostic['retryDecision']='larger_budget'
                    with self.db.connection(write=True) as conn:
                        self._history(conn,item['id'],provider,model,str(exc),'retry',
                                      job_id=item.get('_job_id'),origin=item.get('_origin'),mode=settings['mode'],
                                      attemptId=item.get('_attempt_id'),diagnostics=diagnostic,code=exc.code)
                    item={**item,'_output_retry':diagnostic}
                    if remote:
                        with self.db.connection() as conn:
                            delay=(self._control(conn,self._cooldown_key(settings,provider)) or 0)-time.time()
                        if delay>60:
                            diagnostic['retryDecision']='route_policy'
                            raise
                        if delay>0 and self._event.wait(delay+.05):
                            cancelled(self._event)
                    continue
                if not isinstance(exc,AIError):
                    raise
                if exc.code=='AI_RATE_LIMIT' and exc.retry_after and settings['mode'] not in AUTO_MODES:
                    with self.db.connection(write=True) as conn:
                        cooldown=self._cooldown_key(settings,provider)
                        self._set(conn,cooldown,max(self._control(conn,cooldown) or 0,time.time()+exc.retry_after))
                if not transient_retry or index+1==attempts or exc.code not in ('AI_HTTP','AI_RATE_LIMIT') or not exc.transient or exc.retry_after>4:
                    raise
                if self._event.wait(4.1):
                    cancelled(self._event)

    def cancel(self):
        with self._guard:
            if self._discovery:
                self._event.set()
        if self.pipeline:
            self.pipeline.command({'requestId':uuid.uuid4().hex,'action':'pause'})
        else:
            self._event.set()
        return self.state()

    def shutdown(self):
        self._event.set()
        with self._guard:
            if self._discovery:
                raise DataError('AI_BUSY', 'AI ещё завершает проверку подключения.')
