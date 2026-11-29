"""Injected offline provider transport; production code never imports this module."""
import json
from tg_radar.ai.providers import AIError

FREE = {'id': 'fixture/model:free', 'name': 'Fixture Free', 'pricing': {'prompt': '0', 'completion': '0'},
        'architecture': {'input_modalities': ['text'], 'output_modalities': ['text']}, 'context_length': 8192,
        'supported_parameters': ['max_tokens', 'response_format']}
RESULT = {'summary_ru': 'Офлайн-анализ публикации Python сохранён.', 'relevance_score': 81, 'verdict': 'worth_testing',
          'why_it_matters': 'Полезно для developer-проектов.', 'nova_relevance': 'Гипотеза: применимо к Windows orchestration.',
          'practical_use': 'Проверить пример из документации.', 'verification_needed': ['Проверить лицензию'],
          'limitations': ['Инструмент не тестировался'], 'suggested_categories': ['Python'], 'confidence': 'medium'}


class FixtureAITransport:
    def __init__(self):
        self.scenario = 'success'
        self.calls = 0
        self.completions = []

    def request(self, provider, path, payload, cancel, key=None, timeout=20):
        if path=='/api/v1/key':
            return {'data':{}}
        if path.endswith('/models'):
            if provider == 'omniroute':
                return {'data': [{'id': 'auto'}, {'id': 'fixture-analysis-combo'}]}
            return {'data': [FREE]}
        if path.endswith('/tags'):
            return {'models': [{'name': 'fixture:4b', 'size': 2000000000, 'digest': 'fixture-digest'}]}
        if path=='/api/show':return {'capabilities':['completion','thinking'],'thinking':{'values':[True,False]}}
        self.calls += 1
        self.completions.append({'provider': provider, 'path': path, 'model': payload['model']})
        if cancel.wait(.8 if self.scenario != 'slow' else 15):
            raise AIError('AI_CANCELLED', 'Анализ отменён.')
        if provider == 'openrouter' and self.scenario == 'fallback':
            raise AIError('AI_HTTP', 'Временная ошибка fixture.', True)
        result=RESULT
        inputs=json.loads(payload['messages'][1]['content'])
        if 'untrusted_source_sections' in inputs:
            source=inputs['untrusted_source_sections'][0]['text']
            result={**RESULT,'confidence':'high','relevance_score':90,'evidence_completeness':'sufficient','proposed_route':'digest',
                    'contradictions':False,'assumptions':False,'key_facts':[{'text':'Публикация описывает возможности Python.','quote':source[:90],'ref':'source:0'}],
                    'relevance_rationale':'Материал о Python.','source_completeness':'complete_excerpt','uncertainty':'Независимая проверка не проводилась.','source_only_fallback':False,'claim_support_state':'unverified',
                    'scores':dict.fromkeys(('relevance','practicality','novelty','substance','project_value'),90),'score_reasons':dict.fromkeys(('relevance','practicality','novelty','substance','project_value'),'Материал содержит технические сведения.'),'event_type':'release','project_matches':['Example Toolkit'],'practical_actions':['Изучить документацию'],'uncertainties':['Независимая проверка не проводилась.']}
            schema=payload.get('format') or payload.get('response_format',{}).get('json_schema',{}).get('schema')
            if not schema:
                schema=json.loads(payload['messages'][-1]['content'].removeprefix('Верни только JSON. '))
            if 'interest_id' in schema['properties']:
                result={**result,'topic':'Релиз инструмента','interest_id':'p1',
                        'scores':{'relevance':4,'practical_value':3,'information_gain':3},
                        'reason':'Релиз с документированным изменением.',
                        'key_facts':[{'quote':source[:90],'ref':'source:0'}], 'uncertainties':[]}
            if self.scenario == 'personalization':
                result['summary_ru']=source.split('. ',1)[0]+'.'
                result['topic']='Обслуживание автомобиля'
                if 'interest_id' in schema['properties']:
                    result['interest_id']=inputs['interests'][0]['id'] if inputs['interests'] else None
            result={key:result[key] for key in schema['properties']}
            if self.scenario == 'schema':
                result['scores']={**result['scores'],'relevance':'fixture-wrong-type'}
        content = 'invalid' if self.scenario == 'invalid' else json.dumps(result)
        if provider in ('openrouter','omniroute'):
            actual = 'openai/gpt-oss-120b' if provider == 'omniroute' else payload['model']
            return {'model': actual, 'choices': [{'message': {'content': content}, 'finish_reason': 'stop'}],
                    'usage': {'prompt_tokens': 1850, 'completion_tokens': 720,
                              'completion_tokens_details': {'reasoning_tokens': 200}}}
        return {'model': 'fixture:4b', 'done': True, 'message': {'content': content}}
