"""Run all primary repository regression files; preserve the exact result."""
import datetime,hashlib,json,os,pathlib,re,subprocess,sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
if __name__=='__main__':
    files=sorted([*ROOT.glob('test_*.py'),*(ROOT/'tests').glob('test_*.py')])
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--report',default='reports/documentary_restoration_20261029')
    args=parser.parse_args()
    report=ROOT/args.report;report.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(ROOT))
    from sources.story_release import FILES
    FILES=list(dict.fromkeys([*FILES,'production_controller.py','upload.py',
        'cloud_production/queue.py','cloud_production/plan_handoff.py','cloud_production/production_handlers.py',
        'sources/document_plan.py','sources/document_story.py','sources/video_first_narrative.py',
        'sources/native_local_production.py','sources/local_editorial_model.py',
        'tools/sa_autonomy_native/native_bridge/real_queue.py','tools/sa_autonomy_native/auto_operator.py',
        'local_render_capacity.py',*[str(p.relative_to(ROOT)) for p in files]]))
    hashes={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in FILES}
    command=[sys.executable,'-m','pytest','-q','-o','faulthandler_timeout=90',*[str(p.relative_to(ROOT)) for p in files]]
    env=os.environ.copy();env['SA_BOT_OFFLINE_TESTS']='1';env['PYTHONUTF8']='1'
    guard=report/'offline_guard';guard.mkdir(exist_ok=True)
    guard.joinpath('sitecustomize.py').write_text('''import socket,os,time,json
if os.environ.get("SA_BOT_TEST_NETWORK_DENY")=="1":
    original_dns=socket.getaddrinfo;original_connect=socket.socket.connect;original_ex=socket.socket.connect_ex
    def allowed(host):
        if isinstance(host,bytes):host=host.decode("ascii","ignore")
        return str(host).lower() in {"localhost","127.0.0.1","::1"}
    def check(host):
        if not allowed(host):
            with open(os.environ["SA_BOT_TEST_NETWORK_LOG"],"a",encoding="utf-8") as f:f.write(json.dumps({"at":time.time(),"blocked":True,"pid":os.getpid()})+"\\n")
            raise OSError("OFFLINE_REGRESSION_EXTERNAL_NETWORK_BLOCKED")
    def dns(host,*a,**kw):check(host);return original_dns(host,*a,**kw)
    def connect(self,address):
        if isinstance(address,tuple):check(address[0])
        return original_connect(self,address)
    def connect_ex(self,address):
        if isinstance(address,tuple):check(address[0])
        return original_ex(self,address)
    socket.getaddrinfo=dns;socket.socket.connect=connect;socket.socket.connect_ex=connect_ex
    # Real SDK requests fail immediately; mock transports and loopback remain
    # available to contract tests. Socket blocking remains the final backstop.
    import httpx
    original_send=httpx.Client.send;original_async_send=httpx.AsyncClient.send
    def send(self,request,*a,**kw):
        if isinstance(self._transport,httpx.HTTPTransport) and not allowed(request.url.host):
            raise RuntimeError("OFFLINE_PROVIDER_TRANSPORT_DISABLED")
        return original_send(self,request,*a,**kw)
    async def async_send(self,request,*a,**kw):
        if isinstance(self._transport,httpx.AsyncHTTPTransport) and not allowed(request.url.host):
            raise RuntimeError("OFFLINE_PROVIDER_TRANSPORT_DISABLED")
        return await original_async_send(self,request,*a,**kw)
    httpx.Client.send=send;httpx.AsyncClient.send=async_send
    # Scheduled transports wrap HTTPTransport, bypassing Client.send's direct
    # isinstance check. Return a nonretryable local denial at the INNER network
    # transport so tests cannot spend minutes retrying forbidden live requests.
    original_handle=httpx.HTTPTransport.handle_request
    original_async_handle=httpx.AsyncHTTPTransport.handle_async_request
    def handle(self,request):
        if not allowed(request.url.host):
            return httpx.Response(400,json={'error':{'code':400,'status':'FAILED_PRECONDITION','message':'OFFLINE_REGRESSION_NETWORK_DENIED'}},request=request)
        return original_handle(self,request)
    async def async_handle(self,request):
        if not allowed(request.url.host):
            return httpx.Response(400,json={'error':{'code':400,'status':'FAILED_PRECONDITION','message':'OFFLINE_REGRESSION_NETWORK_DENIED'}},request=request)
        return await original_async_handle(self,request)
    httpx.HTTPTransport.handle_request=handle
    httpx.AsyncHTTPTransport.handle_async_request=async_handle
''',encoding='utf-8')
    env['PYTHONPATH']=str(guard.resolve())+os.pathsep+env.get('PYTHONPATH','')
    env['SA_BOT_TEST_NETWORK_DENY']='1'
    env['SA_BOT_TEST_NETWORK_LOG']=str((report/'blocked_test_network.jsonl').resolve())
    for key in ('RUNPOD_API_KEY','GEMINI_API_KEY','GOOGLE_API_KEY','GROQ_API_KEY','SERPAPI_API_KEY'):env.pop(key,None)
    env['PYTHONUNBUFFERED']='1'
    with (report/'regression.log').open('w',encoding='utf-8') as log:
        result=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,text=True)
    result.stdout=(report/'regression.log').read_text(encoding='utf-8')
    unchanged=all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==sha for n,sha in hashes.items())
    counts={name:int(m[1]) if (m:=re.search(r'(\d+) '+name,result.stdout)) else 0 for name in ('passed','failed','skipped','errors')}
    proof={'status':'PASS' if result.returncode==0 and unchanged else 'FAIL','exit_code':result.returncode,
        'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'counts':counts,'files':len(files),
        'source_unchanged_during_run':unchanged,'source_sha256':hashes,'command':command,'external_python_network':'BLOCKED_BY_SITE_CUSTOMIZE_IN_TEST_PROCESSES','live_provider_calls':0}
    (report/'regression.json').write_text(json.dumps(proof,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in proof.items() if k not in {'command','source_sha256'}}))
    raise SystemExit(0 if proof['status']=='PASS' else 1)
