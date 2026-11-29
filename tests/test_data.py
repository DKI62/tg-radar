from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sqlite3
import sys
import unittest
import uuid
import subprocess
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from tg_radar.database import Database, DataError, MIGRATIONS, SCHEMA_VERSION
from tg_radar.service import DataService, SEED
from tg_radar.bridge import DemoBridge


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(dir=ROOT / '.tools')
        self.directory = Path(self.temp.name)
        self.database = Database(self.directory, timeout=0.05)
        self.service = DataService(self.database, demo=True)

    def tearDown(self):
        self.temp.cleanup()

    def act(self, action, request_id=None):
        return self.service.execute({'contractVersion':1,'requestId':request_id or str(uuid.uuid4()),
                                     'revision':self.service.snapshot()['revision'],'action':action})

    def item(self, item_id='demo-001'):
        return next(x for x in self.service.snapshot()['items'] if x['id'] == item_id)

    def test_fresh_schema_and_reopen_do_not_duplicate_seed(self):
        for _ in range(4):
            self.service = DataService(Database(self.directory), demo=True)
            self.assertEqual(len(self.service.snapshot()['items']), 12)
        with self.database.connection() as conn:
            self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(conn.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')

    def test_note_status_memberships_favorite_and_preferences_survive_restart(self):
        self.act({'type':'note','id':'demo-001','notes':'Долговременная заметка'})
        self.act({'type':'patch','id':'demo-001','patch':{'reviewStatus':'deferred','favorite':True,'collections':['python_dev','mcp_skills']}})
        self.act({'type':'prefs','patch':{'fontSize':21,'density':'compact','readingWidth':'wide','provider':'ollama'}})
        self.service = DataService(Database(self.directory), demo=True)
        self.assertEqual(self.item()['notes'], 'Долговременная заметка')
        self.assertEqual(self.item()['reviewStatus'], 'deferred')
        self.assertTrue(self.item()['favorite'])
        self.assertEqual(set(self.item()['collections']), {'python_dev','mcp_skills'})
        self.assertEqual(self.service.snapshot()['preferences']['fontSize'], 21)
        self.assertEqual(self.service.snapshot()['preferences']['provider'], 'ollama')

    def test_notes_update_and_clear_without_changing_review(self):
        for body in ['abc', 'new', '']:
            self.act({'type':'note','id':'demo-001','notes':body})
            self.assertEqual(self.item()['notes'], body)
        self.assertEqual(self.item()['reviewStatus'], 'new')

    def test_collection_assignment_is_idempotent_and_independent(self):
        for _ in range(2):
            self.act({'type':'patch','id':'demo-001','patch':{'collections':['general_ai']}})
        self.assertEqual(self.item()['collections'], ['general_ai'])
        self.assertEqual(self.item()['reviewStatus'], 'new')

    def test_collection_crud_removes_only_memberships_and_handles_old_undo(self):
        delta = self.act({'type':'collection_save','name':' API notes '})
        key = next(row['id'] for row in delta['collections'] if row['name'] == 'API notes')
        for member in ('demo-001', 'demo-002'):
            self.act({'type':'collection_member','id':member,'collection':key,'included':True})
        self.act({'type':'collection_save','collection':key,'name':'SDK notes'})
        renamed = next(row for row in self.service.page(0, 1, key)['collections'] if row['id'] == key)
        self.assertEqual((renamed['name'], renamed['demoCount']), ('SDK notes', 2))
        page1 = self.service.page(0, 1, key)
        page2 = self.service.page(page1['nextOffset'], 1, key)
        self.assertEqual({page1['items'][0]['id'], page2['items'][0]['id']}, {'demo-001', 'demo-002'})
        self.act({'type':'note','id':'demo-001','notes':'Persistent note'})
        self.act({'type':'patch','id':'demo-001','patch':{'collections':['general_ai'],'favorite':True}})
        self.act({'type':'collection_delete','collection':key})
        self.act({'type':'undo'})
        self.service = DataService(Database(self.directory), demo=True)
        self.assertFalse(self.service.page(0, 10, key)['items'])
        self.assertFalse(self.item()['favorite'])
        self.assertEqual(self.item()['notes'], 'Persistent note')
        self.assertNotIn(key, self.item()['collections'])
        self.assertEqual(len(self.service.snapshot()['items']), 12)
        with self.database.connection() as conn:
            self.assertFalse(conn.execute('PRAGMA foreign_key_check').fetchall())

    def test_undo_preserves_later_notes(self):
        self.act({'type':'patch','id':'demo-001','patch':{'favorite':True}})
        self.act({'type':'note','id':'demo-001','notes':'later'})
        self.act({'type':'undo'})
        self.assertFalse(self.item()['favorite'])
        self.assertEqual(self.item()['notes'], 'later')

    def test_digest_export_is_not_completion(self):
        self.act({'type':'digest_event','kind':'prepared'})
        self.act({'type':'digest_event','kind':'copied'})
        self.service=DataService(Database(self.directory), demo=True)
        self.assertEqual(self.service.snapshot()['digestHistory'][0]['status'], 'exported')
        self.assertEqual(self.service.snapshot()['processedIds'], [])
        self.assertTrue(self.item()['digestSelected'])
        self.act({'type':'digest_event','kind':'download_requested'})
        self.assertEqual(self.service.snapshot()['batch'], 1)

    def test_completion_cleanup_protects_notes_favorites_and_collections(self):
        for item_id, patch_value in [('demo-002',{'favorite':True}),('demo-006',{})]:
            self.act({'type':'patch','id':item_id,'patch':{'digestSelected':True,**patch_value}})
        self.act({'type':'note','id':'demo-006','notes':'protected'})
        self.act({'type':'patch','id':'demo-012','patch':{'digestSelected':True}})
        self.act({'type':'finish','cleanup':True})
        self.service=DataService(Database(self.directory), demo=True)
        self.assertEqual(self.item('demo-012')['reviewStatus'], 'archived')
        for item_id in ['demo-001','demo-002','demo-004','demo-006']:
            self.assertNotEqual(self.item(item_id)['reviewStatus'], 'archived')
        self.assertIn('demo-012', self.service.snapshot()['processedIds'])
        self.assertEqual(self.service.snapshot()['digestHistory'][1]['status'], 'cleaned')
        with self.database.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM digest_members WHERE batch_id=1').fetchone()[0], 5)

    def test_completed_items_cannot_enter_new_digest(self):
        self.act({'type':'finish','cleanup':False})
        with self.assertRaisesRegex(DataError, 'завершённую'):
            self.act({'type':'patch','id':'demo-001','patch':{'digestSelected':True}})

    def test_repeat_scan_is_idempotent_and_does_not_overwrite_user_state(self):
        self.act({'type':'note','id':'demo-001','notes':'retain'})
        self.act({'type':'finish','cleanup':True})
        for run in ['scan-a','scan-b']:
            for phase in range(6):
                self.act({'type':'scan_step','runId':run,'phase':phase})
        snapshot=self.service.snapshot()
        self.assertEqual(len(snapshot['items']),12)
        self.assertEqual(self.item()['notes'],'retain')
        self.assertFalse(self.item()['digestSelected'])
        self.assertTrue(all(x['duplicate_count']==12 and x['new_count']==0 for x in snapshot['scanHistory']))

    def test_discovery_reimport_after_missing_temporary_row_is_blocked_by_identity(self):
        # The internal importer preserves identities; it never merges publications by title.
        self.act({'type':'note','id':'demo-001','notes':'retain'})
        with self.database.connection(write=True) as conn:
            added,duplicate=self.service._import(conn,SEED['items'])
        self.assertEqual((added,duplicate),(0,12))
        self.assertEqual(self.item()['notes'],'retain')

    def test_same_title_different_source_is_distinct_publication(self):
        item={**SEED['items'][0],'id':'demo-independent','sourceId':'independent-demo'}
        with self.database.connection(write=True) as conn:
            self.assertEqual(self.service._import(conn,[item]),(1,0))
        self.assertEqual(len(self.service.snapshot()['items']),13)

    def test_request_retry_is_idempotent(self):
        request={'contractVersion':1,'requestId':'retry-one','revision':0,'action':{'type':'finish','cleanup':False}}
        first=self.service.execute(request)
        self.assertEqual(self.service.execute(request),first)
        self.assertEqual(self.service.snapshot()['batch'],2)

    def test_stale_revision_does_not_overwrite(self):
        self.act({'type':'note','id':'demo-001','notes':'first'})
        with self.assertRaises(DataError) as conflict:
            self.service.execute({'contractVersion':1,'requestId':'stale','revision':0,'action':{'type':'note','id':'demo-001','notes':'lost'}})
        self.assertEqual(conflict.exception.code,'REVISION_CONFLICT')
        self.assertEqual(self.item()['notes'],'first')

    def test_transaction_rollback(self):
        original=self.service.snapshot()
        original_write=self.service._write_item
        count=0
        def failing(conn,item):
            nonlocal count
            original_write(conn,item)
            count+=1
            if count==2: raise sqlite3.OperationalError('simulated disk failure')
        with patch.object(self.service,'_write_item',side_effect=failing),self.assertRaises(DataError):
            self.act({'type':'finish','cleanup':True})
        self.assertEqual(self.service.snapshot(),original)

    def test_foreign_keys_reject_orphan(self):
        with self.assertRaises(DataError),self.database.connection(write=True) as conn:
            conn.execute("INSERT INTO discovery_collections VALUES('missing','windows_automation')")

    def test_invalid_inputs_and_no_sql_path_or_secret_surface(self):
        bridge=DemoBridge(self.directory)
        for action in [
            {'type':'sql','query':'DROP TABLE discoveries'},
            {'type':'patch','id':'demo-001','patch':{'id':'evil'}},
            {'type':'patch','id':'demo-001','patch':{'favorite':'true'}},
            {'type':'prefs','patch':{'api_key':'never-store'}},
            {'type':'prefs','patch':{'fontSize':999}},
            {'type':'note','id':'missing','notes':'x'},
            {'type':'source','sourceType':'RSS','interval':'invalid'},
        ]:
            response=bridge.apply_data_action({'contractVersion':1,'requestId':str(uuid.uuid4()),'revision':0,'action':action})
            self.assertFalse(response['ok'])
            self.assertNotIn(str(self.directory),json.dumps(response))

    def test_database_busy_is_explicit_and_atomic(self):
        with closing(sqlite3.connect(self.database.path)) as lock:
            lock.execute('BEGIN IMMEDIATE')
            with self.assertRaises(DataError) as caught:
                self.act({'type':'note','id':'demo-001','notes':'not committed'})
            self.assertEqual(caught.exception.code,'DATABASE_BUSY')
            lock.rollback()
        self.assertEqual(self.item()['notes'],'')

    def test_unavailable_directory(self):
        file=self.directory/'not-directory'
        file.write_text('keep',encoding='utf-8')
        with self.assertRaises(DataError):
            DataService(Database(file), demo=True)
        self.assertEqual(file.read_text(),'keep')

    def test_newer_schema_is_not_downgraded(self):
        with self.database.connection(write=True) as conn:
            conn.execute('PRAGMA user_version=99')
        with self.assertRaises(DataError) as caught:
            DataService(Database(self.directory), demo=True)
        self.assertEqual(caught.exception.code,'NEWER_SCHEMA')

    def test_source_plan_survives_reopen(self):
        self.act({'type':'source','sourceType':'RSS','enabled':False,'interval':'manual'})
        self.service=DataService(Database(self.directory), demo=True)
        rows=[r for r in self.service.snapshot()['sources'] if r['type']=='RSS' and r['kind']=='demo']
        self.assertTrue(all(r['enabled']==0 and r['interval']=='manual' for r in rows))

    def test_cancel_scan_keeps_committed_steps(self):
        self.act({'type':'scan_step','runId':'cancel-run','phase':0})
        self.act({'type':'scan_cancel','runId':'cancel-run'})
        self.service=DataService(Database(self.directory), demo=True)
        scan=self.service.snapshot()['scanHistory'][0]
        self.assertEqual((scan['status'],scan['processed']),('cancelled',2))

    def test_committed_note_survives_abrupt_process_exit(self):
        script='''import sys,os
from pathlib import Path
sys.path.insert(0,'backend')
from tg_radar.database import Database
from tg_radar.service import DataService
s=DataService(Database(Path(sys.argv[1])))
s.execute({'contractVersion':1,'requestId':'crash-commit','revision':0,'action':{'type':'note','id':'demo-001','notes':'committed before crash'}})
os._exit(7)
'''
        result=subprocess.run([sys.executable,'-c',script,str(self.directory)],cwd=ROOT,check=False)
        self.assertEqual(result.returncode,7)
        self.service=DataService(Database(self.directory), demo=True)
        self.assertEqual(self.item()['notes'],'committed before crash')

    def test_calls_on_distinct_threads_use_distinct_connections(self):
        self.service=DataService(Database(self.directory), demo=True)
        request={'contractVersion':1,'requestId':'parallel-retry','revision':0,'action':{'type':'note','id':'demo-001','notes':'thread safe'}}
        with ThreadPoolExecutor(max_workers=2) as workers:
            results=list(workers.map(self.service.execute,[request,request]))
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.item()['notes'],'thread safe')

    def test_sql_like_note_is_data(self):
        value="'); DROP TABLE discoveries; --"
        self.act({'type':'note','id':'demo-001','notes':value})
        self.assertEqual(self.item()['notes'],value)
        self.assertEqual(len(self.service.snapshot()['items']),12)

    def test_bridge_shutdown_interrupts_only_owned_scan(self):
        bridge=DemoBridge(self.directory)
        request={'contractVersion':1,'requestId':'native-run','revision':0,'action':{'type':'scan_start','runId':'owned-run'}}
        self.assertTrue(bridge.apply_data_action(request)['ok'])
        bridge._shutdown()
        self.assertEqual(self.service.snapshot()['scanHistory'][0]['status'],'interrupted')


class MigrationTests(unittest.TestCase):
    def test_upgrade_backup_preserves_old_database_and_failed_migration_rolls_back(self):
        with TemporaryDirectory(dir=ROOT/'.tools') as folder:
            directory=Path(folder)
            db=Database(directory)
            with closing(sqlite3.connect(db.path)) as conn:
                for statement in MIGRATIONS[1]: conn.execute(statement)
                conn.execute('PRAGMA user_version=1')
                conn.execute("INSERT INTO meta VALUES('sentinel','123')")
                conn.commit()
            with patch.dict(MIGRATIONS,{2:('CREATE TABLE should_rollback(id INTEGER)','INVALID SQL')}):
                with self.assertRaises(DataError):db.initialize()
            with closing(sqlite3.connect(db.path)) as conn:
                self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0],1)
                self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='should_rollback'").fetchone())
            db.initialize()
            backup=next(directory.glob('tg-radar.pre-v1-*.sqlite3'))
            with closing(sqlite3.connect(backup)) as conn:
                self.assertEqual(conn.execute("SELECT value FROM meta WHERE key='sentinel'").fetchone()[0],'123')
                self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0],1)


if __name__=='__main__': unittest.main()
