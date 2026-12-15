"""Independent Windows entrypoints for the controller and lightweight ntfy monitor."""
import argparse
import json
import pathlib
import sys
import time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))


def run(root,command):
    from production_release import PRODUCTION,authorize
    from newsroom.common import write_json
    from runtime_notifications import Notifier
    root=pathlib.Path(root).resolve()
    if root!=PRODUCTION:raise ValueError('PRODUCTION_ROOT_REQUIRED')
    authorize(root/'work/autonomous',write=True)
    health=root/'work/autonomous/controller_health.json'
    old=json.loads(health.read_text()) if health.is_file() else {}
    notifier=Notifier(root);now=time.time()
    from operator_controls import read
    if read(root)['paused']:
        notifier.observe('controller','OPERATOR_PAUSED')
        return {'status':'OPERATOR_PAUSED','notifications':notifier.flush(),'deadman':notifier.deadman(enabled=False)}
    if command=='monitor':
        running=old.get('started_at',0)>old.get('finished_at',0)
        healthy=(now-old.get('started_at',0)<3600 if running else now-old.get('last_success_at',0)<5400)
        observed=('PIPELINE_STALLED_WARNING' if old.get('status')=='PIPELINE_STALLED_WARNING' else 'READY') if healthy else 'CONTROLLER_HEARTBEAT_MISSING'
        notifier.observe('controller',observed)
        return {'status':'HEALTHY' if healthy else 'CONTROLLER_HEARTBEAT_MISSING',
            'notifications':notifier.flush(),'deadman':notifier.deadman() if healthy else {'status':'NOT_REARMED_WHILE_UNHEALTHY'}}
    old.update(started_at=now);write_json(health,old)
    try:
        from production_controller import Controller
        result=Controller(root).tick()
        if result.get('status') not in {'BOUNDED_TICK_COMPLETE','ALREADY_RUNNING'}:raise ValueError('CONTROLLER_NOT_ACTIVE')
        stalled=result.get('pipeline_health',{}).get('status')=='PIPELINE_STALLED_WARNING'
        old.update(last_success_at=time.time(),status='PIPELINE_STALLED_WARNING' if stalled else 'READY',
            pipeline_blockers=result.get('pipeline_health',{}).get('blockers',[]))
        notifier.observe('controller','PIPELINE_STALLED_WARNING' if stalled else 'READY')
        return result
    except Exception:
        old['status']='CONTROLLER_FAILED'
        notifier.observe('controller','CONTROLLER_FAILED');notifier.flush()
        raise
    finally:
        old['finished_at']=time.time();write_json(health,old)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['tick','monitor']);p.add_argument('--root',required=True);a=p.parse_args()
    print(json.dumps(run(a.root,a.command)))
