"""Validated application operations. Transactions are authoritative for native state."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid

from .content import source_text, ai_permitted
from .database import Database, DataError
from .sources.configuration import CATALOG, configuration
from .sources.network import SourceError

SEED = json.loads(Path(__file__).with_name('demo_seed.json').read_text(encoding='utf-8'))
for _item in SEED['items']:
    _item['article'] = [dict(block, text=block['text'].replace('{title}', _item['title'])) if 'text' in block
                        else dict(block) for block in SEED['articleTemplate']] + _item.pop('articleLinks')
DEFAULTS = {
    "welcomeStep": "done",
    "language": "ru",
    'sidebarCollapsed': False, 'sidebarAuto': True, 'fontSize': 17,
    'readingWidth': 'comfortable', 'reducedMotion': False, 'density': 'comfortable',
    'split': 55, 'provider': 'rules', 'fallback': False, 'rulesOnly': True,
    'batchAnalysis': False, 'askCleanup': True, 'preserveMemory': True, 'cloudPermission': False,
}
STATUSES = {'new', 'needs_review', 'reviewed', 'deferred', 'rejected', 'archived'}
CATEGORIES = {'AI Agents', 'MCP', 'Developer Tools', 'LLM', 'Python', 'Research'}
REASONS = {'Needs official source', 'Possible duplicate', 'Possible advertisement',
           'AI uncertain', 'Missing documentation', 'Technical verification required'}
MUTABLE = {'reviewStatus', 'favorite', 'interesting', 'digestSelected', 'category', 'priority', 'reviewReason', 'collections', 'digestDecision'}


def now():
    return datetime.now(timezone.utc).isoformat()


def digest_title(created_at):
    hour = datetime.fromisoformat(created_at.replace('Z', '+00:00')).astimezone().hour
    return 'Утренний обзор' if 6 <= hour < 12 else 'Дневной обзор' if 12 <= hour < 18 else 'Вечерний обзор' if 18 <= hour < 24 else 'Ночной обзор'


def create_digest(conn, batch):
    created = now()
    if any(row[1] == 'title' for row in conn.execute('PRAGMA table_info(digest_batches)')):
        conn.execute("INSERT INTO digest_batches(id,status,created_at,title) VALUES(?,'draft',?,?)", (batch,created,digest_title(created)))
    else:
        conn.execute("INSERT INTO digest_batches(id,status,created_at) VALUES(?,'draft',?)", (batch,created))


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def require(condition, message='Некорректные данные операции.'):
    if not condition:
        raise DataError('INVALID_INPUT', message)


def text(value, limit=200):
    require(isinstance(value, str) and 0 < len(value) <= limit)
    return value


class DataService:
    def __init__(self, database: Database, demo=False, *, welcome=False, offline=False):
        self.database = database
        self.offline = offline
        self.database.initialize()
        with self.database.connection(write=True) as conn:
            if demo:
                self._meta(conn, 'demo_mode', True)
            fresh = not conn.execute("SELECT 1 FROM meta WHERE key='seeded'").fetchone()
            empty_working_profile = fresh and welcome and not demo and not offline
            if fresh:
                if empty_working_profile:
                    conn.execute("INSERT OR IGNORE INTO pipeline_control(key,value) VALUES('settings',?)",
                                 (encode({'interestProfiles': []}),))
                for collection in ([] if empty_working_profile else SEED['collections']):
                    conn.execute('INSERT INTO collections(id,name,created_at,updated_at) VALUES(?,?,?,?)',
                                 (collection['id'], collection['name'], now(), now()))
                for key, value in DEFAULTS.items():
                    conn.execute('INSERT INTO preferences VALUES(?,?)',
                                 (key, encode('start' if key == 'welcomeStep' and welcome else value)))
                self._meta(conn, 'batch', 1)
                self._meta(conn, 'revision', 0)
                self._meta(conn, 'undo', None)
                create_digest(conn,1)
                if demo:
                    self._import(conn, SEED['items'])
                self._meta(conn, 'demo_mode', bool(demo))
                self._sync_members(conn)
                self._meta(conn, 'seeded', True)
            conn.execute("INSERT OR IGNORE INTO preferences VALUES('welcomeStep', ?)", (encode('done'),))
            conn.execute("INSERT OR IGNORE INTO preferences VALUES('language', ?)", (encode('ru'),))
            if not self._get(conn,'public_catalog_v1'):
                for raw in (() if empty_working_profile else CATALOG):
                    source=configuration(raw)
                    conn.execute('''INSERT OR IGNORE INTO sources(id,type,name,url,enabled,kind,settings,created_at,updated_at)
                                 VALUES(?,?,?,?,?,?,?,?,?)''',(source['id'],source['type'],source['name'],source['url'],source['enabled'],source['kind'],encode(source['settings']),now(),now()))
                self._meta(conn,'public_catalog_v1',True)
            if offline and not self._get(conn,'offline_examples_v1'):
                from .demo_analysis import seed
                seed(self,conn)
                self._sync_members(conn)
                self._meta(conn,'offline_examples_v1',True)

    @staticmethod
    def _meta(conn, key, value):
        conn.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, encode(value)))

    @staticmethod
    def _get(conn, key):
        row = conn.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def _import(self, conn, items):
        added, duplicates = 0, 0
        available_collections = {r[0] for r in conn.execute('SELECT id FROM collections')}
        for item in items:
            item = {**item, 'collections': [key for key in item['collections'] if key in available_collections]}
            source = item['sourceId']
            conn.execute('INSERT OR IGNORE INTO sources(id,type,name,enabled,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                         (source, item['sourceType'], source, int(item['sourceType'] in {'GitHub', 'RSS'}), now(), now()))
            # Demo IDs are reliable external IDs scoped by source; never deduplicate by title/project.
            key = 'external:' + item['id']
            if conn.execute('SELECT 1 FROM known_identities WHERE source_id=? AND identity_key=?', (source, key)).fetchone():
                duplicates += 1
                continue
            fingerprint = hashlib.sha256(encode([source, item['id'], item['summary']]).encode()).hexdigest()
            conn.execute('INSERT INTO discoveries VALUES(?,?,?,?,?,?,?,?,?)',
                         (item['id'], source, item['id'], item.get('originalUrl'), fingerprint, encode(item), 1, now(), now()))
            conn.execute('INSERT INTO known_identities VALUES(?,?,?,?,NULL)', (source, key, item['id'], fingerprint))
            self._write_item(conn, item)
            added += 1
        return added, duplicates

    def _items(self, conn, ids=None, limit=1000, offset=0, collection=None):
        # Startup is bounded; actions fetch only affected records, not the whole database.
        if ids is not None and not ids:
            return []
        clause = ' WHERE d.id IN (' + ','.join('?' for _ in ids) + ')' if ids is not None else ''
        if not self._get(conn,'demo_mode'):
            clause+=(' AND ' if clause else ' WHERE ')+'d.demo=0'
        filters = list(ids or [])
        if collection is not None:
            clause += (' AND ' if clause else ' WHERE ') + '''d.id IN
                (SELECT discovery_id FROM discovery_collections WHERE collection_id=?)'''
            filters.append(collection)
        tables={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        batch=self._get(conn,'batch')
        extra=[
            "(SELECT json_group_array(collection_id) FROM (SELECT collection_id FROM discovery_collections "
            "WHERE discovery_id=d.id ORDER BY collection_id)) AS item_collections",
            "EXISTS(SELECT 1 FROM known_identities WHERE discovery_id=d.id AND processed_at IS NOT NULL) AS processed",
        ]
        extra.append("(SELECT choice FROM digest_choices WHERE batch_id=? AND discovery_id=d.id) AS choice"
                     if 'digest_choices' in tables else "NULL AS choice")
        if 'digest_choices' in tables:
            filters.insert(0,batch)
        extra.append("""(SELECT json_group_array(json_object('id',other.id,'name',json_extract(other.payload,'$.sourceName'),'url',other.canonical_url))
                         FROM publication_groups g JOIN discoveries other ON other.id=g.member_id
                         WHERE g.primary_id=d.id) AS related"""
                     if 'publication_groups' in tables else "'[]' AS related")
        extra.append("""(SELECT json_object('decision',decision,'reason',reason,'score',score)
                        FROM prefilter_decisions WHERE discovery_id=d.id) AS local_filter"""
                     if 'prefilter_decisions' in tables else "NULL AS local_filter")
        pipeline_tables='pipeline_jobs' in tables
        if pipeline_tables:
            source_fp='j.source_fingerprint' if any(
                r[1]=='source_fingerprint' for r in conn.execute('PRAGMA table_info(pipeline_jobs)')) else 'NULL'
            job_filter=" AND origin<>'interest_preview'" if source_fp!='NULL' else ''
            extra.extend([
                "(SELECT json_object('status',status,'error',error) FROM ai_attempts "
                "WHERE discovery_id=d.id ORDER BY updated_at DESC LIMIT 1) AS ai_attempt",
                "(SELECT json_object('id',id,'status',status,'group_with',group_with) FROM pipeline_jobs "
                f"WHERE discovery_id=d.id{job_filter} ORDER BY created_at DESC LIMIT 1) AS ai_job",
                "(SELECT json_object('route',p.route,'reason',p.reason,'provenance',p.provenance,"
                f"'schema_version',j.schema_version,'decision_fingerprint',COALESCE(saved.fingerprint,j.fingerprint),"
                f"'source_fingerprint',{source_fp}) "
                "FROM pipeline_decisions p JOIN pipeline_jobs j ON j.id=p.job_id "
                "LEFT JOIN ai_results saved ON saved.rowid=j.result_ref "
                "WHERE p.discovery_id=d.id ORDER BY p.created_at DESC LIMIT 1) AS ai_decision",
                "(SELECT kind FROM user_overrides WHERE discovery_id=d.id) AS manual_kind",
            ])
        rows = conn.execute("SELECT d.payload,d.demo,r.*,coalesce(n.body,'') AS body,"+', '.join(extra)+''' FROM discoveries d
            JOIN review_state r ON r.discovery_id=d.id LEFT JOIN notes n ON n.discovery_id=d.id'''
                            + clause + " ORDER BY d.demo ASC, json_extract(d.payload,'$.publishedAt') DESC,d.id ASC LIMIT ? OFFSET ?", [*filters,limit,offset]).fetchall()
        result = []
        from .ai.intelligence_contract import DEFAULT_PROFILES
        profile_row = conn.execute("SELECT value FROM pipeline_control WHERE key='settings'").fetchone() if pipeline_tables else None
        profiles = json.loads(profile_row[0]).get('interestProfiles', DEFAULT_PROFILES) if profile_row else DEFAULT_PROFILES
        for row in rows:
            item = json.loads(row['payload'])
            item['isDemo']=bool(row['demo'])
            item['_interest_profiles'] = profiles
            if not row['demo'] and item['sourceType'] == 'Telegram':
                item['sourceCategory'] = item.get('category')
            item.update(reviewStatus=row['status'], favorite=bool(row['favorite']), interesting=bool(row['interesting']),
                        digestSelected=bool(row['digest_selected']), category=row['category'], priority=row['priority'], notes=row['body'])
            if row['review_reason']:
                item['reviewReason'] = row['review_reason']
            else:
                item.pop('reviewReason', None)
            item['collections']=json.loads(row['item_collections'])
            item['digestDecision']=row['choice']
            if item['digestDecision']=='review': item['reviewStatus']='needs_review'
            elif item['digestDecision']=='later': item['reviewStatus']='deferred'
            elif item['digestDecision']=='exclude': item['reviewStatus']='archived'
            elif item['digestDecision']=='keep' and item['digestSelected'] and item['reviewStatus']!='reviewed': item['reviewStatus']='new'
            item['processed']=bool(row['processed'])
            related=json.loads(row['related'])
            if related:
                item['relatedSources']=related
            if row['local_filter']:
                item['prefilter']=json.loads(row['local_filter'])
            if pipeline_tables:
                attempt=json.loads(row['ai_attempt']) if row['ai_attempt'] else None
                if attempt and attempt['status']=='error':
                    item['aiError']=attempt['error'] or 'AI не завершился.'
                job=json.loads(row['ai_job']) if row['ai_job'] else None
                decision=json.loads(row['ai_decision']) if row['ai_decision'] else None
                if job or decision:
                    item['pipeline']={**(job or {}),**{k:v for k,v in (decision or {}).items() if k!='source_fingerprint'}}
                    if decision: item['pipeline']['provenance']=json.loads(decision['provenance'])
                    if decision and decision['schema_version']<4:
                        item['pipeline']['legacy_unverified']=True
                        item['pipeline']['provenance']['ai_interpretation']=None
                        item['pipeline']['provenance']['utility']=None
                    if decision and decision['schema_version']==4:
                        from .ai.contracts import fingerprint
                        input_item={**item,'_pipeline':True}
                        if decision['decision_fingerprint']!=fingerprint(input_item):
                            if decision['source_fingerprint']==fingerprint(input_item,source_only=True):
                                item['pipeline']['stale_profile']=True
                            else:
                                item['pipeline']['stale_input']=True
                                item['pipeline']['provenance']['grounding']={'source_sections':[],'warnings':['Источник изменился; требуется повторная обработка.']}
                                item['pipeline']['provenance']['ai_interpretation']=None
                                item['pipeline']['provenance']['utility']=None
                    override=row['manual_kind']
                    if decision and override:
                        item['pipeline']['provenance']['user_override']=True
                        if override=='manually_verified': item['pipeline']['provenance']['verification_status']='manually_verified'
                    if decision and not ai_permitted(item):
                        item['pipeline']['provenance']['ai_interpretation']=None
                        item['pipeline']['provenance']['utility']=None
                        item['pipeline']['provenance']['grounding']={'source_sections':[],'warnings':[]}
            # Effective presentation comes from authoritative review state and manual choice.
            if item.get('pipeline'):
                item['pipeline']['route']=('digest' if item['digestSelected'] and item['digestDecision'] not in ('review','exclude') else
                    'archive' if item['reviewStatus'] in ('archived','rejected') or item['digestDecision']=='exclude' else
                    'review' if item['reviewStatus']=='needs_review' or item['digestDecision']=='review' else
                    'watch' if item['reviewStatus']=='deferred' or item['digestDecision']=='later' else '')
            result.append(item)
        return result

    @staticmethod
    def _write_item(conn, item):
        conn.execute('''INSERT INTO review_state VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(discovery_id) DO UPDATE SET
            status=excluded.status,favorite=excluded.favorite,interesting=excluded.interesting,
            digest_selected=excluded.digest_selected,category=excluded.category,priority=excluded.priority,
            review_reason=excluded.review_reason,updated_at=excluded.updated_at''',
                     (item['id'], item['reviewStatus'], int(item['favorite']), int(item['interesting']),
                      int(item['digestSelected']), item['category'], item['priority'], item.get('reviewReason'), now()))
        conn.execute('INSERT INTO notes VALUES(?,?,?) ON CONFLICT(discovery_id) DO UPDATE SET body=excluded.body,updated_at=excluded.updated_at',
                     (item['id'], item['notes'], now()))
        conn.execute('DELETE FROM discovery_collections WHERE discovery_id=?', (item['id'],))
        conn.executemany('INSERT INTO discovery_collections VALUES(?,?)', [(item['id'], c) for c in item['collections']])
        conn.execute('UPDATE discoveries SET updated_at=? WHERE id=?', (now(), item['id']))

    def _digest_choice(self,conn,item_id,choice):
        batch=self._get(conn,'batch')
        if choice is None:
            conn.execute('DELETE FROM digest_choices WHERE batch_id=? AND discovery_id=?',(batch,item_id))
        else:
            conn.execute('INSERT INTO digest_choices VALUES(?,?,?) ON CONFLICT(batch_id,discovery_id) DO UPDATE SET choice=excluded.choice',(batch,item_id,choice))

    def _sync_members(self, conn, item_id=None):
        batch = self._get(conn, 'batch')
        suffix = ' AND discovery_id=?' if item_id else ''
        args = (item_id,) if item_id else ()
        conn.execute('DELETE FROM digest_members WHERE batch_id=?'+suffix, (batch,*args))
        selected=[r[0] for r in conn.execute("""SELECT r.discovery_id FROM review_state r
            WHERE r.digest_selected=1 AND r.status NOT IN ('needs_review','deferred','archived','rejected')
            AND NOT EXISTS(SELECT 1 FROM known_identities k WHERE k.discovery_id=r.discovery_id AND k.processed_at IS NOT NULL)"""+suffix,args)]
        for start in range(0,len(selected),200):
            for item in self._items(conn,selected[start:start+200]):
                if item.get('digestDecision') in ('review','later','exclude'):
                    continue
                conn.execute('INSERT INTO digest_members VALUES(?,?,?)', (batch,item['id'],encode(self._public_item(item))))
        conn.execute("UPDATE digest_batches SET status='draft' WHERE id=?",(batch,))

    def apply_prefilter(self, conn, item, excluded=()):
        from .workflow import triage, same_event
        from .ai.contracts import prefilter
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='prefilter_decisions'").fetchone(): return None
        decision=triage(item, excluded)
        body=(item.get('content') or {}).get('normalized','')
        groups=conn.execute("SELECT 1 FROM sqlite_master WHERE name='publication_groups'").fetchone()
        if item.get('telegram') and len(body.strip())>=100 and decision['decision']=='candidate':
            duplicate=conn.execute('''SELECT d.id FROM discoveries d JOIN review_state r ON r.discovery_id=d.id
                WHERE d.demo=0 AND d.id>? AND json_extract(d.payload,'$.sourceType')='Telegram'
                AND json_extract(d.payload,'$.content.normalized')=?
                AND json_extract(d.payload,'$.title')=?
                AND (?=0 OR json_extract(d.payload,'$.telegram.aiAllowed')=1)
                AND r.status NOT IN ('archived','rejected')
                AND NOT EXISTS(SELECT 1 FROM known_identities k WHERE k.discovery_id=d.id AND k.processed_at IS NOT NULL)
                ORDER BY d.id DESC LIMIT 1''',(item['id'],body,item['title'],int(ai_permitted(item)))).fetchone()
            if groups:
                conn.execute('DELETE FROM publication_groups WHERE member_id=?',(item['id'],))
            if duplicate:
                if groups:
                    conn.execute('INSERT INTO publication_groups VALUES(?,?)',(item['id'],duplicate[0]))
                    conn.execute('UPDATE publication_groups SET primary_id=? WHERE primary_id=?',(duplicate[0],item['id']))
                decision.update(decision='archive',reason='Точная копия; оригиналы сохранены.')
            elif groups and len(body)>=180 and item.get('publishedAt'):
                for row in conn.execute('''SELECT d.id,d.payload FROM discoveries d
                    JOIN review_state r ON r.discovery_id=d.id
                    WHERE d.demo=0 AND d.id<>? AND r.status NOT IN ('archived','rejected')
                    AND json_extract(d.payload,'$.sourceType')='Telegram'
                    AND json_extract(d.payload,'$.publishedAt') BETWEEN
                        replace(datetime(?,'-7 days'),' ','T') AND replace(datetime(?,'+7 days'),' ','T')
                    AND length(json_extract(d.payload,'$.content.normalized'))>=?
                    AND NOT EXISTS(SELECT 1 FROM known_identities k WHERE k.discovery_id=d.id AND k.processed_at IS NOT NULL)
                    ORDER BY abs(julianday(json_extract(d.payload,'$.publishedAt'))-julianday(?)),d.id LIMIT 40''',
                    (item['id'],item['publishedAt'],item['publishedAt'],len(body),item['publishedAt'])):
                    other=json.loads(row['payload'])
                    if (len(source_text(other)),row['id']) <= (len(body),item['id']):
                        continue
                    if same_event(item,other) and triage(other,excluded)['decision']=='candidate':
                        conn.execute('INSERT INTO publication_groups VALUES(?,?)',(item['id'],row['id']))
                        break
        score=prefilter(item)['score']
        conn.execute('INSERT INTO prefilter_decisions VALUES(?,?,?,?,?,?) ON CONFLICT(discovery_id) DO UPDATE SET fingerprint=excluded.fingerprint,decision=excluded.decision,reason=excluded.reason,score=excluded.score,updated_at=excluded.updated_at',
            (item['id'],decision['fingerprint'],decision['decision'],decision['reason'],score,now()))
        protected=bool(item['notes'].strip() or item['favorite'] or item['interesting'] or item['collections'] or item.get('digestDecision') or
            conn.execute('SELECT 1 FROM user_overrides WHERE discovery_id=?',(item['id'],)).fetchone())
        if not protected and decision['decision'] in ('archive','review'):
            conn.execute('UPDATE review_state SET status=?,digest_selected=0,updated_at=? WHERE discovery_id=?',
                ('archived' if decision['decision']=='archive' else 'needs_review',now(),item['id']))
            if decision['decision']=='archive' and conn.execute("SELECT 1 FROM sqlite_master WHERE name='pipeline_jobs'").fetchone():
                conn.execute("UPDATE pipeline_jobs SET status='canceled',completed_at=? WHERE discovery_id=? AND status IN ('queued','paused','waiting_for_model')",(now(),item['id']))
        return {**decision,'score':score,'protected':protected}

    def _daily_items(self,conn,include_excluded=False,selected_only=False):
        choices=include_excluded and conn.execute("SELECT 1 FROM sqlite_master WHERE name='digest_choices'").fetchone()
        extra=" OR EXISTS(SELECT 1 FROM digest_choices x WHERE x.discovery_id=d.id AND x.batch_id=? AND x.choice='exclude')" if choices else ''
        ids=[r[0] for r in conn.execute(f'''SELECT d.id FROM discoveries d JOIN review_state r ON r.discovery_id=d.id
            WHERE (r.digest_selected=1{extra})
            AND NOT EXISTS(SELECT 1 FROM known_identities k WHERE k.discovery_id=d.id AND k.processed_at IS NOT NULL)
            ORDER BY json_extract(d.payload,'$.publishedAt') DESC,d.id''',(self._get(conn,'batch'),) if choices else ())]
        if not selected_only:
            active=[r[0] for r in conn.execute('''SELECT d.id FROM discoveries d JOIN review_state r ON r.discovery_id=d.id
                WHERE d.demo=0 AND r.digest_selected=0 AND r.status NOT IN ('archived','rejected')
                AND NOT EXISTS(SELECT 1 FROM known_identities k WHERE k.discovery_id=d.id AND k.processed_at IS NOT NULL)
                ORDER BY json_extract(d.payload,'$.publishedAt') DESC,d.id LIMIT 1000''')]
            ids.extend(active)
        ids=list(dict.fromkeys(ids))
        items=[item for start in range(0,len(ids),200) for item in self._items(conn,ids[start:start+200])]
        controls=conn.execute("SELECT 1 FROM sqlite_master WHERE name='pipeline_control'").fetchone()
        row=conn.execute("SELECT value FROM pipeline_control WHERE key='settings'").fetchone() if controls else None
        show_demo=bool(self._get(conn,'demo_mode')) and (json.loads(row[0]).get('showDemo',True) if row else True)
        return [x for x in items if (not x['isDemo'] or show_demo) and (include_excluded or x.get('digestDecision')!='exclude')]

    def _metadata(self, conn):
        batch = self._get(conn, 'batch')
        return {
            'revision': self._get(conn, 'revision'), 'batch': batch,
            'demoMode':bool(self._get(conn,'demo_mode')),
            **({'offlineDemo': True} if self.offline else {}),
            'workflowCounts':self._workflow_counts(conn),
            'collections': [dict(row) for row in conn.execute('''
                SELECT c.id,c.name,SUM(CASE WHEN d.demo=0 THEN 1 ELSE 0 END) AS realCount,
                       SUM(CASE WHEN d.demo=1 THEN 1 ELSE 0 END) AS demoCount
                FROM collections c LEFT JOIN discovery_collections m ON m.collection_id=c.id
                LEFT JOIN discoveries d ON d.id=m.discovery_id
                GROUP BY c.id,c.name ORDER BY c.name COLLATE NOCASE,c.id''')],
            'processedIds': [r[0] for r in conn.execute('SELECT DISTINCT discovery_id FROM known_identities WHERE processed_at IS NOT NULL ORDER BY discovery_id')],
            'digestHistory': [dict(r) for r in conn.execute('SELECT * FROM digest_batches ORDER BY id DESC LIMIT 100')],
            'scanHistory': [dict(r) for r in conn.execute('SELECT * FROM scan_runs ORDER BY started_at DESC LIMIT 100')],
            'activity': [dict(r) for r in conn.execute('SELECT * FROM activity ORDER BY id DESC LIMIT 100')],
            'sources': [{**dict(r),'settings':json.loads(r['settings'])} for r in conn.execute('SELECT * FROM sources WHERE removed=0 ORDER BY kind DESC,name')],
            'totalItems':conn.execute('SELECT COUNT(*) FROM discoveries'+('' if self._get(conn,'demo_mode') else ' WHERE demo=0')).fetchone()[0],
        }

    def _workflow_counts(self,conn,real_only=False):
        # Aggregate SQLite states, independent of the currently loaded page.
        active="NOT EXISTS(SELECT 1 FROM known_identities k WHERE k.discovery_id=d.id AND k.processed_at IS NOT NULL)"
        controls=conn.execute("SELECT 1 FROM sqlite_master WHERE name='pipeline_control'").fetchone()
        settings=conn.execute("SELECT value FROM pipeline_control WHERE key='settings'").fetchone() if controls else None
        show_demo=self._get(conn,'demo_mode') and (json.loads(settings[0]).get('showDemo',False) if settings else True)
        demo='' if show_demo and not real_only else ' AND d.demo=0'
        has_choices=conn.execute("SELECT 1 FROM sqlite_master WHERE name='digest_choices'").fetchone()
        choice="coalesce(x.choice,'')" if has_choices else "''"
        join='LEFT JOIN digest_choices x ON x.discovery_id=d.id AND x.batch_id=?' if has_choices else ''
        rows=conn.execute(f'''SELECT r.status,r.digest_selected,{choice} AS choice,COUNT(*) AS n
            FROM discoveries d JOIN review_state r ON r.discovery_id=d.id
            {join} WHERE {active}{demo} GROUP BY r.status,r.digest_selected,{choice}''',(self._get(conn,'batch'),) if has_choices else ()).fetchall()
        counts={'digest':0,'review':0,'watch':0,'candidates':0,'active':0,'archive':0}
        for row in rows:
            archived=row['status'] in ('archived','rejected') or row['choice']=='exclude'
            counts['archive' if archived else 'active']+=row['n']
            if not archived:
                counts['digest' if row['digest_selected'] and row['choice']!='review' else 'review' if row['status']=='needs_review' or row['choice']=='review' else 'watch' if row['status']=='deferred' else 'candidates']+=row['n']
        return counts

    @staticmethod
    def _public_item(item):
        return {key:value for key,value in item.items() if not key.startswith('_')}

    def snapshot(self):
        with self.database.connection() as conn:
            items=self._items(conn,limit=200)
            merged={x['id']:self._public_item(x) for x in [*items,*self._daily_items(conn,True)]}
            return {'contractVersion': 1, 'items': list(merged.values()),'nextOffset':len(items),
                    'preferences': {r[0]: json.loads(r[1]) for r in conn.execute('SELECT * FROM preferences')},
                    **self._metadata(conn)}

    def page(self, offset, limit=100, collection=None):
        require(type(offset) is int and 0<=offset<=1000000 and type(limit) is int and 1<=limit<=100)
        with self.database.connection() as conn:
            if collection is not None:
                text(collection, 100)
            items=self._items(conn,limit=limit,offset=offset,collection=collection)
            return {'contractVersion':1,'items':[self._public_item(i) for i in items],'nextOffset':offset+len(items),**self._metadata(conn)}

    @staticmethod
    def _validate_patch(conn, patch):
        require(isinstance(patch, dict) and 0 < len(patch) <= len(MUTABLE) and set(patch) <= MUTABLE)
        for key, value in patch.items():
            if key in {'favorite', 'interesting', 'digestSelected'}:
                require(type(value) is bool)
            elif key == 'reviewStatus':
                require(value in STATUSES)
            elif key == 'digestDecision':
                require(value in ('keep','exclude','review','later',None))
            elif key == 'category':
                require(value in CATEGORIES)
            elif key == 'priority':
                require(value in {'high', 'medium', 'low'})
            elif key == 'reviewReason':
                require(value in REASONS)
            elif key == 'collections':
                available = {r[0] for r in conn.execute('SELECT id FROM collections')}
                require(isinstance(value, list) and len(value) <= len(available)
                        and all(isinstance(c, str) and c in available for c in value) and len(set(value)) == len(value))

    @staticmethod
    def _validate_preferences(patch):
        require(isinstance(patch, dict) and bool(patch) and set(patch) <= set(DEFAULTS))
        for key, value in patch.items():
            expected = DEFAULTS[key]
            require(type(value) is type(expected) or (key == 'split' and type(value) is float))
            if key == 'welcomeStep':
                require(value in {'start', 'telegram', 'interests', 'ai', 'finish', 'done'})
            elif key == 'language':
                require(value in {'ru', 'en'})
            elif key == 'fontSize':
                require(value in [15, 17, 19, 21])
            elif key == 'split':
                require(40 <= value <= 66)
            elif key == 'readingWidth':
                require(value in {'narrow', 'comfortable', 'wide'})
            elif key == 'density':
                require(value in {'compact', 'comfortable'})
            elif key == 'provider':
                require(value in {'rules', 'openrouter', 'ollama'})

    def execute(self, request):
        require(isinstance(request, dict) and set(request) == {'contractVersion', 'requestId', 'revision', 'action'})
        require(request['contractVersion'] == 1 and type(request['revision']) is int)
        request_id = text(request['requestId'], 100)
        action = request['action']
        require(isinstance(action, dict))
        kind = action.get('type')
        require(kind in {'patch', 'note', 'prefs', 'undo', 'finish', 'digest_event', 'source', 'source_save','source_deactivate','collection_save','collection_delete','collection_member','scan_start', 'scan_step', 'scan_cancel'})
        allowed = {
            'patch': {'type','id','patch'}, 'note': {'type','id','notes'}, 'prefs': {'type','patch'},
            'undo': {'type'}, 'finish': {'type','cleanup'}, 'digest_event': {'type','kind'},
            'source': {'type','sourceType','enabled','interval'},
            'scan_step': {'type','runId','phase'}, 'scan_cancel': {'type','runId'},
            'scan_start': {'type','runId'},
            'source_save': {'type','source'},'source_deactivate':{'type','id'},
            'collection_save': {'type','collection','name'}, 'collection_delete': {'type','collection'},
            'collection_member': {'type','id','collection','included'},
        }
        require(set(action) <= allowed[kind])
        with self.database.connection(write=True) as conn:
            previous = conn.execute('SELECT result FROM commands WHERE request_id=?', (request_id,)).fetchone()
            if previous:
                return json.loads(previous[0])
            if request['revision'] != self._get(conn, 'revision'):
                raise DataError('REVISION_CONFLICT', 'Данные изменились в другом окне. Обновите состояние.')
            changed = []
            extra = {}
            if kind in {'collection_save', 'collection_delete', 'collection_member'}:
                changed = self._change_collection(conn, kind, action)
            elif kind=='source_save':
                try:
                    source=configuration(action.get('source'))
                except SourceError as exc:
                    raise DataError('INVALID_INPUT',str(exc)) from exc
                current=conn.execute('SELECT kind,url FROM sources WHERE id=?',(source['id'],)).fetchone()
                require(current is None or current['kind']!='demo','Демо-план редактируется отдельно.')
                duplicate=conn.execute("SELECT 1 FROM sources WHERE url=? AND kind=? AND id<>? AND removed=0",(source['url'],source['kind'],source['id'])).fetchone()
                require(not duplicate,'Этот источник уже добавлен.')
                if current is not None and (current['url']!=source['url'] or current['kind']!=source['kind']):
                    conn.execute("UPDATE sources SET removed=1,enabled=0,status='disabled',updated_at=? WHERE id=?",(now(),source['id']))
                    source['id']='source-'+uuid.uuid4().hex
                conn.execute('''INSERT INTO sources(id,type,name,url,enabled,kind,settings,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)
                             ON CONFLICT(id) DO UPDATE SET name=excluded.name,type=excluded.type,url=excluded.url,
                             enabled=excluded.enabled,kind=excluded.kind,settings=excluded.settings,removed=0,updated_at=excluded.updated_at''',
                             (source['id'],source['type'],source['name'],source['url'],source['enabled'],source['kind'],encode(source['settings']),now(),now()))
            elif kind=='source_deactivate':
                source_id=text(action.get('id'))
                require(conn.execute("SELECT 1 FROM sources WHERE id=? AND kind<>'demo'",(source_id,)).fetchone() is not None)
                conn.execute("UPDATE sources SET removed=1,enabled=0,status='disabled',updated_at=? WHERE id=?",(now(),source_id))
            elif kind in {'patch', 'note'}:
                item_id = text(action.get('id'))
                records = self._items(conn, [item_id])
                require(bool(records), 'Материал не найден.')
                item = records[0]
                if kind == 'patch':
                    patch = action.get('patch')
                    self._validate_patch(conn, patch)
                    if item.get('isDemo') is False and 'reviewStatus' in patch and 'digestDecision' not in patch:
                        decision={'needs_review':'review','deferred':'later','archived':'exclude','rejected':'exclude'}.get(patch['reviewStatus'])
                        if decision or item.get('digestDecision') in ('review','later','exclude'):
                            patch={**patch,'digestSelected':False,'digestDecision':decision}
                    if patch.get('digestDecision') in ('keep','review','exclude','later'):
                        decision=patch['digestDecision']
                        patch={**patch,'digestSelected':decision=='keep','reviewStatus':patch.get('reviewStatus',{'keep':'new','review':'needs_review','exclude':'archived','later':'deferred'}[decision])}
                    elif 'digestDecision' in patch and patch['digestDecision'] is None and item.get('digestDecision')=='exclude':
                        patch={**patch,'digestSelected':False,'reviewStatus':'new'}
                    elif 'digestSelected' in patch:
                        patch={**patch,'reviewStatus':patch.get('reviewStatus','new' if patch['digestSelected'] and item['reviewStatus']!='reviewed' else item['reviewStatus'])}
                    if patch.get('digestSelected') and conn.execute('SELECT 1 FROM known_identities WHERE discovery_id=? AND processed_at IS NOT NULL', (item_id,)).fetchone():
                        raise DataError('ALREADY_PROCESSED', 'Материал уже включён в завершённую подборку.')
                    if patch.get('digestSelected') and not item['digestSelected']:
                        require(conn.execute('SELECT COUNT(*) FROM review_state WHERE digest_selected=1').fetchone()[0]<1000,
                                'В одной подборке можно выбрать до 1000 материалов. Завершите текущую подборку.')
                    self._meta(conn, 'undo', {'id': item_id, 'patch': {key: item.get(key) for key in patch}})
                    if item.get('isDemo') is False and 'digestSelected' in patch and 'digestDecision' not in patch:
                        patch={**patch,'digestDecision':'keep' if patch['digestSelected'] else 'exclude'}
                        self._meta(conn,'undo',{'id':item_id,'patch':{key:item.get(key) for key in patch}})
                    if patch.get('digestDecision') in ('keep','review','exclude','later'):
                        patch={**patch,'digestSelected':patch['digestDecision']=='keep'}
                    if patch.get('reviewStatus') in ('archived','rejected'):
                        patch={**patch,'digestSelected':False}
                    item.update(patch)
                    if 'digestDecision' in patch:
                        self._digest_choice(conn,item_id,patch['digestDecision'])
                else:
                    notes = action.get('notes')
                    require(isinstance(notes, str) and len(notes) <= 50000)
                    item['notes'] = notes
                self._write_item(conn, item)
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name='user_overrides'").fetchone():
                    conn.execute('INSERT INTO user_overrides VALUES(?,?,?) ON CONFLICT(discovery_id) DO UPDATE SET kind=excluded.kind,created_at=excluded.created_at',
                                 (item_id,'manually_verified' if kind=='patch' and action['patch'].get('reviewStatus')=='reviewed' else 'manual_edit',now()))
                changed = [item_id]
                self._sync_members(conn)
            elif kind == 'prefs':
                patch = action.get('patch')
                self._validate_preferences(patch)
                conn.executemany('UPDATE preferences SET value=? WHERE key=?', [(encode(v), k) for k,v in patch.items()])
                extra['preferences'] = {r[0]: json.loads(r[1]) for r in conn.execute('SELECT * FROM preferences')}
            elif kind == 'undo':
                undo = self._get(conn, 'undo')
                if undo:
                    item = self._items(conn, [undo['id']])[0]
                    item.update(undo['patch'])
                    if 'digestDecision' in undo['patch']:
                        self._digest_choice(conn,item['id'],undo['patch']['digestDecision'])
                    self._write_item(conn, item)
                    changed = [item['id']]
                    self._meta(conn, 'undo', None)
                    self._sync_members(conn)
            elif kind == 'finish':
                require(type(action.get('cleanup')) is bool)
                controls=conn.execute("SELECT 1 FROM sqlite_master WHERE name='pipeline_control'").fetchone()
                owner=conn.execute("SELECT value FROM pipeline_control WHERE key='owner'").fetchone() if controls else None
                if owner and json.loads(owner[0]):
                    raise DataError('PIPELINE_BUSY','Приостановите текущую обработку перед завершением обзора.')
                batch = self._get(conn, 'batch')
                # Finishing a digest must not consume unread/unanalysed candidates.
                selected = [item['id'] for item in self._daily_items(conn,True,selected_only=True)
                            if (item['digestSelected'] and item.get('digestDecision')!='review') or item.get('digestDecision')=='exclude']
                require(bool(selected), 'Подборка пуста.')
                self._sync_members(conn)
                for item in (x for start in range(0,len(selected),200) for x in self._items(conn,selected[start:start+200])):
                    item['digestSelected'] = False
                    if action['cleanup'] and not (item['favorite'] or item['notes'].strip() or item['collections']):
                        item['reviewStatus'] = 'archived'
                    self._write_item(conn, item)
                    conn.execute('UPDATE known_identities SET processed_at=? WHERE discovery_id=?', (now(), item['id']))
                conn.execute('UPDATE digest_batches SET status=?,completed_at=?,cleaned_at=? WHERE id=?',
                             ('cleaned' if action['cleanup'] else 'completed', now(), now() if action['cleanup'] else None, batch))
                self._meta(conn, 'batch', batch + 1)
                self._meta(conn, 'undo', None)
                create_digest(conn,batch+1)
                changed = selected
            elif kind == 'digest_event':
                event = action.get('kind')
                require(event in {'prepared', 'copied', 'download_requested'})
                batch = self._get(conn, 'batch')
                self._sync_members(conn)
                require(conn.execute('SELECT 1 FROM digest_members WHERE batch_id=?', (batch,)).fetchone() is not None, 'Подборка пуста.')
                conn.execute('UPDATE digest_batches SET status=? WHERE id=?', ('exported' if event == 'copied' else 'prepared', batch))
                conn.execute('INSERT INTO digest_exports(batch_id,kind,created_at) VALUES(?,?,?)', (batch, event, now()))
            elif kind == 'source':
                source_type = action.get('sourceType')
                require(source_type in {'Telegram', 'GitHub', 'RSS', 'Website', 'PyPI'})
                require('enabled' in action or 'interval' in action)
                if 'enabled' in action:
                    require(type(action['enabled']) is bool)
                    conn.execute("UPDATE sources SET enabled=?,updated_at=? WHERE type=? AND kind='demo'", (int(action['enabled']), now(), source_type))
                if 'interval' in action:
                    require(action['interval'] in {'evening', 'manual', 'hourly'})
                    conn.execute("UPDATE sources SET interval=?,updated_at=? WHERE type=? AND kind='demo'", (action['interval'], now(), source_type))
            elif kind == 'scan_start':
                require(bool(self._get(conn,'demo_mode')),'Демонстрационный сбор доступен только в отдельном demo-профиле.')
                run_id=text(action.get('runId'),100)
                conn.execute("INSERT OR IGNORE INTO scan_runs(id,started_at,status) VALUES(?,?,'running')",(run_id,now()))
            elif kind == 'scan_step':
                require(bool(self._get(conn,'demo_mode')),'Демонстрационный сбор доступен только в отдельном demo-профиле.')
                run_id, phase = text(action.get('runId'), 100), action.get('phase')
                require(type(phase) is int and 0 <= phase < 6)
                run = conn.execute('SELECT * FROM scan_runs WHERE id=?', (run_id,)).fetchone()
                if run is None:
                    require(phase == 0)
                    conn.execute("INSERT INTO scan_runs(id,started_at,status) VALUES(?,?,'running')", (run_id, now()))
                else:
                    require(run['status'] == 'running' and run['processed'] == phase * 2)
                added, duplicates = self._import(conn, SEED['items'][phase*2:phase*2+2])
                done = phase == 5
                conn.execute('''UPDATE scan_runs SET processed=processed+2,new_count=new_count+?,duplicate_count=duplicate_count+?,
                             status=?,completed_at=? WHERE id=?''', (added, duplicates, 'completed' if done else 'running', now() if done else None, run_id))
                extra['processed'] = 2
            elif kind == 'scan_cancel':
                run_id = text(action.get('runId'), 100)
                conn.execute("INSERT OR IGNORE INTO scan_runs(id,started_at,status) VALUES(?,?,'running')",(run_id,now()))
                conn.execute("UPDATE scan_runs SET status='cancelled',completed_at=? WHERE id=? AND status='running'", (now(), run_id))
            conn.execute('INSERT INTO activity(kind,discovery_id,created_at) VALUES(?,?,?)', (kind, action.get('id'), now()))
            self._meta(conn, 'revision', self._get(conn, 'revision') + 1)
            changed_items=[self._public_item(item) for start in range(0,len(changed),200)
                           for item in self._items(conn,changed[start:start+200])]
            result = {'contractVersion': 1, 'items': changed_items, **self._metadata(conn), **extra}
            conn.execute('INSERT INTO commands VALUES(?,?,?)', (request_id, encode(result), now()))
            return result

    def _change_collection(self, conn, kind, action):
        key = action.get('collection')
        if kind == 'collection_save':
            name = text(action.get('name'), 80).strip()
            require(name and all(ord(char) >= 32 for char in name), 'Укажите название коллекции.')
            if key is None:
                conn.execute('INSERT INTO collections(id,name,created_at,updated_at) VALUES(?,?,?,?)',
                             ('collection-'+uuid.uuid4().hex, name, now(), now()))
                return []
        text(key, 100)
        require(conn.execute('SELECT 1 FROM collections WHERE id=?', (key,)).fetchone(),
                'Коллекция больше не существует.')
        if kind == 'collection_save':
            conn.execute('UPDATE collections SET name=?,updated_at=? WHERE id=?', (name, now(), key))
        elif kind == 'collection_delete':
            conn.execute('DELETE FROM discovery_collections WHERE collection_id=?', (key,))
            conn.execute('DELETE FROM collections WHERE id=?', (key,))
            undo = self._get(conn, 'undo')
            if undo and key in undo['patch'].get('collections', []):
                undo['patch']['collections'].remove(key)
                self._meta(conn, 'undo', undo)
        else:
            item_id = text(action.get('id'))
            included = action.get('included')
            require(type(included) is bool and self._items(conn, [item_id]), 'Публикация не найдена.')
            if included:
                conn.execute('INSERT OR IGNORE INTO discovery_collections VALUES(?,?)', (item_id, key))
            else:
                conn.execute('DELETE FROM discovery_collections WHERE discovery_id=? AND collection_id=?', (item_id, key))
            return [item_id]
        return []

    def interrupt_runs(self, run_ids):
        with self.database.connection(write=True) as conn:
            for run_id in run_ids:
                conn.execute("UPDATE scan_runs SET status='interrupted',completed_at=? WHERE id=? AND status='running'",(now(),run_id))
