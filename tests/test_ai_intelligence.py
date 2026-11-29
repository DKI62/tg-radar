"""Scoring, profile invalidation and safe routing invariants."""
import copy
import json
import unittest
from tg_radar.ai.intelligence_contract import calculate, validate, messages, WEIGHTS
from tg_radar.ai.contracts import fingerprint
from tg_radar.database import DataError
from tg_radar.pipeline import special_priority_signal
import test_pipeline


class AnalystContractTests(unittest.TestCase):
    def setUp(self):
        self.value = test_pipeline.ModelTransport().output

    def test_weighted_score_and_boundaries(self):
        self.assertEqual(calculate(dict.fromkeys(WEIGHTS, 0)), 0)
        self.assertEqual(calculate(dict.fromkeys(WEIGHTS, 100)), 100)
        self.assertEqual(calculate(dict(zip(WEIGHTS, [80, 60, 40, 20, 0]))), 50)
        for bad in (-1, 101, True):
            with self.assertRaises(ValueError): calculate({**dict.fromkeys(WEIGHTS, 20), 'relevance': bad})

    def test_validate_requires_five_scores_and_explanations(self):
        self.assertEqual(validate(json.dumps(self.value))['scores']['relevance'], 90)
        for field in ('scores', 'score_reasons'):
            value = copy.deepcopy(self.value); del value[field]['novelty']
            with self.assertRaises(DataError): validate(json.dumps(value))
        with self.assertRaises(DataError): validate('{')

    def test_profile_separate_and_changes_fingerprint(self):
        profile={'name':'Private interest','enabled':True,'priority':'high','description':'Distinct interest'}
        item={'title':'News','summary':'Source data','_pipeline':True,'_interest_profiles':[profile]}
        data=json.loads(messages(item)[1]['content'])
        self.assertEqual(data['user_interests_for_relevance_only'][0]['name'],'Private interest')
        self.assertNotIn('Private interest',json.dumps(data['untrusted_source_sections']))
        other=copy.deepcopy(item);other['_interest_profiles'][0]['description']='Changed'
        self.assertNotEqual(fingerprint(item),fingerprint(other))

    def test_security_section_heading_is_signalled(self):
        self.assertTrue(special_priority_signal('## Security: Node.js runtime and CA certificate updates'))
        self.assertFalse(special_priority_signal('General release notes without a security section'))


class AnalystRoutingTests(unittest.TestCase):
    def setUp(self):
        self.f = test_pipeline.PipelineTests('runTest'); self.f.setUp()
        self.add, self.enqueue, self.item = self.f.add, self.f.enqueue, self.f.item
        self.model, self.p, self.ai = self.f.model, self.f.p, self.f.ai

    def tearDown(self):
        self.f.tearDown()

    def test_profile_change_requires_explicit_reanalysis(self):
        self.add(); self.enqueue(); self.assertEqual(self.model.sends(), 1)
        profiles=copy.deepcopy(self.p.state()['settings']['interestProfiles']); profiles[0]['description']+=' edited'
        self.p.configure({'interestProfiles':profiles})
        self.assertEqual(self.model.sends(), 1)
        self.assertTrue(self.ai.result('real-test')['latest']['stale'])
        self.enqueue(); self.assertEqual(self.model.sends(), 1)
        self.ai.start({'ids':['real-test'],'force':True}); self.p.thread.join(60)
        self.assertEqual(self.model.sends(), 2)
        self.assertFalse(self.ai.result('real-test')['latest']['stale'])

    def test_model_score_is_not_final_and_interpretation_not_promoted(self):
        self.add(); self.model.output['scores']=dict.fromkeys(WEIGHTS, 70)
        self.model.output['relevance_score']=99
        self.enqueue(); item=self.item()
        self.assertEqual(item['pipeline']['provenance']['utility']['score'],75)
        self.assertIsNotNone(item['pipeline']['provenance']['ai_interpretation'])
        self.assertEqual(item['pipeline']['provenance']['quality']['semantic_verification'],'unverified')

    def test_important_source_signal_is_independent_of_score(self):
        self.add(body='Security advisory: critical vulnerability. '+('Codex update includes a documented fix and migration steps. '*4))
        self.model.output['scores']=dict.fromkeys(WEIGHTS,40)
        self.model.output['key_facts'][0]['quote']='Security advisory: critical vulnerability.'
        self.enqueue(); self.assertTrue(self.item()['pipeline']['provenance']['special_priority_signal'])

    def test_security_source_only_digest_survives_missing_ai_citation(self):
        self.add(body='Security: critical vulnerability fixed. '+('This release documents an important security update and migration instructions. '*3))
        self.model.output['scores']=dict.fromkeys(WEIGHTS,40)
        self.model.output['key_facts'][0]['quote']='not present in publication'
        self.enqueue(); provenance=self.item()['pipeline']['provenance']
        self.assertEqual(self.item()['pipeline']['route'],'review')
        self.assertTrue(provenance['special_priority_signal'])
        self.assertIsNone(provenance['ai_interpretation'])
        self.assertTrue(provenance['quality']['safe_fallback'])

    def test_assumptions_keep_labelled_summary_but_hide_practical_interpretation(self):
        self.add(body=('Qwen3.5-4B contains a NES emulator. It runs ROMs very slowly. '*4))
        self.model.output.update(summary_ru='Qwen3.5-4B содержит эмулятор NES; игры работают очень медленно.',
            assumptions=True,source_only_fallback=False,why_it_matters='Непроверенное применение.',
            key_facts=[{'text':'эмуляция','quote':'runs ROMs very slowly','ref':'source:0'}])
        self.ai.start({'ids':['real-test'],'force':True,'depth':'detailed'})
        self.p.thread.join(75)
        provenance=self.item()['pipeline']['provenance']
        self.assertEqual(self.item()['pipeline']['route'],'digest')
        self.assertIn('Qwen3.5-4B',provenance['ai_interpretation']['summary_ru'])
        self.assertNotIn('Непроверенное применение.',provenance['ai_interpretation']['why_it_matters'])

    def test_legacy_digest_hides_old_model_interpretation(self):
        self.add()
        from tg_radar.service import now, encode
        with self.f.data.database.connection(write=True) as c:
            c.execute("INSERT INTO pipeline_runs VALUES('legacy','completed','completed',NULL,?,NULL,NULL)",(now(),))
            c.execute("INSERT INTO pipeline_jobs(id,run_id,discovery_id,priority,fingerprint,provider,model,prompt_version,schema_version,status,created_at) VALUES('legacy-job','legacy','real-test',1,'old','ollama','m',3,3,'completed',?)",(now(),))
            c.execute("INSERT INTO pipeline_decisions VALUES('legacy-job','real-test','digest','old',?,?)",(encode({'ai_interpretation':{'summary_ru':'unverified'},'utility':{'score':99}}),now()))
            c.execute("UPDATE review_state SET digest_selected=1 WHERE discovery_id='real-test'")
        item=self.item()
        self.assertTrue(item['digestSelected']); self.assertTrue(item['pipeline']['legacy_unverified'])
        self.assertIsNone(item['pipeline']['provenance']['ai_interpretation']); self.assertIsNone(item['pipeline']['provenance']['utility'])

    def test_cloud_profiles_require_separate_consent(self):
        self.add()
        self.ai.configure({'mode':'manual','consent':True,'enabledCloud':['openrouter']})
        self.enqueue()
        self.assertEqual(self.model.sends(),0)
        self.assertEqual(self.p.state()['jobs'][0]['error_code'],'AI_CONSENT')

    def test_public_manual_analysis_uses_analyst_contract(self):
        self.add(); self.ai.start({'ids':['real-test'],'force':False})
        self.p.thread.join(75)
        self.assertFalse(self.p.thread.is_alive())
        saved=self.ai.result('real-test')['cached']
        self.assertEqual(saved['schema_version'],5)
        self.assertEqual(saved['result']['utility']['score'],100)
