"""Fixed-endpoint HTTP adapters. No redirects, proxies, tools or automatic retries."""
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
import http.client
import ipaddress
import re
from urllib.parse import urlsplit
import json
import os
import socket
import threading
import time
from ..database import DataError
from .catalog import quota_headers, verified_zero, priced_route, price_caps, worst_case_cost, usd_amount


CLOUD = {
    'openrouter': ('openrouter.ai', '/api/v1'),
    'groq': ('api.groq.com', '/openai/v1'),
    'gemini': ('generativelanguage.googleapis.com', '/v1beta/openai'),
    'omniroute': ('127.0.0.1', '/v1'),
    'agentrouter': ('agentrouter.org', '/v1'),
    'custom': ('', '/v1'),
}


class AIError(DataError):
    def __init__(self, code, message, transient=False, retry_after=0):
        super().__init__(code, message)
        self.transient = transient
        self.retry_after = retry_after


def provider_endpoint(value, provider):
    if not isinstance(value, str) or not 0 < len(value) <= 200 or any(not 33<=ord(c)<=126 for c in value):
        raise AIError('AI_ENDPOINT', 'Введите безопасный Base URL API.')
    try:
        parts = urlsplit(value)
        host = parts.hostname or ''
        port = parts.port
        path = parts.path.rstrip('/')
        if (parts.username is not None or parts.password is not None or parts.query or parts.fragment
                or not re.fullmatch(r'(?:/[a-zA-Z0-9_-]+)+', path) or not path.endswith('/v1')):
            raise ValueError()
        if provider == 'omniroute':
            if parts.scheme != 'http' or host != '127.0.0.1' or not port or port < 1024:
                raise ValueError()
        elif (parts.scheme != 'https' or port not in (None,443)
              or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*',host)
              or host.endswith(('.local','.localhost','.internal','.test','.onion'))):
            raise ValueError()
        return parts.scheme, host, port, path
    except ValueError:
        raise AIError('AI_ENDPOINT','Для своего API нужен публичный HTTPS Base URL с /v1. Для OmniRoute — HTTP на 127.0.0.1 с портом и /v1.') from None


def cancelled(cancel):
    if cancel.is_set():
        raise AIError('AI_CANCELLED', 'Анализ отменён.')


def ollama_timeout(model):
    """Allow a bounded local override; Gemma 4 needs a longer cold-start budget."""
    default = 900 if model.lower().split(':', 1)[0] == 'gemma4' else 240
    try:
        value = int(os.environ.get('TG_RADAR_OLLAMA_TIMEOUT_SECONDS', default))
        return value if 30 <= value <= 3600 else default
    except (TypeError, ValueError):
        return default


def inference_lease_seconds():
    # Covers the longest configured local inference plus discovery and validation.
    return max(600, ollama_timeout('gemma4') + 240)


def retry_seconds(value):
    try:
        return min(86400, max(1, int(value)))
    except (TypeError, ValueError):
        try:
            return min(86400, max(1, int(parsedate_to_datetime(value).timestamp() - time.time())))
        except (TypeError, ValueError, OverflowError):
            return 60


class Transport:
    def __init__(self):
        self.telemetry = threading.local()

    def request(self, provider, path, payload, cancel, key=None, timeout=20, *, endpoint=None):
        self.telemetry.quota = {}
        cancelled(cancel)
        if endpoint:
            scheme,host,port,prefix=provider_endpoint(endpoint,provider)
            path=prefix+path.removeprefix(CLOUD[provider][1])
            if scheme=='http':
                conn=http.client.HTTPConnection(host,port,timeout=5)
            else:
                try:
                    addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
                    ips=[ipaddress.ip_address(entry[4][0]) for entry in addresses]
                except (OSError,ValueError):
                    raise AIError('AI_UNAVAILABLE','Не удалось разрешить адрес совместимого API.',True) from None
                if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
                    raise AIError('AI_ENDPOINT','Совместимый API должен разрешаться только в публичные адреса.')
                conn=http.client.HTTPSConnection(host,443,timeout=8)
                # Pin the validated IP; TLS still authenticates the configured hostname.
                conn._create_connection=lambda address,wait,source: socket.create_connection((str(ips[0]),address[1]),wait,source)
        elif provider in ('ollama','omniroute'):
            conn = http.client.HTTPConnection('127.0.0.1', 11434 if provider=='ollama' else 20128, timeout=5)
        elif provider in CLOUD:
            conn = http.client.HTTPSConnection(CLOUD[provider][0], timeout=8)
        else:
            raise AIError('AI_PROVIDER_ERROR', 'Неизвестный AI-провайдер.')
        done = threading.Event()
        deadline = time.monotonic() + timeout

        def interrupt():
            while not done.wait(.1):
                if cancel.is_set() or time.monotonic() >= deadline:
                    try:
                        if conn.sock:
                            conn.sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    conn.close()
                    return

        watcher = threading.Thread(target=interrupt, daemon=True)
        watcher.start()
        response=None
        stage='connection'
        try:
            conn.connect()
            cancelled(cancel)
            if time.monotonic() >= deadline:
                raise TimeoutError()
            conn.sock.settimeout(max(.1, deadline - time.monotonic()))
            headers = {'Content-Type': 'application/json', 'Accept': 'application/json', 'Accept-Encoding': 'identity'}
            if key:
                headers['Authorization'] = 'Bearer ' + key
            body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
            stage='sending'
            conn.request('POST' if body else 'GET', path, body=body, headers=headers)
            stage='awaiting_response'
            response = conn.getresponse()
            stage='response'
            cancelled(cancel)
            self.telemetry.quota = quota_headers(provider,response.getheader,time.time())
            if response.status != 200:
                status = response.status
                code = ('AI_AUTH' if status in (401,403) else 'AI_BILLING' if status==402 else 'AI_RATE_LIMIT' if status==429
                        else 'AI_MODEL_BLOCKED' if status==404 and payload is not None else 'AI_HTTP')
                message = ('Проверьте ключ, регион и разрешения провайдера.' if code=='AI_AUTH' else
                           'Провайдер требует оплату. Проверьте тариф и баланс.' if code=='AI_BILLING' else
                           'Провайдер ограничил запросы.' if status==429 else
                           'Выбранная модель недоступна (HTTP 404).' if code=='AI_MODEL_BLOCKED' else
                           f'Провайдер недоступен (HTTP {status}).')
                delay = retry_seconds(response.getheader('Retry-After')) if status==429 else 0
                error = AIError(code,message,status in (408,429,500,502,503,504),delay)
                error.http_status = status
                error.quota = self.telemetry.quota
                error.model_limit = False
                if provider=='openrouter' and status==429 and payload and not error.quota:
                    try:
                        error_data=json.loads(response.read(8193))
                        metadata=error_data.get('error',{}).get('metadata',{})
                        # OpenRouter documents provider_code for upstream limits.
                        error.model_limit=(isinstance(metadata,dict) and
                                           metadata.get('provider_code') in (429,'429'))
                    except (ValueError,AttributeError,TypeError,OSError):
                        pass
                raise error
            cap = 4_000_000 if path.endswith('/models') else 128_000
            data = response.read(cap + 1)
            cancelled(cancel)
            if len(data) > cap:
                raise AIError('AI_RESPONSE_LIMIT', 'Ответ провайдера превышает допустимый размер.')
            try:
                reply = json.loads(data)
                # Reject echoed credentials even if the response encodes punctuation.
                if key and len(key)>=8 and key in json.dumps(reply,ensure_ascii=False):
                    raise AIError('AI_PROVIDER_ERROR', 'Провайдер вернул недопустимое содержимое.')
                return reply
            except (ValueError, UnicodeError):
                raise AIError('AI_INVALID_OUTPUT', 'Провайдер вернул некорректный JSON.') from None
        except DataError as exc:
            exc.stage=stage
            raise
        except Exception as exc:
            cancelled(cancel)
            if time.monotonic() >= deadline or isinstance(exc, (TimeoutError, socket.timeout)):
                error=AIError('AI_TIMEOUT','Время ожидания модели истекло.',True)
            else:
                error=AIError('AI_UNAVAILABLE','Соединение с провайдером прервано или недоступно.',True)
            error.stage=stage
            raise error from None
        finally:
            done.set()
            if response is not None:
                response.close()
            conn.close()
            watcher.join(.3)


def free_models(response):
    result = []
    raw = response.get('data') if isinstance(response, dict) else None
    for model in raw if isinstance(raw,list) else ():
        try:
            model_id = model['id']
            pricing = model['pricing']
            architecture = model['architecture']
            # A suffix alone is insufficient. Any unknown/nonzero price fails closed.
            if (not isinstance(model_id, str) or not model_id.endswith(':free') or len(model_id) > 200 or
                not {'prompt', 'completion'} <= set(pricing) or
                any(not Decimal(str(value)).is_finite() or Decimal(str(value)) != 0 for value in pricing.values()) or
                'text' not in architecture['input_modalities'] or 'text' not in architecture['output_modalities'] or
                type(model['context_length']) is not int or model['context_length'] < 8192 or
                model.get('expiration_date') is not None or
                ('endpoints' in model and '/api/v1/chat/completions' not in model['endpoints'])):
                continue
            params = model.get('supported_parameters', [])
            if not isinstance(params, list) or 'max_tokens' not in params:
                continue
            endpoint = model.get('top_provider')
            endpoint = endpoint if isinstance(endpoint, dict) else {}
            maximum = endpoint.get('max_completion_tokens')
            endpoint_context = endpoint.get('context_length')
            context = model['context_length']
            if type(endpoint_context) is int and endpoint_context > 0:
                context = min(context,endpoint_context)
            result.append({'id': model_id, 'name': str(model.get('name', model_id))[:200], 'context': context,
                           'outputCap': maximum if type(maximum) is int and maximum > 0 else None,
                           'parameters': [p for p in params if isinstance(p,str)], 'free': True})
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
    return result


def local_models(response):
    result = []
    raw = response.get('models') if isinstance(response,dict) else None
    for model in raw if isinstance(raw,list) else ():
        if not isinstance(model,dict):
            continue
        name = model.get('name', '')
        if (isinstance(name, str) and 0 < len(name) <= 200 and not any(c in name for c in '\r\n') and
            not any(t in name.lower() for t in (':cloud', '-cloud', '://')) and
            not model.get('remote_host') and not model.get('remote_model') and
            isinstance(model.get('size'), int) and model['size'] > 0):
            result.append({'id': name, 'name': name, 'size': model['size'], 'digest': str(model.get('digest', ''))[:100]})
    return result[:200]


class Providers:
    def __init__(self, transport=None, key=None, vault=None):
        self.transport = transport or Transport()
        self._key = key or (lambda: os.environ.get('OPENROUTER_API_KEY', ''))
        self.vault = vault
        self.config = {}
        self.custom_catalog_verified = False

    def _request(self, provider, path, payload, cancel, key=None, timeout=20):
        endpoint=self.config.get(provider+'Endpoint')
        if provider=='custom' and not endpoint:
            raise AIError('AI_ENDPOINT','Укажите Base URL совместимого API.')
        if endpoint:
            return self.transport.request(provider,path,payload,cancel,key,timeout,endpoint=endpoint)
        return self.transport.request(provider,path,payload,cancel,key,timeout)

    def _keys(self):
        keys = self.vault.read() if self.vault else {}
        if not isinstance(keys,dict) or any(p not in CLOUD or not isinstance(k,str) for p,k in keys.items()):
            raise AIError('AI_AUTH','Хранилище ключей имеет неизвестный формат.')
        return keys

    def key_state(self):
        try:
            keys = self._keys()
        except DataError:
            return dict.fromkeys(CLOUD,'locked')
        return {provider: 'stored' if keys.get(provider) else
                'environment' if provider=='openrouter' and provider not in keys and self._key() else 'missing'
                for provider in CLOUD}

    def configured(self):
        return self.key_state()['openrouter'] in ('stored','environment')

    def save_key(self, provider, value):
        keys = self._keys()
        if not value and provider!='openrouter':
            keys.pop(provider, None)
        else:
            keys[provider] = value  # Explicit deletion disables the legacy environment key.
        self.vault.write(keys) if keys else self.vault.clear()

    def _checked_key(self, provider):
        try:
            keys = self._keys()
        except DataError:
            raise AIError('AI_AUTH','Хранилище ключей недоступно для текущего пользователя Windows.') from None
        key = keys[provider] if provider in keys else self._key() if provider=='openrouter' else ''
        if not key and provider not in ('omniroute','custom'):
            raise AIError('AI_KEY_MISSING', 'Сохраните API-ключ провайдера.')
        if any(ord(c)<33 or ord(c)>126 for c in key):
            raise AIError('AI_AUTH', 'Проверьте формат API-ключа провайдера.')
        return key

    def verify_openrouter_key(self,cancel):
        reply=self.transport.request('openrouter','/api/v1/key',None,cancel,self._checked_key('openrouter'))
        if not isinstance(reply,dict) or not isinstance(reply.get('data'),dict):
            raise AIError('AI_INVALID_OUTPUT','Не удалось подтвердить авторизацию OpenRouter.')
        return reply['data']

    def check(self, provider, cancel):
        if provider=='openrouter':
            self.verify_openrouter_key(cancel)
        return self.discover(provider,cancel)

    def catalog(self, provider, cancel):
        if provider=='openrouter':
            account = self.verify_openrouter_key(cancel)
            reply = self.transport.request(provider,'/api/v1/models',None,cancel)
            raw = reply.get('data') if isinstance(reply,dict) else None
            if not isinstance(raw,list) or not raw:
                raise AIError('AI_INVALID_OUTPUT','OpenRouter не вернул каталог моделей.')
            free = {row['id']:row for row in free_models(reply)}
            identifiers={}
            for row in raw:
                if isinstance(row,dict) and isinstance(row.get('id'),str):
                    identifiers[row['id']]=identifiers.get(row['id'],0)+1
            models = []
            for row in raw:
                if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not 0<len(row['id'])<=200:
                    continue
                if identifiers[row['id']]!=1 or any(ord(c)<33 or ord(c)>126 for c in row['id']):
                    continue
                architecture=row.get('architecture')
                if (not isinstance(architecture,dict) or
                    any(not isinstance(architecture.get(f'{direction}_modalities'),list)
                        or 'text' not in architecture[f'{direction}_modalities'] for direction in ('input','output'))):
                    continue
                model = row['id']
                raw_prices = row.get('pricing')
                prices = {}
                if isinstance(raw_prices,dict):
                    for key, value in raw_prices.items():
                        if key not in ('prompt','completion','request','image','audio','web_search','internal_reasoning','input_cache_read','input_cache_write'):
                            prices['unknown']='1'
                            continue
                        try:
                            amount=Decimal(str(value))
                            if amount.is_finite() and amount>=0 and len(str(value))<=32:
                                prices[key]=str(value)
                        except InvalidOperation:
                            prices['unknown']='1'
                base = free.get(model, {'id':model,'name':str(row.get('name',model))[:200],
                    'context':row['context_length'] if type(row.get('context_length')) is int and row['context_length']>0 else None,
                    'parameters':[p for p in row.get('supported_parameters',[]) if isinstance(p,str)][:30]
                        if isinstance(row.get('supported_parameters'),list) else []})
                billed=any(Decimal(prices.get(key,'0'))>0 for key in ('prompt','completion','request'))
                models.append({**base,'price':prices or None,'freeAccess':'zero_price' if model in free
                               else 'paid' if billed and 'unknown' not in prices else 'unverified'})
            if not models:
                raise AIError('AI_INVALID_OUTPUT','Каталог OpenRouter повреждён.')
            # Keep verified models first when the catalog is larger than the storage cap.
            models.sort(key=lambda m:m['freeAccess']!='zero_price')
            daily=account.get('free_model_daily_requests')
            remaining=daily.get('remaining') if isinstance(daily,dict) else None
            return models[:500], remaining if type(remaining) is int and remaining>=0 else None
        models=self.discover(provider,cancel)
        access='local' if provider=='ollama' else 'gateway_unverified' if provider=='omniroute' else 'account_unverified'
        return [{**row,'price':None,'freeAccess':access} for row in models], None

    def discover(self, provider, cancel):
        if provider == 'openrouter':
            return free_models(self.transport.request(provider, '/api/v1/models', None, cancel))
        if provider == 'ollama':
            reply=self.transport.request(provider,'/api/tags',None,cancel)
            if not isinstance(reply,dict) or not isinstance(reply.get('models'),list):
                raise AIError('AI_INVALID_OUTPUT','Ollama не вернула список моделей.')
            return local_models(reply)
        try:
            reply=self._request(provider,CLOUD[provider][1]+'/models',None,cancel,self._checked_key(provider))
        except AIError as exc:
            if provider!='custom' or getattr(exc,'http_status',None) not in (404,405) or not self.config.get('customModel'):
                raise
            # The server did not advertise a catalog; this entry remains manually configured.
            reply={'data':[{'id':self.config['customModel']}]}
            self.custom_catalog_verified=False
        else:
            if provider=='custom':
                self.custom_catalog_verified=True
        if not isinstance(reply,dict) or not isinstance(reply.get('data'),list):
            raise AIError('AI_INVALID_OUTPUT','Провайдер не вернул список моделей.')
        models=[]
        for row in reply['data']:
            model=row.get('id') if isinstance(row,dict) else None
            if not isinstance(model,str) or not 0<len(model)<=200 or any(ord(c)<33 or ord(c)>126 for c in model):
                continue
            if any(word in model.lower() for word in ('embed','whisper','guard','speech','tts','audio','image','vision','realtime','transcri')):
                continue
            if provider=='groq' and (row.get('active') is False or not model.startswith(
                    ('openai/gpt-oss-','llama-','meta-llama/','qwen/','moonshotai/','meta-models/'))):
                continue
            if provider=='gemini' and not model.removeprefix('models/').startswith('gemini-'):
                continue
            models.append({'id':model,'name':model,'free':False,
                           'context':row['context_window'] if type(row.get('context_window')) is int and row['context_window']>0 else None,
                           'outputCap':row['max_completion_tokens'] if provider=='groq'
                               and type(row.get('max_completion_tokens')) is int and row['max_completion_tokens']>0 else None,
                           'parameters':['json_object'] if provider=='groq' else []})
        if provider=='custom' and self.config.get('customModel') and not any(m['id']==self.config['customModel'] for m in models):
            models.insert(0,{'id':self.config['customModel'],'name':self.config['customModel'],'parameters':[]})
        if provider=='custom':
            models=[{**row,'context':self.config.get('customContext') or row.get('context'),
                     'outputCap':self.config.get('customOutput') or None} for row in models]
        return models[:200]

    def analyze(self, provider, model, item, cancel, before_send):
        from ..content import ai_permitted
        if not ai_permitted(item):
            raise AIError('AI_SOURCE_RESTRICTED','Для этого Telegram-источника доступно чтение без AI.')
        chosen = item.get('_catalog_model') if provider=='openrouter' else None
        paid = bool(item.get('_paid_route'))
        if not (isinstance(chosen,dict) and chosen.get('id')==model
                and chosen.get('fresh') is True and (verified_zero(chosen) or paid and priced_route(chosen))):
            chosen = None
        if paid and not chosen:
            raise AIError('AI_MONEY_LIMIT','Цена маршрута больше не подтверждена.')
        if not chosen:
            models = self.discover(provider, cancel)
            chosen = next((m for m in models if m['id'] == model), None)
        if not chosen:
            message={
                'openrouter': 'Выбранная модель не подтверждена как бесплатная.',
                'ollama': 'Выбранная модель не установлена в Ollama.',
            }.get(provider, 'Выбранная модель или комбо отсутствует в каталоге провайдера.')
            raise AIError('AI_MODEL_BLOCKED', message+' Обновите список.')
        from .output import GROQ_SCHEMA_MODELS, budget_plan, response_fields
        pipeline = bool(item.get('_pipeline'))
        remote = provider in CLOUD
        details = self.transport.request('ollama','/api/show',{'model':model},cancel) if pipeline and not remote else {}
        details = details if isinstance(details,dict) else {}
        capabilities = details.get('capabilities')
        if pipeline and not remote and isinstance(capabilities,list) and 'embedding' in capabilities and 'completion' not in capabilities:
            raise AIError('AI_OUTPUT_UNSUPPORTED','Локальная модель не поддерживает генерацию текста.')
        prompt, schema, native, plan = budget_plan(provider,model,chosen,details,item)
        payload = {'model': model, 'messages': prompt, 'stream': False}
        key = self._checked_key(provider) if remote else None
        budget = plan['outputBudget']
        if remote:
            payload['max_completion_tokens' if provider=='groq' else 'max_tokens'] = budget
            if provider=='gemini':
                payload['model']=model.removeprefix('models/')
            if provider=='openrouter':
                caps=price_caps(chosen) if paid else {'prompt':0,'completion':0,'request':0}
                payload['provider']={'allow_fallbacks': False, 'max_price': caps}
                params=chosen.get('parameters',[])
                if 'temperature' in params:
                    payload['temperature']=.1
                if 'reasoning' in params:
                    payload['reasoning']={'effort':'low','exclude':True}
                if native or 'response_format' in params or 'reasoning' in params:
                    payload['provider']['require_parameters']=True
                if not native and 'response_format' in params:
                    payload['response_format']={'type':'json_object'}
            elif provider=='groq':
                if model in GROQ_SCHEMA_MODELS:
                    payload['reasoning_effort']='low'
                if not native:
                    payload['response_format']={'type':'json_object'}
            if native:
                payload['response_format']={'type':'json_schema','json_schema':{
                    'name':'tg_radar_analysis','strict':True,'schema':schema}}
        else:
            payload.update(keep_alive='5m' if pipeline else 0, options={
                'temperature': .1, 'num_ctx': plan['contextLimit'] if pipeline else 4096, 'num_predict':budget})
            if native or not pipeline:
                payload['format']=schema
            thinking=details.get('thinking')
            values=thinking.get('values',[]) if isinstance(thinking,dict) else []
            if isinstance(values,list) and any(v is False for v in values):
                payload['think']=False
        cancelled(cancel)
        if item.get('_output_plan'):
            item['_output_plan'](plan)
        if paid:
            quote=worst_case_cost(chosen,budget)
            account=self.verify_openrouter_key(cancel)
            limit=usd_amount(account.get('limit'))
            remaining=usd_amount(account.get('limit_remaining'))
            if (quote is None or limit is None or remaining is None or remaining<quote
                    or limit>Decimal(item['_paid_route'])/100 or account.get('limit_reset') is not None
                    or account.get('include_byok_in_limit') is not True):
                raise AIError('AI_MONEY_LIMIT','Для платного Auto нужен ключ OpenRouter с постоянным ограниченным лимитом и включённым учётом BYOK.')
            before_send(str(quote))
        else:
            before_send()
        path = CLOUD[provider][1]+'/chat/completions' if remote else '/api/chat'
        try:
            response = self._request(provider,path,payload,cancel,key,90 if remote else ollama_timeout(model))
            if not isinstance(response,dict):
                raise ValueError()
            if response.get('error'):
                error_code = response['error'].get('code') if isinstance(response['error'], dict) else None
                if error_code in (401, 403):
                    raise AIError('AI_AUTH', 'Проверьте ключ и разрешения провайдера.')
                if error_code == 402:
                    raise AIError('AI_BILLING','Провайдер требует оплату. Проверьте тариф и баланс.')
                if error_code == 429:
                    raise AIError('AI_RATE_LIMIT','Провайдер ограничил запросы.',True)
                raise AIError('AI_PROVIDER_ERROR', 'Провайдер не завершил анализ.', error_code in (408, 500, 502, 503, 504))
            if item.get('_phase_callback'):
                item['_phase_callback']('validating')
            return response_fields(response,provider,model,plan)
        except DataError as exc:
            if not getattr(exc,'diagnostics',None):
                exc.diagnostics={**plan,'requestedModel':model,'json':'not_checked','schema':'not_checked'}
            raise
        except (KeyError, IndexError, TypeError, ValueError):
            raise AIError('AI_OUTPUT_EMPTY' if pipeline else 'AI_INVALID_OUTPUT',
                          'Провайдер не вернул завершённый ответ анализа.') from None
