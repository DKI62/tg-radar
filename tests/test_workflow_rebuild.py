"""Confirmed reset, tombstones, separated sync/inference and conservative event grouping."""
import copy,json,sqlite3,unittest,uuid
from unittest.mock import patch
from contextlib import closing
import test_pipeline as fixture
from tg_radar.publication_actions import manage
from tg_radar.database import DataError,SCHEMA_VERSION
from tg_radar.workflow import triage,same_event,route_result
from tg_radar.content import grounded_evidence

class RebuildTests(unittest.TestCase):
    setUp=fixture.PipelineTests.setUp
    tearDown=fixture.PipelineTests.tearDown
    add=fixture.PipelineTests.add
    item=fixture.PipelineTests.item
    act=fixture.PipelineTests.act
    wait=fixture.PipelineTests.wait

    def confirmed(self,scope,operation,**extra):
        preview=manage(self.data,{'scope':scope,'operation':'preview',**extra})
        return manage(self.data,{'scope':scope,'operation':operation,'confirm':True,'token':preview['token'],**extra})

    def test_reset_backup_removes_content_and_checkpoints_preserves_configuration(self):
        self.add();self.act({'type':'note','id':'real-test','notes':'remove only with confirmation'})
        with self.data.database.connection(write=True) as c:
            sources=[tuple(r) for r in c.execute('SELECT id,enabled,url FROM sources')]
            prefs=[tuple(r) for r in c.execute('SELECT * FROM preferences')]
            model=c.execute('SELECT value FROM ai_settings').fetchone()[0]
            c.execute("INSERT INTO source_checkpoints VALUES('public-codex','{}','now')")
            collections=c.execute('SELECT COUNT(*) FROM collections').fetchone()[0]
        with self.assertRaises(DataError):manage(self.data,{'scope':'all','operation':'reset'})
        result=self.confirmed('all','reset');self.assertEqual(result['snapshot']['items'],[])
        with closing(sqlite3.connect(self.path/result['backup'])) as c:self.assertGreater(c.execute('SELECT COUNT(*) FROM discoveries').fetchone()[0],0)
        with self.data.database.connection() as c:
            for table in ('discoveries','known_identities','source_checkpoints','pipeline_jobs','ai_results','notes','digest_members','commands'):
                self.assertEqual(c.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0],0,table)
            self.assertEqual([tuple(r) for r in c.execute('SELECT id,enabled,url FROM sources')],sources)
            self.assertEqual([tuple(r) for r in c.execute('SELECT * FROM preferences')],prefs)
            self.assertEqual(c.execute('SELECT value FROM ai_settings').fetchone()[0],model)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM collections').fetchone()[0],collections)
            self.assertIsNone(c.execute('PRAGMA foreign_key_check').fetchone())
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],SCHEMA_VERSION)

    def test_delete_keeps_tombstone_and_checkpoint_and_confirmation_is_current(self):
        self.add();self.act({'type':'patch','id':'real-test','patch':{'digestDecision':'review'}})
        preview=manage(self.data,{'scope':'review','operation':'preview'})
        self.add('second');self.act({'type':'patch','id':'second','patch':{'digestDecision':'review'}})
        with self.assertRaises(DataError):manage(self.data,{'scope':'review','operation':'delete','token':preview['token'],'confirm':True})
        result=self.confirmed('review','delete');self.assertEqual(result['count'],2)
        with self.data.database.connection() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM discoveries WHERE demo=0").fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM known_identities WHERE discovery_id IN (?,?) AND processed_at IS NOT NULL',('real-test','second')).fetchone()[0],2)
        self.assertEqual(self.confirmed('review','delete')['count'],0)

    def test_sync_prepares_without_inference_then_bounded_analysis_and_cache(self):
        with self.data.database.connection(write=True) as c:c.execute("UPDATE sources SET enabled=(id='public-simon') WHERE kind<>'demo'")
        self.p.command({'requestId':uuid.uuid4().hex,'action':'collect'});self.wait()
        self.assertEqual(self.model.sends(),0);self.assertGreater(self.p.state()['counts'].get('queued',0),0)
        self.assertEqual(self.p.state()['routes']['digest'],0)
        with self.data.database.connection() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM digest_members m JOIN discoveries d ON d.id=m.discovery_id WHERE d.demo=0').fetchone()[0],0)
        self.p.command({'requestId':uuid.uuid4().hex,'action':'analyze','limit':1});self.wait()
        self.assertEqual(self.model.sends(),1)
        self.p.command({'requestId':uuid.uuid4().hex,'action':'analyze'});self.wait()
        self.assertEqual(self.model.sends(),1)

    def test_bulk_review_export_restore_and_later_are_separate_routes(self):
        self.add();self.act({'type':'patch','id':'real-test','patch':{'digestDecision':'review'}})
        self.assertEqual(manage(self.data,{'scope':'review','operation':'export'})['items'][0]['content']['normalized'],self.item()['content']['normalized'])
        self.confirmed('review','archive');self.assertEqual(self.data.snapshot()['workflowCounts']['review'],0)
        self.confirmed('selected','restore',ids=['real-test']);self.assertEqual(self.item()['reviewStatus'],'new')
        self.act({'type':'patch','id':'real-test','patch':{'digestDecision':'later'}})
        self.assertEqual(self.item()['reviewStatus'],'deferred');self.assertFalse(self.item()['digestSelected'])

    def test_review_export_uses_bounded_batch_and_preserves_full_text(self):
        self.add('export-b',body=fixture.BODY*4);self.add('export-a',body=fixture.BODY*3)
        for key in ('export-a','export-b'):
            self.act({'type':'patch','id':key,'patch':{'digestDecision':'review'}})
        with patch.object(self.data,'_items',wraps=self.data._items) as get_items:
            result=manage(self.data,{'scope':'review','operation':'export'})
        self.assertEqual([x['id'] for x in result['items']],['export-a','export-b'])
        self.assertEqual(result['items'][1]['content']['normalized'],self.item('export-b')['content']['normalized'])
        self.assertEqual(get_items.call_count,1)
        first=manage(self.data,{'scope':'review','operation':'export','offset':0,'limit':1})
        second=manage(self.data,{'scope':'review','operation':'export','offset':first['nextOffset'],'limit':1,'token':first['token']})
        self.assertEqual(first['items']+second['items'],result['items'])
        self.assertIsNone(second['nextOffset'])
        self.act({'type':'patch','id':'export-b','patch':{'reviewStatus':'archived'}})
        with self.assertRaises(DataError):
            manage(self.data,{'scope':'review','operation':'export','offset':1,'limit':1,'token':first['token']})

    def test_media_course_promocode_and_cta_skip_but_technical_news_survive(self):
        for body in ('Вебинар: AI фотосессии. Бесплатная регистрация, промокод PHOTO.','Подпишись!','Розыгрыш: выиграй приз!','Вакансии. Ищем разработчика.'):
            self.assertEqual(triage({'title':'Объявление','summary':body})['decision'],'archive',body)
        self.assertEqual(triage({'title':'Фото','summary':'','telegram':{'messages':[{'mediaType':'photo','text':''}]}})['decision'],'archive')
        for body in ('Eigent: бесплатная команда AI Agents https://github.com/eigent-ai/eigent. '+fixture.BODY,'Новая LLM поддерживает API и локальный inference. '*4,'Security update CVE-2026-1234. '+fixture.BODY,'Технический отчёт: обучение с подкреплением для новой LLM. '+fixture.BODY+' Подпишись на канал.','Бесплатная подборка лекций DevOps с документированными API, примерами Python и исходным кодом. '*3):
            self.assertEqual(triage({'title':'Релиз','summary':body})['decision'],'candidate')

    def test_event_grouping_requires_body_overlap_and_keeps_different_versions(self):
        body=('Release v1.2.3 https://github.com/org/tool adds a documented API. '+fixture.BODY)*3
        a={'summary':body};b={'summary':body+' Read the changelog.'}
        self.assertTrue(same_event(a,b));self.assertFalse(same_event(a,{'summary':body.replace('v1.2.3','v1.2.4')}))
        self.assertFalse(same_event(a,{'summary':'Another API release. A completely different implementation for different tasks. '*8}))

    def test_partial_quote_warning_alone_does_not_discard_relevant_post(self):
        self.add();item=self.item();result=copy.deepcopy(self.model.output)
        result['grounding']=grounded_evidence(item,result['key_facts']);result['grounding']['warnings']=['Часть цитат отсутствует']
        result['quality']={'routing_score':76,'summary_allowed':False}
        self.assertEqual(route_result(item,result)[0],'digest')
        result['contradictions']=True;self.assertEqual(route_result(item,result)[0],'review')

    def test_stop_after_current_leaves_remaining_jobs_and_no_active_inference(self):
        self.add('one');self.add('two',body=fixture.BODY+'Extra implementation detail.')
        with self.data.database.connection(write=True) as c:self.p._enqueue(c,None)
        process=self.p._process
        def complete_one(job):
            process(job)
            self.p.command({'requestId':uuid.uuid4().hex,'action':'finish_current'})
        self.p._process=complete_one
        self.p.command({'requestId':uuid.uuid4().hex,'action':'analyze'});self.wait()
        self.assertEqual(self.model.sends(),1)
        self.assertEqual(self.p.state()['counts'].get('queued'),1)
        self.assertFalse(self.p.state()['running'])

    def test_group_links_are_saved_and_deletion_keeps_foreign_keys_valid(self):
        for key in ('shorter','primary'):
            self.add(key,body=('Release v1.2.3 https://github.com/org/tool. '+fixture.BODY*3)+('Extra description.' if key=='primary' else ''))
            with self.data.database.connection(write=True) as c:
                payload=json.loads(c.execute('SELECT payload FROM discoveries WHERE id=?',(key,)).fetchone()[0]);payload['sourceType']='Telegram';payload['telegram']={'aiAllowed':True,'messages':[]}
                c.execute('UPDATE discoveries SET payload=? WHERE id=?',(json.dumps(payload),key))
        with self.data.database.connection(write=True) as c:self.data.apply_prefilter(c,self.data._items(c,['shorter'])[0])
        self.assertEqual(self.item('shorter')['reviewStatus'],'new')
        self.assertEqual(self.item('shorter')['prefilter']['decision'],'candidate')
        self.assertEqual(self.item('primary')['relatedSources'][0]['id'],'shorter')
        self.confirmed('selected','delete',ids=['primary'])
        with self.data.database.connection() as c:self.assertIsNone(c.execute('PRAGMA foreign_key_check').fetchone())

    def test_identical_cross_channel_posts_keep_one_primary_and_all_source_links(self):
        for key in ('copy-a','copy-b','copy-c'):
            self.add(key,body=fixture.BODY*3)
            with self.data.database.connection(write=True) as c:
                payload=json.loads(c.execute('SELECT payload FROM discoveries WHERE id=?',(key,)).fetchone()[0]);payload['sourceType']='Telegram';payload['telegram']={'aiAllowed':True,'messages':[]}
                c.execute('UPDATE discoveries SET payload=? WHERE id=?',(json.dumps(payload),key))
        with self.data.database.connection(write=True) as c:
            for key in ('copy-a','copy-b','copy-c'):self.data.apply_prefilter(c,self.data._items(c,[key])[0])
        self.assertEqual([self.item(k)['reviewStatus'] for k in ('copy-a','copy-b','copy-c')],['archived','archived','new'])
        self.assertEqual(len(self.item('copy-c')['relatedSources']),2)

if __name__=='__main__':unittest.main()
