"""Pinned synthetic v5 responses for the offline demo. Never calls a provider."""
from .ai.contracts import fingerprint
from .ai.intelligence_contract import LEAN_WEIGHTS, validate
from .ai.quality_gate import assess
from .content import evidence, grounded_evidence, interpretation_warnings
from .workflow import route_result

SAMPLES = (
    ('model', 'Northstar 2.0 model release', 'Northstar 2.0 supports offline batch inference using an 8 GB memory profile. The release includes a migration guide and versioned weights.',
     'Northstar 2.0 поддерживает пакетный запуск без сети.', 'Northstar 2.0 supports offline batch inference.', 'digest', (4,3,4)),
    ('tool', 'Paperclip CLI ships dry-run', 'Paperclip CLI adds dry-run support for local task manifests. The guide explains how to preview permissions before applying changes.',
     'Paperclip CLI показывает разрешения до применения изменений.', 'Paperclip CLI previews permissions before applying changes.', 'digest', (4,4,3)),
    ('guide', 'Harbor setup guide', 'Harbor documents a local backup and restore workflow. The walkthrough explains how to verify the restored database before switching profiles.',
     'Harbor описывает проверку восстановленной базы перед переключением профиля.', 'Harbor documents how to verify a restored database before switching profiles.', 'digest', (4,4,3)),
    ('announcement', 'Juniper offline catalog', 'Juniper announced an offline catalog for plugin metadata. The named feature is documented in the announcement; setup instructions are still pending.',
     'Juniper анонсировал каталог метаданных для работы без сети.', 'Juniper announced an offline catalog for plugin metadata.', 'digest', (4,3,2)),
    ('ambiguous', 'Pinecone Bridge compatibility report', 'Pinecone Bridge reports compatibility with the new format, while its sample log reports an unsupported schema. The affected edition is unclear.',
     'Два фрагмента отчёта Pinecone Bridge расходятся в описании совместимости.', 'Two parts of the Pinecone Bridge report disagree about compatibility.', 'review', (3,2,2)),
    ('unrelated', 'Porch club meeting schedule', 'The Porch club published a list of meeting dates for its members. The schedule covers social events and local gatherings.',
     'Клуб Porch опубликовал расписание встреч.', 'The Porch club published its meeting schedule.', 'archive', (0,0,2)),
    ('advertisement', 'Starboard course promotion', 'Starboard offers a discount on a paid course. The announcement contains a signup link and promotional code without technical detail.',
     'Starboard рекламирует платный курс со скидкой.', 'Starboard is promoting a discounted paid course.', 'archive', (0,0,1)),
    ('related', 'Northstar migration note', 'The Northstar maintainers published a separate migration note for Northstar 2.0. The note describes the previous profile format.',
     'Отдельная заметка Northstar посвящена миграции профиля.', 'A separate Northstar note covers profile migration.', 'watch', (3,1,2)),
    ('error', 'Cedar library changelog', 'Cedar published a changelog describing a change to its local indexing options. This source text stays available after the sample analysis error.',
     '', '', 'error', (0,0,0)),
)

UNSURE = 'Из исходника нельзя однозначно определить совместимость.'
SUMMARY_REASON = 'Учебный результат показывает, как сведения из поста влияют на отбор.'
FAILED = 'Демо: ответ не прошёл проверку JSON. Оригинал сохранён.'


def seed(data, conn):
    from .service import encode, now

    stamp = now()
    for key, title, body, brief, brief_en, proposal, grades in SAMPLES:
        item_id = 'offline-case-' + key
        job_id = 'offline-job-' + key
        item = dict(id=item_id, title=title, summary=body, sourceId='Synthetic Telegram Lab',
                    sourceType='Telegram', publishedAt=stamp, category='Developer Tools',
                    priority='medium', reviewStatus='new', collections=[], interesting=False,
                    favorite=False, digestSelected=False, verified=False, notes='', articleLinks=[],
                    why='', content={'normalized':body,'availability':'full_excerpt'}, isDemo=True)
        data._import(conn, [item])
        item = data._items(conn,[item_id])[0]
        fp = fingerprint({**item,'_pipeline':True})
        completed_status = 'failed'
        result_ref = None
        if proposal != 'error':
            uncertain = [{'kind':'material','text':UNSURE}] if proposal == 'review' else []
            result = validate(dict(summary_ru=brief, topic=title, interest_id='p1' if grades[0] else None,
                scores=dict(zip(LEAN_WEIGHTS,grades)), reason=SUMMARY_REASON,
                key_facts=[{'quote':body.split('. ',1)[0], 'ref':'source:0'}],
                uncertainties=uncertain, proposed_route=proposal), 'lean')
            result.update(demo_fixture=True, demo_summary_en=brief_en,
                          interest_name='Developer Tools' if grades[0] else None,
                          interest_profile_id='offline-tools' if grades[0] else None)
            for fact in result['key_facts']:
                fact['text'] = brief
            result['grounding'] = grounded_evidence(item,result['key_facts'])
            result['grounding']['warnings'] = interpretation_warnings(item,result)
            result['quality'] = assess(item,result)
            result['utility'] = dict(score=result['quality']['routing_score'], weights=LEAN_WEIGHTS,
                                     algorithm_version=2, actual_model='offline-fixture', assessed_at=stamp)
            route, reason = route_result(item,result)
            completed_status = 'needs_review' if route == 'review' else 'completed'
            result_ref = conn.execute('INSERT INTO ai_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING rowid',
                (item_id,'demo','offline-fixture',5,5,fp,'offline-fixture',encode(result),stamp,stamp,0,'{}',0)).fetchone()[0]
            status = {'digest':'new','watch':'deferred','review':'needs_review','archive':'archived'}[route]
            conn.execute('UPDATE review_state SET status=?,digest_selected=? WHERE discovery_id=?',
                         (status,int(route == 'digest'),item_id))
        conn.execute("""INSERT INTO pipeline_jobs(id,discovery_id,priority,fingerprint,provider,model,prompt_version,
            schema_version,status,created_at,completed_at,error_code,error,result_ref)
            VALUES(?,?,0,?,'demo','offline-fixture',4,4,?,?,?,?,?,?)""",
            (job_id,item_id,fp,completed_status,stamp,stamp,'AI_INVALID_OUTPUT' if proposal=='error' else None,
             FAILED if proposal=='error' else None,result_ref))
        if result_ref is not None:
            summary = {'summary_ru':brief, 'demo_summary_en':brief_en, 'why_it_matters':SUMMARY_REASON,
                       'interest_id':result['interest_profile_id'], 'interest_name':result['interest_name']}
            provenance = {**evidence(item),'demo_fixture':True, 'user_override':False, 'ai_confidence':None,
                          'automatically_proposed':route=='digest', 'utility':result['utility'],
                          'quality':result['quality'], 'grounding':result['grounding'],
                          'ai_interpretation':summary if result['quality']['summary_allowed'] else None}
            conn.execute('INSERT INTO pipeline_decisions VALUES(?,?,?,?,?,?)',
                         (job_id,item_id,route,reason,encode(provenance),stamp))
    conn.execute('INSERT INTO publication_groups VALUES(?,?)',('offline-case-related','offline-case-model'))
    conn.execute("INSERT INTO discovery_collections VALUES('offline-case-guide','python_dev')")
