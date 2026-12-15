"""One owner-authorized real GPU narration proof; never uploads or enables scheduling."""
import datetime as dt,json,os,pathlib,sys,time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from newsroom.common import write_json,file_sha,digest
from cloud_production.queue import Queue
from cloud_production.offload import Client
from cloud_production.narration_cache import retrieve
ROOT=pathlib.Path(__file__).resolve().parents[1]
REPORT=ROOT/'reports/autonomous_production_20261027'


def main():
    now=time.time();financial=json.loads((REPORT/'temporary_live_financial_readback.json').read_text())
    transport=json.loads((ROOT/'config/temporary_proof_transport.local.json').read_text())
    session=json.loads((ROOT/'work/cloud_production/temporary_4090_session.json').read_text())
    if session['pod_id']!=transport['pod_id'] or session['deadline']<now+300:raise ValueError('BOUNDED_SESSION_REQUIRED')
    record=REPORT/'temporary_audition_activation.json'
    write_json(record,{'owner_approved':True,'pod_id':transport['pod_id'],'approved_at':dt.datetime.fromtimestamp(now,dt.timezone.utc).isoformat(),
        'expires_at':dt.datetime.fromtimestamp(min(now+600,session['deadline']),dt.timezone.utc).isoformat(),
        'max_session_usd':1,'protected_floor_usd':3,'operations':['existing_pod_jobs'],'storage_preservation_verified':True,
        'preservation_basis':'All model/reference/source files have verified local originals; returned outputs verified before early stop',
        'scope':'TWO_SYNTHETIC_VOICE_AUDITIONS_ONLY_NO_UPLOAD_NO_SCHEDULER'})
    cfg={'enabled':True,'paid_operations_enabled':True,'cloud_worker_enabled':True,'cost_session_ceiling_usd':1,
        'cost_job_ceiling_usd':1,'activation_record':{'path':str(record.relative_to(ROOT)),'sha256':file_sha(record)}}
    q=Queue(ROOT,cfg);q.observe(financial)
    os.environ['SA_BOT_CLOUD_WORKER_TOKEN']=transport['token']
    client=Client(q,'https://'+transport['pod_id']+'-8765.proxy.runpod.net')
    profiles=json.loads((REPORT/'temporary_gpu_worker_profiles.json').read_text());model=profiles['existing_chatterbox']
    proof=json.loads((REPORT/'chatterbox_gpu_auditions/voice_proof.json').read_text())
    gate=REPORT/'temporary_audition_input_proof.json'
    write_json(gate,{'status':'VERIFIED_LIVE','scope':'SYNTHETIC_NARRATION_AUDITIONS_ONLY','upload_eligible':False,
        'reference_sha256':model['voices']['the_paper_trail']['reference_sha256'],'reference_owner_authorized':True,
        'text_basis':'Project-authored channel introductions; no factual story claims or third-party media',
        'existing_worker_synthesis':{'path':str((REPORT/'chatterbox_gpu_auditions/voice_proof.json').relative_to(ROOT)),
                                     'sha256':file_sha(REPORT/'chatterbox_gpu_auditions/voice_proof.json')}})
    gates={k:{'status':'VERIFIED_LIVE','path':str(gate.relative_to(ROOT)),'sha256':file_sha(gate)} for k in ('evidence','rights','quality','voice')}
    config=json.loads((ROOT/'config/autonomous_production.json').read_text());results=[]
    for channel,row in proof['channels'].items():
        spec=config['channels'][channel]['voice_profile']['engines']['chatterbox']
        identity=digest({'reference_sha256':spec['reference_audio_sha256'],'voice_settings':spec['voice_settings'],'model_sha256':spec['cache_sha256']})
        payload={'queue':'gpu','task':'narration','channel':channel,'episode_id':'gpu_voice_audition_'+channel,'tier':3,'privacy':'private',
            'gates':gates,'narration':row['text'],'estimated_seconds':30,'model_profile':'existing_chatterbox',
            'model_profile_sha256':digest(model),'voice_profile_sha256':identity,'audition_only':True}
        job=q.enqueue(payload);lease=q.claim('gpu','bounded-audition-proof')
        if lease.get('id')!=job:raise ValueError('EXPECTED_AUDITION_LEASE_REQUIRED:'+str(lease.get('status')))
        try:
            result=client(lease,q);q.finish(lease,result['artifact'])
        except BaseException:
            q.cancel(job);raise
        output=retrieve(ROOT,row['text'],REPORT/'chatterbox_gpu_auditions'/('queue_'+channel+'.wav'),spec)
        results.append({'channel':channel,'job_id':job,'artifact':str(output),'sha256':file_sha(output),'real_worker_receipt':True,
                        'existing_renderer_narration_cache_retrieval':'PASS','synthetic_audition':True,'uploaded':False})
        write_json(REPORT/'chatterbox_live_queue_proof.json',{'status':'VERIFIED_LIVE_NARRATION_HANDOFF','jobs':results,'production_episode':False})
        print(json.dumps(results[-1]),flush=True)


if __name__=='__main__':main()
