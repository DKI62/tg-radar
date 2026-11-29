"""Catalog metadata and strict routing policy. No requests or pricing guesses."""
from datetime import datetime, timedelta, timezone
import re
from decimal import Decimal, InvalidOperation, ROUND_UP

TTL = 86400
REFRESH_INTERVAL = 60
LEVELS = ('A', 'B', 'C')
METRICS = ('classification', 'relevance', 'json', 'russian', 'explanation')


def model_key(provider, model):
    return provider + ':' + model


def level(policy):
    if policy.get('level') in LEVELS:
        return policy['level']
    scores = policy.get('scores', {})
    if all(metric in scores for metric in METRICS):
        # JSON errors cannot be compensated for by fluent prose.
        if scores['json'] < 60:
            return 'C'
        average = sum(scores[metric] for metric in METRICS) / len(METRICS)
        return 'A' if average >= 85 and scores['json'] >= 90 else 'B' if average >= 65 else 'C'
    return 'B'


def active_hold(health, provider, model, now):
    matches = [health.get(key) for key in (
        'connection:' + provider, 'quota:' + provider, 'provider:' + provider,
        'model:' + model_key(provider, model))]
    return [entry for entry in matches if entry and
            (entry.get('until') is None or entry['until'] > now)]


def verified_zero(entry):
    prices = entry.get('price')
    model = entry.get('id')
    if (entry.get('freeAccess')!='zero_price' or not isinstance(model,str) or not model.endswith(':free')
            or not isinstance(prices,dict) or not {'prompt','completion'} <= prices.keys()):
        return False
    try:
        return all(Decimal(str(value)).is_finite() and Decimal(str(value))==0 for value in prices.values())
    except (ValueError,InvalidOperation):
        return False


def usd_amount(value):
    try:
        amount=Decimal(str(value))
        return amount if amount.is_finite() and 0 <= amount <= 100000 else None
    except InvalidOperation:
        return None


def priced_route(entry):
    prices=entry.get('price') or {}
    return (entry.get('provider')=='openrouter' and entry.get('freeAccess')=='paid' and isinstance(prices,dict)
            and type(entry.get('context')) is int and 8192<=entry['context']<=2000000
            and 'max_tokens' in entry.get('parameters',()) and 'reasoning' not in entry.get('parameters',())
            and {'prompt','completion','request'}<=prices.keys() and all(usd_amount(v) is not None for v in prices.values())
            and all(Decimal(str(v))==0 for k,v in prices.items() if k not in ('prompt','completion','request')))


def price_caps(entry):
    prices=entry['price']
    return {**{key:str(Decimal(str(prices[key]))*1000000) for key in ('prompt','completion')},
            'request':str(prices['request']),'image':0}


def worst_case_cost(entry, output):
    if not priced_route(entry): return None
    prices=entry['price']
    # Reserve the entire advertised context plus output and a fee margin, regardless of the prompt estimate.
    amount=(Decimal(str(prices['prompt']))*entry['context']+Decimal(str(prices['completion']))*output
            +Decimal(str(prices['request'])))*Decimal('1.10')
    return amount.quantize(Decimal('0.000001'),rounding=ROUND_UP)


def rank_models(entries, settings, health, now):
    choices = []
    favorite = (settings['openrouterModel'], settings['openrouterFallback'])
    for entry in entries:
        provider, model = entry.get('provider'), entry.get('id')
        free=verified_zero(entry)
        paid=(settings.get('mode')=='budget' and settings.get('paidOpenRouter') and priced_route(entry)
              and all(settings.get(key,0)>0 for key in ('moneyPerDay','moneyTotal','moneyPerItem')))
        if (provider != 'openrouter' or provider not in settings['enabledCloud']
                or not (free or paid) or not settings['consent']
                or not isinstance(model, str) or not entry.get('fresh')):
            continue
        policy = settings['modelPolicy'].get(model_key(provider, model), {})
        grade = level(policy)
        if (policy.get('excluded') or LEVELS.index(grade) > LEVELS.index(settings['minimumQuality'])
                or active_hold(health, provider, model, now)):
            continue
        quality = sum(policy.get('scores', {}).values())
        pinned = policy.get('pinned', model in favorite)
        preference = favorite.index(model) if model in favorite else len(favorite)
        preset=settings.get('priorityPreset')
        cost=worst_case_cost(entry,4096) if not free and preset=='economy' else Decimal(0)
        duration=entry.get('lastDurationMs') if preset=='balance' else 0
        duration=duration if type(duration) is int and duration>=0 else 10**9
        choices.append(((not free, cost, LEVELS.index(grade), not pinned, duration, -quality, preference,
                         'response_format' not in entry.get('parameters', ()),
                         -(entry.get('context') or 0), model), (provider, model)))
    return [route for _, route in sorted(choices)]


def midnight_utc(now):
    return (datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            + timedelta(days=1)).timestamp()


def quota_headers(provider, header, now):
    """Read only documented request quotas and their documented time formats."""
    name = 'x-ratelimit-remaining-requests' if provider == 'groq' else 'x-ratelimit-remaining'
    if provider not in ('groq', 'openrouter'):
        return {}
    remaining = header(name)
    if not isinstance(remaining, str) or not re.fullmatch(r'[0-9]{1,10}', remaining):
        return {}
    raw = header('x-ratelimit-reset-requests' if provider == 'groq' else 'x-ratelimit-reset')
    until = None
    if isinstance(raw, str):
        if provider == 'openrouter' and re.fullmatch(r'[0-9]{13}', raw):
            until = int(raw) / 1000
        elif provider == 'groq':
            parts = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?', raw)
            if parts and any(parts.groups()):
                h, m, s = (float(x or 0) for x in parts.groups())
                until = now + h * 3600 + m * 60 + s
    return {'remaining': int(remaining), 'resetAt': until if until and now < until <= now + 86400 else None,
            'observedAt': now}
