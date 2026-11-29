"""Response contract and bounded generation budgets for the shared executor."""
import hashlib
import json
import re

from ..database import DataError
from . import intelligence_contract as analyst
from .contracts import SCHEMA, messages, validate_result


GROQ_SCHEMA_MODELS = {
    'openai/gpt-oss-20b': (131072, 65536),
    'openai/gpt-oss-120b': (131072, 65536),
    'qwen/qwen3.8-27b': (131072, 16384),
}


def positive_int(value):
    return value if type(value) is int and value > 0 else None


def grow_output_budget(limit):
    return limit + max(512, limit // 2)


def observed_budgets(model, provider, item):
    """Use durable article results and recent, route-scoped response observations."""
    observations = [
        (row, row['diagnostics'])
        for row in (*item.get('_output_saved', ()), *item.get('_output_history', ()))
        if row.get('provider') == provider and (row.get('diagnostics') or {}).get('requestedModel') == model
    ]
    actual_by_profile = {}
    if provider == 'omniroute':
        for row, usage in observations:
            if row.get('itemId') == item['id'] and usage.get('actualModel'):
                actual_by_profile[usage.get('profile')] = usage['actualModel']
    budgets = {}
    for row, usage in observations:
        profile = usage.get('profile')
        if profile not in ('lean', 'compact', 'full'):
            continue
        same_article = row.get('itemId') == item['id']
        # A combo can switch models. Keep the article's own floor, and use
        # other articles as evidence only for the last observed target.
        actual = actual_by_profile.get(profile)
        if not same_article and actual and usage.get('actualModel') != actual:
            continue
        limit = positive_int(usage.get('outputBudget')) or 0
        target = 0
        if row.get('status') == 'success':
            # Provider completion counts include reasoning. Use the larger count
            # when the gateway only reports reasoning separately.
            spent = max(positive_int(usage.get(key)) or 0
                        for key in ('completion_tokens', 'eval_count', 'reasoning_tokens'))
            target = max(spent + 512 if spent else 0, limit if same_article else 0)
        elif same_article and row.get('code') == 'AI_OUTPUT_TRUNCATED' and limit:
            target = grow_output_budget(limit)
        budgets[profile] = max(budgets.get(profile, 0), target)
    return budgets


def budget_plan(provider, model, chosen, details, item):
    parameters = chosen.get('parameters', [])
    local = provider == 'ollama'
    direct_groq = GROQ_SCHEMA_MODELS.get(model) if provider == 'groq' else None
    context = positive_int(chosen.get('context'))
    output_cap = positive_int(chosen.get('outputCap'))
    if direct_groq:
        context = min(context or direct_groq[0], direct_groq[0])
        output_cap = min(output_cap or direct_groq[1], direct_groq[1])
    if local:
        info = details.get('model_info') if isinstance(details.get('model_info'), dict) else {}
        context = min([6144] + [value for key, value in info.items()
                               if key.endswith('.context_length') and positive_int(value)])
    # Gateway discovery verifies model identity only. It does not identify the target of a combo.
    if provider == 'omniroute':
        context = output_cap = None
    native_schema = bool(direct_groq or provider == 'openrouter' and 'structured_outputs' in parameters)
    local_schema = local and 'completion' in (details.get('capabilities') or ())
    thinking = details.get('thinking')
    thinking_values = thinking.get('values') if isinstance(thinking, dict) else None
    local_reasoning = (local and 'thinking' in (details.get('capabilities') or ())
                       and (not isinstance(thinking_values, list) or not any(v is False for v in thinking_values)))
    reasoning = bool(direct_groq or 'reasoning' in parameters or local_reasoning)
    previous = item.get('_output_previous') or {}
    retry = item.get('_output_retry') or {}
    pipeline = bool(item.get('_pipeline'))
    full_capable = native_schema and context is not None and context >= 8192 and (output_cap or 0) >= 3072
    profile = 'legacy'
    if pipeline and item.get('_lean'):
        profile = 'lean'
    elif pipeline:
        profile = 'full' if (item.get('_detailed') or full_capable) and previous.get('preferCompact') is not True else 'compact'
        if retry.get('profile') == 'full' and retry.get('outputBudget', 0) >= (output_cap or 6144):
            profile = 'compact'
    ceiling = min(output_cap or 6144, 3072 if local else 6144)
    for candidate in ('full', 'compact') if profile == 'full' else (profile,):
        schema = analyst.output_schema(candidate) if pipeline else SCHEMA
        native = native_schema or local_schema
        target = 4096 if candidate == 'full' else 3072 if reasoning or provider == 'omniroute' else 1600
        if candidate == 'lean':
            target = 2304 if provider == 'omniroute' else 1800 if reasoning else 768
        if candidate == 'legacy':
            target = 1400 if local else 1600
        target = max(target, previous.get('budgets', {}).get(candidate, 0))
        if retry.get('profile') == candidate:
            target = max(target, grow_output_budget(retry['outputBudget']))
        excerpts = (3200, 1800, 1000) if pipeline and context else (3200,)
        for source_budget in excerpts:
            prompt = (analyst.messages(item, candidate, native=native, source_budget=source_budget)
                      if pipeline else messages(item))
            # Tokenizers vary. Budget UTF-8 text, framing and any separate schema conservatively.
            wire = json.dumps([prompt, schema if native else None], ensure_ascii=False, separators=(',', ':')).encode()
            shape = hashlib.sha256(wire).hexdigest()
            counts = [retry]
            counts.extend(row.get('diagnostics') or {} for row in item.get('_output_saved', ())
                          if row.get('provider') == provider)
            measured = [entry.get('prompt_tokens') or entry.get('prompt_eval_count')
                        for entry in counts if entry.get('requestShape') == shape and
                        entry.get('requestedModel') == model]
            estimated_input = max((len(wire) + 2)//3 + 256, *(positive_int(value) or 0 for value in measured), 0)
            limit = min(ceiling, context - estimated_input if context else ceiling)
            minimum = {'full': 2800, 'compact': 900, 'lean': 400, 'legacy': 600}[candidate]
            if limit >= minimum and (limit >= target or source_budget == excerpts[-1]):
                budget = min(target, limit)
                if retry and retry.get('profile') == candidate and budget <= retry['outputBudget']:
                    continue
                return prompt, schema, native, {'profile': candidate, 'outputBudget': budget,
                    'contextLimit': context, 'maxModelOutput': output_cap, 'inputTokenEstimate': estimated_input,
                    'sourceBudget': source_budget, 'requestShape': shape, 'promptBytes': len(wire),
                    'reasoningAllowance': reasoning or provider == 'omniroute'}
    raise DataError('AI_OUTPUT_CONTEXT', 'Контекст модели слишком мал для безопасного структурированного анализа.')


def response_fields(response, provider, requested, plan):
    """Read only final content and bounded, non-sensitive response metadata."""
    remote = provider != 'ollama'
    diagnostics = {**plan, 'requestedModel': requested, 'responseReceived': True, 'json': 'not_checked', 'schema': 'not_checked'}
    usage = response.get('usage') if isinstance(response.get('usage'), dict) else {}
    counts = usage if remote else response
    keys = ('prompt_tokens','completion_tokens','total_tokens') if remote else ('prompt_eval_count','eval_count')
    for key in keys:
        if type(counts.get(key)) is int and 0 <= counts[key] <= 1000000:
            diagnostics[key] = counts[key]
    for details in (usage.get('completion_tokens_details'), usage, response):
        reasoning = details.get('reasoning_tokens') if isinstance(details, dict) else None
        if type(reasoning) is int and 0 <= reasoning <= 1000000:
            diagnostics['reasoning_tokens'] = reasoning
            break
    actual = response.get('model')
    if (isinstance(actual, str) and 0 < len(actual) <= 200 and all(33 <= ord(c) <= 126 for c in actual)
            and (provider != 'omniroute' or actual != requested)):
        diagnostics['actualModel'] = actual
    choices = response.get('choices')
    choice = choices[0] if remote and isinstance(choices, list) and choices else response if not remote else None
    reason = choice.get('finish_reason' if remote else 'done_reason') if isinstance(choice, dict) else None
    diagnostics['finishReason'] = (reason if reason in ('stop','length','content_filter','tool_calls','function_call','error',
                                                         'load','unload','cancelled') else 'unknown' if reason is not None else None)
    spent = max(diagnostics.get('completion_tokens', 0), diagnostics.get('eval_count', 0),
                diagnostics.get('reasoning_tokens', 0))
    at_limit = spent >= plan['outputBudget']

    def fail(code, message):
        from .providers import AIError
        error = AIError(code if plan['profile'] != 'legacy' else 'AI_INVALID_OUTPUT', message)
        error.stage = 'validation'
        error.diagnostics = diagnostics
        raise error

    if not isinstance(choice, dict):
        fail('AI_OUTPUT_EMPTY', 'Провайдер не вернул вариант ответа.')
    if reason == 'length':
        fail('AI_OUTPUT_TRUNCATED', 'Модель достигла лимита ответа до завершения JSON.')
    if reason not in (None, 'stop') or not remote and response.get('done') is not True:
        fail('AI_OUTPUT_FINISH', 'Провайдер прервал генерацию структурированного ответа.')
    message = choice.get('message')
    if not isinstance(message, dict) or message.get('refusal') or message.get('tool_calls'):
        fail('AI_OUTPUT_FINISH', 'Модель не вернула итоговый текст анализа.')
    content = message.get('content')
    if isinstance(content, list) and content and all(isinstance(part, dict) and part.get('type') == 'text'
            and isinstance(part.get('text'), str) for part in content):
        content = ''.join(part['text'] for part in content)
    if not isinstance(content, str) or not content.strip():
        if at_limit and reason is None:
            fail('AI_OUTPUT_TRUNCATED', 'Ответ пуст, и расход достиг лимита. Вероятен обрыв генерации.')
        fail('AI_OUTPUT_EMPTY', 'Модель не вернула итоговый текст JSON.')
    try:
        decoded = analyst.decode(content)
    except (ValueError, RecursionError) as exc:
        diagnostics['json'] = 'invalid'
        if at_limit and reason is None and isinstance(exc, json.JSONDecodeError):
            fail('AI_OUTPUT_TRUNCATED', 'JSON некорректен, и расход достиг лимита. Вероятен обрыв генерации.')
        fail('AI_OUTPUT_JSON', 'Модель вернула некорректный JSON.')
    diagnostics['json'] = 'valid'
    if not isinstance(decoded, dict):
        diagnostics['schema'] = 'invalid'
        diagnostics['schemaIssue'] = analyst.schema_issue(decoded, SCHEMA)
        fail('AI_OUTPUT_SCHEMA', 'Ожидается объект JSON.')
    try:
        if plan['profile'] == 'legacy':
            if issue := analyst.schema_issue(decoded, SCHEMA):
                diagnostics['schemaIssue'] = issue
            result = validate_result(json.dumps(decoded,ensure_ascii=False))
        else:
            if plan['profile'] == 'lean' and isinstance(decoded.get('reason'), str):
                reason = decoded['reason']
                limit = analyst.LEAN_SCHEMA['properties']['reason']['maxLength']
                if len(reason) > limit:
                    clean = ' '.join(reason.split())
                    if len(clean) > limit:
                        sentences = re.split(r'(?<=[.!?]) +', clean)
                        clean = ' '.join(dict.fromkeys(sentences))
                    if 0 < len(clean) <= limit:
                        decoded = {**decoded, 'reason': clean}
                        diagnostics['normalizedFields'] = ['reason']
            result = analyst.validate(decoded, plan['profile'])
    except DataError as exc:
        diagnostics['schema'] = 'invalid'
        if issue := getattr(exc, 'schema_issue', None):
            diagnostics['schemaIssue'] = issue
        fail('AI_OUTPUT_SCHEMA', 'Ответ модели не соответствует схеме анализа.')
    diagnostics['schema'] = 'valid'
    return result, diagnostics.get('actualModel', requested), diagnostics
