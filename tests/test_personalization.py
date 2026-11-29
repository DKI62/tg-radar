"""P2 policy fixtures and isolated SQLite workload. No model or network requests."""
import json
from collections import Counter
from time import perf_counter
import unittest
from uuid import uuid4

import p2_examples
import test_pipeline as fixture
from test_lean_analysis import run_case, wire
from tg_radar.ai.contracts import fingerprint, prefilter
from tg_radar.ai.intelligence_contract import lean_messages, prompt_interests
from tg_radar.ai.output import budget_plan
from tg_radar.database import DataError
from tg_radar.interests import normalize_profiles
from tg_radar.pipeline import Pipeline
from tg_radar.service import encode, now
from tg_radar.workflow import triage


def profiles():
    return normalize_profiles([{**p, 'enabled': True, 'priority': 'medium'} for p in p2_examples.PROFILES])


class InterestPolicyTests(unittest.TestCase):
    def test_migration_retains_old_fingerprint_and_semantic_versions(self):
        old = [{'name': 'Транспорт', 'description': 'Эксплуатация автомобилей', 'enabled': True, 'priority': 'high'}]
        migrated = normalize_profiles(old)
        # Older desktop clients could distinguish names by surrounding whitespace.
        legacy_pair=normalize_profiles([old[0],{**old[0],'name':' '+old[0]['name']+' '}])
        self.assertEqual(normalize_profiles(legacy_pair,legacy_pair),legacy_pair)
        self.assertNotEqual(legacy_pair[0]['id'],legacy_pair[1]['id'])
        self.assertEqual(migrated[0]['id'], normalize_profiles(migrated)[0]['id'])
        base = {'title': 'Батарея гибрида', 'summary': 'Руководство', '_pipeline': True}
        self.assertEqual(fingerprint({**base, '_interest_profiles': old}),
                         fingerprint({**base, '_interest_profiles': migrated}))
        modified = normalize_profiles([{**migrated[0], 'concepts': ['тормоза', 'шины']}], migrated)
        cosmetics = normalize_profiles([{**modified[0], 'concepts': ['ШИНЫ', ' тормоза ']}], modified)
        self.assertEqual((migrated[0]['version'], modified[0]['version'], cosmetics[0]['version']), (1, 2, 2))
        self.assertEqual(fingerprint({**base, '_interest_profiles': modified}),
                         fingerprint({**base, '_interest_profiles': cosmetics}))
        with self.assertRaises(DataError):
            normalize_profiles([{**modified[0], 'version': 1}], modified)

    def test_prefilter_uses_domains_and_empty_interests_keep_candidates(self):
        actual = profiles()
        post = {'title': 'Осмотр тормозов автомобиля',
                'summary': 'Сервис опубликовал памятку о замене тормозной жидкости в зимний период.',
                '_interest_profiles': actual}
        self.assertEqual(prefilter(post)['interestId'], actual[1]['id'])
        self.assertGreater(prefilter(post)['score'], prefilter({**post,'_interest_profiles':[actual[0]]})['score'])
        self.assertGreater(prefilter({**post,'_interest_profiles':[]})['score'], 0)
        self.assertIsNone(prefilter({**post,'_interest_profiles':[]})['interestId'])
        advert = {'title':'Реклама', 'summary':'Промокод на вебинар AI Python Ollama. Зарегистрируйтесь со скидкой!'}
        self.assertEqual(triage(advert)['decision'], 'archive')
        negative={**post,'_interest_profiles':[{**actual[1], 'exclusions':['осмотр тормозов автомобиля']}]}
        self.assertLess(prefilter(negative)['score'],prefilter(post)['score'])
        self.assertNotEqual(triage(negative)['decision'],'archive')
        picture={'title':'Транспорт','sourceType':'Telegram','telegram':{'messages':[{'mediaType':'photo'}]}}
        self.assertEqual(triage({**picture,'summary':'Подпись к изображению'})['decision'],'archive')
        self.assertEqual(triage({**picture,'summary':'Обновили допуски шин'})['decision'],'review')

    def test_bounded_profiles_leave_public_excerpts_intact(self):
        large=normalize_profiles([{'name':f'Своя тема {i} '+('x'*60), 'description':'y'*500,
                                   'priority':'high', 'enabled':True, 'concepts':['z'*64]*6,
                                   'exclusions':['n'*200]*6} for i in range(20)])
        item={'title':'Новости региона','summary':'Публикация. '*180,'_interest_profiles':large,
              'notes':'private_note','collections':['private_collection']}
        prompt=lean_messages(item,False,1800)
        data=json.loads(prompt[1]['content'])
        self.assertEqual(len(data['interests']),20)
        self.assertEqual(sum(len(s['text']) for s in data['untrusted_source_sections']),1800)
        self.assertLess(len(encode(data['interests'])),3400)
        self.assertNotIn('private_',encode(prompt))
        self.assertNotIn(large[0]['id'],encode(prompt))
        self.assertEqual(prompt_interests(item),prompt_interests({**item,'_interest_profiles':large[::-1]}))

    def test_synthetic_p2_corpus_routes_and_prompt_sizes(self):
        all_profiles=profiles()
        expected=Counter(example.route for example in p2_examples.EXAMPLES)
        counts=Counter()
        groups=Counter()
        calls=0
        characters=byte_count=0
        for example in p2_examples.EXAMPLES:
            item={'title':example.title,'summary':example.text,'sourceType':'Telegram',
                  '_interest_profiles':all_profiles,'_lean':True,'_pipeline':True}
            prompt=lean_messages(item,False,1800)
            characters+=sum(len(row['content']) for row in prompt)
            byte_count+=sum(len(row['content'].encode()) for row in prompt)
            decision=triage(item)['decision']
            route='archive' if decision=='archive' else 'review' if decision=='review' else None
            if route is None:
                # Mock outputs exercise quality gates; their classifications are deliberately seeded.
                quote=example.text[:100] if example.kind!='unsupported' else 'Фразы нет в сохранённом источнике.'
                doubtful=example.kind in ('contradiction','injection')
                relevant=example.route not in ('watch','archive')
                payload=wire(quote,summary_ru=example.text[:200],topic=example.title,
                             interest_id=f'p{example.interest+1}' if relevant else None,
                             scores={'relevance':4 if relevant else 2 if example.route=='watch' else 0,
                                     'practical_value':3 if relevant else 2 if example.route=='watch' else 0,
                                     'information_gain':3 if relevant else 2 if example.route=='watch' else 1},
                             reason='Сведения основаны на тексте примера.',
                             uncertainties=[{'kind':'material','text':'Основное утверждение требует уточнения.'}] if doubtful else [],
                             proposed_route=example.route)
                *_,plan=budget_plan('omniroute','fixture/combo',{}, {},item)
                route,_,_=run_case(item,payload,plan)
                calls+=1
            with self.subTest(publication=example.id):
                self.assertEqual(route,example.route)
                if example.kind=='without_terms':
                    self.assertGreater(prefilter(item)['score'],0)
            groups[example.interest]+=int(route=='digest')
            counts[route]+=1
        self.assertEqual(counts,expected)
        self.assertEqual(len(groups),4)
        print(f'P2 SYNTHETIC routes={dict(counts)} mock_responses={calls} '
              f'prompt_chars={characters} prompt_utf8={byte_count} digest_by_interest={dict(groups)}')


class InterestPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.PipelineTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)

    def test_preview_is_read_only_and_explicit_preview_preserves_normal_result_and_resume(self):
        f=self.f
        item_id=f.add()
        f.ai.start({'ids':[item_id],'force':False})
        f.wait()
        draft={**profiles()[0],'name':'Эфемерная группа'}
        old=f.ai.result(item_id)['latest']
        f.add('waiting',body=fixture.BODY+'Other additions.')
        with f.data.database.connection(write=True) as conn:
            f.p._enqueue(conn,None)
            pending=conn.execute("SELECT id FROM pipeline_jobs WHERE discovery_id='waiting'").fetchone()[0]
            f.p._set(conn,'resume_plan',{'ids':[pending]})
        settings=f.p.state()['settings']['interestProfiles']
        seen=f.p.preview_interest(draft)
        self.assertEqual(seen['sampled'],2)
        self.assertTrue(seen['stronger'] or seen['weaker'])
        self.assertEqual(f.model.sends(),1)
        f.ai.start({'ids':[item_id],'force':True,'interestPreview':draft})
        f.wait()
        job=f.ai.state()['job']
        self.assertEqual(job['kind'],'interest_preview')
        self.assertEqual(job['status'],'completed')
        self.assertEqual(job['preview']['interestName'],draft['name'])
        self.assertEqual(f.ai.result(item_id)['latest'],old)
        self.assertEqual(f.p.state()['settings']['interestProfiles'],settings)
        self.assertEqual(f.model.sends(),2)
        with f.data.database.connection() as conn:
            self.assertEqual(f.p._get(conn,'resume_plan')['ids'],[pending])
            self.assertEqual(conn.execute('SELECT status FROM pipeline_jobs WHERE id=?',(pending,)).fetchone()[0],'queued')
            self.assertNotIn('draft',f.p._get(conn,'interest_preview'))

    def test_feedback_replaces_example_and_preserves_history_without_new_analysis(self):
        f=self.f
        original=f.p.state()['settings']['interestProfiles'][0]
        item_id=f.add()
        f.ai.start({'ids':[item_id],'force':False})
        f.wait()
        for value in ('useful','uninteresting'):
            f.p.configure({'interestFeedback':{'profileId':original['id'],'itemId':item_id,'value':value}})
        updated=f.p.state()['settings']['interestProfiles'][0]
        self.assertEqual(updated['version'],original['version']+2)
        self.assertEqual(updated['positiveExamples'],[])
        self.assertEqual(updated['negativeExamples'],[f.item()['title']])
        self.assertTrue(f.ai.result(item_id)['latest']['stale'])
        self.assertTrue(f.item()['pipeline']['stale_profile'])
        self.assertTrue(f.item()['digestSelected'])
        self.assertEqual(f.model.sends(),1)
        # An updated pending job must not relabel a prior answer after a failed attempt.
        with f.data.database.connection(write=True) as conn:
            conn.execute("UPDATE pipeline_jobs SET status='waiting_for_route' WHERE discovery_id=?",(item_id,))
        f.model.fail=True
        f.ai.start({'ids':[item_id],'force':True})
        f.wait()
        self.assertTrue(f.item()['pipeline']['stale_profile'])
        self.assertTrue(f.ai.result(item_id)['latest']['stale'])
        self.assertTrue(f.item()['digestSelected'])

    def test_exact_result_reuse_does_not_reuse_changed_content_or_force(self):
        f=self.f
        for key in ('one','two'):
            f.add(key)
            with f.data.database.connection(write=True) as conn:
                item=json.loads(conn.execute('SELECT payload FROM discoveries WHERE id=?',(key,)).fetchone()[0])
                item.update(sourceType='Telegram',telegram={'aiAllowed':True,'messages':[]})
                item.pop('release',None)
                conn.execute('UPDATE discoveries SET payload=? WHERE id=?',(encode(item),key))
            f.ai.start({'ids':[key],'force':False})
            f.wait()
        self.assertEqual(f.model.sends(),1)
        self.assertTrue(f.ai.result('two')['latest']['usage']['reused'])
        f.add('three',body=fixture.BODY+'The new version also lists other configuration flags.')
        f.ai.start({'ids':['three'],'force':False}); f.wait()
        f.ai.start({'ids':['two'],'force':True}); f.wait()
        self.assertEqual(f.model.sends(),3)
        for key in ('release-v1','release-v2'):
            f.add(key)
            f.ai.start({'ids':[key],'force':False}); f.wait()
        self.assertEqual(f.model.sends(),5)

    def test_1300_publications_in_batches_and_restart(self):
        f=self.f
        n=1300
        started=perf_counter()
        template_id=f.add('p2-template')
        with f.data.database.connection(write=True) as conn:
            source,raw=conn.execute('SELECT source_id,payload FROM discoveries WHERE id=?',(template_id,)).fetchone()
            for index in range(n-1):
                key=f'load-{index:04}'
                item=json.loads(raw)
                item.update(id=key,title=f'Практический пример {index}',originalUrl=f'https://example.org/items/{index}')
                item['content']['normalized']+=f' Independent fixture item {index}.'
                conn.execute('INSERT INTO discoveries VALUES(?,?,?,?,?,?,?,?,?)',
                             (key,source,key,item['originalUrl'],'fp',encode(item),0,now(),now()))
                conn.execute('INSERT INTO known_identities VALUES(?,?,?,?,NULL)',(source,'external:'+key,key,'fp'))
                f.data._write_item(conn,item)
            queries=[]
            conn.set_trace_callback(queries.append)
            first=f.data._items(conn,limit=100)
            conn.set_trace_callback(None)
            self.assertEqual(len(first),100)
            self.assertLess(len(queries),12)
            measure=perf_counter()
            f.p._enqueue(conn,None)
            enqueued=perf_counter()-measure
            conn.execute("UPDATE pipeline_jobs SET created_at='2020-01-01T00:00:00Z',priority=0 WHERE discovery_id='load-0000'")
        self.assertEqual(f.p.state()['counts']['queued'],n)
        f.p.configure({'requestDelay':0,'interestProfiles':[]})
        f.p.command({'requestId':uuid4().hex,'action':'analyze','limit':3})
        f.wait()
        self.assertIsNotNone(f.ai.result('load-0000')['latest'])
        f.act({'type':'patch','id':template_id,'patch':{'favorite':True}})
        f.p.shutdown()
        f.p=Pipeline(f.data,f.ai,f.collector)
        f.p.command({'requestId':uuid4().hex,'action':'analyze','limit':2})
        f.wait()
        self.assertEqual(f.model.sends(),5)
        self.assertEqual(f.p.state()['successfulCount'],5)
        self.assertTrue(f.item(template_id)['favorite'])
        with f.data.database.connection(write=True) as conn:
            f.p._enqueue(conn,None)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM pipeline_jobs').fetchone()[0],n)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_results').fetchone()[0],5)
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertIsNone(conn.execute('PRAGMA foreign_key_check').fetchone())
        print(f'P2 LOAD posts={n} enqueue_s={enqueued:.2f} wall_s={perf_counter()-started:.2f} '
              f'list_sql_statements={len(queries)} mock_sends={f.model.sends()}')
