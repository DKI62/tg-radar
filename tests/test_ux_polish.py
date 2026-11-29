"""Offline acceptance of run-scoped Telegram windows and the working AI history."""
import copy,json,unittest,uuid
from datetime import datetime,timezone,timedelta
import test_telegram as telegram
import test_pipeline as pipeline
from telegram_fixture import message,FakeClient
from tg_radar.database import DataError
from tg_radar.publication_actions import manage
from tg_radar.workflow import same_event

class TelegramWindowTests(unittest.TestCase):
    setUp=telegram.TelegramTests.setUp
    tearDown=telegram.TelegramTests.tearDown
    login=telegram.TelegramTests.login
    real=telegram.TelegramTests.real
    def scan(self,days=0):
        run=uuid.uuid4().hex
        self.collector.start({'runId':run,'telegramDays':days})
        self.collector._thread.join(60)
        self.assertFalse(self.collector._thread.is_alive())
        return self.collector.progress({'runId':run,'revision':-1})['progress']
    def cursor(self,channel='123'):
        with self.data.database.connection() as c:
            r=c.execute('SELECT cursor FROM source_checkpoints WHERE source_id=?',('telegram-'+channel,)).fetchone()
            return json.loads(r[0]) if r else None
    def test_history_extends_three_to_thirty_then_incremental_respects_tombstones(self):
        self.login()
        for key,days in ((1,20),(2,10),(3,2),(4,1)):
            m=message(key,'Python MCP release with documented implementation details. '*4);m.date=datetime.now(timezone.utc)-timedelta(days=days);self.messages.append(m)
        self.assertEqual(self.scan()['newCount'],2)
        self.assertEqual(self.cursor()['lastMessageId'],4)
        self.assertTrue(any('Новый канал' in x['warning'] for x in self.collector._runs[next(reversed(self.collector._runs))]['results']))
        item=self.real()[0]
        preview=manage(self.data,{'scope':'selected','operation':'preview','ids':[item['id']]})
        manage(self.data,{'scope':'selected','operation':'delete','ids':[item['id']],'confirm':True,'token':preview['token']})
        self.assertEqual(self.scan(30)['newCount'],2)
        self.assertNotIn(item['id'],[x['id'] for x in self.real()])
        self.assertEqual(self.cursor()['lastMessageId'],4)
        self.assertEqual(self.scan(30)['newCount'],0)
        self.messages.append(message(5,'New Python MCP release with complete original text. '*5))
        self.assertEqual(self.scan()['newCount'],1)
        self.assertEqual(self.scan()['newCount'],0)
        self.assertEqual(self.cursor()['lastMessageId'],5)
        with self.data.database.connection() as c:
            self.assertEqual(json.loads(c.execute("SELECT settings FROM sources WHERE id='telegram-123'").fetchone()[0])['backfillDays'],3)
    def test_channel_failure_does_not_advance_its_own_cursor(self):
        self.login();self.messages.append(message(8,'Python API content '*20))
        self.tg.channels['124']={'id':124,'title':'Second offline channel','username':'other_fixture','accessHash':'456'}
        self.tg.action({'action':'select','channelId':124,'enabled':True,'aiAllowed':False})
        original=self.tg._fetch
        async def partial(source,checkpoint):
            if source['settings']['channelId']==124:raise DataError('TEST_TIMEOUT','offline timeout')
            return await original(source,checkpoint)
        self.tg._fetch=partial
        self.assertEqual(self.scan()['status'],'partial')
        self.assertEqual(self.cursor()['lastMessageId'],8);self.assertIsNone(self.cursor('124'))
        self.tg._fetch=original
        self.assertEqual(self.scan()['newCount'],1)
        self.assertEqual(self.cursor('124')['lastMessageId'],8)
        self.assertEqual(self.scan()['newCount'],0)
    def test_history_boundary_keeps_the_first_album_caption(self):
        self.login()
        caption='Python MCP release with documented API and reproducible examples. '*5
        first=message(1,caption,77,True);first.date=datetime.now(timezone.utc)-timedelta(days=1,hours=1)
        second=message(2,'',77,True);second.date=datetime.now(timezone.utc)-timedelta(days=1)+timedelta(hours=1)
        self.messages.extend([first,second])
        self.assertEqual(self.scan(1)['newCount'],1)
        item=self.real()[0]
        self.assertEqual(item['telegram']['messageIds'],[1,2])
        self.assertIn(caption.strip(),item['content']['normalized'])
        self.assertEqual(item['prefilter']['decision'],'candidate')

class HistoryTests(unittest.TestCase):
    setUp=pipeline.PipelineTests.setUp
    tearDown=pipeline.PipelineTests.tearDown
    add=pipeline.PipelineTests.add
    act=pipeline.PipelineTests.act
    def test_completion_order_pages_current_route_and_deleted_last_page(self):
        for i in range(12):
            key=f'post-{i:02}';self.add(key)
            with self.data.database.connection(write=True) as c:
                c.execute("INSERT INTO pipeline_jobs(id,discovery_id,priority,fingerprint,provider,model,prompt_version,schema_version,status,created_at,completed_at) VALUES(?,?,0,?,'ollama','fixture:4b',4,4,'completed','2026-11-01','2026-11-02')",(f'job-{i:02}',key,key))
        first=self.p.state()['history'];self.assertEqual(first['total'],12)
        self.assertEqual([j['id'] for j in first['items']],[f'job-{i:02}' for i in range(10)])
        self.act({'type':'patch','id':'post-10','patch':{'digestDecision':'later'}})
        second=self.p.state(10)['history'];self.assertEqual(second['items'][0]['route'],'watch')
        self.act({'type':'patch','id':'post-10','patch':{'reviewStatus':'archived'}})
        self.assertEqual(self.p.state(10)['history']['items'][0]['route'],'archive')
        ids=['post-10','post-11'];preview=manage(self.data,{'scope':'selected','operation':'preview','ids':ids})
        manage(self.data,{'scope':'selected','operation':'delete','ids':ids,'confirm':True,'token':preview['token']})
        last=self.p.state(10)['history'];self.assertEqual(last['pages'],1);self.assertEqual(last['offset'],0);self.assertEqual(last['total'],10)
        self.assertFalse(any(j['discovery_id'] in ids for j in last['items']))
        with self.data.database.connection(write=True) as c:
            for n in range(105):
                c.execute("INSERT INTO pipeline_jobs(id,discovery_id,priority,fingerprint,provider,model,prompt_version,schema_version,status,created_at) VALUES(?,'post-00',0,?,'ollama','fixture:4b',4,4,'queued','2026-11-03')",(f'waiting-{n}',f'waiting-{n}'))
        state=self.p.state();self.assertTrue(all(j['status']=='queued' for j in state['jobs']))
        self.assertEqual(len(state['recentResults']),10)
        self.assertEqual(state['recentResults'][0]['id'],'job-09')
        self.assertEqual(self.model.sends(),0)
    def test_shared_article_groups_paraphrases_but_versions_advisories_dates_stay_distinct(self):
        a={'summary':'Revolut adopts GLM models for an internal coding workflow. '*6+' https://example.org/news/revolut-glm-integration?utm_source=a','publishedAt':'2026-11-01T12:00:00+00:00'}
        b={'summary':'Интеграция GLM в Revolut для разработчиков, отдельное описание события. '*6+' https://example.org/news/revolut-glm-integration?utm_source=b','publishedAt':'2026-11-02T12:00:00+00:00'}
        self.assertTrue(same_event(a,b))
        self.assertFalse(same_event(a,{**b,'summary':b['summary'].replace('/news/','/NEWS/')}))
        self.assertFalse(same_event({**a,'summary':a['summary']+' v2.1'},{**b,'summary':b['summary']+' v2.2'}))
        self.assertFalse(same_event({**a,'summary':a['summary']+' CVE-2026-1000'},{**b,'summary':b['summary']+' CVE-2026-2000'}))
        self.assertFalse(same_event(a,{**b,'publishedAt':'2026-11-20T12:00:00+00:00'}))
        self.assertFalse(same_event(a,{**b,'summary':'An unrelated event about Revolut using different systems. '*6}))
