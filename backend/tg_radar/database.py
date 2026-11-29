"""SQLite lifetime, migrations and local recovery boundaries. No UI dependencies."""
from __future__ import annotations

from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3
import time

SCHEMA_VERSION = 13
MIGRATIONS = {
    13: (
        '''CREATE INDEX discoveries_telegram_date ON discoveries(json_extract(payload,'$.publishedAt'))
           WHERE demo=0 AND json_extract(payload,'$.sourceType')='Telegram' ''',
        'CREATE INDEX pipeline_job_discovery ON pipeline_jobs(discovery_id,created_at DESC)',
        'ALTER TABLE pipeline_jobs ADD COLUMN source_fingerprint TEXT',
        '''CREATE INDEX pipeline_source_identity ON pipeline_jobs(discovery_id,source_fingerprint)
           WHERE origin<>'interest_preview' AND status<>'canceled' ''',
        '''CREATE INDEX discoveries_normalized ON discoveries(json_extract(payload,'$.content.normalized'))
           WHERE demo=0''',
        '''CREATE INDEX ai_result_reuse ON ai_results(json_extract(usage,'$.reuseKey'))
           WHERE schema_version=5''',
    ),
    12: (
        "ALTER TABLE pipeline_jobs ADD COLUMN origin TEXT NOT NULL DEFAULT 'queue'",
        'ALTER TABLE pipeline_jobs ADD COLUMN force INTEGER NOT NULL DEFAULT 0',
        'ALTER TABLE pipeline_jobs ADD COLUMN reused INTEGER NOT NULL DEFAULT 0',
    ),
    11: (
        'ALTER TABLE digest_batches ADD COLUMN title TEXT',
        '''UPDATE digest_batches SET title=CASE
           WHEN CAST(strftime('%H',created_at,'localtime') AS INTEGER) BETWEEN 6 AND 11 THEN 'Утренний обзор'
           WHEN CAST(strftime('%H',created_at,'localtime') AS INTEGER) BETWEEN 12 AND 17 THEN 'Дневной обзор'
           WHEN CAST(strftime('%H',created_at,'localtime') AS INTEGER) BETWEEN 18 AND 23 THEN 'Вечерний обзор'
           WHEN strftime('%H',created_at,'localtime') IS NOT NULL THEN 'Ночной обзор'
           ELSE 'Обзор' END''',
        '''CREATE TABLE pipeline_history_hidden(job_id TEXT NOT NULL REFERENCES pipeline_jobs(id) ON DELETE CASCADE,
           completed_at TEXT NOT NULL, PRIMARY KEY(job_id,completed_at))''',
    ),
    10: (
        '''CREATE TABLE publication_groups(member_id TEXT PRIMARY KEY REFERENCES discoveries(id),
           primary_id TEXT NOT NULL REFERENCES discoveries(id))''',
    ),
    9: (
        '''CREATE TABLE prefilter_decisions(discovery_id TEXT PRIMARY KEY REFERENCES discoveries(id),
           fingerprint TEXT NOT NULL,decision TEXT NOT NULL,reason TEXT NOT NULL,score INTEGER NOT NULL,updated_at TEXT NOT NULL)''',
    ),
    1: (
        'CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)',
        '''CREATE TABLE sources(id TEXT PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL,
           url TEXT, enabled INTEGER NOT NULL DEFAULT 0, interval TEXT NOT NULL DEFAULT 'evening',
           created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''',
        '''CREATE TABLE discoveries(id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
           external_id TEXT, canonical_url TEXT, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
           demo INTEGER NOT NULL CHECK(demo=1), created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''',
        'CREATE INDEX discoveries_source ON discoveries(source_id)',
        '''CREATE TABLE known_identities(source_id TEXT NOT NULL REFERENCES sources(id),
           identity_key TEXT NOT NULL, discovery_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
           processed_at TEXT, PRIMARY KEY(source_id, identity_key))''',
        'CREATE INDEX identities_discovery ON known_identities(discovery_id)',
        '''CREATE TABLE review_state(discovery_id TEXT PRIMARY KEY REFERENCES discoveries(id),
           status TEXT NOT NULL, favorite INTEGER NOT NULL, interesting INTEGER NOT NULL,
           digest_selected INTEGER NOT NULL, category TEXT NOT NULL, priority TEXT NOT NULL,
           review_reason TEXT, updated_at TEXT NOT NULL)''',
        'CREATE INDEX review_status ON review_state(status)',
        '''CREATE TABLE notes(discovery_id TEXT PRIMARY KEY REFERENCES discoveries(id),
           body TEXT NOT NULL, updated_at TEXT NOT NULL)''',
        '''CREATE TABLE collections(id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
           created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''',
        '''CREATE TABLE discovery_collections(discovery_id TEXT NOT NULL REFERENCES discoveries(id),
           collection_id TEXT NOT NULL REFERENCES collections(id), PRIMARY KEY(discovery_id,collection_id))''',
        'CREATE INDEX collection_members ON discovery_collections(collection_id)',
        '''CREATE TABLE digest_batches(id INTEGER PRIMARY KEY, status TEXT NOT NULL,
           created_at TEXT NOT NULL, completed_at TEXT, cleaned_at TEXT)''',
        '''CREATE TABLE digest_members(batch_id INTEGER NOT NULL REFERENCES digest_batches(id),
           discovery_id TEXT NOT NULL REFERENCES discoveries(id), snapshot TEXT NOT NULL,
           PRIMARY KEY(batch_id,discovery_id))''',
        '''CREATE TABLE digest_exports(id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES digest_batches(id),
           kind TEXT NOT NULL, created_at TEXT NOT NULL)''',
        'CREATE TABLE preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL)',
        '''CREATE TABLE source_checkpoints(source_id TEXT PRIMARY KEY REFERENCES sources(id),
           cursor TEXT, updated_at TEXT NOT NULL)''',
    ),
    2: (
        '''CREATE TABLE scan_runs(id TEXT PRIMARY KEY, started_at TEXT NOT NULL, completed_at TEXT,
           status TEXT NOT NULL, processed INTEGER NOT NULL DEFAULT 0, new_count INTEGER NOT NULL DEFAULT 0,
           duplicate_count INTEGER NOT NULL DEFAULT 0, summary TEXT NOT NULL DEFAULT '')''',
        '''CREATE TABLE activity(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, discovery_id TEXT,
           created_at TEXT NOT NULL)''',
        '''CREATE TABLE commands(request_id TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL)''',
    ),
    3: (
        '''CREATE TABLE discoveries_v3(id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
           external_id TEXT, canonical_url TEXT, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
           demo INTEGER NOT NULL CHECK(demo IN (0,1)), created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''',
        'INSERT INTO discoveries_v3 SELECT * FROM discoveries',
        'DROP TABLE discoveries',
        'ALTER TABLE discoveries_v3 RENAME TO discoveries',
        'CREATE INDEX discoveries_source ON discoveries(source_id)',
        "ALTER TABLE sources ADD COLUMN kind TEXT NOT NULL DEFAULT 'demo'",
        "ALTER TABLE sources ADD COLUMN settings TEXT NOT NULL DEFAULT '{}'",
        'ALTER TABLE sources ADD COLUMN removed INTEGER NOT NULL DEFAULT 0',
        'ALTER TABLE sources ADD COLUMN last_attempt_at TEXT',
        'ALTER TABLE sources ADD COLUMN last_success_at TEXT',
        "ALTER TABLE sources ADD COLUMN status TEXT NOT NULL DEFAULT 'idle'",
        'ALTER TABLE sources ADD COLUMN error TEXT',
        'ALTER TABLE sources ADD COLUMN fetched_count INTEGER NOT NULL DEFAULT 0',
        'ALTER TABLE sources ADD COLUMN new_count INTEGER NOT NULL DEFAULT 0',
        'ALTER TABLE sources ADD COLUMN known_count INTEGER NOT NULL DEFAULT 0',
        'ALTER TABLE sources ADD COLUMN http_status INTEGER',
        'ALTER TABLE sources ADD COLUMN next_allowed_at TEXT',
        "ALTER TABLE scan_runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'demo'",
        '''CREATE TABLE scan_source_results(run_id TEXT NOT NULL REFERENCES scan_runs(id),
           source_id TEXT NOT NULL REFERENCES sources(id), status TEXT NOT NULL, fetched INTEGER NOT NULL,
           new_count INTEGER NOT NULL, known INTEGER NOT NULL, skipped INTEGER NOT NULL,
           error TEXT, PRIMARY KEY(run_id,source_id))''',
        'CREATE INDEX sources_active ON sources(kind,removed,enabled)',
    ),
    4: (
        '''CREATE TABLE ai_settings(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)''',
        '''CREATE TABLE ai_results(discovery_id TEXT NOT NULL REFERENCES discoveries(id),
           provider TEXT NOT NULL, model TEXT NOT NULL, prompt_version INTEGER NOT NULL,
           schema_version INTEGER NOT NULL, fingerprint TEXT NOT NULL, actual_model TEXT NOT NULL,
           result TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
           duration_ms INTEGER NOT NULL, usage TEXT NOT NULL, fallback INTEGER NOT NULL,
           PRIMARY KEY(discovery_id,provider,model,prompt_version,schema_version,fingerprint))''',
        '''CREATE TABLE ai_attempts(id TEXT PRIMARY KEY, discovery_id TEXT NOT NULL REFERENCES discoveries(id),
           provider TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL, error TEXT,
           created_at TEXT NOT NULL, updated_at TEXT NOT NULL, duration_ms INTEGER NOT NULL DEFAULT 0)''',
        'CREATE INDEX ai_attempts_discovery ON ai_attempts(discovery_id,created_at DESC)',
        'CREATE TABLE ai_requests(id INTEGER PRIMARY KEY, sent_at REAL NOT NULL)',
        'CREATE INDEX ai_requests_time ON ai_requests(sent_at)',
        'CREATE TABLE ai_control(key TEXT PRIMARY KEY,value TEXT NOT NULL)',
    ),
    5: (
        '''CREATE TABLE pipeline_runs(id TEXT PRIMARY KEY,status TEXT NOT NULL,phase TEXT NOT NULL,
           scan_id TEXT,created_at TEXT NOT NULL,completed_at TEXT,error TEXT)''',
        '''CREATE TABLE pipeline_jobs(id TEXT PRIMARY KEY,run_id TEXT REFERENCES pipeline_runs(id),
           discovery_id TEXT NOT NULL REFERENCES discoveries(id),priority INTEGER NOT NULL,
           fingerprint TEXT NOT NULL,provider TEXT NOT NULL,model TEXT NOT NULL,prompt_version INTEGER NOT NULL,
           schema_version INTEGER NOT NULL,status TEXT NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,
           created_at TEXT NOT NULL,started_at TEXT,completed_at TEXT,error_code TEXT,error TEXT,
           result_ref INTEGER,group_with TEXT,UNIQUE(discovery_id,fingerprint,provider,model,prompt_version,schema_version))''',
        'CREATE INDEX pipeline_job_order ON pipeline_jobs(status,priority DESC,created_at,id)',
        '''CREATE TABLE pipeline_decisions(job_id TEXT PRIMARY KEY REFERENCES pipeline_jobs(id),
           discovery_id TEXT NOT NULL REFERENCES discoveries(id),route TEXT NOT NULL,reason TEXT NOT NULL,
           provenance TEXT NOT NULL,created_at TEXT NOT NULL)''',
        'CREATE INDEX pipeline_decision_item ON pipeline_decisions(discovery_id,created_at DESC)',
        '''CREATE TABLE user_overrides(discovery_id TEXT PRIMARY KEY REFERENCES discoveries(id),
           kind TEXT NOT NULL,created_at TEXT NOT NULL)''',
        "INSERT INTO user_overrides SELECT id,'legacy_protected',updated_at FROM discoveries WHERE demo=0",
        'CREATE TABLE pipeline_control(key TEXT PRIMARY KEY,value TEXT NOT NULL)',
        'CREATE TABLE pipeline_commands(id TEXT PRIMARY KEY,created_at TEXT NOT NULL)',
        'CREATE TABLE source_aliases(source_id TEXT PRIMARY KEY REFERENCES sources(id),predecessor TEXT NOT NULL REFERENCES sources(id))',
    ),
    6: (
        "UPDATE pipeline_jobs SET status='paused',error_code='LEGACY_SCHEMA',error='Старая версия анализа; создайте новую очередь для повторной обработки.' WHERE schema_version<3 AND status IN ('queued','enriching','waiting_for_model','analyzing','validating')",
    ),
    7: (
        "UPDATE pipeline_jobs SET status='paused',error_code='LEGACY_SCHEMA',error='Прежний анализ сохранён; для нового индекса создайте новую очередь.' WHERE schema_version<4 AND status IN ('queued','enriching','waiting_for_model','analyzing','validating')",
    ),
    8: (
        '''CREATE TABLE digest_choices(batch_id INTEGER NOT NULL REFERENCES digest_batches(id),
           discovery_id TEXT NOT NULL REFERENCES discoveries(id),choice TEXT NOT NULL,
           PRIMARY KEY(batch_id,discovery_id))''',
    ),
}


class DataError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Database:
    def __init__(self, directory: Path, timeout: float = 2.0):
        self.path = directory / 'tg-radar.sqlite3'
        self.timeout = timeout

    @contextmanager
    def connection(self, write: bool = False, foreign_keys: bool = True):
        # One connection per bridge call, created and closed on that call's thread.
        conn = None
        try:
            conn = sqlite3.connect(self.path, timeout=self.timeout, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=' + ('ON' if foreign_keys else 'OFF'))
            conn.execute(f'PRAGMA busy_timeout={int(self.timeout * 1000)}')
            conn.execute('PRAGMA synchronous=FULL')
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield conn
            conn.commit()
        except sqlite3.Error as exc:
            if conn is not None and conn.in_transaction:
                conn.rollback()
            code = 'DATABASE_BUSY' if 'locked' in str(exc).lower() else 'DATABASE_ERROR'
            raise DataError(code, 'База занята. Повторите действие.' if code == 'DATABASE_BUSY'
                            else 'Не удалось прочитать или записать локальные данные.') from exc
        except Exception:
            if conn is not None and conn.in_transaction:
                conn.rollback()
            raise
        finally:
            if conn is not None:
                conn.close()

    def initialize(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            exists = self.path.exists() and self.path.stat().st_size > 0
            with closing(sqlite3.connect(self.path, timeout=self.timeout)) as conn:
                version = conn.execute('PRAGMA user_version').fetchone()[0]
                if version > SCHEMA_VERSION:
                    raise DataError('NEWER_SCHEMA', 'Эта база создана более новой версией TG Radar.')
                if version == 0 and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    raise DataError('UNKNOWN_SCHEMA', 'Неизвестная структура базы. Исходный файл сохранён.')
                if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise DataError('INTEGRITY_ERROR', 'Проверка целостности базы не пройдена. Файл сохранён.')
                if exists and 0 < version < SCHEMA_VERSION:
                    # SQLite backup API captures committed data, including WAL, before migration.
                    backup_path = self.path.with_name(f'tg-radar.pre-v{version}-{time.time_ns()}.sqlite3')
                    with closing(sqlite3.connect(backup_path)) as backup:
                        conn.backup(backup)
                conn.execute('PRAGMA journal_mode=WAL')
            # Rebuild the parent discoveries table without changing child FK targets.
            # Exclusive writer + backup + FK check keep migration atomic and recoverable.
            with self.connection(write=True, foreign_keys=False) as conn:
                version = conn.execute('PRAGMA user_version').fetchone()[0]
                for target in range(version + 1, SCHEMA_VERSION + 1):
                    for statement in MIGRATIONS[target]:
                        conn.execute(statement)
                    conn.execute(f'PRAGMA user_version={target}')
                if conn.execute('PRAGMA foreign_key_check').fetchone():
                    raise DataError('MIGRATION_INTEGRITY', 'Миграция нарушила связи данных; изменения отменены.')
        except OSError as exc:
            raise DataError('PATH_UNAVAILABLE', 'Каталог локальных данных недоступен для записи.') from exc
        except sqlite3.Error as exc:
            raise DataError('DATABASE_ERROR', 'Не удалось открыть или обновить базу. Исходные данные сохранены.') from exc
