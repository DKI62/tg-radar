"""Isolated checks for persistent history visibility and digest titles."""
import os
import uuid
import unittest
from unittest.mock import patch
from datetime import datetime
from tg_radar.database import Database, DataError
from tg_radar.service import DataService, digest_title
import test_pipeline as fixture


class FunctionalFixTests(unittest.TestCase):
    setUp = fixture.PipelineTests.setUp
    tearDown = fixture.PipelineTests.tearDown
    add = fixture.PipelineTests.add
    act = fixture.PipelineTests.act

    def test_local_title_boundaries(self):
        for hour, expected in ((0,'Ночной обзор'),(5,'Ночной обзор'),(6,'Утренний обзор'),(11,'Утренний обзор'),(12,'Дневной обзор'),(17,'Дневной обзор'),(18,'Вечерний обзор'),(23,'Вечерний обзор')):
            local = datetime(2026,11,6,hour).astimezone().isoformat()
            self.assertEqual(digest_title(local), expected)

    def test_migration_persists_existing_digest_titles(self):
        directory=self.path/'v10'
        with patch('tg_radar.database.SCHEMA_VERSION',10):
            legacy=DataService(Database(directory),demo=True)
        with legacy.database.connection(write=True) as c:
            c.execute("""INSERT INTO pipeline_jobs(id,discovery_id,priority,fingerprint,provider,model,
                prompt_version,schema_version,status,created_at)
                VALUES('legacy-job','demo-001',1,'old','ollama','fixture:4b',4,4,'queued','2020-01-01')""")
        reopened = DataService(Database(directory),demo=True)
        original = reopened.snapshot()['digestHistory'][0]['title']
        self.assertTrue(original)
        with reopened.database.connection(write=True) as c:
            self.assertEqual(tuple(c.execute("SELECT origin,force,reused FROM pipeline_jobs WHERE id='legacy-job'").fetchone()),('queue',0,0))
            c.execute("UPDATE digest_batches SET created_at='2020-01-01T00:00:00+00:00'")
        again = DataService(Database(directory),demo=True)
        self.assertEqual(again.snapshot()['digestHistory'][0]['title'],original)

    def test_hide_one_completed_history_keeps_user_data_and_active_job(self):
        self.add('saved');self.act({'type':'patch','id':'saved','patch':{'favorite':True,'collections':['python_dev']}})
        self.act({'type':'note','id':'saved','notes':'Keep this note'})
        with self.data.database.connection(write=True) as c:
            for job,status,completed in (('finished','completed','2026-11-02'),('active','queued',None),('running','analyzing',None)):
                c.execute("INSERT INTO pipeline_jobs(id,discovery_id,priority,fingerprint,provider,model,prompt_version,schema_version,status,created_at,completed_at) VALUES(?,'saved',0,?,'ollama','fixture:4b',4,4,?,'2026-11-01',?)",(job,job,status,completed))
            c.execute("INSERT INTO ai_results VALUES('saved','ollama','fixture:4b',4,4,'saved-fp','fixture:4b','{}','2026-11-01','2026-11-01',1,'{}',0)")
            self.p._set(c,'owner',{'id':self.p.owner,'pid':os.getpid()})
        with self.assertRaises(DataError):
            self.p.command({'requestId':uuid.uuid4().hex,'action':'hide_history','jobId':'active'})
        self.p.command({'requestId':uuid.uuid4().hex,'action':'hide_history','jobId':'finished'})
        state=self.p.state();self.assertEqual(state['history']['total'],0);self.assertTrue(state['running'])
        with self.data.database.connection() as c:
            item=self.data._items(c,['saved'])[0]
            self.assertTrue(item['favorite']);self.assertEqual(item['notes'],'Keep this note')
            self.assertIn('python_dev',item['collections'])
            self.assertEqual(c.execute("SELECT status FROM pipeline_jobs WHERE id='active'").fetchone()[0],'queued')
            self.assertEqual(c.execute("SELECT status FROM pipeline_jobs WHERE id='running'").fetchone()[0],'analyzing')
            self.assertEqual(c.execute("SELECT status FROM pipeline_jobs WHERE id='finished'").fetchone()[0],'completed')
            self.assertEqual(c.execute("SELECT result FROM ai_results WHERE discovery_id='saved'").fetchone()[0],'{}')
        reopened=DataService(Database(self.path),demo=True)
        with reopened.database.connection() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM pipeline_history_hidden WHERE job_id='finished'").fetchone()[0],1)
            self.assertIsNone(c.execute('PRAGMA foreign_key_check').fetchone())
        with self.data.database.connection(write=True) as c:
            self.p._set(c,'owner',None)


if __name__ == '__main__':
    unittest.main()
