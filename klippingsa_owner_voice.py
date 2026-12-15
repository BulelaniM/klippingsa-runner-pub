"""Private owner-reference preparation and fail-closed KlippingSA voice policy."""
from pathlib import Path
import hashlib
import json
import re
import subprocess
import wave
from difflib import SequenceMatcher

CHANNEL='klippingsa'
MODEL='Qwen/Qwen3-TTS-12Hz-1.7B-Base'
OWNER_RECORDING=Path('C:/Users/Bulel/Documents/Sound Recordings/20261118_193002.m4a')


def require_channel(channel):
    if channel!=CHANNEL:raise ValueError('Explicit KlippingSA channel identifier required')


def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def speech_chunks(text,limit=420):
    """Group complete sentences; preserve overlong sentences for explicit review."""
    sentences=re.split(r'(?<=[.!?])\s+',str(text).strip())
    chunks=[];current=''
    for sentence in sentences:
        if not sentence:continue
        if len(sentence)>limit:raise ValueError('Sentence exceeds the voice chunk limit; editorial split required')
        if current and len(current)+len(sentence)+1>limit:chunks.append(current);current=''
        current=(current+' '+sentence).strip()
    if current:chunks.append(current)
    return chunks


def transcript_check(expected,observed):
    def tokens(s):
        s=s.casefold().replace('’',"'").replace("let's","let us").replace("can't","can not").replace("won't","will not")
        s=s.replace("here's", "here is").replace("centres", "centers")
        s=re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", s)
        for number, word in enumerate(("zero one two three four five six seven eight nine ten eleven twelve "
                                       "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty").split()):
            s=re.sub(r"\b"+str(number)+r"\b", word, s)
        for ordinal, word in (("third","three"),("eleventh","eleven"),("seventeenth","seventeen")):
            s=re.sub(r"\b"+ordinal+r"\b", word, s)
        s=re.sub(r"n['’]t\b",' not',s)
        for a,b in [('3rd','third'),('11th','eleventh')]:s=re.sub(r'\b'+a+r'\b',b,s)
        return re.findall(r"[\w']+",s)
    a,b=tokens(expected),tokens(observed)
    matcher=SequenceMatcher(a=a,b=b,autojunk=False)
    differences=[{'operation':tag,'expected':a[i:j],'observed':b[k:l]} for tag,i,j,k,l in matcher.get_opcodes() if tag!='equal']
    numbers=set('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million first second third fourth fifth eleventh'.split())
    critical=any(w in {'not','never','no'}|numbers or any(c.isdigit() for c in w) for x in differences for w in x['expected']+x['observed'])
    return {'status':'PASS' if not differences else 'REVISE','differences':differences,
            'critical_negation_or_number':critical,'token_similarity':matcher.ratio(),
            'identity_verification':'NOT_ESTABLISHED_BY_TRANSCRIPTION'}


def prepare_reference(storage,*,channel,source=OWNER_RECORDING):
    require_channel(channel)
    source=Path(source).resolve()
    if source!=OWNER_RECORDING.resolve():raise ValueError('Only the supplied owner recording is authorized')
    if not source.is_file():raise FileNotFoundError('Supplied owner voice recording missing')
    sha=digest(source);folder=storage.output('private/owner_voice/'+sha[:16]);folder.mkdir(parents=True,exist_ok=True)
    original=folder/'original.m4a'
    if not original.exists():original.write_bytes(source.read_bytes())
    if digest(original)!=sha:raise ValueError('Private reference snapshot hash mismatch')
    probe=json.loads(subprocess.run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(original)],capture_output=True,text=True,check=True,timeout=30).stdout)
    wav=folder/'reference_full.wav'
    if not wav.exists():subprocess.run(['ffmpeg','-nostdin','-n','-v','error','-i',str(original),'-vn','-ac','1','-ar','24000','-c:a','pcm_s16le',str(wav)],check=True,timeout=45)
    import numpy as np
    with wave.open(str(wav),'rb') as f:
        rate=f.getframerate();audio=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype(float)/32768
    clipping=float(np.mean(np.abs(audio)>=.999));rms=float(np.sqrt(np.mean(audio*audio)))
    result={'channel':channel,'source_path':str(source),'source_sha256':sha,'snapshot_path':str(original),
        'full_wav_path':str(wav),'full_wav_sha256':digest(wav),'duration_seconds':len(audio)/rate,
        'sample_rate':rate,'channels':1,'original_probe':probe,'clipping_fraction':clipping,
        'rms_dbfs':float(20*np.log10(max(rms,1e-10))),'model':MODEL,
        'status':'PASS' if len(audio)/rate>=5 and clipping<.001 and rms>.003 else 'BLOCK',
        'speaker_identity':'OWNER_SUPPLIED_REFERENCE; GENERATED FIDELITY NOT YET VERIFIED'}
    (folder/'reference_manifest.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def check_long_voice(project,policy):
    if project.get('kind')!='long':return []
    require_channel(project.get('channel'))
    if not policy.get('required'):return []
    problems=[]
    if not re.fullmatch(r'[0-9a-f]{64}',str(policy.get('reference_sha256',''))):
        return ['Mandatory owner reference hash missing or invalid']
    for seg in project.get('segments',[]):
        if not seg.get('narration_path'):continue
        proof=seg.get('owner_voice') or {}
        if str(seg.get('narration_engine','')).casefold()!='qwen3tts':
            problems.append(f"{seg.get('id')}: mandatory owner Base-model engine required")
        if proof.get('channel')!=CHANNEL or proof.get('model')!=MODEL or proof.get('reference_sha256')!=policy.get('reference_sha256'):
            problems.append(f"{seg.get('id')}: mandatory owner-cloned narration missing or mismatched")
        if proof.get('transcript_status')!='PASS':problems.append(f"{seg.get('id')}: generated narration transcript verification incomplete")
    return problems


def validate_receipt(segment,storage,policy):
    if not re.fullmatch(r'[0-9a-f]{64}',str(policy.get('reference_sha256',''))):
        raise ValueError('Owner reference hash missing or invalid')
    path=storage.input(segment.get('narration_receipt_path',''))
    if not path.is_file() or digest(path)!=segment.get('narration_receipt_sha256'):
        raise ValueError('Owner narration receipt hash missing or mismatched')
    receipt=json.loads(path.read_text(encoding='utf-8'))
    wav=storage.input(segment['narration_path'])
    text_sha=hashlib.sha256(segment.get('narration_text','').encode('utf-8')).hexdigest()
    if (receipt.get('channel')!=CHANNEL or receipt.get('model')!=MODEL
            or receipt.get('reference_sha256')!=policy.get('reference_sha256')
            or receipt.get('wav_sha256')!=digest(wav) or receipt.get('text_sha256')!=text_sha
            or segment.get('narration_sha256')!=receipt.get('wav_sha256')
            or segment.get('narration_text_sha256')!=text_sha
            or receipt.get('transcript_check',{}).get('status')!='PASS'
            or receipt.get('paid_api_calls') is not False):
        raise ValueError('Owner narration source/text/model/ASR binding failed')
    return receipt
