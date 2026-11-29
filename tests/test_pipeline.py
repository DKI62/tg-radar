"""Deterministic SQLite pipeline, evidence gates and recovery acceptance."""
import copy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
import uuid
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from tg_radar.database import Database,DataError
from tg_radar.service import DataService,encode,now
from tg_radar.pipeline import Pipeline
from tg_radar.ai.service import AIService
from tg_radar.ai.providers import Providers,AIError
from tg_radar.ai.pipeline_contract import validate,messages
from tg_radar.ai.contracts import prefilter,fingerprint
from tg_radar.sources.collection import SourceCollector
from tg_radar.sources.parsers import entry,parse_feed,parse_releases
from tg_radar.sources.network import Response
from test_ai import FixtureTransport,RESULT,LOCAL

BODY='Codex adds a documented Python API for local Windows automation and an MCP integration. The release describes configuration options and the supported API parameters. A developer can test this integration in an isolated project. No performance measurements are supplied. '
V2={**RESULT,'confidence':'high','relevance_score':90,'evidence_completeness':'sufficient','proposed_route':'digest',
    'contradictions':False,'assumptions':False,'key_facts':[{'text':'Добавлен документированный Python API.','quote':'Codex adds a documented Python API','ref':'source:0'}]}

def output_for_request(payload, result):
    native = payload.get('format') or payload.get('response_format', {}).get('json_schema', {}).get('schema')
    schema = native or json.loads(payload['messages'][-1]['content'].removeprefix('Верни только JSON. '))
    if 'interest_id' in schema.get('properties',{}) and 'interest_id' not in result:
        scores = result['scores']
        uncertain = (result.get('confidence')=='low' or result.get('evidence_completeness')!='sufficient'
                     or result.get('contradictions') or result.get('assumptions'))
        return {'summary_ru': result['summary_ru'], 'topic': 'Пример релиза', 'interest_id': 'p1',
                'scores': {'relevance': round(scores['relevance']/25), 'practical_value': round(scores['practicality']/25),
                           'information_gain': round(scores['substance']/25)},
                'reason': result['why_it_matters'],
                'key_facts': [{k: fact[k] for k in ('quote','ref')} for fact in result['key_facts'][:1]],
                'uncertainties': [{'kind':'material', 'text':'Недостаточно подтверждений.'}] if uncertain else [], 'proposed_route': result['proposed_route']}
    return {key: result[key] for key in schema['properties'] if key in result} if 'scores' in schema.get('properties',{}) else result


class ModelTransport(FixtureTransport):
    def __init__(self):
        super().__init__();self.output={**copy.deepcopy(V2),'relevance_rationale':'Релевантно разработке.','source_completeness':'complete_excerpt','uncertainty':'Независимая проверка не проводилась.','source_only_fallback':False,'claim_support_state':'unverified','scores':dict.fromkeys(('relevance','practicality','novelty','substance','project_value'),90),'score_reasons':dict.fromkeys(('relevance','practicality','novelty','substance','project_value'),'Технический материал с примерами.'),'event_type':'release','project_matches':['Example Toolkit'],'practical_actions':['Изучить документацию'],'uncertainties':['Не проверено независимо']};self.fail=False;self.block=False
    def request(self,provider,path,payload,cancel,key=None,timeout=20):
        if provider=='omniroute' and path=='/v1/models':
            return {'data':[{'id':'auto'},{'id':'fixture-analysis-combo'}]}
        if path=='/openai/v1/models':
            return {'data':[{'id':'openai/gpt-oss-20b','active':True}]}
        if path=='/api/show':return {'capabilities':['completion','thinking'],'thinking':{'values':[True,False]}}
        if path in ('/api/chat','/api/v1/chat/completions','/openai/v1/chat/completions','/v1/chat/completions'):
            self.calls.append((provider,path,payload))
            if self.block:
                cancel.wait(10)
                if cancel.is_set():raise AIError('AI_CANCELLED','Остановлено.')
            if self.fail:raise AIError('AI_UNAVAILABLE','Ollama недоступна.',True)
            body='bad json' if self.output is None else json.dumps(output_for_request(payload,self.output))
            if provider in ('openrouter','groq','omniroute'):return {'model':payload['model'],'choices':[{'message':{'content':body},'finish_reason':'stop'}]}
            return {'model':LOCAL['name'],'done':True,'message':{'content':body}}
        return super().request(provider,path,payload,cancel,key,timeout)

class FeedTransport:
    def __init__(self):self.calls=0;self.published=now()
    def get(self,url,conditional,cancel,github_only=False):
        self.calls+=1
        data=f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>stable-pipeline</id><title>Codex Python</title><link href="https://simonwillison.net/2026/Nov/3/codex/"/><published>{self.published}</published><content>{BODY}</content></entry></feed>'.encode()
        return Response(200,{},data,url)

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(dir=ROOT/'.tools');self.path=Path(self.temp.name)
        self.data=DataService(Database(self.path), demo=True);self.model=ModelTransport()
        self.ai=AIService(self.data,Providers(self.model,lambda:'test-placeholder'))
        self.ai.configure({'ollamaModel':LOCAL['name'],'openrouterModel':'fixture/model:free'})
        self.collector=SourceCollector(self.data,FeedTransport());self.p=Pipeline(self.data,self.ai,self.collector)
    def tearDown(self):
        self.p.shutdown();self.ai.shutdown();self.collector.shutdown();self.temp.cleanup()
    def add(self,id='real-test',body=BODY,repo='openai/codex',title='Codex Python MCP',prerelease=False):
        with self.data.database.connection(write=True) as c:
            source=dict(c.execute("SELECT * FROM sources WHERE id='public-codex'").fetchone());source['settings']=json.loads(source['settings'])
            record=entry(id,title,'https://github.com/'+repo+'/releases/tag/'+id,body,now(),metadata={'repository':repo,'tag':id,'prerelease':prerelease})
            item=SourceCollector._publication(source,record,id)
            c.execute('INSERT INTO discoveries VALUES(?,?,?,?,?,?,?,?,?)',(id,source['id'],id,record.url,'fp',encode(item),0,now(),now()))
            c.execute('INSERT INTO known_identities VALUES(?,?,?,?,NULL)',(source['id'],'external:'+id,id,'fp'))
            self.data._write_item(c,item)
        return id
    def command(self,action,job=None,request_id=None):
        return self.p.command({'requestId':request_id or uuid.uuid4().hex,'action':action,**({'jobId':job} if job else {})})
    def wait(self):
        self.p.thread.join(60);self.assertFalse(self.p.thread.is_alive(),'fixture pipeline did not finish')
        return self.p.state()
    def enqueue(self):self.command('enqueue');return self.wait()
    def act(self,action):
        self.data.execute({'contractVersion':1,'requestId':uuid.uuid4().hex,'revision':self.data.snapshot()['revision'],'action':action})
    def item(self,id='real-test'):
        with self.data.database.connection() as c:return self.data._items(c,[id])[0]

    def test_digest_requires_quotes_source_and_confidence_and_does_not_finish_batch(self):
        self.add();s=self.enqueue();self.assertEqual(s['routes']['digest'],1)
        item=self.item();self.assertTrue(item['digestSelected']);self.assertFalse(item['verified'])
        self.assertEqual(item['reviewStatus'],'new');self.assertTrue(item['pipeline']['provenance']['automatically_proposed'])
        with self.data.database.connection() as c:
            self.assertEqual(c.execute('SELECT status FROM digest_batches WHERE id=1').fetchone()[0],'draft')
            self.assertEqual(c.execute('SELECT COUNT(*) FROM digest_members WHERE discovery_id=?',('real-test',)).fetchone()[0],1)
    def test_incomplete_content_never_calls_model_or_enters_digest(self):
        self.add(body='Release 0.167.0-alpha.2');s=self.enqueue()
        self.assertEqual(s['routes']['review'],1);self.assertFalse(self.item()['digestSelected']);self.assertEqual(self.model.sends(),0)
    def test_partial_evidence_and_low_confidence_route_review_even_with_high_score(self):
        self.add();self.model.output['confidence']='low';self.model.output['evidence_completeness']='partial'
        self.assertEqual(self.enqueue()['routes']['review'],1);self.assertEqual(self.item()['reviewStatus'],'needs_review')
    def test_hallucinated_quote_cannot_route_digest(self):
        self.add();self.model.output['key_facts'][0]['quote']='Unsupported capability never supplied'
        self.assertEqual(self.enqueue()['routes']['review'],1)
    def test_assumptions_or_contradictions_block_digest(self):
        self.add();self.model.output['contradictions']=True
        self.assertEqual(self.enqueue()['routes']['review'],1)
    def test_safe_archive_and_manual_restore_are_durable(self):
        self.add();self.model.output.update(relevance_score=10,verdict='low_relevance',proposed_route='archive')
        self.p.configure({'excludeKeywords':['Codex adds']})
        self.assertEqual(self.enqueue()['routes']['archive'],1);self.assertEqual(self.item()['reviewStatus'],'archived')
        self.act({'type':'patch','id':'real-test','patch':{'reviewStatus':'new'}})
        self.assertEqual(self.item()['reviewStatus'],'new')
        with self.data.database.connection() as c:
            self.assertIsNotNone(c.execute('SELECT 1 FROM user_overrides WHERE discovery_id=?',('real-test',)).fetchone())
        self.assertEqual(self.model.sends(),0)
    def test_user_note_and_decisions_override_route_even_when_note_cleared(self):
        self.add();self.act({'type':'note','id':'real-test','notes':'private note'})
        self.act({'type':'note','id':'real-test','notes':''})
        self.enqueue();self.assertFalse(self.item()['digestSelected']);self.assertEqual(self.item()['reviewStatus'],'new')
        self.assertTrue(self.item()['pipeline']['provenance']['user_override'])
    def test_user_edit_during_inference_wins(self):
        self.add();self.model.block=True;self.command('enqueue')
        for _ in range(200):
            if self.model.sends():break
            time.sleep(.01)
        self.act({'type':'patch','id':'real-test','patch':{'reviewStatus':'deferred'}})
        self.command('pause');self.wait()
        self.model.block=False;self.command('resume');self.wait()
        self.assertEqual(self.item()['reviewStatus'],'deferred');self.assertFalse(self.item()['digestSelected'])
    def test_repeat_bridge_event_and_reenqueue_suppress_duplicate_job_and_call(self):
        self.add();rid=uuid.uuid4().hex;self.command('enqueue',request_id=rid);self.wait()
        self.command('enqueue',request_id=rid);self.enqueue()
        self.assertEqual(self.p.state()['total'],1);self.assertEqual(self.model.sends(),1)
    def test_changed_input_creates_new_job_and_preserves_old_result(self):
        self.add();self.enqueue()
        with self.data.database.connection(write=True) as c:
            x=json.loads(c.execute("SELECT payload FROM discoveries WHERE id='real-test'").fetchone()[0]);x['content']['normalized']+=' Changed public evidence.'
            c.execute('UPDATE discoveries SET payload=? WHERE id=?',(encode(x),'real-test'))
        self.assertTrue(self.ai.result('real-test')['latest']['stale']);self.enqueue()
        self.assertEqual(self.p.state()['total'],2);self.assertEqual(self.model.sends(),2)

    def test_collection_window_includes_updated_known_records_and_uses_new_fingerprint(self):
        self.add();self.enqueue();since=now()
        with self.data.database.connection(write=True) as c:
            x=json.loads(c.execute("SELECT payload FROM discoveries WHERE id='real-test'").fetchone()[0]);x['content']['normalized']+=' Updated release body.'
            c.execute('UPDATE discoveries SET payload=?,updated_at=? WHERE id=?',(encode(x),now(),'real-test'))
            self.p._enqueue(c,self.p.state()['run']['id'],since)
        self.assertEqual(self.p.state()['total'],2);self.command('analyze');self.wait();self.assertEqual(self.model.sends(),2)
    def test_priority_pause_resume_and_cancel_pending(self):
        self.add('one');self.add('two');self.model.block=True;self.command('enqueue')
        for _ in range(200):
            if self.model.sends():break
            time.sleep(.01)
        self.command('pause');s=self.wait();self.assertTrue(s['paused'])
        queued=next(j for j in s['jobs'] if j['status']=='queued');self.command('priority',queued['id'])
        self.assertEqual(next(j for j in self.p.state()['jobs'] if j['id']==queued['id'])['priority'],100)
        self.command('stop');self.assertTrue(all(j['status']=='canceled' for j in self.p.state()['jobs']))
        self.assertEqual(len([x for x in self.data.snapshot()['items'] if x['isDemo'] is False]),2)
    def test_restart_does_not_resume_until_user_command(self):
        self.add()
        enqueue=self.p._enqueue
        def pause_at_prepare(*args):
            enqueue(*args)
            self.p.event.set()
        self.p._enqueue=pause_at_prepare
        self.command('enqueue')
        self.assertEqual(self.wait()['resumeCount'],1)
        self.assertEqual(self.model.sends(),0)
        self.p.shutdown()
        self.ai.shutdown()
        self.ai=AIService(self.data,self.ai.providers);self.p=Pipeline(self.data,self.ai,self.collector)
        self.assertIsNone(self.p.thread);self.assertTrue(self.p.state()['paused'])
        self.command('resume');self.assertEqual(self.wait()['counts']['completed'],1)
    def test_new_batch_scope_survives_pause_and_restart_without_taking_older_jobs(self):
        older=self.add('older')
        with self.data.database.connection(write=True) as c:
            self.p._enqueue(c,None)
            scan_started=now()
            c.execute("INSERT INTO pipeline_runs VALUES('collection','completed','completed','fixture-scan',?,?,NULL)",
                      (scan_started,scan_started))
        fresh=self.add('fresh',repo='example/fresh')
        with self.data.database.connection(write=True) as c:
            self.p._enqueue(c,'collection',scan_started)
            c.execute("UPDATE pipeline_jobs SET priority=100 WHERE discovery_id=?",(older,))
        self.assertEqual(self.p.state()['newQueued'],1)
        self.model.block=True
        self.command('analyze_new')
        deadline=time.monotonic()+5
        while not self.model.sends() and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertEqual(self.p.state()['current']['discovery_id'],fresh)
        self.assertEqual(self.p.state()['batch']['total'],1)
        self.command('pause')
        self.wait()
        self.p.shutdown()
        self.ai.shutdown()
        self.model.block=False
        self.ai=AIService(self.data,self.ai.providers)
        self.p=Pipeline(self.data,self.ai,self.collector)
        self.command('resume')
        jobs={job['discovery_id']:job for job in self.wait()['jobs']}
        self.assertEqual(jobs[fresh]['status'],'completed')
        self.assertEqual(jobs[older]['status'],'queued')
        self.assertEqual(jobs[older]['attempts'],0)
        self.command('analyze')
        self.assertEqual(self.wait()['counts']['completed'],2)

    def test_resume_targeted_reader_does_not_start_backlog(self):
        older=self.add('older')
        direct=self.add('direct',repo='example/direct')
        with self.data.database.connection(write=True) as conn:
            self.p._enqueue(conn,None)
        self.model.block=True
        self.ai.start({'ids':[direct],'force':False})
        deadline=time.monotonic()+5
        while not self.model.sends() and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertEqual(self.p.state()['current']['discovery_id'],direct)
        self.command('pause')
        self.wait()
        self.assertEqual(self.p.state()['resumeCount'],1)
        self.model.block=False
        self.command('resume')
        state=self.wait()
        self.assertEqual(state['resumeCount'],0)
        by_id={job['discovery_id']:job for job in state['jobs']}
        self.assertEqual(by_id[direct]['status'],'completed')
        self.assertEqual((by_id[older]['status'],by_id[older]['attempts']),('queued',0))
        self.assertEqual(self.model.sends(),2)
        with self.assertRaisesRegex(DataError,'Нет остановленной партии'):
            self.command('resume')

    def test_interrupted_owner_recovers_as_paused_and_retryable(self):
        self.add()
        self.model.block=True;self.command('enqueue');time.sleep(.3);self.command('pause');self.wait()
        job=self.p.state()['jobs'][0]
        with self.data.database.connection(write=True) as c:
            c.execute("UPDATE pipeline_jobs SET status='analyzing' WHERE id=?",(job['id'],));self.p._set(c,'owner',{'id':'dead-owner','pid':99999999})
        recovered=Pipeline(self.data,self.ai,self.collector)
        self.assertEqual(recovered.state()['jobs'][0]['error_code'],'INTERRUPTED');self.assertEqual(recovered.state()['jobs'][0]['status'],'paused')
    def test_invalid_output_is_failed_without_creating_a_review_decision(self):
        self.add();self.model.output=None;s=self.enqueue()
        self.assertEqual(s['jobs'][0]['error_code'],'AI_OUTPUT_JSON')
        self.assertEqual(s['routes']['review'],0)
        self.assertEqual(s['jobs'][0]['status'],'failed')
        self.assertIsNone(self.ai.result('real-test')['latest'])
        self.assertEqual(self.item()['reviewStatus'],'new')
        self.assertEqual(self.item()['pipeline']['route'],'')
        self.assertTrue(s['jobs'][0]['error'])
    def test_missing_model_waits_without_busy_retry_loop(self):
        self.add();self.model.fail=True;s=self.enqueue();calls=self.model.sends()
        self.assertEqual(s['counts']['waiting_for_route'],1);self.assertTrue(s['paused'])
        time.sleep(.1);self.assertEqual(self.model.sends(),calls)
    def test_cloud_queue_requires_separate_consent(self):
        self.add();self.ai.configure({'mode':'openrouter','consent':True})
        state=self.enqueue()
        self.assertEqual(self.model.sends(),0)
        self.assertEqual(state['jobs'][0]['error_code'],'AI_CONSENT')
        self.assertFalse(any(call[0]=='ollama' for call in self.model.calls))
        self.p.configure({'profilesCloudConsent':True,'cloudMaxPerRun':1})
        self.command('resume')
        self.wait()
        self.assertEqual(self.model.sends(),1)
        self.assertEqual(self.ai.result('real-test')['latest']['provider'],'openrouter')
    def test_demo_cleanup_only_hides_and_reports_protected_links(self):
        before=self.data.snapshot();s=self.p.state();self.assertEqual(s['demo']['total'],12);self.assertGreater(s['demo']['collections'],0)
        self.p.configure({'showDemo':True});self.command('hide_demo')
        self.assertFalse(self.p.state()['settings']['showDemo']);self.assertEqual(before,self.data.snapshot())
        self.assertEqual(len(DataService(Database(self.path), demo=True).snapshot()['items']),12)
    def test_simon_replacement_preserves_history_and_url_identity(self):
        with self.data.database.connection(write=True) as c:
            c.execute("UPDATE sources SET url='https://simonwillison.net/atom/everything/' WHERE id='public-simon'")
        self.command('replace_simon')
        with self.data.database.connection() as c:
            self.assertEqual(c.execute("SELECT enabled FROM sources WHERE id='public-simon'").fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM source_aliases').fetchone()[0],1)
        self.assertIsNone(self.p.thread)

    def test_simon_canonical_alias_preserves_processed_identity_and_notes(self):
        transport=self.collector.transport
        with self.data.database.connection(write=True) as c:
            c.execute("UPDATE sources SET url='https://simonwillison.net/atom/everything/' WHERE id='public-simon'")
        def scan(source):
            run=uuid.uuid4().hex;self.collector.start({'runId':run,'sourceIds':[source]})
            self.collector._thread.join(10);self.assertFalse(self.collector._thread.is_alive())
            return self.collector.progress({'runId':run,'revision':-1})['progress']
        self.assertEqual(scan('public-simon')['newCount'],1)
        with self.data.database.connection() as c: old=c.execute('SELECT id FROM discoveries WHERE demo=0').fetchone()[0]
        self.act({'type':'note','id':old,'notes':'Keep original source note'})
        with self.data.database.connection(write=True) as c:c.execute('UPDATE known_identities SET processed_at=? WHERE discovery_id=?',(now(),old))
        self.command('replace_simon');new=scan('public-simon-entries-v1')
        self.assertEqual(new['newCount'],0);self.assertEqual(new['known'],1)
        self.assertEqual(self.item(old)['notes'],'Keep original source note');self.assertEqual(self.item(old)['sourceId'],'public-simon')
        with self.data.database.connection() as c:self.assertIsNotNone(c.execute('SELECT processed_at FROM known_identities WHERE discovery_id=? AND processed_at IS NOT NULL',(old,)).fetchone())

    def test_real_crash_owner_recovery_is_durable_and_no_inference_on_reopen(self):
        self.add()
        script="""import sys,os,json
from pathlib import Path
sys.path.insert(0,'backend')
from tg_radar.service import DataService,now
from tg_radar.database import Database
from tg_radar.ai.service import AIService
from tg_radar.sources.collection import SourceCollector
from tg_radar.pipeline import Pipeline
d=DataService(Database(Path(sys.argv[1])));a=AIService(d);p=Pipeline(d,a,SourceCollector(d))
with d.database.connection(write=True) as c:
 c.execute('INSERT INTO pipeline_runs VALUES(?,?,?,?,?,?,?)',('crash-run','running','queue',None,now(),None,None))
 p._enqueue(c,'crash-run');c.execute(\"UPDATE pipeline_jobs SET status='analyzing'\")
 p._set(c,'owner',{'id':'pipeline:crashed','pid':os.getpid()})
os._exit(0)
"""
        subprocess.run([sys.executable,'-c',script,str(self.path)],cwd=ROOT,check=True)
        self.p=Pipeline(self.data,self.ai,self.collector)
        self.assertEqual(self.p.state()['jobs'][0]['status'],'paused');self.assertEqual(self.model.sends(),0)
        self.command('resume');self.assertEqual(self.wait()['counts']['completed'],1)

    def test_existing_v4_real_user_decisions_get_conservative_migration_protection(self):
        with TemporaryDirectory(dir=ROOT/'.tools') as directory:
            with patch('tg_radar.database.SCHEMA_VERSION',4):
                d=DataService(Database(Path(directory)), demo=True)
                with d.database.connection(write=True) as c:
                    c.execute("UPDATE discoveries SET demo=0 WHERE id='demo-001'")
            upgraded=DataService(Database(Path(directory)), demo=True)
            with upgraded.database.connection() as c:
                self.assertEqual(c.execute("SELECT kind FROM user_overrides WHERE discovery_id='demo-001'").fetchone()[0],'legacy_protected')
                self.assertIsNone(c.execute('PRAGMA foreign_key_check').fetchone())
    def test_collection_and_queue_one_click_and_repeat_no_duplicates(self):
        with self.data.database.connection(write=True) as c:c.execute("UPDATE sources SET enabled=CASE WHEN id='public-simon' THEN 1 ELSE 0 END")
        self.command('collect');first=self.wait();calls=self.model.sends();self.assertEqual(first['total'],1)
        self.command('collect');self.wait();self.assertEqual(self.p.state()['total'],1);self.assertEqual(self.model.sends(),calls)
    def test_thin_releases_preserve_individual_ids_without_model_jobs(self):
        self.add('release-one',body='',prerelease=True,title='0.167.0-alpha.1');self.add('release-two',body='',prerelease=True,title='0.167.0-alpha.2')
        s=self.enqueue();self.assertEqual(s['total'],0);self.assertEqual(self.model.sends(),0)
        self.assertEqual(s['routes']['review'],2)
        self.assertEqual(len([x for x in self.data.snapshot()['items'] if not x['isDemo']]),2)
    def test_non_thinking_mode_uses_ollama_api_capability(self):
        self.add();self.enqueue();payload=next(c[2] for c in self.model.calls if c[1]=='/api/chat')
        self.assertIs(payload['think'],False);self.assertEqual(payload['keep_alive'],'5m');self.assertEqual(payload['options']['num_ctx'],6144)

    def test_materially_different_prereleases_are_never_grouped(self):
        self.add('one',body=BODY,prerelease=True,title='Security fix');self.add('two',body=BODY,prerelease=True,title='New API')
        s=self.enqueue();self.assertTrue(all(j['group_with'] is None for j in s['jobs']));self.assertEqual(self.model.sends(),2)

    def test_source_change_during_inference_blocks_stale_automatic_routing(self):
        self.add();original=self.ai.providers.analyze
        def analyze(*args):
            result=original(*args)
            with self.data.database.connection(write=True) as c:
                x=json.loads(c.execute("SELECT payload FROM discoveries WHERE id='real-test'").fetchone()[0]);x['content']['normalized']+=' Material source correction.'
                c.execute('UPDATE discoveries SET payload=? WHERE id=?',(encode(x),'real-test'))
            return result
        self.ai.providers.analyze=analyze;s=self.enqueue()
        self.assertEqual(s['jobs'][0]['error_code'],'STALE_INPUT');self.assertFalse(self.item()['digestSelected'])
        self.assertIsNone(self.ai.result('real-test')['latest'])

    def test_explicit_exclusion_is_reversible_without_model_call(self):
        self.add();self.p.configure({'excludeKeywords':['Codex adds']});s=self.enqueue()
        self.assertEqual(s['routes']['archive'],1);self.assertEqual(self.model.sends(),0)
        self.act({'type':'patch','id':'real-test','patch':{'reviewStatus':'new'}});self.assertEqual(self.item()['reviewStatus'],'new')

    def test_auto_queue_persists_selected_provider_and_does_not_repeat_after_config_change(self):
        self.add()
        self.ai.configure({'mode':'auto','enabledCloud':['openrouter'],'consent':True,
                           'openrouterModel':'no-longer-free:free','openrouterFallback':'fixture/model:free'})
        original=self.model.request

        def mock_request(provider,path,payload,cancel,key=None,timeout=20):
            if path=='/api/v1/key':
                return {'data':{}}
            return original(provider,path,payload,cancel,key,timeout)

        self.model.request=mock_request
        self.p.configure({'cloudEnabled':True,'profilesCloudConsent':True,'cloudMaxPerRun':3})
        state=self.enqueue()
        job=next(j for j in state['jobs'] if j['discovery_id']=='real-test')
        self.assertIn(job['status'],('completed','needs_review'))
        self.assertEqual((job['provider'],job['model']),('openrouter','fixture/model:free'))
        self.assertIsNotNone(job['result_ref'])
        self.assertEqual(self.model.sends(),1)
        self.ai.configure({'openrouterModel':'another-model:free'})
        self.enqueue()
        self.ai.configure({'mode':'ollama'})
        self.enqueue()
        self.assertEqual(self.model.sends(),1)

    def test_free_wait_is_restored_after_restart_without_duplicate_analysis(self):
        self.add()
        self.ai.configure({'mode':'auto','enabledCloud':['openrouter'],'consent':True})
        original=self.model.request
        unavailable=True

        def mock_request(provider,path,payload,cancel,key=None,timeout=20):
            if path=='/api/v1/key':
                return {'data':{}}
            if path=='/api/v1/chat/completions' and unavailable:
                self.model.calls.append((provider,path,payload))
                raise AIError('AI_RATE_LIMIT','Общая квота.',True,120)
            return original(provider,path,payload,cancel,key,timeout)

        self.model.request=mock_request
        self.p.configure({'cloudEnabled':True,'profilesCloudConsent':True,'cloudMaxPerRun':3})
        before=self.enqueue()
        job=before['jobs'][0]
        self.assertEqual((job['status'],job['error_code']),('paused','AI_FREE_WAIT'))
        self.assertIsNotNone(before['nextRetryAt'])
        self.p.shutdown()
        unavailable=False
        with self.data.database.connection(write=True) as c:
            self.ai._set(c,'catalog:health',{})
            self.ai._set(c,'cooldown:openrouter',0)
            self.p._set(c,'free_retry',{'at':time.time()-1,'limit':0})
        self.p=Pipeline(self.data,self.ai,self.collector)
        deadline=time.monotonic()+10
        while self.p.thread is None and time.monotonic()<deadline:
            time.sleep(.05)
        self.assertIsNotNone(self.p.thread)
        after=self.wait()
        done=next(row for row in after['jobs'] if row['id']==job['id'])
        self.assertIn(done['status'],('completed','needs_review'))
        self.assertEqual(self.model.sends(),2)
        self.assertIsNone(after['nextRetryAt'])
        with self.data.database.connection() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM ai_results WHERE discovery_id=?',('real-test',)).fetchone()[0],1)
        self.enqueue()
        self.assertEqual(self.model.sends(),2)

    def test_previous_auto_free_block_does_not_mask_manual_or_local_route(self):
        self.add()
        with self.data.database.connection(write=True) as c:
            self.p._enqueue(c, None)
            c.execute("UPDATE pipeline_jobs SET status='paused',error_code='AI_FREE_WAIT',error='Free route blocked'")
        for mode in ('manual', 'ollama', 'auto'):
            self.ai.configure({'mode':mode})
            with self.data.database.connection(write=True) as c:
                self.p._set(c, 'free_retry', {'mode':'auto','at':time.time()+3600,'limit':1})
            state = self.p.state()
            self.assertEqual(bool(state['blockingJob']), mode == 'auto')
            self.assertEqual(bool(state['nextRetryAt']), mode == 'auto')
            self.assertEqual(state['jobs'][0]['status'], 'paused')
        self.assertEqual(self.model.sends(), 0)

    def test_scheduled_recovery_defers_busy_ai_and_clears_revoked_consent(self):
        self.add()
        self.ai.configure({'mode':'auto','consent':True,'enabledCloud':['openrouter']})
        self.p.configure({'cloudEnabled':True,'profilesCloudConsent':True})
        self.model.fail=True
        self.enqueue()
        with self.data.database.connection(write=True) as c:
            c.execute("UPDATE pipeline_jobs SET status='paused',error_code='AI_FREE_WAIT'")
            self.p._set(c,'free_retry',{'at':time.time()-1,'limit':0})
        with patch.object(self.ai,'_busy',return_value=True):
            self.p._retry_free()
        self.assertGreater(self.p.state()['nextRetryAt'],time.time())
        self.p._retry_timer.cancel()
        with self.data.database.connection(write=True) as c:
            self.p._set(c,'free_retry',{'at':time.time()-1,'limit':0})
        with patch.object(self.ai,'_busy',side_effect=[False,True]):
            self.p._retry_free()
            self.p.thread.join(10)
        self.assertFalse(self.p.thread.is_alive())
        self.assertGreater(self.p.state()['nextRetryAt'],time.time())
        self.p._retry_timer.cancel()
        self.ai.configure({'consent':False})
        with self.data.database.connection(write=True) as c:
            self.p._set(c,'free_retry',{'at':time.time()-1,'limit':0})
        self.p._retry_free()
        self.assertIsNone(self.p.state()['nextRetryAt'])
        self.assertEqual(self.model.sends(),1)

    def test_same_config_in_general_reader_reanalyze_and_resume(self):
        configure={
            'ollama':({'mode':'ollama'},('ollama',LOCAL['name'])),
            'auto':({'mode':'auto','consent':True,'enabledCloud':['openrouter']},('openrouter','fixture/model:free')),
            'manual':({'mode':'manual','consent':True,'enabledCloud':['groq'],'approvedCloud':['groq'],
                       'manualProvider':'groq','groqModel':'openai/gpt-oss-20b'},
                      ('groq','openai/gpt-oss-20b')),
        }
        self.ai.providers._checked_key=lambda provider:'synthetic-key'
        self.ai.providers.key_state=lambda:{p:'stored' for p in ('openrouter','groq','gemini','omniroute')}
        self.ai.configure({'consent':True})
        self.p.configure({'profilesCloudConsent':True})
        for mode,(configuration,expected) in configure.items():
            with self.subTest(mode=mode):
                self.ai.configure(configuration)
                if mode=='manual':
                    self.ai.configure({'allowUnverifiedCost':True})
                general=self.add('general-'+mode,title='Codex Python MCP '+mode+' general')
                self.enqueue()
                direct=self.add('reader-'+mode,title='Codex Python MCP '+mode+' reader')
                self.ai.start({'ids':[direct],'force':False})
                self.wait()
                self.ai.start({'ids':[direct],'force':True})
                self.wait()
                self.assertEqual(self.ai.state()['job']['status'],'completed')
                for item_id in (general,direct):
                    value=self.ai.result(item_id)['latest']
                    self.assertEqual((value['provider'],value['actual_model']),expected)
                    row=next(job for job in self.p.state()['jobs'] if job['discovery_id']==item_id)
                    self.assertEqual((row['provider'],row['actual_model']),expected)
                self.p.shutdown()
                self.p=Pipeline(self.data,self.ai,self.collector)
                with self.assertRaisesRegex(DataError,'Нет остановленной партии'):
                    self.command('resume')
                self.assertEqual(self.ai.state()['job']['status'],'completed')
        with self.data.database.connection() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM ai_results').fetchone()[0],6)
        self.assertEqual(self.model.sends(),9)

    def test_queue_status_filter_uses_database_before_paging_and_keeps_global_counts(self):
        direct=self.add('queued-visible')
        paused=self.add('waiting-visible')
        with self.data.database.connection(write=True) as c:
            self.p._enqueue(c,None)
            c.execute("UPDATE pipeline_jobs SET status='paused',error_code='AI_RATE_LIMIT' WHERE discovery_id=?",(paused,))
        filtered=self.p.state(job_filter='quota')
        self.assertEqual(filtered['total'],2)
        self.assertEqual(filtered['filteredTotal'],1)
        self.assertEqual(filtered['counts'],{'paused':1,'queued':1})
        self.assertEqual([job['discovery_id'] for job in filtered['jobs']],[paused])
        self.assertEqual([job['discovery_id'] for job in self.p.state(job_filter='queued')['jobs']],[direct])

    def test_manual_omniroute_combo_reader_leaves_other_jobs_alone(self):
        picked=self.add('picked',title='Python MCP release')
        queued=self.add('queued',title='SQLite migration release',repo='example/sqlite')
        waiting=self.add('waiting',title='Compiler release',repo='example/compiler')
        db=self.data.database
        with db.connection(write=True) as c:
            self.p._enqueue(c,None)
            c.execute("UPDATE pipeline_jobs SET origin='reader',priority=500 WHERE discovery_id=?",(queued,))
            c.execute("UPDATE pipeline_jobs SET status='waiting_for_route',error_code='AI_AUTH' WHERE discovery_id=?",(waiting,))

        def unrelated_jobs():
            with db.connection() as c:
                return [dict(row) for row in c.execute("SELECT * FROM pipeline_jobs WHERE discovery_id IN (?,?) ORDER BY id",(queued,waiting))]

        untouched=unrelated_jobs()
        self.ai.configure({'mode':'manual','manualProvider':'omniroute','omnirouteModel':'fixture-analysis-combo'})
        self.ai.configure({'enabledCloud':['omniroute'],'approvedCloud':['omniroute'],
                           'consent':True,'allowUnverifiedCost':True,'fallback':True})
        self.p.configure({'profilesCloudConsent':True})
        self.assertEqual(self.model.calls,[])
        self.ai.start({'ids':[picked],'force':False})
        self.wait()
        self.assertEqual(unrelated_jobs(),untouched)
        result=self.ai.result(picked)['latest']
        self.assertEqual((result['provider'],result['model'],result['actual_model']),('omniroute','fixture-analysis-combo','fixture-analysis-combo'))
        self.assertEqual(self.ai.state()['job']['completed'],1)

        self.command('analyze')
        self.wait()
        self.assertEqual(self.ai.result(queued)['latest']['actual_model'],'fixture-analysis-combo')
        self.assertEqual(next(row for row in unrelated_jobs() if row['discovery_id']==waiting),
                         next(row for row in untouched if row['discovery_id']==waiting))
        self.assertEqual([(provider,path,payload['model']) for provider,path,payload in self.model.calls],
                         [('omniroute','/v1/chat/completions','fixture-analysis-combo')]*2)

    def test_reader_starts_after_previous_worker_releases_queue_ownership(self):
        item_id=self.add()
        finished=threading.Event()
        previous=threading.Thread(target=finished.wait,args=(15,))
        previous.start()
        self.addCleanup(previous.join)
        self.addCleanup(finished.set)
        # The previous worker released the SQLite owner, but its thread has not returned yet.
        self.p.thread=previous
        self.ai.start({'ids':[item_id],'force':False})
        self.assertIsNot(self.p.thread,previous)
        self.wait()
        self.assertEqual(self.ai.state()['job']['status'],'completed')
        self.assertEqual(self.model.sends(),1)

    def test_simultaneous_reader_request_reuses_active_background_job(self):
        item_id=self.add()
        self.model.block=True
        self.command('enqueue')
        deadline=time.monotonic()+10
        while self.model.sends()==0 and time.monotonic()<deadline:
            time.sleep(.02)
        self.assertEqual(self.model.sends(),1)
        self.ai.start({'ids':[item_id],'force':False})
        with self.assertRaises(DataError):
            self.ai.start({'ids':[item_id],'force':True})
        self.model.block=False
        self.wait()
        self.assertEqual(self.ai.state()['job']['status'],'completed')
        self.assertEqual(self.model.sends(),1)
        self.assertEqual(len(self.p.state()['jobs']),1)

    def test_atomic_save_failure_keeps_original_and_does_not_complete(self):
        item_id=self.add()
        with patch.object(self.p,'_route',side_effect=OSError('synthetic disk failure')):
            self.ai.start({'ids':[item_id],'force':False})
            state=self.wait()
        self.assertEqual(state['jobs'][0]['error_code'],'AI_SAVE')
        self.assertIsNone(state['jobs'][0]['actual_model'])
        self.assertEqual(state['successfulCount'],0)
        self.assertEqual(self.ai.state()['job']['status'],'failed')
        self.assertEqual(self.ai.state()['job']['completed'],0)
        self.assertIsNone(self.ai.result(item_id)['latest'])
        self.assertEqual(self.item()['title'],'Codex Python MCP')

    def test_short_provider_failure_is_reported_as_billing_not_timeout(self):
        item_id=self.add()
        self.ai.configure({'mode':'manual','consent':True,'enabledCloud':['openrouter']})
        self.p.configure({'profilesCloudConsent':True})
        original=self.model.request
        def fail(provider,path,payload,cancel,key=None,timeout=20):
            if path=='/api/v1/chat/completions':
                self.model.calls.append((provider,path,payload))
                time.sleep(1.8)
                raise AIError('AI_BILLING','Провайдер требует оплату.')
            return original(provider,path,payload,cancel,key,timeout)
        self.model.request=fail
        self.ai.start({'ids':[item_id],'force':False})
        self.wait()
        job=self.ai.state()['job']
        self.assertEqual((job['status'],job['completed'],job['results'][0]['code']),('waiting',0,'AI_BILLING'))
        self.assertEqual(self.model.sends(),1)
        self.assertEqual(self.ai.result(item_id)['attempt']['code'],'AI_BILLING')
        self.assertEqual(self.ai.state()['connections']['openrouter'],'billing')

    def test_cloud_queue_stops_at_explicit_run_budget(self):
        self.add('one');self.add('two');self.ai.configure({'mode':'manual','consent':True,'enabledCloud':['openrouter']})
        self.p.configure({'cloudEnabled':True,'profilesCloudConsent':True,'cloudMaxPerRun':1});s=self.enqueue()
        self.assertEqual(self.model.sends(),1);self.assertTrue(s['paused'])
        self.assertTrue(any(j['error_code']=='CLOUD_RUN_LIMIT' for j in s['jobs']))

class ContentTests(unittest.TestCase):
    def test_release_body_is_not_cut_to_preview_length(self):
        body=BODY*15
        record=parse_releases(json.dumps([{'id':1,'tag_name':'v1','html_url':'https://github.com/openai/codex/releases/tag/v1','body':body}]).encode(),'openai/codex')[0]
        self.assertLessEqual(len(record.summary),701);self.assertGreater(len(record.content['normalized']),700)
        self.assertLessEqual(len(record.content['ai_excerpt']),3200)
    def test_atom_content_is_preferred_to_short_summary_without_fetching_article(self):
        data=f'<feed><entry><title>Python</title><id>1</id><summary>short</summary><content>{BODY}</content></entry></feed>'.encode()
        record=parse_feed(data,'https://example.org/')[0];self.assertEqual(record.summary,'short');self.assertIn('documented',record.content['normalized'])
    def test_prefilter_handles_aliases_case_punctuation_short_titles_and_cache(self):
        for title in ('CODEX','Claude-Code','AI_AGENTS','MCP/Skills','Cursor'):
            item={'title':title,'sourceName':'Developer tools'}
            self.assertGreater(prefilter(item)['score'],0);self.assertEqual(prefilter(item)['score'],prefilter(item,True)['score'])
    def test_compact_schema_rejects_model_verification_and_bad_fact_shapes(self):
        validate(json.dumps(V2))
        for value in ({**V2,'verification_status':'manually_verified'},{**V2,'key_facts':[{'text':'fact'}]}):
            with self.assertRaises(DataError):validate(json.dumps(value))
    def test_prompt_keeps_technical_names_and_private_notes_out(self):
        item={'title':'MCP Python v1.2','summary':BODY,'notes':'PRIVATE-PIPELINE-NOTE','collections':['private']}
        prompt=json.dumps(messages(item),ensure_ascii=False)
        self.assertNotIn('PRIVATE-PIPELINE-NOTE',prompt);self.assertIn('MCP Python v1.2',prompt)

if __name__=='__main__':unittest.main()
