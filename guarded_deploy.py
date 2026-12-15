"""Hash-checked source transaction and non-destructive rollback, never activation.

The caller must stop controllers before applying a reviewed source manifest.
Credentials, caches, media, runtime state and main config are never ported.
"""
import hashlib
import json
import os
import pathlib
import tempfile


def sha(path):
    p=pathlib.Path(path)
    if not p.is_file():return None
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def target(root,name):
    p=(root/name).resolve();p.relative_to(root)
    if pathlib.Path(name).is_absolute() or p==root:raise ValueError('RELATIVE_SOURCE_PATH_REQUIRED')
    if p.suffix not in {'.py','.json','.md','.ps1'}:raise ValueError('SOURCE_TYPE_REFUSED')
    if any(s in str(name).lower() for s in ('token','credentials','secret','config.json','state.json','.local.')):
        raise ValueError('ACCOUNT_STATE_PORT_REFUSED')
    if tuple(s.lower() for s in p.relative_to(root).parts[:2])==('config','oauth'):
        raise ValueError('ACCOUNT_STATE_PORT_REFUSED')
    if p.relative_to(root).parts[0] in {'out','raw','logs','voices','assets','dossiers'}:
        raise ValueError('RUNTIME_STATE_PORT_REFUSED')
    return p


def replace(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.release_',suffix='.tmp')
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def apply(root,candidate,rows,journal,*,quiesced=False):
    root=pathlib.Path(root).resolve();candidate=pathlib.Path(candidate).resolve();journal=pathlib.Path(journal).resolve()
    if not quiesced:raise ValueError('QUIESCED_CONTROLLERS_REQUIRED')
    if journal.exists():raise ValueError('NEW_TRANSACTION_JOURNAL_REQUIRED')
    seen=set();prepared=[]
    for row in rows:
        name=row['path'];p=target(root,name);source=target(candidate,name)
        if name in seen:raise ValueError('DUPLICATE_RELEASE_PATH')
        seen.add(name)
        if sha(p)!=row.get('expected_production_sha256'):raise ValueError('PRODUCTION_PREIMAGE_DRIFT')
        if sha(source)!=row['candidate_sha256']:raise ValueError('CANDIDATE_HASH_MISMATCH')
        prepared.append((row,p,source.read_bytes(),p.read_bytes() if p.exists() else None))
    journal.mkdir(parents=True)
    # Persist all preimages and the full plan before the first source write.
    state={'status':'APPLYING','root':str(root),'files':[]}
    for i,(row,p,data,old) in enumerate(prepared):
        if old is not None:(journal/str(i)).write_bytes(old)
        state['files'].append({**row,'preimage':str(i) if old is not None else None})
    replace(journal/'transaction.json',json.dumps(state,indent=2).encode())
    try:
        for row,p,data,old in prepared:
            if sha(p)!=row.get('expected_production_sha256'):raise ValueError('PRODUCTION_CHANGED_DURING_DEPLOY')
            replace(p,data)
        state['status']='APPLIED_INERT';replace(journal/'transaction.json',json.dumps(state,indent=2).encode())
    except BaseException:
        rollback(journal);raise
    return state


def rollback(journal):
    journal=pathlib.Path(journal).resolve();state=json.loads((journal/'transaction.json').read_text())
    root=pathlib.Path(state['root']).resolve();conflicts=[]
    # Validate the entire rollback before touching even one file.
    for row in state['files']:
        p=target(root,row['path']);current=sha(p)
        if current not in {row['candidate_sha256'],row.get('expected_production_sha256')}:
            conflicts.append(row['path'])
        if row['preimage'] is not None:
            backup=(journal/row['preimage']).resolve();backup.relative_to(journal)
            if sha(backup)!=row['expected_production_sha256']:raise ValueError('ROLLBACK_BACKUP_CHANGED')
    if conflicts:raise ValueError('ROLLBACK_REFUSES_NEWER_USER_EDITS')
    for row in reversed(state['files']):
        p=target(root,row['path'])
        if row['preimage'] is None:p.unlink(missing_ok=True)
        else:replace(p,(journal/row['preimage']).read_bytes())
    state['status']='ROLLED_BACK';replace(journal/'transaction.json',json.dumps(state,indent=2).encode())
    return state
