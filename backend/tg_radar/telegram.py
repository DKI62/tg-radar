"""User-initiated Telegram client on one asyncio loop; no automatic joins or sends."""
import asyncio
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import re
import threading
from .database import DataError
from .service import now, encode, require
from .secure_store import SecretStore
from .sources.adapters import FetchResult
from .sources.network import Response, SourceError, check_cancel
from .telegram_content import message_record, post_entry


class TelegramService:
    def __init__(self, data, vault=None, client_factory=None):
        self.data = data
        self.vault = vault or SecretStore(data.database.path.parent)
        self.factory = client_factory
        self.client = None
        self.secret = None
        self.phone = None
        self.code_hash = None
        self.phase = 'disconnected'
        self.account = None
        self.channels = {}
        self.guard = threading.Lock()
        self.pending = None
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name='TG-Radar-Telegram', daemon=True)
        self.thread.start()

    def state(self):
        with self.data.database.connection() as c:
            selected = {str(json.loads(r['settings'])['channelId']): dict(r) for r in c.execute("SELECT * FROM sources WHERE kind='telegram' AND removed=0")}
        channels = []
        for key, value in list(self.channels.items()):
            source = selected.get(key)
            channels.append({'id': int(key), 'title': value['title'], 'username': value.get('username'),
                             'selected': bool(source and source['enabled']),
                             'aiAllowed': bool(source and json.loads(source['settings']).get('aiAllowed'))})
        return {'phase': self.phase, 'account': self.account, 'channels': channels,
                'available': self.factory is not None or importlib.util.find_spec('telethon') is not None,
                'savedSession': self.vault.path.exists() if hasattr(self.vault, 'path') else bool(self.secret)}

    def _run(self, coroutine, cancel=None, timeout=60):
        finished=threading.Event()
        self.pending=finished
        async def operation():
            try: return await coroutine
            finally: finished.set()
        future = asyncio.run_coroutine_threadsafe(operation(), self.loop)
        try:
            for _ in range(timeout * 5):
                if cancel is not None:
                    check_cancel(cancel)
                try:
                    return future.result(.2)
                except FutureTimeout:
                    continue
            raise DataError('TELEGRAM_TIMEOUT', 'Telegram не ответил. Повторите подключение или сбор.')
        finally:
            if not future.done():
                future.cancel()
                finished.wait(2)

    async def _connect(self):
        if self.client is None:
            self.secret = self.secret or self.vault.read()
            self.channels = dict(self.secret.get('channels', {}))
            require(bool(self.secret.get('apiId') and self.secret.get('apiHash')), 'Введите API ID и API Hash в настройках Telegram.')
            if self.factory:
                self.client = self.factory(self.secret)
            else:
                try:
                    from telethon import TelegramClient
                    from telethon.sessions import StringSession
                except ImportError:
                    raise DataError('TELEGRAM_DEPENDENCY', 'Установите зависимости TG Radar: требуется Telethon 1.45.0.') from None
                self.client = TelegramClient(StringSession(self.secret.get('session', '')), self.secret['apiId'], self.secret['apiHash'],
                                             flood_sleep_threshold=0, request_retries=0, connection_retries=1,
                                             timeout=15, receive_updates=False, device_model='TG Radar Desktop')
        if not self.client.is_connected():
            await self.client.connect()
        return self.client

    async def _authorized(self):
        client = await self._connect()
        if not await client.is_user_authorized():
            self.phase = 'disconnected'
            raise DataError('TELEGRAM_AUTH', 'Подключите Telegram в настройках приложения.')
        self.phase = 'connected'
        return client

    async def _persist(self):
        me = await self.client.get_me()
        self.account = {'name': getattr(me, 'first_name', '') or 'Telegram', 'username': getattr(me, 'username', None)}
        self.secret['session'] = self.client.session.save()
        self.vault.write(self.secret)
        self.phase = 'connected'

    async def _action(self, request):
        action = request['action']
        if action == 'send_code':
            require(set(request) == {'action', 'apiId', 'apiHash', 'phone'})
            require(type(request['apiId']) is int and 0 < request['apiId'] < 2**31, 'API ID должен быть положительным числом.')
            require(isinstance(request['apiHash'], str) and re.fullmatch('[a-fA-F0-9]{32}', request['apiHash']) is not None, 'API Hash должен содержать 32 шестнадцатеричных символа.')
            require(isinstance(request['phone'], str) and re.fullmatch(r'\+[0-9]{7,15}', request['phone']) is not None, 'Введите телефон в международном формате +7…')
            require(self.phase != 'connected', 'Сначала отключите текущий аккаунт.')
            if self.client:
                await self.client.disconnect()
                self.client = None
            self.secret = {'apiId': request['apiId'], 'apiHash': request['apiHash']}
            self.phone = request['phone']
            client = await self._connect()
            sent = await client.send_code_request(self.phone)
            self.code_hash = sent.phone_code_hash
            self.phase = 'code'
        elif action == 'sign_in':
            require(set(request) == {'action', 'code'} and isinstance(request['code'], str) and re.fullmatch(r'[0-9]{3,10}', request['code']) is not None)
            require(self.phase == 'code' and self.phone and self.code_hash, 'Сначала запросите код.')
            try:
                await self.client.sign_in(phone=self.phone, code=request['code'], phone_code_hash=self.code_hash)
            except Exception as exc:
                if type(exc).__name__ == 'SessionPasswordNeededError':
                    self.phase = 'password'
                    return
                raise
            await self._persist()
            self.phone = self.code_hash = None
        elif action == 'password':
            require(set(request) == {'action', 'password'} and isinstance(request['password'], str) and 0 < len(request['password']) <= 256)
            require(self.phase == 'password', 'Telegram не запрашивал пароль 2FA.')
            await self.client.sign_in(password=request['password'])
            await self._persist()
            self.phone = self.code_hash = None
        elif action in ('connect', 'channels'):
            require(set(request) == {'action'})
            client = await self._authorized()
            await self._persist()
            if action == 'channels':
                self.channels = {}
                async for dialog in client.iter_dialogs():
                    entity = dialog.entity
                    if getattr(entity, 'broadcast', False) and not getattr(entity, 'left', False):
                        self.channels[str(entity.id)] = {'id': entity.id, 'title': entity.title,
                            'username': getattr(entity, 'username', None), 'accessHash': str(entity.access_hash)}
                self.secret['channels'] = self.channels
                self.vault.write(self.secret)
        elif action == 'cancel_login':
            require(set(request)=={'action'} and self.phase!='connected')
            if self.client: await self.client.disconnect()
            self.client=self.secret=None
            self.phone=self.code_hash=None
            self.phase='disconnected'
        elif action == 'disconnect':
            require(set(request) == {'action'})
            # Only TG Radar's own encrypted session is used. Revoke it at Telegram too.
            if self.client or self.vault.read():
                client = await self._connect()
                if await client.is_user_authorized():
                    await client.log_out()
                await client.disconnect()
            self.vault.clear()
            self.client = self.secret = self.account = None
            self.phone = self.code_hash = None
            self.channels = {}
            self.phase = 'disconnected'
        elif action == 'select':
            require({'action','channelId','enabled','aiAllowed'} <= set(request) <= {'action','channelId','enabled','aiAllowed','backfillDays'})
            require(type(request['channelId']) is int and type(request['enabled']) is bool and type(request['aiAllowed']) is bool)
            require('backfillDays' not in request or type(request['backfillDays']) is int and request['backfillDays'] in (1,3,7))
            channel = self.channels.get(str(request['channelId']))
            require(channel is not None and self.phase == 'connected', 'Обновите доступные каналы после подключения.')
            self._select(channel, request)
        else:
            raise DataError('INVALID_INPUT', 'Неизвестная операция Telegram.')

    def action(self, request):
        require(isinstance(request, dict) and isinstance(request.get('action'), str))
        require(self.guard.acquire(blocking=False), 'Дождитесь завершения текущей операции Telegram.')
        try:
            require(self.pending is None or self.pending.is_set(),'Предыдущий запрос Telegram ещё отменяется. Повторите через несколько секунд.')
            self._run(self._safe(self._action(request)))
            return self.state()
        finally:
            self.guard.release()

    async def _safe(self, coroutine):
        try:
            return await coroutine
        except DataError:
            raise
        except Exception as exc:
            name = type(exc).__name__
            if name in ('FloodWaitError', 'FloodTestPhoneWaitError'):
                seconds = min(86400, max(1, int(getattr(exc, 'seconds', 60))))
                retry = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
                raise SourceError('rate_limit', f'Telegram просит подождать {seconds} с. Повторите позже.', 429, retry) from None
            messages = {'PhoneCodeInvalidError': 'Неверный код Telegram. Проверьте код и повторите.',
                        'PhoneCodeExpiredError': 'Код истёк. Запросите новый код.',
                        'PasswordHashInvalidError': 'Неверный пароль 2FA. Повторите ввод.',
                        'ApiIdInvalidError': 'Проверьте API ID и API Hash.',
                        'PhoneNumberInvalidError': 'Проверьте номер телефона.',
                        'SessionRevokedError': 'Сессия отозвана. Подключите Telegram заново.',
                        'AuthKeyUnregisteredError': 'Сессия больше не действует. Подключите Telegram заново.'}
            raise DataError('TELEGRAM_ERROR', messages.get(name, 'Не удалось выполнить запрос Telegram. Проверьте подключение и повторите.')) from None

    def _select(self, channel, request):
        source_id = f"telegram-{channel['id']}"
        url = f"https://t.me/{channel['username']}" if channel.get('username') else f"https://t.me/c/{channel['id']}"
        with self.data.database.connection(write=True) as c:
            row = c.execute('SELECT settings FROM sources WHERE id=?', (source_id,)).fetchone()
            settings = json.loads(row[0]) if row else {'category': 'Developer Tools', 'positive': [], 'negative': []}
            settings.update(channelId=channel['id'], username=channel.get('username'), aiAllowed=request['aiAllowed'])
            settings['backfillDays']=request.get('backfillDays',settings.get('backfillDays',3))
            c.execute('''INSERT INTO sources(id,type,name,url,enabled,interval,created_at,updated_at,kind,settings)
                VALUES(?,?,?,?,?,'evening',?,?,'telegram',?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,url=excluded.url,
                enabled=excluded.enabled,settings=excluded.settings,updated_at=excluded.updated_at,removed=0''',
                (source_id, 'Telegram', channel['title'], url, int(request['enabled']), now(), now(), encode(settings)))
            # Revoking permission also blocks already collected items, cached analysis and new manual requests.
            for row in c.execute('SELECT id,payload FROM discoveries WHERE source_id=?', (source_id,)).fetchall():
                item = json.loads(row['payload'])
                meta = item.get('telegram', {})
                meta['aiAllowed'] = bool(request['aiAllowed'] and not meta.get('linkOnly') and item.get('content', {}).get('normalized', '').strip()
                    and not any(m.get('protected') or m.get('forward') for m in meta.get('messages', [])))
                item['telegram'] = meta
                c.execute('UPDATE discoveries SET payload=? WHERE id=?', (encode(item), row['id']))
            self.data._meta(c, 'revision', self.data._get(c, 'revision') + 1)

    async def _fetch(self, source, checkpoint):
        client = await self._authorized()
        from telethon.tl.types import InputPeerChannel
        key = str(source['settings']['channelId'])
        channel = self.channels.get(key) or self.secret.get('channels', {}).get(key)
        require(channel is not None, 'Обновите список доступных Telegram-каналов.')
        peer = InputPeerChannel(int(key), int(channel['accessHash']))
        last = int(checkpoint.get('lastMessageId', 0))
        days = source.get('telegramDays', 0)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days or source['settings'].get('backfillDays', 3))).isoformat()
        arguments = {'min_id': last, 'reverse': True} if last and not days else {'offset_date': datetime.fromisoformat(cutoff), 'reverse': True}
        messages = []
        async for message in client.iter_messages(peer, limit=None, **arguments):
            messages.append(message)
        if last and not days:
            # Refresh recent edits and the tail album without advancing the new-message cursor from this overlap.
            recent = [m async for m in client.iter_messages(peer, limit=30, max_id=last + 1)]
        elif messages and getattr(messages[0],'grouped_id',None):
            # A date boundary may cut an album's first caption; include only that same group.
            group=messages[0].grouped_id
            recent=[m async for m in client.iter_messages(peer,limit=30,max_id=messages[0].id) if getattr(m,'grouped_id',None)==group]
        else:
            recent = []
        high = max([last, *[m.id for m in messages]])
        by_id = {m.id: m for m in [*recent, *messages]}
        groups = {}
        for message in sorted(by_id.values(), key=lambda m: m.id):
            if getattr(message, 'action', None) is not None or getattr(message, 'ttl_period', None):
                continue
            group = ('album', message.grouped_id) if getattr(message, 'grouped_id', None) else ('message', message.id)
            groups.setdefault(group, []).append(message_record(message))
        entries = [post_entry(int(key), channel['title'], channel.get('username'), records, source['settings'].get('aiAllowed', False)) for records in groups.values()]
        return FetchResult(Response(200, {}, b'', source['url']), entries,
                           f"Новый канал: начальная история {source['settings'].get('backfillDays', 3)} дн." if not last and not days else '',
                           {'cutoff': cutoff, 'lastMessageId': high, 'pending': False})

    def fetch(self, source, checkpoint, cancel, phase):
        require(self.guard.acquire(blocking=False), 'Дождитесь завершения операции Telegram.')
        try:
            require(self.pending is None or self.pending.is_set(),'Предыдущий запрос Telegram ещё отменяется. Повторите через несколько секунд.')
            phase('fetching', source['name'])
            return self._run(self._safe(self._fetch(source, checkpoint)), cancel, timeout=90)
        finally:
            self.guard.release()

    def shutdown(self):
        if self.loop.is_closed():
            return
        if self.client:
            self._run(self.client.disconnect(), timeout=20)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(2)
        if not self.thread.is_alive():
            self.loop.close()
