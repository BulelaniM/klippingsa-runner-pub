"""Independent local safety process for the single owner-approved Pod.

Survives controller/Codex exit. Windows shutdown or loss of network can prevent
API shutdown; this is deliberately reported, never described as an absolute
provider billing cutoff. No deletion or provisioning operation exists here.
"""
import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from cloud_production.runpod_v2 import RunpodV2,POD
from newsroom.common import write_json


def run(root,session_path):
    root=pathlib.Path(root).resolve();session_path=pathlib.Path(session_path).resolve();session_path.relative_to(root/'work')
    session=json.loads(session_path.read_text())
    client=RunpodV2(root=root)
    if session.get('reconcile_job'):
        from cloud_production.session import reconciliation_target
        reconciliation_target(root,session['reconcile_job'],session['pod_id'])
        client.pod_id=session['pod_id']
    pod=client.pod_id
    if session.get('pod_id')!=pod or session.get('stop_authorized') is not True:raise ValueError('EXISTING_POD_STOP_AUTHORIZATION_REQUIRED')
    deadline=float(session['deadline'])
    if not time.time()<deadline<=time.time()+1800:raise ValueError('BOUNDED_DEADLINE_REQUIRED')
    state=session_path.with_suffix('.watchdog.json')
    write_json(state,{'status':'WATCHDOG_READY','pid':os.getpid(),'deadline':deadline,'pod_id':pod,
        'survives_controller_exit':True,'survives_windows_power_off':False})
    while True:
        now=time.time()
        try:
            value=json.loads(session_path.read_text())
            if value.get('replacement_name'):
                from cloud_production.replacement import enabled
                if not enabled(json.loads((root/'config/gpu_runtime_policy.json').read_text())):raise ValueError('REPLACEMENT_STOP_AUTHORIZATION_REQUIRED')
                matches=[p for p in client.resource_inventory() if p.get('name')==value['replacement_name']]
                if len(matches)>1:raise ValueError('AMBIGUOUS_REPLACEMENT_IDENTITY')
                if matches:
                    client.pod_id=pod=matches[0]['id']
                    if value.get('creation_outcome_unknown') is True:
                        value.update(pod_id=pod,creation_outcome_unknown=False);write_json(session_path,value)
            if value.get('completed') is True and value.get('start_intent') is False:
                write_json(state,{'status':'CANCELLED_BEFORE_START','pod_id':pod,'at':now,'pid':os.getpid()});return
            if value.get('completed') is True:
                observed=client.observe()
                if observed['status'] in {'EXITED','STOPPED'}:
                    write_json(state,{'status':'STOP_VERIFIED','pod_id':pod,'at':now,'pid':os.getpid()});return
            if (now>=deadline or now>=float(value.get('lease_until',deadline))) and value.get('creation_outcome_unknown') is not True:
                observed=client.stop()
                write_json(state,{'status':'STOP_VERIFIED','pod_id':pod,'at':now,'pid':os.getpid(),'readback':observed});return
            write_json(state,{'status':'WATCHDOG_READY','pid':os.getpid(),'deadline':deadline,'pod_id':pod,
                'heartbeat':now,'survives_windows_power_off':False})
        except Exception as exc:
            write_json(state,{'status':'RETRY_STOP' if now>=deadline else 'WATCHDOG_ERROR','pid':os.getpid(),
                'deadline':deadline,'error_type':type(exc).__name__,'pod_id':pod})
            if now<deadline:deadline=now # fail safely on malformed/missing lease
        time.sleep(5)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',required=True);p.add_argument('--session',required=True);a=p.parse_args()
    run(a.root,a.session)
