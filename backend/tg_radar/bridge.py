from typing import Literal, TypedDict
from pathlib import Path
import threading
from .database import Database, DataError
from .paths import portable_data_directory, prepare_data_directory
from .service import DataService
from .sources.collection import SourceCollector
from .sources.network import SourceError
from .ai.service import AIService
from .ai.providers import Providers
from .pipeline import Pipeline
from .telegram import TelegramService


class AppInfo(TypedDict):
    name: str
    version: str
    mode: Literal['local', 'demo']


class RuntimeStatus(TypedDict):
    engine: str
    integrations: Literal['connected','disconnected']


class DemoBridge:
    """Explicit functional allowlist; no SQL, path, shell or network arguments."""

    def __init__(self, directory: Path | None = None, demo=False, *, offline=False, welcome=False):
        self._directory = directory
        self._offline = offline
        self._welcome = welcome
        self._demo_mode = demo
        self._service = None
        self._init_lock = threading.Lock()
        self._runs = set()
        self._collector = None
        self._ai_service = None
        self._pipeline_service = None
        self._telegram_service = None
        self._maintenance_lock = threading.RLock()

    def _data(self):
        with self._init_lock:
            if self._service is None:
                directory = self._directory or prepare_data_directory(portable_data_directory())
                self._service = DataService(Database(directory), demo=self._demo_mode, welcome=self._welcome, offline=self._offline)
        return self._service

    def _call(self, operation, *, online=False):
        try:
            if online and self._offline:
                raise DataError('DEMO_OFFLINE', 'В офлайн-демо используются только демонстрационные данные.')
            return {'ok': True, 'data': operation(self._data())}
        except DataError as exc:
            return {'ok': False, 'error': {'code': exc.code, 'message': str(exc)}}
        except SourceError as exc:
            return {'ok': False, 'error': {'code': exc.code, 'message': str(exc)}}
        except (TypeError, ValueError, KeyError):
            return {'ok': False, 'error': {'code': 'INVALID_INPUT', 'message': 'Некорректные данные операции.'}}
        except Exception:
            return {'ok': False, 'error': {'code': 'INTERNAL_ERROR', 'message': 'Операция не выполнена. Повторите действие.'}}

    def get_data_snapshot(self):
        return self._call(lambda service: service.snapshot())

    def apply_data_action(self, request):
        result=self._call(lambda service: service.execute(request))
        if result['ok'] and request['action']['type'] in {'scan_start','scan_step'}:
            self._runs.add(request['action']['runId'])
        return result

    def get_discoveries_page(self, offset, limit=100, collection=None):
        return self._call(lambda service:service.page(offset,limit,collection))

    def _sources(self,service):
        telegram=self._telegram(service)
        with self._init_lock:
            if self._collector is None:
                self._collector=SourceCollector(service,telegram=telegram)
        return self._collector

    def start_source_scan(self, request):
        with self._maintenance_lock:
            return self._call(lambda service: self._sources(service).start(request), online=True)

    def get_source_scan(self, request):
        return self._call(lambda service:self._sources(service).progress(request))

    def cancel_source_scan(self, run_id):
        return self._call(lambda service:self._sources(service).cancel(run_id))

    def _shutdown(self):
        if self._pipeline_service is not None:
            self._pipeline_service.shutdown()
        if self._ai_service is not None:
            self._ai_service.shutdown()
        if self._collector is not None:
            self._collector.shutdown()
        if self._telegram_service is not None:
            self._telegram_service.shutdown()
        if self._service is not None and self._runs:
            self._service.interrupt_runs(self._runs)

    def _ai(self, service):
        with self._init_lock:
            if self._ai_service is None:
                providers = Providers(key=lambda: "") if self._offline else None
                self._ai_service = AIService(service, providers)
        return self._ai_service

    def _telegram(self,service):
        with self._init_lock:
            if self._telegram_service is None:
                self._telegram_service=TelegramService(service)
        return self._telegram_service

    def get_telegram_state(self):
        return self._call(lambda service:self._telegram(service).state())

    def telegram_action(self,request):
        return self._call(lambda service: self._telegram(service).action(request), online=True)

    def get_ai_state(self):
        return self._call(lambda service: self._pipeline(service).ai.state())

    def configure_ai(self, patch):
        return self._call(lambda service: self._ai(service).configure(patch), online=True)

    def discover_ai_models(self, provider):
        return self._call(lambda service: self._ai(service).discover(provider), online=True)

    def get_ai_result(self, discovery_id):
        return self._call(lambda service: self._ai(service).result(discovery_id))

    def preview_ai_batch(self, limit=5, force=False, interest=None):
        return self._call(lambda service: self._pipeline(service).preview_interest(interest) if interest is not None
                          else self._ai(service).preview(limit,force))

    def start_ai_analysis(self, request):
        def start(service):
            self._pipeline(service)
            return self._ai(service).start(request)
        with self._maintenance_lock:
            return self._call(start, online=True)

    def cancel_ai_analysis(self):
        return self._call(lambda service: self._ai(service).cancel())

    def _pipeline(self,service):
        # Resolve other lazy services before acquiring this object's initialization lock.
        ai,collector=self._ai(service),self._sources(service)
        with self._init_lock:
            if self._pipeline_service is None:
                self._pipeline_service=Pipeline(service,ai,collector)
        return self._pipeline_service

    def get_pipeline_state(self,offset=0,job_filter='all'):
        return self._call(lambda service:self._pipeline(service).state(offset,job_filter))

    def pipeline_command(self,request):
        with self._maintenance_lock:
            return self._call(lambda service: self._pipeline(service).command(request), online=True)

    def manage_publications(self,request):
        def operation(service):
            from .publication_actions import manage
            from .service import require
            if isinstance(request,dict) and request.get('operation') not in ('preview','export'):
                require(request.get('confirm') is True,'Требуется явное подтверждение.')
                pipeline=self._pipeline(service)
                from .pipeline import alive
                with service.database.connection() as c:
                    owner=pipeline._get(c,'owner')
                    require(not owner or owner['id']==pipeline.owner or not alive(owner['pid']),'Очередь работает в другом окне; очистка отменена.')
                try:
                    pipeline.shutdown()
                    self._ai(service).shutdown()
                    self._sources(service).shutdown()
                    result=manage(service,request)
                    if request.get('operation')=='reset':
                        self._runs.clear()
                        pipeline.batch_processed = pipeline.batch_total = 0
                        pipeline.batch_limit = None
                    return result
                finally:
                    pipeline.closed=False
            return manage(service,request)
        with self._maintenance_lock:
            return self._call(operation)

    def configure_pipeline(self,patch):
        return self._call(lambda service:self._pipeline(service).configure(patch))

    def get_discovery(self,discovery_id):
        def get(service):
            from .service import text
            with service.database.connection() as c:
                items=service._items(c,[text(discovery_id)])
                return {'contractVersion':1,'items':[service._public_item(i) for i in items],**service._metadata(c)}
        return self._call(get)

    def get_app_info(self) -> AppInfo:
        return {'name': 'TG Radar', 'version': '0.1.0', 'mode': 'demo' if self._offline else 'local'}

    def get_runtime_status(self) -> RuntimeStatus:
        return {'engine': 'Windows WebView2', 'integrations': 'connected' if self._telegram_service and self._telegram_service.phase=='connected' else 'disconnected'}
