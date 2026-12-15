"""Generate clearly synthetic local episode previews; no render/provider/upload."""
import json
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'tests'))
from unified_fixtures import dossier,legal_document
from plan_v3_features import DEFAULT_FLAGS
from plan_v3_extensions import prepare
from scripts.unified_update_support import ROOT,REPORT
from newsroom.common import write_json

def main():
    root=REPORT/'synthetic_example';root.mkdir(parents=True,exist_ok=True)
    relative='work/experiments/plan_v3_editing_director/channel_director_v2_p0_contract_gate/profiles'
    import shutil
    shutil.copytree(ROOT/relative,root/relative,dirs_exist_ok=True)
    flags={**DEFAULT_FLAGS,'ENABLE_CLAIM_LEDGER':True,'ENABLE_TACTILE_COMPOSITOR':True,
           'ENABLE_THUMBNAIL_ENGINE':True,'ENABLE_DURABLE_JOBS':True,'ENABLE_VISUAL_QA':True,
           'ENABLE_REVIEW_CONTACT_SHEET':True}
    cold=dossier(text='CCTV source reports a SYNTHETIC vehicle moving left; fixture only.')
    cold['approved_editorial_formats']=['incident_reconstruction']
    incident=prepare(root,cold,'cold_joburg','incident_reconstruction',3,
         {**flags,'ENABLE_INCIDENT_LOCATOR':True,'ENABLE_INCIDENT_RECONSTRUCTION':True})
    law=dossier(text='Synthetic holding only. Costs reserved.')
    law['approved_editorial_formats']=['legal_case_explainer']
    paper=prepare(root,law,'the_paper_trail','legal_case_explainer',5,{**flags,'ENABLE_LEGAL_EXPLAINER':True},documents=[legal_document()])
    results={'synthetic':True,'external_provider_calls':0,'real_media_rendered':False,'upload_performed':False,
             'Cold Joburg':incident,'Paper Trail':paper}
    write_json(root/'example_index.json',results)
    from review_contact_sheet import render
    jobs=[]
    for label,episode in [('Cold Joburg',incident),('Paper Trail',paper)]:
        jobs.append({'job_id':episode['job_id'],'title':'SYNTHETIC QA ONLY — '+label,'claims_total':len(episode['ledger']['claims']),
                     'claims_linked':len(episode['ledger']['claims']),'channel_readiness':episode['branding_profile']['readiness'],
                     'rights_status':'Original synthetic graphics; no third-party footage permission claimed',
                     'warnings':['Fixture evidence only. No live fact, law, identity or rights validation.'],
                     'thumbnails':episode.get('thumbnail_candidates',[])})
    page=render(root,jobs,root/'daily_review.html')
    (root/'README.md').write_text('# SYNTHETIC OFFLINE EXAMPLES\n\nAll records, holdings, people and events are fictional fixtures. '
        'These graphics demonstrate local contracts and channel-specific styling. No real CCTV, law, source photograph, '
        'provider request, TTS, upload or process control is represented as verified.\n',encoding='utf-8')
    print(json.dumps({'review':page,'index':str(root/'example_index.json')}))

if __name__=='__main__':main()
