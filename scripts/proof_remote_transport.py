"""Scoped authenticated file transport for the one owner-authorized proof Pod."""
import base64,json,pathlib,secrets,subprocess,sys,time
import requests
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
CONFIG=ROOT/'config/temporary_proof_transport.local.json'
SSH=['ssh.exe','-tt','-i',str(ROOT/'config/runpod_proof_ssh.local.key'),'-o','BatchMode=yes','-o','ConnectTimeout=15',
     '-o','StrictHostKeyChecking=accept-new','-o','UserKnownHostsFile='+str(ROOT/'config/runpod_proof_known_hosts.local.txt'),
     't4911tylb9g5cn-6441164c@ssh.runpod.io']


def shell(command,timeout=30):
    result=subprocess.run(SSH,input='stty -echo\n'+command+'\nexit\n',capture_output=True,text=True,timeout=timeout)
    if result.returncode:raise RuntimeError('REMOTE_SHELL_FAILURE')
    return result.stdout


def bootstrap():
    token=secrets.token_hex(32);CONFIG.write_text(json.dumps({'token':token,'pod_id':'t4911tylb9g5cn'}))
    code='''import http.server,pathlib,json,hashlib
ROOT=pathlib.Path('/workspace/sa_bot');ROOT.mkdir(parents=True,exist_ok=True)
TOKEN=TOKEN_VALUE
class Handler(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_PUT(self):
  if self.headers.get('Authorization')!='Bearer '+TOKEN:self.send_error(403);return
  p=(ROOT/self.path.lstrip('/')).resolve()
  try:p.relative_to(ROOT)
  except ValueError:self.send_error(403);return
  n=int(self.headers.get('Content-Length','0'))
  if not 0<n<=2200000000:self.send_error(413);return
  p.parent.mkdir(parents=True,exist_ok=True)
  with p.open('wb') as f:
   left=n
   while left:
    chunk=self.rfile.read(min(left,1048576))
    if not chunk:raise ValueError('INCOMPLETE_UPLOAD')
    f.write(chunk);left-=len(chunk)
  with p.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
  body=json.dumps({'sha256':sha,'bytes':n}).encode();self.send_response(200);self.end_headers();self.wfile.write(body)
 def do_GET(self):
  if self.headers.get('Authorization')!='Bearer '+TOKEN:self.send_error(403);return
  p=(ROOT/self.path.lstrip('/')).resolve()
  try:p.relative_to(ROOT/'outputs')
  except ValueError:self.send_error(403);return
  if not p.is_file():self.send_error(404);return
  self.send_response(200);self.send_header('Content-Length',str(p.stat().st_size));self.end_headers()
  with p.open('rb') as f:
   while block:=f.read(1048576):self.wfile.write(block)
http.server.ThreadingHTTPServer(('0.0.0.0',8765),Handler).serve_forever()
'''.replace('TOKEN_VALUE',repr(token))
    encoded=base64.b64encode(code.encode()).decode()
    command="python -c \"import base64,pathlib;pathlib.Path('/tmp/sa_proof_transport.py').write_bytes(base64.b64decode('"+encoded+"'))\"\nnohup python /tmp/sa_proof_transport.py >/tmp/sa_proof_transport.log 2>&1 &"
    shell(command)
    print(json.dumps({'status':'SCOPED_TRANSFER_SERVICE_STARTED','pod_id':'t4911tylb9g5cn'}))


def upload():
    from newsroom.common import file_sha
    config=json.loads(CONFIG.read_text());headers={'Authorization':'Bearer '+config['token']}
    profile=json.loads((ROOT/'config/autonomous_production.json').read_text())['channels']['the_paper_trail']['voice_profile']['engines']['chatterbox']
    snapshot=pathlib.Path(profile['snapshot_path']);revision=snapshot.name
    entries=[(snapshot/name,'hf/hub/models--ResembleAI--chatterbox/snapshots/'+revision+'/'+name) for name in profile['cache_sha256']]
    entries.append((snapshot.parent.parent/'refs/main','hf/hub/models--ResembleAI--chatterbox/refs/main'))
    entries.extend([(ROOT/profile['reference_audio'],'ref_chatterbox_12s.wav'),
        (ROOT/'work/experiments/plan_v3_editing_director/channel_director_v2_prevoice_phase5/chatterbox_worker.py','chatterbox_worker.py'),
        (ROOT/'cloud_production/remote_inventory.py','remote_inventory.py')])
    receipts=[]
    for source,name in entries:
        if source.stat().st_size>10000000:
            print(json.dumps({'direct_official_pinned_fetch_required':name}),flush=True)
            continue
        with source.open('rb') as f:response=requests.put('https://t4911tylb9g5cn-8765.proxy.runpod.net/'+name,data=f,headers=headers,timeout=(20,300),allow_redirects=False)
        response.raise_for_status();result=response.json()
        if result['sha256']!=file_sha(source):raise ValueError('TRANSFER_HASH_MISMATCH')
        receipts.append({'local_path':str(source),'remote_path':name,**result});print(json.dumps({'transferred':name,**result}),flush=True)
    (ROOT/'reports/autonomous_production_20261027/temporary_gpu_transfer.json').write_text(json.dumps(receipts,indent=2))


if __name__=='__main__':
    {'bootstrap':bootstrap,'upload':upload}[sys.argv[1]]()
