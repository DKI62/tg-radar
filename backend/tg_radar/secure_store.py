"""Current Windows user's DPAPI vault; secrets never enter the application database."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
from .database import DataError


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    if os.name != 'nt':
        raise DataError('SECURE_STORAGE', 'Защищённое хранение Telegram доступно в Windows.')
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    crypt.CryptProtectData.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    crypt.CryptProtectData.restype = wintypes.BOOL
    crypt.CryptUnprotectData.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        ok = crypt.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        ok = crypt.CryptProtectData(ctypes.byref(source), 'TG Radar Telegram', None, None, None, 1, ctypes.byref(target))
    if not ok:
        raise DataError('SECURE_STORAGE', 'Windows не смогла открыть защищённые данные Telegram для этого пользователя.')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class SecretStore:
    def __init__(self, directory, *, cloud=False):
        self.path = Path(directory) / 'secrets' / ('ai-providers.bin' if cloud else 'telegram.bin')
        self.label = 'ключи AI-провайдеров' if cloud else 'локальную сессию Telegram'

    def _check_path(self):
        for path in (self.path.parent, self.path, self.path.with_suffix('.tmp')):
            if path.is_symlink() or path.is_junction():
                raise DataError('SECURE_STORAGE', 'Защищённое хранилище должно быть локальным каталогом без ссылок.')

    def read(self):
        self._check_path()
        try:
            return json.loads(protect(self.path.read_bytes(), decrypt=True)) if self.path.exists() else {}
        except (OSError, ValueError):
            raise DataError('SECURE_STORAGE', f'Не удалось прочитать {self.label}.') from None

    def write(self, value):
        self._check_path()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_bytes(protect(json.dumps(value).encode('utf-8')))
            temporary.replace(self.path)
        except OSError:
            raise DataError('SECURE_STORAGE', f'Не удалось сохранить {self.label}.') from None

    def clear(self):
        self._check_path()
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            raise DataError('SECURE_STORAGE', f'Не удалось удалить {self.label}.') from None
