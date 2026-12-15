"""Prepare/close one bounded migrated-Pod inventory lease; never starts a Pod."""
import argparse,json,os,pathlib,subprocess,sys,time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from cloud_production.queue import Queue
from cloud_production.runpod_v2 import RunpodV2
from cloud_production.budget import evaluate
from newsroom.common import write_json
ROOT=pathlib.Path(__file__).resolve().parents[1]
SESSION=ROOT/'work/cloud_production/migration_probe_session.json'
JOB='migration_inventory_20261027'


def prepare():
    client=RunpodV2(root=ROOT);observed=client.observe();q=Queue(ROOT);now=time.time()
    if observed['status']!='EXITED' or observed['id']!=q.cfg['pod_id']:raise ValueError('STOPPED_APPROVED_MIGRATED_POD_REQUIRED')
    cfg={**q.cfg,'idle_storage_horizon_hours':1,'session_seconds':300,'startup_seconds':15,'shutdown_transfer_seconds':15}
    # Financial readback: owner console, 27 Oct; current storage/spend $0/hr.
    # The extra 1 cent/hour is a conservative budget allowance, not observed billing.
    snapshot=json.loads((ROOT/'reports/autonomous_production_20261027/migration_financial_readback.json').read_text())
    if snapshot['pod_id']!=client.pod_id or float(snapshot['pod_hourly_usd'])!=float(observed['cost']):
        raise ValueError('FRESH_MATCHED_FINANCIAL_READBACK_REQUIRED')
    q.observe(snapshot)
    with q.db() as c:
        c.execute('BEGIN IMMEDIATE')
        reserved=sum(float(r[0]) for r in c.execute("SELECT amount FROM reservations WHERE status IN ('reserved','uncertain')"))
        admission=evaluate(snapshot,cfg,now,180,reserved=reserved)
        if admission['status']!='ADMISSIBLE' or float(admission['projected_usd'])>.1:raise ValueError('BUDGET_HELD')
        c.execute('INSERT INTO reservations VALUES(?,?,?,?,?)',(JOB,'.10','reserved',now,None))
    write_json(SESSION,{'pod_id':client.pod_id,'stop_authorized':True,'deadline':now+240,'lease_until':now+240,
        'completed':False,'purpose':'READ_ONLY_MIGRATED_CHATTERBOX_INVENTORY','max_session_usd':.10})
    process=subprocess.Popen([sys.executable,str(ROOT/'scripts/runpod_deadline_watchdog.py'),'--root',str(ROOT),'--session',str(SESSION)],
        cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    for _ in range(40):
        path=SESSION.with_suffix('.watchdog.json')
        if path.exists():
            proof=json.loads(path.read_text())
            if proof.get('status')=='WATCHDOG_READY' and proof.get('pod_id')==client.pod_id:
                write_json(ROOT/'reports/autonomous_production_20261027/migration_probe_admission.json',{'snapshot':snapshot,'admission':admission,'watchdog':proof})
                print(json.dumps({'status':'READY_FOR_BOUNDED_START','pod_id':client.pod_id,'watchdog_pid':process.pid,'deadline':now+240,'reserved_usd':.10}));return
        time.sleep(.1)
    raise ValueError('WATCHDOG_NOT_READY')


def close(not_started):
    observed=RunpodV2(root=ROOT).observe()
    if observed['status']!='EXITED':raise ValueError('STOP_FIRST_AND_VERIFY')
    value=json.loads(SESSION.read_text());value['completed']=True;write_json(SESSION,value)
    q=Queue(ROOT)
    with q.db() as c:c.execute('UPDATE reservations SET status=?,actual=? WHERE job=?',('cancelled' if not_started else 'uncertain','0' if not_started else None,JOB))
    print(json.dumps({'status':'CLOSED_STOP_VERIFIED','pod':observed,'billing_reservation':'cancelled' if not_started else 'held_pending_billing'}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['prepare','close']);p.add_argument('--not-started',action='store_true');a=p.parse_args()
    prepare() if a.command=='prepare' else close(a.not_started)
