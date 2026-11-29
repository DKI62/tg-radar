from datetime import datetime,timezone
import json
import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
import uuid
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from tg_radar.database import Database,DataError
from tg_radar.service import DataService
from tg_radar.telegram import TelegramService
from tg_radar.telegram_content import message_record,post_entry
from tg_radar.sources.collection import SourceCollector
from tg_radar.secure_store import SecretStore
from tg_radar.ai.service import AIService
from tg_radar.ai.providers import Providers
from tg_radar.pipeline import Pipeline
from tg_radar.publication_actions import manage
from telegram_fixture import FakeClient,MemoryVault,message


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(dir=ROOT/'.tools')
        self.data=DataService(Database(Path(self.temp.name)), demo=True)
        self.vault=MemoryVault();self.messages=[]
        self.tg=TelegramService(self.data,self.vault,lambda secret:FakeClient(secret,self.messages))
        self.collector=SourceCollector(self.data,telegram=self.tg)
        with self.data.database.connection(write=True) as c:c.execute('UPDATE sources SET enabled=0')
    def tearDown(self):
        self.collector.shutdown();self.tg.shutdown();self.temp.cleanup()
    def login(self,allow=False):
        s=self.tg.action({'action':'send_code','apiId':123,'apiHash':'a'*32,'phone':'+70000000000'})
        self.assertEqual(s['phase'],'code')
        s=self.tg.action({'action':'sign_in','code':'12345'});self.assertEqual(s['phase'],'password')
        s=self.tg.action({'action':'password','password':'offline-placeholder'});self.assertEqual(s['phase'],'connected')
        self.tg.action({'action':'channels'})
        self.tg.action({'action':'select','channelId':123,'enabled':True,'aiAllowed':allow,'backfillDays':3})
    def scan(self):
        run=uuid.uuid4().hex;self.collector.start({'runId':run,'sourceIds':['telegram-123']});self.collector._thread.join(15)
        self.assertFalse(self.collector._thread.is_alive())
        return self.collector.progress({'runId':run,'revision':-1})
    def act(self,action):
        return self.data.execute({'contractVersion':1,'requestId':uuid.uuid4().hex,'revision':self.data.snapshot()['revision'],'action':action})
    def real(self):return [x for x in self.data.snapshot()['items'] if x['isDemo'] is False]

    def test_auth_two_factor_channel_selection_and_secret_boundary(self):
        self.login();state=self.tg.state()
        self.assertEqual(len(state['channels']),1);self.assertTrue(state['channels'][0]['selected'])
        self.assertNotIn('apiHash',json.dumps(state));self.assertNotIn('accessHash',json.dumps(state))
        self.assertNotIn('offline-session-placeholder',json.dumps(self.data.snapshot()))
        self.assertNotIn('phone',self.vault.value)
        self.tg.action({'action':'disconnect'});self.assertEqual(self.vault.value,{})

    def test_full_long_text_caption_album_link_and_restart_without_duplicates(self):
        self.login()
        long='Заголовок\n\n'+('Полный технический текст <literal>\n'*900)+'КОНЕЦ ПОСТА'
        self.messages.extend([message(1,long),message(2,'Подпись к изображению',photo=True),message(3,'Первая подпись',77,True),message(4,'Вторая подпись',77,True),message(5,'https://example.org/external')])
        first=self.scan();self.assertEqual(first['progress']['newCount'],4)
        items=self.real();self.assertEqual(len(items),4)
        self.assertEqual(next(x for x in items if x['telegram']['messageId']==1)['content']['normalized'],long)
        album=next(x for x in items if x['telegram']['groupedId'])
        self.assertEqual(album['content']['normalized'],'Первая подпись\n\nВторая подпись')
        self.assertEqual(album['telegram']['messageIds'],[3,4])
        link=next(x for x in items if x['telegram']['linkOnly']);self.assertEqual(link['summary'],'');self.assertFalse(link['telegram']['aiAllowed'])
        self.assertEqual(self.scan()['progress']['newCount'],0)
        self.messages.append(message(6,'Поздняя подпись альбома',77,True))
        self.messages[2].message='Исправленная подпись';self.messages[2].edit_date=datetime.now(timezone.utc)
        self.scan();album=next(x for x in self.real() if x['telegram']['groupedId'])
        self.assertEqual(album['telegram']['messageIds'],[3,4,6]);self.assertIn('Исправленная подпись',album['content']['normalized']);self.assertIn('Вторая подпись',album['content']['normalized'])
        self.assertEqual(len(self.real()),4)
        restarted=DataService(Database(Path(self.temp.name)), demo=True)
        with restarted.database.connection() as c:
            cursor=json.loads(c.execute("SELECT cursor FROM source_checkpoints WHERE source_id='telegram-123'").fetchone()[0]);self.assertEqual(cursor['lastMessageId'],6)
            self.assertEqual(c.execute("SELECT count(*) FROM known_identities WHERE identity_key LIKE 'telegram:123:%'").fetchone()[0],7)

    def test_backlog_paging_never_advances_past_unsaved_messages(self):
        self.login();self.messages.extend(message(i,f'Tехнический пост {i}') for i in range(1,181))
        self.assertEqual(self.scan()['progress']['newCount'],180)
        self.assertEqual(self.scan()['progress']['newCount'],0)
        self.assertEqual(len(self.real()),180)

    def test_confirmed_reset_reimports_history_once_without_disconnect(self):
        self.login(allow=True)
        self.messages.append(message(1,'Python MCP: обновление API для локальных инструментов. '*4))
        self.assertEqual(self.scan()['progress']['newCount'],1)
        self.assertEqual(self.scan()['progress']['newCount'],0)
        saved_session = self.vault.read()
        preview = manage(self.data, {'scope':'all','operation':'preview'})
        manage(self.data, {'scope':'all','operation':'reset','token':preview['token'],'confirm':True,'days':3})
        self.assertFalse(self.real())
        self.assertEqual(self.tg.state()['phase'],'connected')
        self.assertTrue(self.tg.state()['channels'][0]['selected'])
        self.assertEqual(self.vault.read(),saved_session)
        self.assertEqual(self.scan()['progress']['newCount'],1)
        self.assertEqual(self.scan()['progress']['newCount'],0)

    def test_transaction_failure_keeps_cursor_and_next_scan_recovers(self):
        self.login();self.messages.append(message(1,'Содержательный пост'))
        with patch.object(self.data,'_write_item',side_effect=DataError('TEST_WRITE','synthetic failure')):
            self.assertEqual(self.scan()['progress']['status'],'error')
        with self.data.database.connection() as c:self.assertIsNone(c.execute("SELECT cursor FROM source_checkpoints WHERE source_id='telegram-123'").fetchone())
        self.assertEqual(len(self.real()),0);self.assertEqual(self.scan()['progress']['newCount'],1)

    def test_reader_only_queue_digest_decisions_finish_and_restart(self):
        self.login();self.messages.append(message(1,'Python MCP update: '+('полный исходный текст '*30)));self.scan()
        item=self.real()[0]
        ai=AIService(self.data,Providers(key=lambda:''));p=Pipeline(self.data,ai,self.collector)
        try:
            with patch.object(ai.providers,'analyze',side_effect=AssertionError('AI must not receive reader-only text')):
                p.command({'requestId':uuid.uuid4().hex,'action':'enqueue'});p.thread.join(15)
                self.assertEqual(p.state()['routes']['review'],0)
                self.assertEqual(p.state()['total'],0)
            with self.data.database.connection() as c:self.assertEqual(len(self.data._daily_items(c)),1)
            self.act({'type':'patch','id':item['id'],'patch':{'digestSelected':False}})
            with self.data.database.connection() as c:self.assertEqual(self.data._daily_items(c),[])
            self.act({'type':'patch','id':item['id'],'patch':{'digestDecision':None}})
            self.act({'type':'note','id':item['id'],'notes':'Моя заметка'})
            self.act({'type':'patch','id':item['id'],'patch':{'digestSelected':True}})
            self.act({'type':'finish','cleanup':True})
            reopened=DataService(Database(Path(self.temp.name)), demo=True)
            with reopened.database.connection() as c:
                self.assertEqual(reopened._daily_items(c),[]);saved=reopened._items(c,[item['id']])[0];self.assertEqual(saved['notes'],'Моя заметка');self.assertTrue(saved['processed'])
        finally:p.shutdown();ai.shutdown()

    def test_forward_and_protected_posts_are_reader_only_even_for_allowed_source(self):
        self.login(True);a=message(1,'Полный текст пересланного сообщения',forward=True);b=message(2,'Защищённая подпись',photo=True);b.noforwards=True
        self.messages.extend([a,b]);self.scan();self.assertTrue(all(not x['telegram']['aiAllowed'] for x in self.real()))

    def test_windows_vault_encrypts_and_roundtrips_without_plaintext(self):
        vault=SecretStore(Path(self.temp.name));vault.write({'session':'not-a-real-session','apiHash':'not-real'})
        self.assertNotIn(b'not-a-real-session',vault.path.read_bytes());self.assertEqual(vault.read()['session'],'not-a-real-session');vault.clear()

    def test_invalid_auth_never_connects(self):
        with self.assertRaises(DataError):self.tg.action({'action':'send_code','apiId':1,'apiHash':'bad','phone':'+70000000000'})
        self.assertIsNone(self.tg.client)

    def test_existing_ai_provider_and_model_survive_startup_without_legacy_marker(self):
        with self.data.database.connection(write=True) as c:
            c.execute('INSERT INTO ai_settings VALUES(1,?)', (json.dumps({
                'mode': 'openrouter', 'ollamaModel': 'fixture:4b',
                'openrouterModel': 'fixture/legacy-remote:free',
            }),))
        ai=AIService(self.data)
        settings=ai.state()['settings']
        self.assertEqual((settings['mode'],settings['manualProvider']),('manual','openrouter'))
        self.assertEqual(settings['openrouterModel'],'fixture/legacy-remote:free')
        self.assertEqual(ai.state()['settings']['ollamaModel'], 'fixture:4b')
        ai.configure({'ollamaModel':'manual:local'})
        reopened=AIService(self.data)
        self.assertEqual(reopened.state()['settings']['ollamaModel'],'manual:local')

    def test_cancelled_fetch_does_not_commit_or_advance_checkpoint(self):
        self.login()
        async def slow(*args,**kwargs):
            await asyncio.sleep(120)
            if False: yield None
        self.tg.client.iter_messages=slow
        run=uuid.uuid4().hex;self.collector.start({'runId':run,'sourceIds':['telegram-123']})
        self.collector.cancel(run);self.collector._thread.join(10)
        self.assertFalse(self.collector._thread.is_alive())
        self.assertEqual(self.collector.progress({'runId':run,'revision':-1})['progress']['status'],'cancelled')
        with self.data.database.connection() as c:self.assertIsNone(c.execute("SELECT cursor FROM source_checkpoints WHERE source_id='telegram-123'").fetchone())

    def test_flood_wait_is_durable_and_no_messages_are_lost(self):
        self.login()
        class FloodWaitError(Exception): seconds=61
        async def blocked(*args,**kwargs):
            raise FloodWaitError()
            if False: yield None
        self.tg.client.iter_messages=blocked
        self.assertEqual(self.scan()['progress']['status'],'error')
        with self.data.database.connection() as c:
            row=c.execute("SELECT next_allowed_at,error FROM sources WHERE id='telegram-123'").fetchone();self.assertTrue(row[0]);self.assertIn('61',row[1])
            self.assertIsNone(c.execute("SELECT cursor FROM source_checkpoints WHERE source_id='telegram-123'").fetchone())

    def test_switch_to_primary_model_keeps_pending_job_identity(self):
        self.login(True);self.messages.append(message(1,'Достаточный исходный текст '*20));self.scan()
        ai=AIService(self.data);ai.configure({'ollamaModel':'gemma4:e4b-it-q4_K_M'})
        p=Pipeline(self.data,ai,self.collector)
        try:
            with self.data.database.connection(write=True) as c:p._enqueue(c,None)
            before=p.state()['jobs']
            self.assertEqual(len(before),1)
            self.assertIsNone(before[0]['actual_model'])
            self.assertEqual(ai.state()['settings']['ollamaModel'],'gemma4:e4b-it-q4_K_M')
            p.command({'requestId':uuid.uuid4().hex,'action':'use_primary_model'})
            after=p.state()['jobs']
            self.assertEqual(len(after),1)
            self.assertEqual((after[0]['id'],after[0]['status']),(before[0]['id'],'queued'))
            self.assertIsNone(after[0]['actual_model'])
            self.assertEqual(ai.state()['settings']['ollamaModel'],'qwen3.5:2b-q4_K_M')
        finally:p.shutdown();ai.shutdown()


if __name__=='__main__':unittest.main()
