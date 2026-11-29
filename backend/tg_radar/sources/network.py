"""Bounded HTTPS GET transport. No proxies, credentials, cookies or automatic redirects."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit, urlunsplit, urljoin, parse_qsl

MAX_BYTES = 2 * 1024 * 1024
USER_AGENT = 'TG-Radar/0.1 public-source-reader (manual; no authentication)'


class SourceError(Exception):
    def __init__(self, code: str, message: str, status: int | None = None, retry_at: str | None = None):
        super().__init__(message)
        self.code, self.status, self.retry_at = code, status, retry_at


class Cancelled(SourceError):
    def __init__(self):
        super().__init__('cancelled', 'Проверка отменена.')


def check_cancel(cancel: threading.Event):
    if cancel.is_set():
        raise Cancelled()


def safe_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or re.search(r'[\x00-\x20\x7f\\]', value):
        raise SourceError('invalid_url', 'Нужен корректный публичный HTTPS URL.')
    try:
        parts = urlsplit(value)
        host = (parts.hostname or '').encode('idna').decode('ascii').lower().rstrip('.')
        port = parts.port
    except (ValueError, UnicodeError):
        raise SourceError('invalid_url', 'Некорректный адрес источника.') from None
    if (parts.scheme.lower() != 'https' or not host or len(host) > 253 or '%' in host
            or parts.username is not None or parts.password is not None or port not in (None, 443)
            or host == 'localhost' or host.endswith(('.localhost', '.local', '.internal', '.test', '.invalid'))):
        raise SourceError('unsafe_url', 'Разрешены только публичные HTTPS-адреса без авторизации и нестандартных портов.')
    if any(key.lower() in {'token', 'access_token', 'api_key', 'key', 'password', 'secret', 'auth'} for key, _ in parse_qsl(parts.query)):
        raise SourceError('unsafe_url', 'Источники с секретами в URL не поддерживаются.')
    try:
        address = ipaddress.ip_address(host)
        if not address.is_global or address.is_multicast or address.is_reserved:
            raise SourceError('private_address', 'Локальные и внутренние адреса запрещены.')
    except ValueError:
        if not re.fullmatch(r'[a-z0-9.-]+', host) or '.' not in host:
            raise SourceError('unsafe_url', 'Нужен публичный адрес источника.')
    authority = f'[{host}]' if ':' in host else host
    return urlunsplit(('https', authority, parts.path or '/', parts.query, ''))


def public_addresses(host: str, resolver=socket.getaddrinfo) -> list[str]:
    try:
        answers = resolver(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise SourceError('dns_error', 'Не удалось определить адрес источника.') from None
    result = list(dict.fromkeys(answer[4][0] for answer in answers))
    if not result or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast or ipaddress.ip_address(ip).is_reserved for ip in result):
        raise SourceError('private_address', 'DNS источника указывает на непубличный адрес. Запрос заблокирован.')
    return result


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, address, timeout):
        super().__init__(host, timeout=timeout, context=ssl.create_default_context())
        self._address = address

    def connect(self):
        # Pin the validated address; TLS SNI/certificate verification still use the original host.
        raw = socket.create_connection((self._address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]
    body: bytes
    url: str


def retry_time(headers: dict[str, str], timestamp: float | None = None) -> str | None:
    timestamp = time.time() if timestamp is None else timestamp
    value = headers.get('retry-after', '')
    try:
        target = timestamp + max(0, int(value)) if value.isdigit() else parsedate_to_datetime(value).timestamp()
    except (ValueError, TypeError, OverflowError):
        target = 0
    if headers.get('x-ratelimit-remaining') == '0':
        try:
            target = max(target, float(headers.get('x-ratelimit-reset', 0)))
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(target, timezone.utc).isoformat() if timestamp < target else None
    except (ValueError,OverflowError,OSError):
        return None


class Transport:
    def __init__(self, resolver=socket.getaddrinfo, connection_factory=PinnedHTTPSConnection,
                 connect_timeout=4.0, read_timeout=5.0, total_timeout=20.0):
        self.resolver, self.connection_factory = resolver, connection_factory
        self.connect_timeout, self.read_timeout, self.total_timeout = connect_timeout, read_timeout, total_timeout

    def get(self, url: str, conditional: dict[str, str], cancel: threading.Event, github_only=False) -> Response:
        deadline = time.monotonic() + self.total_timeout
        for attempt in range(2):
            try:
                return self._get(url, conditional, cancel, deadline, github_only)
            except SourceError as exc:
                # Never retry 403/429, invalid XML, SSRF failures or user cancellation.
                if attempt or exc.retry_at or exc.code not in {'timeout', 'connection_error', 'server_error'}:
                    raise
                check_cancel(cancel)
                if cancel.wait(0.5) or time.monotonic() >= deadline:
                    raise Cancelled() if cancel.is_set() else SourceError('timeout', 'Время ожидания источника истекло.')
        raise SourceError('connection_error', 'Не удалось получить источник.')

    def _get(self, url, conditional, cancel, deadline, github_only=False):
        current = safe_url(url)
        for redirect in range(4):
            check_cancel(cancel)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SourceError('timeout', 'Время ожидания источника истекло.')
            parts = urlsplit(current)
            if github_only and (parts.hostname!='api.github.com' or not re.fullmatch(r'/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/releases',parts.path)
                                or any(k not in {'page','per_page'} for k,v in parse_qsl(parts.query))):
                raise SourceError('github_endpoint','GitHub collector принимает только официальный read-only Releases endpoint.')
            addresses = public_addresses(parts.hostname, self.resolver)
            check_cancel(cancel)
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                raise SourceError('timeout','Время ожидания DNS истекло.')
            conn = self.connection_factory(parts.hostname, addresses[0], min(self.connect_timeout, remaining))
            reply = None
            try:
                conn.connect()
                wire = conn.sock
                wire.settimeout(min(self.read_timeout, max(0.1, deadline - time.monotonic())))
                headers = {'User-Agent': USER_AGENT, 'Accept-Encoding': 'identity', 'Accept': 'application/atom+xml, application/rss+xml, application/xml, application/json;q=0.9'}
                if parts.hostname == 'api.github.com':
                    headers.update({'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2026-03-10'})
                for key, value in conditional.items():
                    if key in {'If-None-Match', 'If-Modified-Since'} and isinstance(value, str) and len(value) <= 1024 and not re.search(r'[\r\n]', value):
                        headers[key] = value
                target = urlunsplit(('', '', parts.path or '/', parts.query, ''))
                conn.request('GET', target, headers=headers)
                reply = conn.getresponse()
                received = {key.lower(): value[:4096] for key, value in reply.getheaders()}
                if reply.status in {301, 302, 303, 307, 308}:
                    if redirect == 3 or not received.get('location'):
                        raise SourceError('redirect_limit', 'Слишком много перенаправлений источника.')
                    current = safe_url(urljoin(current, received['location']))
                    # Conditional validators belong to the original endpoint, not an unrelated redirected host.
                    if urlsplit(current).hostname != parts.hostname:
                        conditional = {}
                    continue
                if reply.status == 304:
                    return Response(304, received, b'', current)
                if reply.status != 200:
                    status = reply.status
                    code = 'server_error' if status >= 500 else 'rate_limit' if status in {403, 429} else 'http_error'
                    message = {403:'Источник отказал в доступе или исчерпан лимит.', 404:'Источник не найден (HTTP 404).', 429:'Источник ограничил частоту запросов (HTTP 429).'}.get(status, f'Источник вернул HTTP {status}.')
                    raise SourceError(code, message, status, retry_time(received))
                if received.get('content-encoding', 'identity').lower() not in {'', 'identity'}:
                    raise SourceError('encoding', 'Источник вернул неподдерживаемое сжатие; распаковка не выполнялась.')
                try:
                    if int(received.get('content-length', '0')) > MAX_BYTES:
                        raise SourceError('response_size', 'Ответ источника превышает 2 МБ.')
                except ValueError:
                    raise SourceError('response_size', 'Некорректный размер ответа.') from None
                chunks, size = [], 0
                while True:
                    check_cancel(cancel)
                    if time.monotonic() >= deadline:
                        raise SourceError('timeout', 'Время ожидания источника истекло.')
                    wire.settimeout(min(self.read_timeout, max(0.1, deadline - time.monotonic())))
                    block = reply.read1(16384)
                    if not block:
                        break
                    size += len(block)
                    if size > MAX_BYTES:
                        raise SourceError('response_size', 'Ответ источника превышает 2 МБ.')
                    chunks.append(block)
                check_cancel(cancel)
                return Response(200, received, b''.join(chunks), current)
            except (TimeoutError, socket.timeout):
                raise SourceError('timeout', 'Источник не ответил вовремя.') from None
            except (OSError, http.client.HTTPException):
                raise SourceError('connection_error', 'Не удалось установить защищённое соединение с источником.') from None
            finally:
                if reply is not None:
                    reply.close()
                conn.close()
        raise SourceError('redirect_limit', 'Слишком много перенаправлений.')
