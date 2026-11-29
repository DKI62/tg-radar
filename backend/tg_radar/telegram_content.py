"""Lossless Telegram text/caption and album mapping into the existing Entry contract."""
import re
from .sources.parsers import Entry


def timestamp(value):
    return value.isoformat() if value else None


def message_record(message):
    forward = getattr(message, 'fwd_from', None)
    media = getattr(message, 'media', None)
    entities=[]
    for entity in getattr(message,'entities',None) or []:
        value={'type':type(entity).__name__,'offset':entity.offset,'length':entity.length}
        if getattr(entity,'url',None) and entity.url.startswith('https://'):value['url']=entity.url
        if getattr(entity,'language',None):value['language']=entity.language
        entities.append(value)
    # Telegram objects/access hashes are deliberately not serialized.
    return {'id': message.id, 'text': getattr(message, 'message', '') or '',
            'date': timestamp(message.date), 'editedAt': timestamp(getattr(message, 'edit_date', None)),
            'groupedId': str(message.grouped_id) if getattr(message, 'grouped_id', None) else None,
            'mediaType': type(media).__name__ if media else None,
            'entities':entities,
            'protected': bool(getattr(message, 'noforwards', False)),
            'forward': {'date': timestamp(getattr(forward, 'date', None)),
                        'channelPost': getattr(forward, 'channel_post', None),
                        'author': getattr(forward, 'post_author', None),
                        'channelId': getattr(getattr(forward,'from_id',None),'channel_id',None)} if forward else None}


def post_entry(channel_id, channel_name, username, messages, ai_allowed=False):
    records = sorted(messages, key=lambda x: x['id'])
    first = records[0]
    texts = list(dict.fromkeys(x['text'] for x in records if x['text']))
    text = '\n\n'.join(texts)
    link_only = bool(text.strip()) and not re.sub(r'https?://\S+|t\.me/\S+|\s+', '', text).strip()
    meaningful = bool(text.strip()) and not link_only
    url = f"https://t.me/{username}/{first['id']}" if username else f"https://t.me/c/{channel_id}/{first['id']}"
    group = first.get('groupedId')
    identity = f'telegram:{channel_id}:album:{group}' if group else f"telegram:{channel_id}:{first['id']}"
    title = next((line.strip() for line in text.splitlines() if line.strip()), '')[:160]
    if not title or link_only:
        title = f"{channel_name} · {'Альбом' if group else 'Публикация'} #{first['id']}"
    metadata = {'channelId': channel_id, 'channelName': channel_name, 'username': username,
                'messageId': first['id'], 'messageIds': [x['id'] for x in records],
                'groupedId': group, 'messages': records, 'linkOnly': link_only,
                'aiAllowed': bool(ai_allowed and meaningful and not any(x.get('protected') or x.get('forward') for x in records))}
    content = {'normalized': text, 'raw_metadata': {'messages': records}, 'preview': text[:700],
               'ai_excerpt': text[:3200] if meaningful else '', 'source': 'telegram_message',
               'availability': 'full_text' if meaningful else 'link_only' if link_only else 'metadata_only',
               'quality': 'substantive' if meaningful else 'thin', 'truncated': False,
               'language': 'ru' if re.search('[А-Яа-я]', text) else 'unknown',
               'references': [{'id': 'source:0', 'url': url}]}
    return Entry(identity, title, url, text[:700] if meaningful else '', first['date'],
                 max((x['editedAt'] for x in records if x.get('editedAt')), default=None),
                 channel_name, (), metadata, content)


def merge_album(record, previous, settings):
    old = previous.get('telegram') or {}
    if not record.metadata.get('groupedId') or old.get('groupedId') != record.metadata['groupedId']:
        return record
    messages = {x['id']: x for x in old.get('messages', [])}
    messages.update({x['id']: x for x in record.metadata['messages']})
    return post_entry(record.metadata['channelId'], record.metadata['channelName'], record.metadata['username'],
                      list(messages.values()), settings.get('aiAllowed', False))
