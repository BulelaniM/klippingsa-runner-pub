"""Package verified local review outputs; never upload or activate."""
import pathlib,json,sqlite3,hashlib,shutil,time
DEV=pathlib.Path(__file__).resolve().parents[1];STAGE=DEV/'work/visual_bridge_runtime';OUT=DEV/'reports/documentary_restoration_20261029'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def run():
    job='2d96fc55b37b9b6a3affae49c8e07a87'
    with sqlite3.connect(STAGE/'work/cloud_production/queue.db') as db:
        db.row_factory=sqlite3.Row;row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone())
        if row['status']!='completed':raise RuntimeError('RENDER_COMPLETION_REQUIRED')
        p=json.loads(row['payload']);parents=[dict(r) for r in db.execute('SELECT j.* FROM jobs j JOIN dependencies d ON j.id=d.parent WHERE d.job=?',(job,))]
        if any(r['status']!='completed' for r in parents):raise RuntimeError('NARRATION_COMPLETION_REQUIRED')
        if db.execute("SELECT 1 FROM jobs WHERE queue='delivery' AND json_extract(payload,'$.episode_id')=?",(p['episode_id'],)).fetchone():raise RuntimeError('OWNER_REVIEW_MUST_PRECEDE_DELIVERY')
    artifact=pathlib.Path(row['artifact'])
    if sha(artifact)!=row['artifact_sha']:raise RuntimeError('RENDER_RECEIPT_HASH_CHANGED')
    metadata=json.loads(artifact.read_text())['source_story']
    qa=metadata['qa']
    if not qa.get('full_decode_checked') or qa.get('critical_failures'):raise RuntimeError('FULL_QA_REQUIRED')
    native=STAGE/p['plan_path'];plan=json.loads(native.read_text());d=json.loads((STAGE/'dossiers'/(p['dossier_id']+'.json')).read_text())
    media=STAGE/'out'/(p['run_stamp']+'_source_story.mp4');thumb=pathlib.Path(metadata['thumbnail_path'])
    full=json.loads(artifact.with_suffix('.full_qa.json').read_text())
    if full['plan_sha256']!=sha(native) or not any(o['sha256']==sha(media) for o in full['outputs']):raise RuntimeError('FULL_QA_ARTIFACT_BINDING_CHANGED')
    if sha(thumb)!=metadata['thumbnail_sha256']:raise RuntimeError('THUMBNAIL_HASH_CHANGED')
    results={}
    for source,name in ((media,'Paper_Trail_Maumela_REVIEW.mp4'),(thumb,'Paper_Trail_Maumela_thumbnail.jpg'),(native,'review_native_plan.json'),(artifact,'review_render_metadata.json'),(artifact.with_suffix('.full_qa.json'),'review_full_qa.json')):
        dest=OUT/name;shutil.copy2(source,dest);results[name]={'path':str(dest),'sha256':sha(dest),'size_bytes':dest.stat().st_size}
    prefix=p['run_stamp']+'_source_story'
    for source in (STAGE/'out').glob(prefix+'*'):
        if source.is_file() and source.suffix in ('.json','.jpg'):shutil.copy2(source,OUT/source.name)
    voices=[]
    for r in parents:
        receipt=pathlib.Path(r['artifact']).with_suffix('.wav.receipt.json');body=json.loads(receipt.read_text())
        if not body.get('cache_reuse') or body.get('new_remote_synthesis') is not False:raise RuntimeError('VERIFIED_AUDIO_REUSE_REQUIRED')
        voices.append({'job_id':r['id'],'artifact_sha256':r['artifact_sha'],'cache_receipt_sha256':sha(receipt),'source_job_id':body['source_job_id'],'new_remote_synthesis':False})
    source_proof=STAGE/d['narrative_proof']['path'];shutil.copy2(source_proof,OUT/'reviewed_narrative.json')
    report={'status':'RENDERED_FOR_OWNER_REVIEW_NOT_RELEASE_ACCEPTED','at':time.time(),'episode':p['episode_id'],'dossier':p['dossier_id'],'render_job':job,'title':d['title'],'narration_words':sum(len(b['text'].split()) for b in d['beats']),'source_urls':[s['url'] for s in d['sources']],'narrative_proof_sha256':sha(source_proof),'artifacts':results,'qa':qa,'visual_timeline_qa':metadata.get('visual_timeline_qa'),'audio_reuse':voices,'new_uploads':0,'scheduler_paused':True,'limitations':['Short case explainer; below configured long-form target','Three licensed model-context photographs are repeated; no specific preserved-vehicle footage','Source pages share underlying SIU assertions','Human owner review pending; numerical coverage does not approve editorial quality']}
    (OUT/'review_evidence.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({'status':report['status'],'episode':report['episode'],'artifacts':results,'qa_status':qa['status'],'coverage':report['visual_timeline_qa']}))
if __name__=='__main__':run()
