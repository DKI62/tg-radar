from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
import json
import socket
import sqlite3
import sys
import threading
import time
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from tg_radar.database import Database, DataError, MIGRATIONS, SCHEMA_VERSION
from tg_radar.service import DataService
from tg_radar.sources.network import Transport, Response, SourceError, Cancelled, safe_url, public_addresses, retry_time, MAX_BYTES
from tg_radar.sources.parsers import parse_feed, parse_releases, entry, plain, date
from tg_radar.sources.collection import SourceCollector, TERMINAL
from tg_radar.sources.configuration import configuration, relevance

STAMP=datetime.now(timezone.utc).isoformat()
RSS=b'''<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Fixture</title><item><guid>stable-1</guid><title>Python MCP release</title><link>https://example.org/post?utm_source=rss#part</link><description><![CDATA[<p>Useful <b>developer</b> news</p><script>secret()</script><img src="https://x.org/a" onerror="bad()">]]></description><pubDate>Mon, 02 Nov 2026 10:00:00 +0300</pubDate><author>Ada</author><category>Python</category></item></channel></rss>'''
ATOM=b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>tag:example.org,2026:1</id><title>Atom MCP</title><link href="/atom-post"/><updated>2026-11-02T09:00:00Z</updated><author><name>Ada</name></author><category term="MCP"/><summary type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">safe<script>evil()</script></div></summary></entry></feed>'''

def feed(count=1,dated=True,old=False):
    stamp=(datetime.now(timezone.utc)-timedelta(days=20)).isoformat() if old else STAMP
    return ('<rss version="2.0"><channel>'+''.join(f'<item><guid>id-{i}</guid><title>Python update {i}</title><description>developer content</description><link>https://example.org/{i}</link>'+ (f'<pubDate>{stamp}</pubDate>' if dated else '')+'</item>' for i in range(count))+'</channel></rss>').encode()

class ParsingTests(unittest.TestCase):
    def test_rss_normalizes_metadata_and_html(self):
        row=parse_feed(RSS,'https://example.org/feed')[0]
        self.assertEqual(row.identity,'external:stable-1');self.assertEqual(row.url,'https://example.org/post')
        self.assertEqual(row.published,'2026-11-02T07:00:00+00:00');self.assertEqual(row.tags,('Python',));self.assertEqual(row.author,'Ada')
        self.assertEqual(row.summary,'Useful developer news')

    def test_atom_namespaces_updated_relative_link_xhtml(self):
        row=parse_feed(ATOM,'https://example.org/feed')[0]
        self.assertEqual(row.identity,'external:tag:example.org,2026:1');self.assertEqual(row.url,'https://example.org/atom-post')
        self.assertEqual(row.updated,'2026-11-02T09:00:00+00:00');self.assertIsNone(row.published)
        self.assertEqual(row.summary,'safe');self.assertEqual(row.author,'Ada')

    def test_identity_fallback_url_then_content_not_title(self):
        a=entry(None,'Same','https://example.org/post?utm_medium=x','One')
        self.assertEqual(a.identity,'url:https://example.org/post')
        b=entry(None,'Same',None,'One');c=entry(None,'Same',None,'Two')
        self.assertTrue(b.identity.startswith('fingerprint:'));self.assertNotEqual(b.identity,c.identity)

    def test_missing_timestamp_guid_and_incomplete_record(self):
        rows=parse_feed(b'<rss><channel><item><title>X</title><link>https://example.org/x</link></item><item><description>no title</description></item></channel></rss>','https://example.org/feed')
        self.assertEqual(len(rows),1);self.assertIsNone(rows[0].published);self.assertTrue(rows[0].identity.startswith('url:'))

    def test_long_external_ids_preserve_distinction_with_bounded_index(self):
        first=entry('x'*1500+'a','Title',None,'content')
        second=entry('x'*1500+'b','Title',None,'content')
        self.assertNotEqual(first.identity,second.identity);self.assertLess(len(first.identity),100)

    def test_malformed_xml_is_explicit(self):
        with self.assertRaises(SourceError) as caught:parse_feed(b'<rss><channel>', 'https://example.org/')
        self.assertEqual(caught.exception.code,'invalid_xml')

    def test_entities_utf16_and_excessive_depth_blocked(self):
        for data in ['<!DOCTYPE rss [<!ENTITY e SYSTEM "file:///secret">]><rss/>'.encode('utf-16'),('<rss>'+'<x>'*33+'</x>'*33+'</rss>').encode()]:
            with self.assertRaises(SourceError):parse_feed(data,'https://example.org/')

    def test_document_size_entry_count_and_non_feed_blocked(self):
        for data in [b'x'*(MAX_BYTES+1),feed(501),b'<html/>']:
            with self.assertRaises(SourceError):parse_feed(data,'https://example.org/')

    def test_unexpected_encoding_cp1251_and_invalid(self):
        data='<?xml version="1.0" encoding="windows-1251"?><rss><channel><item><title>Новость</title></item></channel></rss>'.encode('cp1251')
        self.assertEqual(parse_feed(data,'https://example.org/')[0].title,'Новость')
        with self.assertRaises(SourceError):parse_feed(b'\xff<rss/>','https://example.org/')

    def test_release_metadata_drafts_and_prerelease(self):
        rows=parse_releases(json.dumps([{'id':7,'tag_name':'v2','name':'Version 2','body':'<b>Notes</b>','html_url':'https://github.com/org/repo/releases/tag/v2','published_at':STAMP,'author':{'login':'Ada'},'prerelease':True,'assets':[{'browser_download_url':'never'}]}, {'id':8,'tag_name':'v3','draft':True}]).encode(),'org/repo')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0].identity,'external:7');self.assertTrue(rows[0].metadata['prerelease']);self.assertNotIn('assets',rows[0].metadata)

    def test_invalid_release_json_and_malformed_author(self):
        for data in [b'no json',b'{}']:
            with self.assertRaises(SourceError):parse_releases(data,'org/repo')
        row=parse_releases(b'[{"id":1,"tag_name":"v1","author":"bad","published_at":123}]','org/repo')[0]
        self.assertIsNone(row.published);self.assertEqual(row.author,'')

    def test_excerpt_and_html_do_not_retain_executable_content(self):
        value=plain('<style>bad</style><iframe>bad</iframe><svg>bad</svg><p>'+('word '*500)+'</p>')
        self.assertNotIn('bad',value);self.assertLessEqual(len(value.split()),90);self.assertLessEqual(len(value),701)

    def test_date_unknown_and_timezone(self):
        self.assertIsNone(date('invalid'));self.assertIsNone(date(None));self.assertEqual(date('2026-11-02T10:00:00-03:00'),'2026-11-02T13:00:00+00:00')

    def test_local_relevance_never_deletes_and_negative_penalty(self):
        score=relevance('Python sponsored','MCP',{'positive':['Python','MCP'],'negative':['sponsored']})
        self.assertEqual(score['score'],-1);self.assertFalse(score['matched'])

class FakeReply:
    def __init__(self,status=200,body=b'<rss/>',headers=None):self.status=status;self.body=body;self.headers=headers or {};self.closed=False
    def getheaders(self):return list(self.headers.items())
    def read1(self,size):value,self.body=self.body[:size],self.body[size:];return value
    def close(self):self.closed=True

class NetworkTests(unittest.TestCase):
    def transport(self,replies):
        self.connections=[];self.requests=[]
        def connection(host,address,timeout):
            reply=replies.pop(0);conn=Mock();conn.sock=Mock()
            conn.getresponse.side_effect=reply if isinstance(reply,Exception) else None
            conn.getresponse.return_value=reply
            conn.request.side_effect=lambda *args,**kwargs:self.requests.append((host,address,args,kwargs))
            self.connections.append(conn);return conn
        return Transport(resolver=lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))],connection_factory=connection)

    def test_https_public_validation(self):
        for url in ['http://example.org','https://localhost/a','https://127.0.0.1','https://[::1]','https://10.1.2.3','https://169.254.169.254','https://user:pass@example.org','https://example.org:8443','https://example.org/?token=x','https://example.org\\@evil.org','https://x.local/']:
            with self.subTest(url=url),self.assertRaises(SourceError):safe_url(url)
        self.assertEqual(safe_url('https://EXAMPLE.org/a#b'),'https://example.org/a')

    def test_all_dns_answers_must_be_public(self):
        with self.assertRaises(SourceError):public_addresses('example.org',lambda *a,**k:[(2,1,6,'',('93.184.216.34',443)),(2,1,6,'',('127.0.0.1',443))])

    def test_redirect_revalidates_and_blocks_private_dns(self):
        reply=FakeReply(302,headers={'location':'https://localhost/hidden'})
        transport=self.transport([reply])
        with self.assertRaises(SourceError):transport.get('https://example.org/',{},threading.Event())
        self.assertEqual(len(self.connections),1);self.assertTrue(reply.closed);self.connections[0].close.assert_called_once()

    def test_redirect_limit(self):
        transport=self.transport([FakeReply(302,headers={'location':'/again'}) for _ in range(4)])
        with self.assertRaises(SourceError) as caught:transport.get('https://example.org/',{},threading.Event())
        self.assertEqual(caught.exception.code,'redirect_limit');self.assertEqual(len(self.connections),4)

    def test_size_cap_and_unsupported_compression(self):
        for reply in [FakeReply(headers={'content-length':str(MAX_BYTES+1)}),FakeReply(body=b'x'*(MAX_BYTES+1)),FakeReply(headers={'content-encoding':'gzip'})]:
            with self.subTest(headers=reply.headers),self.assertRaises(SourceError):self.transport([reply]).get('https://example.org/',{},threading.Event())

    def test_timeouts_retry_once_and_429_never_retries(self):
        with self.assertRaises(SourceError) as caught:self.transport([socket.timeout(),socket.timeout()]).get('https://example.org/',{},threading.Event())
        self.assertEqual(caught.exception.code,'timeout');self.assertEqual(len(self.connections),2)
        with self.assertRaises(SourceError) as caught:self.transport([FakeReply(429,headers={'retry-after':'120'})]).get('https://example.org/',{},threading.Event())
        self.assertEqual(caught.exception.status,429);self.assertIsNotNone(caught.exception.retry_at);self.assertEqual(len(self.connections),1)

    def test_server_error_retries_404_does_not(self):
        response=self.transport([FakeReply(500),FakeReply()]).get('https://example.org/',{},threading.Event())
        self.assertEqual(response.status,200);self.assertEqual(len(self.connections),2)
        with self.assertRaises(SourceError):self.transport([FakeReply(404)]).get('https://example.org/',{},threading.Event())
        self.assertEqual(len(self.connections),1)

    def test_cancel_before_connect_and_during_body(self):
        cancel=threading.Event();cancel.set()
        with self.assertRaises(Cancelled):self.transport([]).get('https://example.org/',{},cancel)
        self.assertFalse(self.connections)
        cancel.clear();reply=FakeReply();reply.read1=lambda n:(cancel.set() or b'data')
        with self.assertRaises(Cancelled):self.transport([reply]).get('https://example.org/',{},cancel)
        self.assertTrue(reply.closed)

    def test_validators_pinned_address_and_github_redirect_restriction(self):
        transport=self.transport([FakeReply(304)])
        response=transport.get('https://example.org/',{'If-None-Match':'"a"','Authorization':'forbidden'},threading.Event())
        headers=self.requests[0][3]['headers'];self.assertEqual(response.status,304);self.assertEqual(self.requests[0][1],'93.184.216.34');self.assertNotIn('Authorization',headers);self.assertEqual(headers['If-None-Match'],'"a"')
        with self.assertRaises(SourceError):self.transport([FakeReply(302,headers={'location':'https://example.org/a'})]).get('https://api.github.com/repos/org/repo/releases?per_page=5&page=1',{},threading.Event(),github_only=True)

    def test_retry_after_and_rate_reset(self):
        self.assertEqual(retry_time({'x-ratelimit-remaining':'0','x-ratelimit-reset':'1200'},1000),'1970-01-01T00:20:00+00:00')
        self.assertIsNone(retry_time({'retry-after':'bad'},1000))
        self.assertIsNotNone(retry_time({'retry-after':str(31*86400)},1000))

class FixtureTransport:
    def __init__(self,body=None):self.body=body or feed();self.calls=[];self.etag=False;self.error_urls=set()
    def get(self,url,conditional,cancel,github_only=False):
        if cancel.is_set():raise Cancelled()
        self.calls.append((url,conditional,github_only))
        if any(part in url for part in self.error_urls):raise SourceError('http_error','Fixture unavailable',404)
        if self.etag and conditional.get('If-None-Match')=='"fixture"':return Response(304,{'etag':'"fixture"'},b'',url)
        return Response(200,{'etag':'"fixture"','last-modified':'Mon, 02 Nov 2026 07:00:00 GMT'},self.body,url)

class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(dir=ROOT/'.tools');self.directory=Path(self.temp.name)
        self.service=DataService(Database(self.directory), demo=True);self.transport=FixtureTransport();self.collector=SourceCollector(self.service,self.transport)
        self.save('fixture','https://example.org/feed')
    def tearDown(self):self.collector.shutdown();self.temp.cleanup()
    def act(self,action):return self.service.execute({'contractVersion':1,'requestId':str(uuid.uuid4()),'revision':self.service.snapshot()['revision'],'action':action})
    def save(self,source_id,url,kind='rss'):
        return self.act({'type':'source_save','source':{'id':source_id,'name':source_id,'kind':kind,'url':url,'enabled':True}})
    def scan(self,ids=None,**kwargs):
        run=str(uuid.uuid4());self.collector.start({'runId':run,'sourceIds':ids or ['fixture'],**kwargs})
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            result=self.collector.progress({'runId':run,'revision':-1})
            if result['progress']['status'] in TERMINAL:return result
            time.sleep(.01)
        self.fail('fixture worker did not finish')
    def real(self):return [x for x in self.service.snapshot()['items'] if not x['isDemo']]
    def checkpoint(self):
        with self.service.database.connection() as conn:
            row=conn.execute("SELECT cursor FROM source_checkpoints WHERE source_id='fixture'").fetchone()
            return json.loads(row[0]) if row else None

    def test_repeat_duplicate_identity_checkpoint_and_reopen(self):
        self.transport.body=feed(2).replace(b'</channel>',b'<item><guid>id-0</guid><title>same identity changed title</title></item></channel>')
        first=self.scan()['progress'];self.assertEqual((first['newCount'],first['known']),(2,1))
        checkpoint=self.checkpoint();self.assertEqual(checkpoint['etag'],'"fixture"')
        self.service=DataService(Database(self.directory), demo=True);self.collector.service=self.service
        second=self.scan()['progress'];self.assertEqual(second['newCount'],0);self.assertEqual(second['known'],3);self.assertEqual(len(self.real()),2)
        self.assertEqual(self.transport.calls[-1][1]['If-None-Match'],'"fixture"')

    def test_conditional_304_no_new_and_checkpoint_preserved(self):
        self.scan();checkpoint=self.checkpoint();self.transport.etag=True
        result=self.scan()['progress'];self.assertEqual(result['newCount'],0);self.assertEqual(result['status'],'completed');self.assertEqual(result['results'][0]['status'],'not_modified');self.assertEqual(checkpoint,self.checkpoint())
        self.assertEqual(self.transport.calls[-1][1]['If-Modified-Since'],'Mon, 02 Nov 2026 07:00:00 GMT')

    def test_user_notes_review_collections_and_completed_digest_preserved(self):
        self.scan();item=self.real()[0];item_id=item['id']
        self.act({'type':'note','id':item_id,'notes':'retain note'})
        self.act({'type':'patch','id':item_id,'patch':{'collections':['mcp_skills'],'favorite':True,'category':'Research','reviewStatus':'reviewed','digestSelected':True}})
        self.act({'type':'finish','cleanup':True});self.scan()
        row=self.real()[0];self.assertEqual(row['notes'],'retain note');self.assertEqual(row['collections'],['mcp_skills']);self.assertTrue(row['favorite']);self.assertEqual(row['category'],'Research');self.assertEqual(row['reviewStatus'],'reviewed');self.assertFalse(row['digestSelected']);self.assertIn(item_id,self.service.snapshot()['processedIds']);self.assertEqual(row['discoveredAt'],item['discoveredAt'])

    def test_initial_backfill_7_days_cap_and_undated_limit(self):
        self.transport.body=feed(2,old=True);result=self.scan()['progress'];self.assertEqual(result['newCount'],0);self.assertEqual(result['skipped'],2)
        self.transport.body=feed(70);first=self.scan()['progress'];self.assertEqual(first['newCount'],50);self.assertEqual(first['status'],'partial');self.assertTrue(self.checkpoint()['pending']);self.assertIsNone(self.checkpoint()['etag'])
        second=self.scan()['progress'];self.assertEqual(second['newCount'],20);self.assertEqual(len(self.real()),70);self.assertFalse(self.checkpoint()['pending']);self.assertEqual(self.transport.calls[-1][1],{})

    def test_undated_feed_safely_limits_import(self):
        self.transport.body=feed(30,dated=False);result=self.scan()['progress'];self.assertEqual(result['newCount'],10);self.assertEqual(result['skipped'],20)

    def test_partial_failure_keeps_success_and_error_metadata(self):
        self.save('failure','https://example.org/bad');self.transport.error_urls={'/bad'}
        result=self.scan(['fixture','failure'])['progress'];self.assertEqual(result['status'],'partial');self.assertEqual(result['newCount'],1);self.assertEqual(result['errors'],1);self.assertEqual(len(self.real()),1)
        source=next(x for x in self.service.snapshot()['sources'] if x['id']=='failure');self.assertEqual(source['http_status'],404);self.assertIn('unavailable',source['error'])

    def test_transaction_failure_does_not_advance_checkpoint_or_rows(self):
        with patch.object(self.service,'_write_item',side_effect=sqlite3.OperationalError('disk full')):
            result=self.scan()['progress']
        self.assertEqual(result['status'],'error');self.assertIsNone(self.checkpoint());self.assertEqual(self.real(),[])
        self.assertEqual(self.scan()['progress']['newCount'],1)

    def test_cancel_waits_worker_and_rolls_back_current_batch(self):
        entered=threading.Event()
        def waiting(url,conditional,cancel,github_only=False):
            entered.set();cancel.wait(3);raise Cancelled()
        self.transport.get=waiting;self.collector.start({'runId':'cancel','sourceIds':['fixture']});self.assertTrue(entered.wait(3))
        self.collector.cancel('cancel');self.collector.shutdown()
        self.assertFalse(self.collector._thread.is_alive());self.assertIsNone(self.checkpoint());self.assertEqual(self.collector.progress({'runId':'cancel','revision':-1})['progress']['status'],'cancelled')

    def test_connection_test_never_imports_or_checkpoints(self):
        result=self.scan(testOnly=True)['progress'];self.assertEqual(result['status'],'completed');self.assertEqual(result['fetched'],1);self.assertEqual(self.real(),[]);self.assertIsNone(self.checkpoint())

    def test_source_edit_endpoint_new_namespace_deactivation_keeps_data(self):
        self.scan();self.save('fixture','https://example.org/other')
        sources=self.service.snapshot()['sources'];self.assertFalse(any(x['id']=='fixture' for x in sources));self.assertEqual(len(self.real()),1)
        replacement=next(x for x in sources if x['url']=='https://example.org/other');self.act({'type':'source_deactivate','id':replacement['id']});self.assertEqual(len(self.real()),1)

    def test_source_scoped_identity_and_pagination(self):
        self.save('other','https://example.org/other');self.scan(['fixture','other']);self.assertEqual(len(self.real()),2)
        first=self.service.page(0,1);second=self.service.page(1,1);self.assertNotEqual(first['items'][0]['id'],second['items'][0]['id']);self.assertEqual(first['totalItems'],14)

    def test_digest_limit_rejects_extra_selection_without_silent_export_omission(self):
        self.scan();target=self.real()[0]['id']
        with self.service.database.connection(write=True) as conn:
            # Keep the existing two selected seed records and add 998 selected fixtures.
            for i in range(998):
                item_id=f'cap-{i}'
                conn.execute("INSERT INTO discoveries SELECT ?,source_id,external_id,canonical_url,fingerprint,json_set(payload,'$.id',?),demo,created_at,updated_at FROM discoveries WHERE id='demo-001'",(item_id,item_id))
                conn.execute("INSERT INTO review_state SELECT ?,status,favorite,interesting,1,category,priority,review_reason,updated_at FROM review_state WHERE discovery_id='demo-001'",(item_id,))
        with self.assertRaisesRegex(DataError,'1000'):
            self.act({'type':'patch','id':target,'patch':{'digestSelected':True}})
        with self.service.database.connection() as conn:
            self.assertEqual(conn.execute('SELECT digest_selected FROM review_state WHERE discovery_id=?',(target,)).fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM review_state WHERE digest_selected=1').fetchone()[0],1000)

    def test_disabled_source_excluded_default_and_manual_allowed(self):
        self.act({'type':'source_save','source':{'id':'fixture','name':'fixture','kind':'rss','url':'https://example.org/feed','enabled':False}})
        with self.service.database.connection(write=True) as conn:conn.execute("UPDATE sources SET enabled=0 WHERE kind<>'demo'")
        self.collector.start({'runId':'none'})
        self.collector._thread.join(3)
        self.assertEqual(self.collector.progress({'runId':'none','revision':-1})['progress']['total'],0)
        self.assertEqual(self.transport.calls,[])
        self.assertEqual(self.scan()['progress']['newCount'],1)

    def test_start_is_idempotent_and_concurrent_scan_rejected(self):
        entered=threading.Event();release=threading.Event();original=self.transport.get
        def waiting(*args,**kwargs):entered.set();release.wait(3);return original(*args,**kwargs)
        self.transport.get=waiting
        try:
            self.collector.start({'runId':'owned','sourceIds':['fixture']});self.assertTrue(entered.wait(3))
            same=self.collector.start({'runId':'owned','sourceIds':['fixture']});self.assertEqual(same['progress']['runId'],'owned')
            with self.assertRaises(DataError) as caught:self.collector.start({'runId':'second','sourceIds':['fixture']})
            self.assertEqual(caught.exception.code,'SCAN_BUSY')
        finally:release.set();self.collector._thread.join(3)

    def test_rate_limit_is_persisted_and_following_requests_are_skipped(self):
        self.save('github-a','org/one','github');self.save('github-b','org/two','github')
        count=0
        retry=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()
        def limited(*args,**kwargs):
            nonlocal count
            count+=1;raise SourceError('rate_limit','HTTP 429',429,retry)
        self.transport.get=limited
        first=self.scan(['github-a','github-b'])['progress'];self.assertEqual(first['errors'],2);self.assertEqual(count,1)
        self.service=DataService(Database(self.directory), demo=True);self.collector.service=self.service
        self.scan(['github-a']);self.assertEqual(count,1)

    def test_unexpected_304_cannot_create_checkpoint(self):
        self.transport.get=lambda url,*args,**kwargs:Response(304,{},b'',url)
        result=self.scan()['progress'];self.assertEqual(result['status'],'error');self.assertIsNone(self.checkpoint())

    def test_final_github_page_exhaustion_preserves_first_validator_and_pauses_other_repositories(self):
        self.save('githubfixture','org/repo','github');self.save('later','org/later','github')
        calls=[];reset=str(int(time.time())+120)
        def response(url,conditional,cancel,github_only=False):
            calls.append(url);page=1 if 'page=1' in url else 2
            rows=[{'id':i,'tag_name':f'v{i}','published_at':STAMP} for i in (range(1,6) if page==1 else [6])]
            return Response(200,{'etag':'first' if page==1 else 'second','x-ratelimit-remaining':'1' if page==1 else '0','x-ratelimit-reset':reset},json.dumps(rows).encode(),url)
        self.transport.get=response
        result=self.scan(['githubfixture','later'])['progress'];self.assertEqual(result['newCount'],6);self.assertEqual(result['status'],'partial');self.assertEqual(len(calls),2)
        with self.service.database.connection() as conn:
            checkpoint=json.loads(conn.execute("SELECT cursor FROM source_checkpoints WHERE source_id='githubfixture'").fetchone()[0]);self.assertEqual(checkpoint['etag'],'first')
            self.assertIsNotNone(conn.execute("SELECT next_allowed_at FROM sources WHERE id='later'").fetchone()[0])

    def test_github_official_endpoint_pagination_draft_filtering(self):
        self.save('githubfixture','org/repo','github')
        self.transport.body=json.dumps([{'id':123,'tag_name':'v1','published_at':STAMP,'html_url':'https://github.com/org/repo/releases/tag/v1'}]).encode()
        result=self.scan(['githubfixture'])['progress'];self.assertEqual(result['newCount'],1)
        url,_,official=self.transport.calls[-1];self.assertEqual(url,'https://api.github.com/repos/org/repo/releases?per_page=5&page=1');self.assertTrue(official)

class SourceMigrationTests(unittest.TestCase):
    def test_populated_v2_preserves_all_child_rows_and_backup(self):
        with TemporaryDirectory(dir=ROOT/'.tools') as directory:
            db=Database(Path(directory))
            with closing(sqlite3.connect(db.path)) as conn:
                for version in (1,2):
                    for statement in MIGRATIONS[version]:conn.execute(statement)
                conn.execute('PRAGMA user_version=2')
                conn.execute("INSERT INTO sources(id,type,name,created_at,updated_at) VALUES('s','RSS','s','t','t')")
                conn.execute("INSERT INTO discoveries VALUES('d','s','e',NULL,'f','{}',1,'t','t')")
                conn.execute("INSERT INTO notes VALUES('d','keep note','t')")
                conn.execute("INSERT INTO collections(id,name,created_at,updated_at) VALUES('c','c','t','t')")
                conn.execute("INSERT INTO discovery_collections VALUES('d','c')")
                conn.execute("INSERT INTO digest_batches(id,status,created_at) VALUES(1,'completed','t')")
                conn.execute("INSERT INTO digest_members VALUES(1,'d','{}')");conn.commit()
            db.initialize()
            with db.connection() as conn:
                self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0],SCHEMA_VERSION);self.assertEqual(conn.execute('PRAGMA foreign_keys').fetchone()[0],1);self.assertIsNone(conn.execute('PRAGMA foreign_key_check').fetchone());self.assertEqual(conn.execute('SELECT body FROM notes').fetchone()[0],'keep note');self.assertEqual(conn.execute('SELECT COUNT(*) FROM digest_members').fetchone()[0],1);self.assertEqual(conn.execute('SELECT COUNT(*) FROM discovery_collections').fetchone()[0],1)
            backup=next(Path(directory).glob('tg-radar.pre-v2-*.sqlite3'))
            with closing(sqlite3.connect(backup)) as conn:self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0],2);self.assertEqual(conn.execute('SELECT body FROM notes').fetchone()[0],'keep note')

if __name__=='__main__':unittest.main()
