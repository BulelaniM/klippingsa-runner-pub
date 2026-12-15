"""Bounded owner-requested single-story review; never starts the scheduler."""
import argparse,json,os,pathlib,sys,time,shutil
DEV=pathlib.Path(__file__).resolve().parents[1]
ROOT=DEV/'work/visual_bridge_runtime'

def sync():
    for folder in ('sources','newsroom'):
        for p in (DEV/folder).glob('*.py'):shutil.copy2(p,ROOT/folder/p.name)
    for name in ('bot.py','original_graphics.py','tactile_compositor.py','audio_mastering.py','production_controller.py','edit_director.py','edit_compiler.py','longform_pacing.py','editorial_reuse.py','provider_clients.py','channel_editorial.py','channel_policy.py','bot_editorial_pro.py','thumbnail_generator.py','plan_v3_extensions.py','cloud_production/production_handlers.py','cloud_production/narration_cache.py','cloud_production/plan_handoff.py'):
        shutil.copy2(DEV/name,ROOT/name)
    for name in ('tools/plan_v3_live_sfx_adapter.py','tools/plan_v3_visual_overlay_adapter_v1.py','timebase_consumer_contract_v1/timeline_consumer_contract.py'):
        relative='work/experiments/plan_v3_editing_director/'+name
        target=ROOT/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(DEV/relative,target)


def research():
    from sources.story_pipeline import StoryPipeline
    from sources.search_router import SearchRouter
    from newsroom.common import digest,write_json
    cfg=json.loads((ROOT/'config/story_research.json').read_text(encoding='utf-8-sig'));cfg['DAILY_SCREEN_LIMIT']=10
    write_json(ROOT/'config/story_research.json',cfg)
    # Select the owner's named event from the existing actual SIU dossier.
    candidates=[]
    for path in (ROOT/'dossiers').glob('*.json'):
        for s in json.loads(path.read_text(encoding='utf-8-sig')).get('sources',[]):
            if 'siu.org.za/' in s.get('url','') and 'ferrari' in s.get('url','').lower():candidates.append(s)
    if not candidates:raise ValueError('EXISTING_MAUMELA_SOURCE_NOT_FOUND')
    seed=max(candidates,key=lambda s:'dismissal' in s['url'])
    seed={**seed,'canonical_url':seed['url'],'kind':'news','title':seed.get('title') or 'Morgan Maumela Ferrari SF90 preservation order Tembisa Hospital'}
    router=SearchRouter(ROOT);hits=router.search('Morgan Maumela Ferrari SF90 Tembisa (site:sabcnews.com OR site:iol.co.za OR site:timeslive.co.za OR site:news24.com OR site:dailymaverick.co.za OR site:newzroomafrika.tv)','visual_reference','C')
    identity=digest(['single_story_review_v1',seed['url']])[:24]
    write_json(ROOT/'reports/single_story_review/search.json',{'seed':seed,'hits':hits,'provider_status':router.last_report})
    try:result=StoryPipeline(ROOT,router=router).process(identity,[seed]+hits)
    except Exception as exc:
        write_json(ROOT/'reports/single_story_review/last_error.json',{'type':type(exc).__name__,'reason':str(exc),'provider_code':getattr(exc,'provider_code',''),'provider_message':getattr(exc,'provider_message','')});raise
    write_json(ROOT/'reports/single_story_review/research.json',result)
    print(json.dumps({'research':result.get('outcome'),'dossiers':result.get('dossiers'),'reason':result.get('reason')}),flush=True)

def run(step,revision=1):
    from production_controller import Controller
    from cloud_production.runtime import Controller as Dispatcher
    from cloud_production.production_handlers import handlers
    from newsroom.common import write_json
    result=json.loads((ROOT/'reports/single_story_review/research.json').read_text(encoding='utf-8-sig'))
    topic=result['dossiers'][0];c=Controller(ROOT);c.maintain_identities(time.time());episode=c.put('the_paper_trail',topic,time.time())
    if revision>1:
        from newsroom.common import digest
        episode=digest(['owner_review_revision',revision,'the_paper_trail',topic])[:32]
        with c.ledger.db() as db:
            db.execute('INSERT OR IGNORE INTO episodes(id,channel,dossier,state,reason,changed) VALUES(?,?,?,?,?,?)',(episode,'the_paper_trail',topic,'DISCOVERED','Owner-review visual revision; original narration retained',time.time()))
    with c.ledger.db() as db:row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
    from cloud_production.queue import Queue
    with c.ledger.db() as db: saved=db.execute('SELECT value FROM controller_state WHERE key=?',('native_handoff:'+episode,)).fetchone()
    if saved:
        with Queue(ROOT).db() as db: rendered=db.execute('SELECT status FROM jobs WHERE id=?',(json.loads(saved[0])['render_job'],)).fetchone()
        if rendered and rendered[0]=='completed':
            write_json(ROOT/'reports/single_story_review/progress.json',{'state':'RENDERED_FOR_OWNER_REVIEW','episode':episode,'topic':topic});return
    event=c.progress(row);print(json.dumps(event),flush=True)
    if step=='prepare':return
    for attempt in range(20):
        with c.ledger.db() as db:row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
        with c.ledger.db() as db: saved=db.execute('SELECT value FROM controller_state WHERE key=?',('native_handoff:'+episode,)).fetchone()
        if saved:
            from cloud_production.queue import Queue
            with Queue(ROOT).db() as db: rendered=db.execute('SELECT status FROM jobs WHERE id=?',(json.loads(saved[0])['render_job'],)).fetchone()
            if rendered and rendered[0]=='completed':
                write_json(ROOT/'reports/single_story_review/progress.json',{'state':'RENDERED_FOR_OWNER_REVIEW','episode':episode,'topic':topic});return
        event=c.progress(row);write_json(ROOT/'reports/single_story_review/progress.json',event)
        if event.get('state')=='UPLOADED_PRIVATE':return
        dispatch=Dispatcher(ROOT,{'batch_size':4},handlers=handlers(c)).tick()
        print(json.dumps(dispatch),flush=True)
        if any(e.get('status')=='HOLD_STAGE_ERROR' for e in dispatch.get('events',[])):raise ValueError('PROOF_STAGE_HELD_SEE_LOG')
        time.sleep(2)
    raise ValueError('PROOF_BOUNDED_RUN_EXHAUSTED')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('step',choices=['sync','research','prepare','run']);p.add_argument('--revision',type=int,default=1);a=p.parse_args()
    sync();sys.path.insert(0,str(ROOT));os.environ['SA_BOT_ROOT']=str(ROOT)
    if a.step=='research':research()
    elif a.step!='sync':run(a.step,a.revision)
