"""Workflow regressions: local rules, route reuse, manual priority, migration and data safety."""
import copy,json,sqlite3,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import test_pipeline as fixture
from tg_radar.database import Database,SCHEMA_VERSION
from tg_radar.service import DataService
from tg_radar.workflow import triage,route_result
from tg_radar.ai.quality_gate import assess
from tg_radar.content import grounded_evidence

class CleanupTests(unittest.TestCase):
    setUp=fixture.PipelineTests.setUp
    tearDown=fixture.PipelineTests.tearDown
    add=fixture.PipelineTests.add
    command=fixture.PipelineTests.command
    wait=fixture.PipelineTests.wait
    enqueue=fixture.PipelineTests.enqueue
    act=fixture.PipelineTests.act
    item=fixture.PipelineTests.item

    def test_prefilter_ads_contests_and_technical_sponsored_material(self):
        def check(body): return triage({'title':'Новость','summary':body})['decision']
        self.assertEqual(check('Продажа рекламы. Купить рекламу в канале. Реферальный бонус.'),'archive')
        self.assertEqual(check('Студенческий конкурс МГТС: призы 600000, регистрация до ноября.'),'archive')
        self.assertEqual(check('AI-фотосессия: бесплатный вебинар в 19:00 с приглашённым экспертом. Подбираем образы и показываем готовые фотографии.'),'archive')
        self.assertEqual(check('Вебинар в 19:00 о релизе Python SDK v1.2. Добавили новый API для инструментов и опубликовали документацию.'),'candidate')
        self.assertEqual(check('Реклама. На Python с aiogram обрабатываем команды и сообщения. '*4),'candidate')
        for term in ('MCP','Claude Code','Hermes','OpenClaw','Codex','Python SDK','Security update CVE-2026-1234'):
            self.assertEqual(check(term+' adds a documented API and implementation examples. '*5),'candidate')
        self.assertEqual(check('MCP!'),'review')
        self.assertEqual(check('https://example.org/article'),'review')

    def test_no_digest_before_ai_and_noise_does_not_get_an_ai_job(self):
        self.add('spam',body='Купить рекламу. Продажа рекламных размещений. '*8,title='Реклама')
        self.add()
        self.assertFalse(self.item()['digestSelected'])
        before=self.data.snapshot()['workflowCounts'];self.assertEqual(before['digest'],0)
        s=self.enqueue()
        self.assertEqual(self.model.sends(),1)
        self.assertFalse(any(j['discovery_id']=='spam' for j in s['jobs']))
        self.assertEqual(self.item('spam')['reviewStatus'],'archived')
        self.assertEqual(s['routes']['digest'],1)

    def test_cached_reroute_manual_choice_and_restart_without_new_calls(self):
        self.add();self.enqueue();calls=self.model.sends()
        self.act({'type':'patch','id':'real-test','patch':{'digestSelected':False,'digestDecision':'review','reviewStatus':'needs_review'}})
        self.command('reapply_routes');self.command('reapply_routes')
        item=self.item();self.assertFalse(item['digestSelected']);self.assertEqual(item['pipeline']['route'],'review')
        self.assertEqual(self.p.state()['routes']['digest'],0)
        self.assertEqual(self.model.sends(),calls)
        self.assertEqual(len([j for j in self.p.state()['jobs'] if j['discovery_id']=='real-test']),1)
        reopened=DataService(Database(self.path),demo=True)
        with reopened.database.connection() as c:self.assertEqual(reopened._items(c,['real-test'])[0]['digestDecision'],'review')

    def test_route_thresholds_low_irrelevance_and_security_protection(self):
        self.add();item=self.item();result=copy.deepcopy(self.model.output)
        result['grounding']=grounded_evidence(item,result['key_facts']);result['grounding']['warnings']=[]
        for score,expected in ((90,'digest'),(65,'digest'),(45,'watch'),(20,'archive')):
            result['quality']={'routing_score':score};result.update(verdict='low_relevance' if score<35 else 'worth_testing',proposed_route='archive' if score<35 else 'digest')
            self.assertEqual(route_result(item,result)[0],expected)
        item['content']['normalized']='Security update CVE-2026-1234: '+fixture.BODY
        self.assertEqual(route_result(item,result)[0],'review')
        result['source_completeness']='insufficient';result['quality']['routing_score']=95
        self.assertEqual(route_result(item,result)[0],'review')

    def test_neutral_russian_summary_survives_risky_advice(self):
        source=('Codex publishes guidance for Python projects. The author discusses uv.lock and environment configuration. '*3)
        item={'summary':source,'content':{'normalized':source}}
        result=copy.deepcopy(self.model.output)
        result.update(summary_ru='Автор обсуждает настройку окружения и управление зависимостями проекта.',practical_use='Удалите uv.lock при любых проблемах.',assumptions=True)
        result['grounding']=grounded_evidence(item,[{'text':'Environment guidance','quote':'environment configuration','ref':'source:0'}]);result['grounding']['warnings']=[]
        q=assess(item,result);self.assertTrue(q['summary_allowed']);self.assertFalse(q['interpretation_allowed'])
        result['summary_ru']='Удалите uv.lock при любых проблемах.'
        self.assertFalse(assess(item,result)['summary_allowed'])

    def test_explicit_demo_mode_and_safe_cleanup_protect_user_edits(self):
        self.act({'type':'note','id':'demo-001','notes':'Keep my note'})
        real=self.add();self.command('cleanup_demo')
        self.assertEqual(self.item()['id'],real)
        with self.data.database.connection() as c:
            self.assertEqual(c.execute("SELECT body FROM notes WHERE discovery_id='demo-001'").fetchone()[0],'Keep my note')
            self.assertIsNone(c.execute('PRAGMA foreign_key_check').fetchone())
        with TemporaryDirectory(dir=self.path) as directory:
            production=DataService(Database(Path(directory)))
            self.assertEqual(production.snapshot()['items'],[])
            self.assertFalse(production.snapshot()['demoMode'])
            self.assertEqual(DataService(Database(Path(directory))).snapshot()['items'],[])

    def test_v8_migration_preserves_content_notes_and_checkpoints(self):
        with TemporaryDirectory(dir=self.path) as directory:
            db=Database(Path(directory))
            with patch('tg_radar.database.SCHEMA_VERSION',8):
                old=DataService(db,demo=True)
                snapshot=old.snapshot()
            upgraded=DataService(db,demo=True)
            from tg_radar.service import digest_title
            for record in snapshot['digestHistory']:
                record['title']=digest_title(record['created_at'])
            self.assertEqual(upgraded.snapshot(),snapshot)
            self.assertTrue(list(Path(directory).glob('tg-radar.pre-v8-*.sqlite3')))
            with db.connection() as c:self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],SCHEMA_VERSION)

    def test_reapply_archives_noise_and_cancels_only_its_pending_job(self):
        self.add();self.enqueue()
        with self.data.database.connection(write=True) as c:
            payload=json.loads(c.execute("SELECT payload FROM discoveries WHERE id='real-test'").fetchone()[0])
            payload.update(title='Продажа рекламных размещений',summary='Купить рекламу. '*20);payload['content']['normalized']=payload['summary']
            c.execute("UPDATE discoveries SET payload=? WHERE id='real-test'",(json.dumps(payload),))
            c.execute("UPDATE pipeline_jobs SET status='queued' WHERE discovery_id='real-test'")
        self.command('reapply_routes')
        self.assertEqual(self.item()['reviewStatus'],'archived')
        self.assertEqual(self.p.state()['jobs'][0]['status'],'canceled')
        self.assertEqual(self.model.sends(),1)

    def test_finish_does_not_consume_unselected_candidates(self):
        self.add();self.enqueue();self.add('unread')
        self.act({'type':'patch','id':'real-test','patch':{'reviewStatus':'reviewed'}})
        self.act({'type':'patch','id':'real-test','patch':{'digestSelected':True}})
        self.assertEqual(self.item()['reviewStatus'],'reviewed')
        self.act({'type':'finish','cleanup':True})
        self.assertTrue(self.item()['processed'])
        self.assertFalse(self.item('unread')['processed'])
        self.assertEqual(self.item('unread')['reviewStatus'],'new')

    def test_explicit_restore_overrides_exclusion_rule_without_losing_source(self):
        self.add();self.p.configure({'excludeKeywords':['Codex adds']});self.enqueue()
        self.assertEqual(self.model.sends(),0)
        original=self.item()['content']['normalized']
        self.act({'type':'patch','id':'real-test','patch':{'reviewStatus':'new'}})
        self.enqueue()
        self.assertEqual(self.model.sends(),1)
        self.assertEqual(self.item()['content']['normalized'],original)
