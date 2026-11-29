"""Offline E2E bridge harness. Binds loopback only; never installed in the app."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import sys
import threading
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'backend'))
from tg_radar.bridge import DemoBridge
from tg_radar.sources.collection import SourceCollector
from tg_radar.sources.network import Response, SourceError, Cancelled
from tg_radar.ai.service import AIService
from tg_radar.ai.providers import Providers
from tg_radar.telegram import TelegramService
sys.path.insert(0,str(ROOT/'tests'))
from telegram_fixture import MemoryVault,FakeClient,message
from ai_provider import FixtureAITransport

class FixtureTransport:
    def get(self,url,conditional,cancel,github_only=False):
        if cancel.wait(.7):raise Cancelled()
        if 'unavailable' in url:raise SourceError('http_error','Fixture HTTP 404',404)
        if conditional.get('If-None-Match')=='"e2e"':return Response(304,{'etag':'"e2e"'},b'',url)
        stamp=datetime.now(timezone.utc).isoformat()
        if 'pipeline-test-feed' in url:
            body=f'<rss><channel><item><guid>pipeline-stable</guid><title>Python Windows automation MCP release</title><link>https://blog.python.org/pipeline-fixture</link><pubDate>{stamp}</pubDate><description>Python adds documented Windows automation and MCP configuration. The release documents supported API parameters and gives reproducible examples for developer tools. The update describes local integration, Python options and explicit permissions. No performance benchmark is claimed. Developers should verify the license before adoption.</description></item></channel></rss>'.encode()
            return Response(200,{'etag':'"e2e"'},body,url)
        body=f'<rss version="2.0"><channel><item><guid>e2e-stable</guid><title>Offline Python release</title><link>https://example.org/release</link><pubDate>{stamp}</pubDate><description>Python release provides a documented API for developer tooling with configuration options and clear examples. The update describes supported environments and recommends checking the official documentation before use.</description><category>Python</category></item></channel></rss>'.encode()
        return Response(200,{'etag':'"e2e"'},body,url)

(ROOT/'.tools').mkdir(exist_ok=True)
profile=TemporaryDirectory(prefix='sources1-e2e-',dir=ROOT/'.tools')
ai_profile=TemporaryDirectory(prefix='ai1-e2e-',dir=ROOT/'.tools')
pipeline_profile=TemporaryDirectory(prefix='pipeline1-e2e-',dir=ROOT/'.tools')
omni_profile=TemporaryDirectory(prefix='omniroute-e2e-',dir=ROOT/'.tools')
telegram_profile=TemporaryDirectory(prefix='telegram1-e2e-',dir=ROOT/'.tools')
polish_profile=TemporaryDirectory(prefix='ux-polish-e2e-',dir=ROOT/'.tools')
product_profile=TemporaryDirectory(prefix='product-p1-e2e-',dir=ROOT/'.tools')
interests_profile=TemporaryDirectory(prefix='interests-p2-e2e-',dir=ROOT/'.tools')
telegram_vault=MemoryVault()
telegram_messages=[message(1,'Длинная Telegram-публикация\n\n'+('Полный технический текст Python MCP.\n'*650)+'КОНЕЦ ДЛИННОГО ПОСТА'),message(2,'Подпись к изображению',photo=True),message(3,'Подпись первого кадра',77,True),message(4,'Подпись второго кадра',77,True),message(5,'https://example.org/external-article')]
active_profile=profile
bridge=None
ai_transport=FixtureAITransport()
guard=threading.RLock()
def reopen():
    global bridge
    if bridge:bridge._shutdown()
    bridge=DemoBridge(Path(active_profile.name), demo=True);service=bridge._data()
    # Only this generated profile: default catalog is disabled so all responses are controlled.
    with service.database.connection(write=True) as conn:conn.execute("UPDATE sources SET enabled=0 WHERE id LIKE 'public-%'")
    bridge._telegram_service=TelegramService(service,telegram_vault,lambda secret:FakeClient(secret,telegram_messages))
    bridge._collector=SourceCollector(service,FixtureTransport(),telegram=bridge._telegram_service)
    bridge._ai_service=AIService(service,Providers(ai_transport,lambda:'offline-test-placeholder'))
reopen()
PUBLIC={'get_app_info','get_runtime_status','get_data_snapshot','apply_data_action','get_discoveries_page','start_source_scan','get_source_scan','cancel_source_scan',
        'get_ai_state','configure_ai','discover_ai_models','get_ai_result','preview_ai_batch','start_ai_analysis','cancel_ai_analysis'}
PUBLIC.update({'get_pipeline_state','pipeline_command','configure_pipeline','get_discovery'})
PUBLIC.update({'get_telegram_state','telegram_action'})
PUBLIC.add('manage_publications')
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_OPTIONS(self):self.send_response(204);self.cors();self.end_headers()
    def cors(self):
        self.send_header('Access-Control-Allow-Origin','http://127.0.0.1:5173');self.send_header('Access-Control-Allow-Headers','Content-Type');self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
    def do_GET(self):
        self.send_response(200);self.cors();self.end_headers();self.wfile.write(b'ready')
    def do_POST(self):
        global active_profile
        if self.path == '/__e2e_shutdown':
            token = os.environ.get('TG_RADAR_E2E_SHUTDOWN_TOKEN')
            if not token or self.headers.get('X-TG-Radar-Test-Token') != token:
                self.send_error(403); return
            self.send_response(200); self.end_headers()
            threading.Thread(target=server.shutdown, daemon=True).start()
            return
        size=int(self.headers.get('Content-Length','0'))
        if size>65536:self.send_error(413);return
        request=json.loads(self.rfile.read(size))
        with guard:
            if request['method']=='reopen':reopen();response={'ok':True}
            elif request['method']=='telegram_profile':
                active_profile=telegram_profile if request.get('args',[False])[0] else profile
                reopen();response={'ok':True}
            elif request['method']=='telegram_new':
                if not any(m.id==6 for m in telegram_messages):telegram_messages.append(message(6,'Новое инкрементальное сообщение Python'))
                response={'ok':True}
            elif request['method']=='ai_profile':
                active_profile=ai_profile if request.get('args',[False])[0] else profile
                reopen();response={'ok':True}
            elif request['method']=='interest_profile':
                active_profile=interests_profile if request.get('args',[False])[0] else profile
                reopen();response={'ok':True}
            elif request['method']=='interest_sample' and active_profile is interests_profile:
                from tg_radar.service import encode,now
                from tg_radar.sources.parsers import entry
                service=bridge._data()
                count=request.get('args',[1])[0]
                if type(count) is not int or not 1<=count<=1300:
                    self.send_error(400); return
                with service.database.connection(write=True) as c:
                    source=dict(c.execute("SELECT * FROM sources WHERE id='public-codex'").fetchone())
                    source['settings']=json.loads(source['settings'])
                    for index in reversed(range(count)):
                        key=f'interests-sample-{index:04}'
                        title='Обновление регламента обслуживания автомобиля' if not index else f'Синтетическая заметка {index}'
                        body=('Инженеры обновили инструкцию по проверке тормозной жидкости автомобиля. Приведены'
                              ' условия проведения проверки, меры предосторожности и перечень нужных инструментов.'
                              if not index else f'Публичный учебный пример {index} о переменах в городском парке. '*3)
                        record=entry(key,title,f'https://example.org/fixtures/{index}',body,now())
                        item=SourceCollector._publication(source,record,key)
                        c.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?,?,?,?)',
                                  (key,source['id'],key,record.url,key,encode(item),0,now(),now()))
                        service._write_item(c,item)
                    service._meta(c,'revision',service._get(c,'revision')+1)
                response={'ok':True}
            elif request['method']=='product_profile':
                active_profile=product_profile if request.get('args',[False])[0] else profile
                reopen();response={'ok':True}
            elif request['method']=='pipeline_profile':
                active_profile=pipeline_profile if request.get('args',[False])[0] else profile
                reopen();response={'ok':True}
            elif request['method']=='omni_profile':
                active_profile=omni_profile if request.get('args',[False])[0] else profile
                reopen();response={'ok':True}
            elif request['method']=='ai_fixture':
                ai_transport.scenario=request.get('args',['success'])[0]
                response={'calls':ai_transport.calls,'completions':ai_transport.completions}
            elif request['method']=='omniroute_queue' and active_profile is omni_profile:
                from tg_radar.service import encode,now
                from tg_radar.sources.parsers import entry
                service=bridge._data()
                pipeline=bridge._pipeline(service)
                with service.database.connection(write=True) as c:
                    source=dict(c.execute("SELECT * FROM sources WHERE id='public-codex'").fetchone())
                    source['settings']=json.loads(source['settings'])
                    for key,topic in [('direct','Python extension'),('queued','SQLite driver'),('waiting','TypeScript compiler')]:
                        item_id='omniroute-'+key
                        body=f'{topic} ships a technical release with documented integration, configuration and permissions. '*5
                        record=entry(item_id,topic+' MCP release',
                                     'https://github.com/example/'+key+'/releases/tag/v1',body,now())
                        item=SourceCollector._publication(source,record,item_id)
                        stamp=now()
                        c.execute('INSERT INTO discoveries VALUES(?,?,?,?,?,?,?,?,?)',
                                  (item_id,source['id'],item_id,record.url,item_id,encode(item),0,stamp,stamp))
                        service._write_item(c,item)
                    pipeline._enqueue(c,None)
                    c.execute("UPDATE pipeline_jobs SET origin='reader',priority=500 WHERE discovery_id='omniroute-queued'")
                    c.execute("UPDATE pipeline_jobs SET status='waiting_for_route',error_code='AI_AUTH' WHERE discovery_id='omniroute-waiting'")
                    service._meta(c,'revision',service._get(c,'revision')+1)
                response={'ok':True}
            elif request['method']=='polish_history':
                # Generated fixture only; no real profile or inference.
                from tg_radar.sources.parsers import entry
                with bridge._data().database.connection(write=True) as c:
                    source=dict(c.execute("SELECT * FROM sources WHERE id='public-codex'").fetchone());source['settings']=json.loads(source['settings'])
                    for n in (range(23,24) if request.get('args')==['append'] else range(23)):
                        key=f'polish-history-{n:02}'
                        record=entry(key,f'История: Python MCP release {n+1}','https://example.org/news/'+key,'Python MCP API implementation with documented examples. '*8)
                        item=SourceCollector._publication(source,record,key)
                        c.execute('INSERT INTO discoveries VALUES(?,?,?,?,?,?,?,?,?)',(key,source['id'],key,record.url,key,json.dumps(item),0,'2026-11-01','2026-11-01'))
                        bridge._data()._write_item(c,item)
                        c.execute("INSERT INTO pipeline_jobs(id,discovery_id,priority,fingerprint,provider,model,prompt_version,schema_version,status,created_at,completed_at) VALUES(?,?,0,?,'ollama','fixture:4b',4,4,'completed','2026-11-01','2026-11-02')",(key,key,key))
                    c.execute("UPDATE review_state SET status='needs_review' WHERE discovery_id LIKE 'polish-history-%'")
                    bridge._data()._meta(c,'revision',bridge._data()._get(c,'revision')+1)
                response={'ok':True}
            elif request['method']=='polish_profile':
                active_profile=polish_profile if request.get('args',[False])[0] else profile
                reopen();response={'ok':True}
            elif request['method'] in PUBLIC:response=getattr(bridge,request['method'])(*request.get('args',[]))
            else:self.send_error(400);return
        self.send_response(200);self.cors();self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(response).encode())
if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8766),Handler)
    try:server.serve_forever()
    finally:server.server_close();bridge._shutdown();profile.cleanup();ai_profile.cleanup();pipeline_profile.cleanup();omni_profile.cleanup();telegram_profile.cleanup();polish_profile.cleanup();product_profile.cleanup();interests_profile.cleanup()
