"""DEV-only, opt-in SSH+SCP Chatterbox bridge for the approved Paper Trail voice.

Does not manage Pod lifecycle, execute uploads or access production.
Only invoked by channel_chatterbox when SA_BOT_DEV_REMOTE_CHATTERBOX=1.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
import wave

DEV_NAME='sa_viral_bot_dev_planv2_gate_20261014_172223'
CHANNEL='the_paper_trail'
REF_SHA='b53fffe43de8818a321f67795e16e164f4dd860c599ba401a4dfea509d18a118'
HOST=os.environ.get('SA_BOT_RUNPOD_HOST','213.173.104.90')
PORT=int(os.environ.get('SA_BOT_RUNPOD_PORT','24990'))
REMOTE='/workspace/sa_voice_worker'


def sha(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for x in iter(lambda:f.read(1024*1024), b''):
            h.update(x)
    return h.hexdigest()


def execute(args, timeout=45):
    cp=subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=timeout)
    if cp.returncode:
        raise RuntimeError('REMOTE_TRANSPORT_FAILED:'+str(cp.returncode)+':'+cp.stderr[-320:])
    return cp.stdout


def verify_root(root: Path) -> Path:
    root=Path(root).resolve()
    if os.name!='nt' or root.name != DEV_NAME or not (root/'bot.py').is_file():
        raise RuntimeError('DEV_WINDOWS_ROOT_REQUIRED')
    if root.name.casefold() == 'sa_viral_bot':
        raise RuntimeError('PRODUCTION_FORBIDDEN')
    branch=execute(['git','-C',str(root),'branch','--show-current'], timeout=15).strip()
    if branch!='qwen-runpod-dev':
        raise RuntimeError('WRONG_DEV_BRANCH')
    ref=root/'voices/chatterbox/frozen_20261105_conditioning.wav'
    if not ref.is_file() or sha(ref)!=REF_SHA:
        raise RuntimeError('FROZEN_REFERENCE_HASH_MISMATCH')
    return root


def ssh_base(host=HOST,port=PORT):
    key=Path.home()/'.ssh'/'id_ed25519'
    if not key.is_file():
        raise RuntimeError('SSH_PRIVATE_KEY_NOT_FOUND')
    return ['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
            '-o','ConnectTimeout=12','-i',str(key),'-p',str(port),f'root@{host}']


def scp_base(host=HOST,port=PORT):
    key=Path.home()/'.ssh'/'id_ed25519'
    return ['scp','-q','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
            '-o','ConnectTimeout=12','-i',str(key),'-P',str(port)]


def remote_synthesize(root, text: str, base, channel, *, host=HOST, port=PORT):
    root=verify_root(root)
    if channel != CHANNEL:
        raise ValueError('GPU_VOICE_REFERENCE_APPROVED_FOR_PAPER_TRAIL_ONLY')
    if not isinstance(text,str) or not 1 <= len(text.strip()) <= 3500:
        raise ValueError('GPU_VOICE_TEXT_OUT_OF_BOUNDS')
    output=Path(str(base)+'.wav').resolve()
    if not output.is_relative_to(root):
        raise RuntimeError('OUTPUT_MUST_BE_INSIDE_DEV')
    if output.exists():
        raise RuntimeError('REFUSE_OVERWRITE_EXISTING_AUDIO')
    worker=root/'tools/runpod_voice_worker.py'
    if not worker.is_file():
        raise RuntimeError('DEV_REMOTE_WORKER_SCRIPT_MISSING')
    job=uuid.uuid4().hex
    path=f'{REMOTE}/jobs/{job}'
    req={'text':text, 'channel':CHANNEL,'cfg_weight':.72,'exaggeration':.35}
    out_receipt=Path(str(output)+'.runpod.json')
    if out_receipt.exists():
        raise RuntimeError('REFUSE_OVERWRITE_RECEIPT')
    with tempfile.TemporaryDirectory(prefix='sa_gpu_voice_') as temp:
        folder=Path(temp)
        (folder/'request.json').write_text(json.dumps(req,ensure_ascii=False),encoding='utf-8')
        execute(ssh_base(host,port)+[f'mkdir -p {path}'],timeout=30)
        execute(scp_base(host,port)+[str(folder/'request.json'),str(worker),f'root@{host}:{path}/'],timeout=60)
        # Remote worker itself is fixed code; the job ID is generated hex-only.
        stdout=execute(ssh_base(host,port)+[
            f'HF_HOME=/workspace/chatterbox_hf timeout 600 /opt/sa-chatterbox-env/bin/python -u {path}/runpod_voice_worker.py --job-id {job}'
        ], timeout=625)
        if 'REMOTE_GPU_TTS=PASS' not in stdout:
            raise RuntimeError('GPU_RECEIPT_NOT_CONFIRMED')
        execute(scp_base(host,port)+[f'root@{host}:{path}/output.wav',str(folder/'output.wav')],timeout=80)
        execute(scp_base(host,port)+[f'root@{host}:{path}/receipt.json',str(folder/'receipt.json')],timeout=35)
        receipt=json.loads((folder/'receipt.json').read_text(encoding='utf-8'))
        if receipt.get('status')!='GPU_TTS_PASS' or receipt.get('reference_sha256')!=REF_SHA:
            raise RuntimeError('GPU_PROVENANCE_INVALID')
        if receipt.get('text_sha256')!=hashlib.sha256(text.encode('utf-8')).hexdigest():
            raise RuntimeError('GPU_INPUT_HASH_MISMATCH')
        if receipt.get('device')!='cuda' or receipt.get('output_sha256')!=sha(folder/'output.wav'):
            raise RuntimeError('GPU_OUTPUT_HASH_MISMATCH')
        with wave.open(str(folder/'output.wav'),'rb') as wav:
            if wav.getnchannels()!=1 or wav.getframerate()!=24000 or wav.getnframes()==0:
                raise RuntimeError('GPU_AUDIO_FORMAT_INVALID')
        output.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(folder/'output.wav',output)
        if sha(output)!=receipt['output_sha256']:
            output.unlink(missing_ok=True)
            raise RuntimeError('GPU_LOCAL_COPY_MISMATCH')
        receipt['local_output']=str(output)
        receipt['remote_job_id']=job
        out_receipt.write_text(json.dumps(receipt,indent=2,ensure_ascii=False),encoding='utf-8')
        return output


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--dev-root',required=True)
    p.add_argument('--smoke',action='store_true')
    p.add_argument('--text-file')
    p.add_argument('--output-base')
    p.add_argument('--host',default=HOST)
    p.add_argument('--port',type=int,default=PORT)
    ns=p.parse_args()
    if not ns.smoke and (not ns.text_file or not ns.output_base):
        p.error('TEXT_FILE_AND_OUTPUT_BASE_REQUIRED')
    root=verify_root(Path(ns.dev_root))
    text=('Welcome to The Paper Trail. We follow the evidence, not the noise.'
          if ns.smoke else Path(ns.text_file).read_text(encoding='utf-8'))
    if ns.smoke:
        base=root/'.autonomy'/'runpod_gpu_voice_smoke'
    else:
        source=Path(ns.text_file).resolve()
        if not source.is_file() or not source.is_relative_to(root) or source.stat().st_size > 20_000:
            raise RuntimeError('DEV_TEXT_FILE_REQUIRED')
        base=Path(ns.output_base)
    output=remote_synthesize(root,text,base,CHANNEL,host=ns.host,port=ns.port)
    print('GPU_BRIDGE_STATUS=PASS',flush=True)
    print('GPU_BRIDGE_WAV='+str(output),flush=True)
    print('GPU_BRIDGE_SHA256='+sha(output),flush=True)
    print('GPU_BRIDGE_RECEIPT='+str(output)+'.runpod.json',flush=True)

if __name__=='__main__':
    main()
