"""Offline interoperability and policy checks. All HTTP traffic stays on loopback."""
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from test_ai import FREE, LOCAL, RESULT, ROOT
from tg_radar.ai.providers import AIError, CLOUD, Providers, Transport
from tg_radar.ai.service import AIService
from tg_radar.ai.catalog import quota_headers, TTL
from tg_radar.database import DataError, Database
from tg_radar.secure_store import SecretStore
from tg_radar.service import DataService

KEY = 'synthetic-credential-a83c'
MODELS = {'groq': 'openai/gpt-oss-20b', 'gemini': 'gemini-2.5-flash', 'omniroute': 'fixture-analysis-combo'}


class TestCloudEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(dir=ROOT / '.tools')
        self.addCleanup(self.tmp.cleanup)
        self.profile = Path(self.tmp.name)
        self.calls = []
        self.errors = {}
        self.invalid = False
        self.account = {}
        self.upstream_limited = set()
        self.invalid_models = set()
        self.models = [FREE]
        self.data = DataService(Database(self.profile), demo=True)
        self.vault = SecretStore(self.profile, cloud=True)
        self.providers = Providers(vault=self.vault, key=lambda: '')
        self.ai = AIService(self.data, self.providers)

    @contextmanager
    def loopback(self):
        case = self
        real = http.client.HTTPConnection

        class Request(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.reply(None)

            def do_POST(self):
                self.reply(json.loads(self.rfile.read(int(self.headers['Content-Length']))))

            def reply(self, body):
                case.calls.append((self.path, self.headers.get('Authorization'), body))
                error = case.errors.get(self.path)
                if isinstance(error,list):
                    error=error.pop(0) if error else None
                if body and body.get('model') in case.upstream_limited:
                    self.send_response(429)
                    self.send_header('Retry-After','30')
                    self.end_headers()
                    self.wfile.write(b'{"error":{"metadata":{"provider_code":429}}}')
                    return
                if error:
                    self.send_response(error)
                    if error==429:
                        self.send_header('Retry-After','120')
                    self.end_headers()
                    return
                if self.path == '/api/v1/key':
                    response = {'data':case.account}
                elif self.path == '/api/v1/models':
                    response = {'data':case.models}
                elif self.path.endswith('/models'):
                    provider = next(p for p in MODELS if self.path==CLOUD[p][1]+'/models')
                    response = {'data':[{'id':MODELS[provider]}, {'id':'text-embedding'}]}
                elif self.path == '/api/tags':
                    response = {'models':[LOCAL]}
                elif self.path == '/api/chat':
                    response = {'done':True,'model':LOCAL['name'],'message':{'content':json.dumps(RESULT)}}
                else:
                    response = {'model':body['model'],'choices':[{'finish_reason':'stop',
                        'message':{'content':'{}' if case.invalid or body['model'] in case.invalid_models else json.dumps(RESULT)}}]}
                output = json.dumps(response).encode()
                self.send_response(200)
                self.send_header('Content-Length',str(len(output)))
                self.end_headers()
                self.wfile.write(output)

        with ThreadingHTTPServer(('127.0.0.1',0),Request) as server:
            thread = threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            def connection(*_, **kwargs):
                return real('127.0.0.1',server.server_port,**kwargs)
            try:
                with patch('http.client.HTTPSConnection',side_effect=connection) as tls, \
                        patch('http.client.HTTPConnection',side_effect=connection) as local:
                    yield tls,local
            finally:
                server.shutdown()
                thread.join()

    def save(self, provider, key=KEY):
        return self.ai.configure({'action':'credential','provider':provider,'key':key})

    def test_credentials_encrypted_removed_and_absent_from_state_and_database(self):
        self.assertEqual(self.save('groq')['credentials']['groq'],'stored')
        self.assertNotIn(KEY.encode(), self.vault.path.read_bytes())
        self.assertNotIn(KEY, json.dumps(self.ai.state()))
        self.assertNotIn(KEY.encode(),self.data.database.path.read_bytes())
        self.assertEqual(AIService(self.data).state()['credentials']['groq'],'stored')
        self.assertEqual(self.save('groq',None)['credentials']['groq'],'missing')
        self.assertFalse(self.vault.path.exists())

    def test_three_external_adapters_and_openrouter_authentication(self):
        for provider in ('openrouter','groq','gemini'):
            self.save(provider)
        with self.loopback() as (tls,local):
            self.assertEqual(self.ai.configure({'action':'check_provider','provider':'openrouter'})['connections']['openrouter'],'available')
            self.assertEqual(self.calls[0][0],'/api/v1/key')
            for provider,model in MODELS.items():
                with self.subTest(provider=provider):
                    listed=self.providers.check(provider,threading.Event())
                    self.assertEqual([m['id'] for m in listed],[model])
                    result,actual,_=self.providers.analyze(provider,model,
                        {'notes':'PRIVATE_NOTE','collections':['PRIVATE_COLLECTION']},threading.Event(),lambda:None)
                    self.assertEqual((result,actual),(RESULT,model))
                    path,bearer,body=self.calls[-1]
                    self.assertEqual(path,CLOUD[provider][1]+'/chat/completions')
                    self.assertEqual(body['model'],model)
                    self.assertEqual(bearer,None if provider=='omniroute' else 'Bearer '+KEY)
                    self.assertNotIn(KEY,json.dumps(body))
                    self.assertNotIn('PRIVATE_',json.dumps(body))
                    if provider!='omniroute':
                        self.assertEqual(tls.call_args.args[0],CLOUD[provider][0])
            self.assertEqual(local.call_args.args[:2],('127.0.0.1',20128))

    def test_http_errors_invalid_output_and_gateway_unavailable(self):
        self.save('groq')
        cancel=threading.Event()
        with self.loopback():
            for status,code in ((401,'AI_AUTH'),(403,'AI_AUTH'),(429,'AI_RATE_LIMIT'),(500,'AI_HTTP'),(302,'AI_HTTP')):
                self.errors['/openai/v1/models']=status
                with self.assertRaises(AIError) as failure:
                    self.providers.check('groq',cancel)
                self.assertEqual(failure.exception.code,code)
            self.errors.clear()
            self.invalid=True
            with self.assertRaises(DataError) as failure:
                self.providers.analyze('groq',MODELS['groq'],{},cancel,lambda:None)
            self.assertEqual(failure.exception.code,'AI_INVALID_OUTPUT')
        with patch('http.client.HTTPConnection') as unavailable:
            unavailable.return_value.connect.side_effect=OSError('synthetic connection refused')
            with self.assertRaises(AIError) as failure:
                self.providers.check('omniroute',cancel)
            self.assertEqual(failure.exception.code,'AI_UNAVAILABLE')

    def test_automatic_zero_price_falls_back_once_and_reuses_result_after_restart(self):
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':list(CLOUD),
                           'openrouterModel':FREE['id'],'ollamaModel':LOCAL['name'],'fallback':True})
        item=self.data.snapshot()['items'][0]
        self.errors['/api/v1/chat/completions']=429
        with self.loopback():
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            result=self.ai._analyze('fixture',item,settings,False)
            self.assertEqual((result['status'],result['provider'],result['fallback']),('success','ollama',True))
            self.assertEqual([path for path,_,body in self.calls if body],['/api/v1/chat/completions','/api/chat'])
            count=len(self.calls)
            reopened=AIService(self.data,self.providers)
            self.assertEqual(reopened._analyze('fixture',item,settings,False)['status'],'cached')
            self.assertEqual(len(self.calls),count)
            self.assertEqual(reopened.state()['settings']['mode'],'auto')

    def test_unverified_cost_and_price_changes_block_completion(self):
        self.save('groq')
        self.save('openrouter')
        item=self.data.snapshot()['items'][0]
        self.models=[{**FREE,'pricing':{'prompt':'0','completion':'0.001'}}]
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter','groq','omniroute'],
                           'openrouterModel':FREE['id'],'groqModel':MODELS['groq'],'allowUnverifiedCost':True})
        with self.loopback():
            def attempt():
                with self.ai.db.connection() as conn:
                    settings=self.ai._settings(conn)
                return self.ai._analyze('fixture',item,settings,True)
            self.assertEqual(attempt()['code'],'AI_FREE_WAIT')
            self.ai.configure({'mode':'manual','manualProvider':'groq','allowUnverifiedCost':True})
            self.assertEqual(attempt()['code'],'AI_MODEL_BLOCKED')
            self.ai.configure({'allowUnverifiedCost':True})
            self.assertEqual(attempt()['code'],'AI_CONSENT')
            self.ai.configure({'approvedCloud':['groq']})
            self.assertEqual(attempt()['provider'],'groq')
            sent=[path for path,_,body in self.calls if body]
            self.assertEqual(sent,['/openai/v1/chat/completions'])

    def test_transient_server_error_retries_once_before_success(self):
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter'],'openrouterModel':FREE['id']})
        self.errors['/api/v1/chat/completions']=[503]
        with self.loopback():
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            result=self.ai._analyze('fixture',self.data.snapshot()['items'][0],settings,False)
            self.assertEqual(result['status'],'success')
            self.assertEqual([path for path,_,body in self.calls if body],['/api/v1/chat/completions']*2)
            self.assertEqual(self.ai.state()['accounting']['used'],2)

    def test_catalog_merges_five_sources_and_restores_after_restart(self):
        for provider in ('openrouter','groq','gemini'):
            self.save(provider)
        self.models=[FREE,{**FREE,'id':'fixture/reserve:free'}]
        configured={'openrouter','groq','gemini','omniroute'}
        self.ai.configure({'enabledCloud':sorted(configured)})
        with self.loopback():
            view=self.ai.refresh_catalog()['catalog']
            self.assertEqual({row['provider'] for row in view['models']},configured|{'ollama'})
            self.assertGreaterEqual(len(view['models']),6)
            self.assertEqual(sum(row['freeAccess']=='zero_price' for row in view['models']),2)
            count=len(self.calls)
            self.ai.refresh_catalog()
            self.assertEqual(len(self.calls),count)
            self.assertEqual(AIService(self.data,self.providers).state()['catalog']['models'],view['models'])

    def test_budget_reserves_before_send_and_unfunded_or_uncapped_requests_fail_closed(self):
        paid={**FREE,'id':'fixture/paid','pricing':{'prompt':'0.0000005','completion':'0.000001','request':'0'}}
        self.models=[paid]
        self.account={'limit':0.10,'limit_remaining':0.10,'include_byok_in_limit':True,'limit_reset':None}
        self.save('openrouter')
        policy={'mode':'budget','consent':True,'enabledCloud':['openrouter'],'paidOpenRouter':True,
                'moneyTotal':10,'moneyPerDay':1,'moneyPerItem':1}
        item=self.data.snapshot()['items'][0]
        with self.loopback():
            self.ai.configure({**policy,'mode':'auto'})
            self.assertEqual(self.ai._analyze('free',item,self.ai.state()['settings'],True)['code'],'AI_FREE_WAIT')
            self.assertFalse(any(path.endswith('/chat/completions') for path,_,_ in self.calls))
            self.ai.configure(policy)
            self.assertEqual(self.ai._analyze('paid',item,self.ai.state()['settings'],True)['status'],'success')
            sent=[body for path,_,body in self.calls if path.endswith('/chat/completions')]
            self.assertEqual([body['model'] for body in sent],['fixture/paid'])
            self.assertEqual(sent[0]['provider']['max_price']['request'],'0')
            self.assertGreater(self.ai.state()['accounting']['moneyTotal'],0)
            with self.data.database.connection(write=True) as conn:
                self.ai._set(conn,'cooldown:openrouter',0)
            result=self.ai._analyze('overspend',item,self.ai.state()['settings'],True)
            self.assertEqual(result['code'],'AI_MONEY_LIMIT')
            self.assertEqual(sum(path.endswith('/chat/completions') for path,_,_ in self.calls),1)
            self.account.pop('limit')
            self.assertEqual(self.ai._analyze('uncapped',item,self.ai.state()['settings'],True)['code'],'AI_MONEY_LIMIT')
            self.assertEqual(sum(path.endswith('/chat/completions') for path,_,_ in self.calls),1)

    def test_provider_endpoints_reject_ambiguous_addresses_and_never_reuse_keys(self):
        from tg_radar.ai.providers import provider_endpoint
        for url in ('http://api.example.com/v1','https://127.0.0.1/v1','https://admin@api.example.com/v1',
                    'https://api.example.com/v1?next=evil','https://router.internal/v1','https://api.example.com/a%2F/v1'):
            with self.subTest(url=url),self.assertRaises(DataError):
                provider_endpoint(url,'custom')
        self.assertEqual(provider_endpoint('http://127.0.0.1:20129/v1','omniroute')[2],20129)
        self.ai.configure({'customEndpoint':'https://api.example.com/v1','customName':'Synthetic'})
        self.save('custom')
        with self.assertRaisesRegex(DataError,'Удалите прежний ключ'):
            self.ai.configure({'customEndpoint':'https://example.net/v1'})
        self.ai.configure({'enabledCloud':['custom'],'approvedCloud':['custom']})
        removed=self.save('custom',None)['settings']
        self.assertNotIn('custom',removed['enabledCloud'])
        self.assertNotIn('custom',removed['approvedCloud'])
        saved=self.ai.configure({'customEndpoint':'https://example.net/v1'})['settings']
        self.assertEqual(saved['customEndpoint'],'https://example.net/v1')
        with patch('socket.getaddrinfo',return_value=[(2,1,6,'',('10.0.0.2',443))]):
            with self.assertRaises(DataError) as blocked:
                self.providers._request('custom','/v1/models',None,threading.Event())
            self.assertEqual(blocked.exception.code,'AI_ENDPOINT')

    def test_manual_compatibility_and_shared_quota_never_certify_free_access(self):
        self.ai.configure({'customEndpoint':'https://fixture.example.com/v1','customModel':'fixture/manual',
                           'customContext':8192,'customOutput':2048,'gatewayUpstream':'groq'})
        self.save('agentrouter')
        requests=[]
        def request(provider,path,payload,cancel,key=None,timeout=20,**kwargs):
            requests.append((provider,path,payload,kwargs))
            if path.endswith('/models'):
                return {'data':[{'id':'fixture/manual'}]}
            return {'model':'fixture/upstream','choices':[{'finish_reason':'stop','message':{'content':json.dumps(RESULT)}}]}
        self.providers.transport.request=request
        for provider in ('agentrouter','custom'):
            view=self.ai.configure({'action':'check_provider','provider':provider})
            self.assertEqual(view['connections'][provider],'available')
            analyzed,actual,_=self.providers.analyze(provider,'fixture/manual',{},threading.Event(),lambda:None)
            self.assertEqual((analyzed,actual),(RESULT,'fixture/upstream'))
            self.assertFalse(any(row['freeAccess']=='zero_price' for row in view['catalog']['models']))
        self.assertEqual(requests[-1][-1]['endpoint'],'https://fixture.example.com/v1')
        self.ai._record_health('omniroute','fixture/chat',AIError('AI_RATE_LIMIT','mock quota',True,60))
        with self.data.database.connection() as conn:
            self.assertIn('quota:groq', self.ai._health(conn))
            self.assertIn('quota:omniroute',self.ai._health(conn))

    def test_fourth_verified_model_is_reached_without_paid_or_weak_fallback(self):
        ids=[f'fixture/route-{i}:free' for i in range(1,5)]
        self.models=[{**FREE,'id':model} for model in ids]+[
            {**FREE,'id':'fixture/paid:free','pricing':{'prompt':'1','completion':'1'}},
            {**FREE,'id':'fixture/weak:free'}]
        self.invalid_models.update(ids[:3])
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter','groq']})
        with self.loopback():
            self.ai.refresh_catalog()
            for model,grade in ((ids[0],'A'),(ids[1],'A'),('fixture/weak:free','C')):
                self.ai.configure({'action':'model_policy','provider':'openrouter','model':model,'policy':{'level':grade}})
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            result=self.ai._analyze('all-eligible',self.data.snapshot()['items'][0],settings,False)
            self.assertEqual((result['status'],result['requestedModel']),('success',ids[-1]))
            self.assertEqual([body['model'] for _,_,body in self.calls if body],ids)

    def test_model_limit_switches_then_model_returns_after_recovery(self):
        reserve='fixture/reserve:free'
        self.models=[FREE,{**FREE,'id':reserve}]
        self.upstream_limited.add(FREE['id'])
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter'],'openrouterModel':FREE['id']})
        item=self.data.snapshot()['items'][0]
        with self.loopback():
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            result=self.ai._analyze('route',item,settings,True)
            self.assertEqual((result['requestedModel'],result['fallback']),(reserve,True))
            restarted=AIService(self.data,self.providers)
            self.assertEqual(restarted._auto_routes(settings)[0],[('openrouter',reserve)])
            self.upstream_limited.clear()
            with self.ai.db.connection(write=True) as conn:
                self.ai._set(conn,'catalog:health',{})
                self.ai._set(conn,'cooldown:openrouter',0)
            self.assertEqual(restarted._auto_routes(settings)[0][0],('openrouter',FREE['id']))
            second=restarted._analyze('another',self.data.snapshot()['items'][1],settings,False)
            self.assertEqual(second['requestedModel'],FREE['id'])

    def test_shared_quota_waits_without_touching_other_free_models(self):
        self.models=[FREE,{**FREE,'id':'fixture/reserve:free'}]
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter']})
        self.errors['/api/v1/chat/completions']=429
        with self.loopback():
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            result=self.ai._analyze('route',self.data.snapshot()['items'][0],settings,False)
            self.assertEqual(result['status'],'waiting')
            self.assertGreater(result['retryAt'],time.time())
            sent=[row for row in self.calls if row[2]]
            self.assertEqual(len(sent),1)
            restarted=AIService(self.data,self.providers)
            self.assertEqual(restarted._auto_routes(settings)[0],[])
            self.assertEqual(len([row for row in self.calls if row[2]]),1)

    def test_quality_pins_exclusions_and_stale_or_corrupt_catalog_fail_closed(self):
        reserve='fixture/reserve:free'
        self.models=[FREE,{**FREE,'id':reserve}]
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter']})
        with self.loopback():
            self.ai.refresh_catalog()
            self.ai.configure({'action':'model_policy','provider':'openrouter','model':FREE['id'],
                               'policy':{'pinned':True,'scores':dict.fromkeys(
                                  ('classification','relevance','json','russian','explanation'),40)}})
            self.ai.configure({'action':'model_policy','provider':'openrouter','model':reserve,
                               'policy':{'level':'A'}})
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            self.assertEqual(self.ai._auto_routes(settings)[0],[('openrouter',reserve)])
            self.ai.configure({'action':'model_policy','provider':'openrouter','model':reserve,
                               'policy':{'level':'A','excluded':True}})
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            self.assertEqual(self.ai._auto_routes(settings)[0],[])
            with self.ai.db.connection(write=True) as conn:
                saved=self.ai._control(conn,'catalog:openrouter')
                saved['checkedAt']=time.time()-TTL-1
                self.ai._set(conn,'catalog:openrouter',saved)
            self.assertEqual(self.ai._auto_routes(settings)[0],[])
            with self.ai.db.connection(write=True) as conn:
                conn.execute("UPDATE ai_control SET value='not json' WHERE key='catalog:openrouter'")
            self.assertEqual(self.ai.state()['catalog']['models'][0]['provider'],'ollama')
            self.assertEqual(self.ai._auto_routes(settings)[0],[])

    def test_last_successful_gateway_catalog_is_kept_if_refresh_fails(self):
        self.ai.configure({'enabledCloud':['omniroute']})
        with self.loopback():
            original=self.ai.refresh_catalog()['catalog']
            self.errors['/v1/models']=503
            with self.ai.db.connection(write=True) as conn:
                self.ai._set(conn,'catalog:retry:omniroute',0)
            current=self.ai.refresh_catalog()['catalog']
            self.assertEqual(current['sources']['omniroute']['checkedAt'],original['sources']['omniroute']['checkedAt'])
            self.assertIn('503',current['sources']['omniroute']['error'])
            model=next(m for m in current['models'] if m['provider']=='omniroute')
            self.assertEqual(model['freeAccess'],'gateway_unverified')
            self.assertFalse(model['available'])

    def test_invalid_json_restarts_complete_analysis_on_next_model(self):
        reserve='fixture/reserve:free'
        self.models=[FREE,{**FREE,'id':reserve}]
        self.invalid_models.add(FREE['id'])
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter'],'openrouterModel':FREE['id']})
        with self.loopback():
            with self.ai.db.connection() as conn:
                settings=self.ai._settings(conn)
            item=self.data.snapshot()['items'][0]
            result=self.ai._analyze('fixture',item,settings,False)
            self.assertEqual((result['status'],result['requestedModel']),('success',reserve))
            posts=[body for _,_,body in self.calls if body]
            self.assertEqual([body['model'] for body in posts],[FREE['id'],reserve])
            self.assertEqual(posts[0]['messages'],posts[1]['messages'])
            self.assertTrue(all(post['provider']['max_price']=={'prompt':0,'completion':0,'request':0} for post in posts))
            with self.ai.db.connection() as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_results WHERE discovery_id=?',(item['id'],)).fetchone()[0],1)

    def test_valid_json_with_damaged_catalog_rows_is_ignored(self):
        self.save('openrouter')
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter']})
        with self.loopback():
            self.ai.refresh_catalog()
        with self.ai.db.connection(write=True) as conn:
            catalog=self.ai._control(conn,'catalog:openrouter')
            original=catalog['models'][0]
            catalog['models']=[{**original,'name':None},{**original,'id':''}]
            self.ai._set(conn,'catalog:openrouter',catalog)
        self.assertFalse(any(row['provider']=='openrouter' for row in self.ai.state()['catalog']['models']))
        with self.ai.db.connection() as conn:
            settings=self.ai._settings(conn)
        self.assertEqual(self.ai._auto_routes(settings)[0],[])

    def test_legacy_settings_do_not_share_model_rules_between_profiles(self):
        with self.ai.db.connection(write=True) as conn:
            legacy=self.ai._settings(conn)
            legacy.pop('modelPolicy')
            conn.execute('UPDATE ai_settings SET value=? WHERE id=1',(json.dumps(legacy),))
        self.save('openrouter')
        with self.loopback():
            self.ai.discover('openrouter',verify=True)
            self.ai.refresh_catalog()
        self.ai.configure({'action':'model_policy','provider':'openrouter','model':FREE['id'],
                           'policy':{'excluded':True}})
        other=DataService(Database(self.profile/'independent'),demo=True)
        other_ai=AIService(other,self.providers)
        self.assertEqual(other_ai.state()['settings']['modelPolicy'],{})
        self.assertTrue(self.ai.state()['settings']['modelPolicy']['openrouter:'+FREE['id']]['excluded'])

    def test_documented_quota_headers(self):
        start=1_800_000_000
        quota=quota_headers('groq',{'x-ratelimit-remaining-requests':'0',
            'x-ratelimit-reset-requests':'2m0.5s'}.get,start)
        self.assertEqual(quota['resetAt'],start+120.5)
        self.assertEqual(quota['remaining'],0)
        self.assertEqual(quota_headers('gemini',{'x-ratelimit-remaining':'4'}.get,start),{})

    def test_transport_never_follows_redirects_or_reads_error_contents(self):
        with self.loopback():
            self.errors['/v1/models']=302
            with self.assertRaises(AIError):
                Transport().request('omniroute','/v1/models',None,threading.Event(),KEY)
            self.assertEqual(len(self.calls),1)
