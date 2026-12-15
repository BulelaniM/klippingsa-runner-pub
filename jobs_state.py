"""Durable hash-checked stages and at-most-once external side-effect intents."""
import json
import pathlib
import sqlite3
import time
from contextlib import contextmanager
from newsroom.common import digest,file_sha,scoped,utc

STAGES=('DISCOVERED','DOSSIER_READY','SCRIPT_DRAFTED','REDTEAM_APPROVED','AUDIO_ALIGNED','ASSETS_READY','RENDERED','UPLOADED_PRIVATE')

class JobsState:
    def __init__(self,root):
        self.root=pathlib.Path(root).resolve()
        from newsroom.common import guard_write
        self.path=guard_write(self.root/'work/research/jobs_state.db')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:c.executescript('''
        CREATE TABLE IF NOT EXISTS extension_jobs(job_id TEXT PRIMARY KEY,version INTEGER,channel TEXT,format TEXT);
        CREATE TABLE IF NOT EXISTS extension_stages(job_id TEXT,stage TEXT,input_hash TEXT,artifact TEXT,artifact_hash TEXT,status TEXT,attempts INTEGER,error TEXT,next_retry REAL,PRIMARY KEY(job_id,stage));
        CREATE TABLE IF NOT EXISTS external_intents(key TEXT PRIMARY KEY,job_id TEXT,operation TEXT,status TEXT,receipt TEXT);
        ''')
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.path,timeout=5);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()
    def create(self,job_id,channel,format):
        from newsroom.common import safe_id
        safe_id(job_id)
        with self.connect() as c:
            old=c.execute('SELECT * FROM extension_jobs WHERE job_id=?',(job_id,)).fetchone()
            if old and (old['channel'],old['format'])!=(channel,format):raise ValueError('JOB_IDENTITY_CONFLICT')
            c.execute('INSERT OR IGNORE INTO extension_jobs VALUES(?,1,?,?)',(job_id,channel,format))
        return job_id
    def valid(self,job_id,stage,inputs):
        if stage not in STAGES:raise ValueError('UNKNOWN_STAGE')
        with self.connect() as c:
            row=c.execute('SELECT * FROM extension_stages WHERE job_id=? AND stage=?',(job_id,stage)).fetchone()
            dependencies=c.execute('SELECT * FROM extension_stages WHERE job_id=?',(job_id,)).fetchall()
        if not row:return False
        by_stage={r['stage']:r for r in dependencies}
        for dependency in STAGES[:STAGES.index(stage)]:
            parent=by_stage.get(dependency)
            try:
                valid=bool(parent and parent['status'] in {'VERIFIED_OFFLINE','VERIFIED_LIVE','DEGRADED'}
                           and file_sha(scoped(self.root,parent['artifact']))==parent['artifact_hash'])
            except (ValueError,OSError,TypeError):valid=False
            if not valid:
                self.invalidate(job_id,dependency)
                return False
        try:okay=row['input_hash']==digest(inputs) and file_sha(scoped(self.root,row['artifact']))==row['artifact_hash'] and row['status'] in {'VERIFIED_OFFLINE','VERIFIED_LIVE','DEGRADED'}
        except (ValueError,OSError,TypeError):okay=False
        if not okay:self.invalidate(job_id,stage)
        return okay
    def invalidate(self,job_id,stage):
        with self.connect() as c:
            c.executemany('DELETE FROM extension_stages WHERE job_id=? AND stage=?',[(job_id,s) for s in STAGES[STAGES.index(stage):]])
        # External intents survive artifact invalidation. An uncertain effect is
        # reconciled, never repeated just because the acknowledgment was lost.
    def finish(self,job_id,stage,inputs,artifact,*,status='VERIFIED_OFFLINE',external_receipt=None):
        if stage not in STAGES or status not in {'VERIFIED_OFFLINE','VERIFIED_LIVE','DEGRADED','HOLD'}:raise ValueError('INVALID_STAGE_STATUS')
        path=scoped(self.root,artifact)
        if not path.is_file():raise ValueError('ARTIFACT_MISSING')
        index=STAGES.index(stage)
        with self.connect() as c:
            if not c.execute('SELECT 1 FROM extension_jobs WHERE job_id=?',(job_id,)).fetchone():raise ValueError('JOB_MISSING')
            if index:
                previous=c.execute('SELECT status,artifact,artifact_hash FROM extension_stages WHERE job_id=? AND stage=?',(job_id,STAGES[index-1])).fetchone()
                if not previous or previous[0]=='HOLD':raise ValueError('DEPENDENCY_STAGE_MISSING_OR_HOLD')
                try:previous_ok=file_sha(scoped(self.root,previous['artifact']))==previous['artifact_hash']
                except (OSError,ValueError,TypeError):previous_ok=False
                if not previous_ok:raise ValueError('DEPENDENCY_ARTIFACT_CHANGED_OR_MISSING')
                for ancestor in STAGES[:index-1]:
                    parent=c.execute('SELECT * FROM extension_stages WHERE job_id=? AND stage=?',(job_id,ancestor)).fetchone()
                    try:
                        ancestor_ok=bool(parent and parent['status']!='HOLD' and file_sha(scoped(self.root,parent['artifact']))==parent['artifact_hash'])
                    except (OSError,ValueError,TypeError):ancestor_ok=False
                    if not ancestor_ok:raise ValueError('DEPENDENCY_ARTIFACT_CHANGED_OR_MISSING')
            if stage=='UPLOADED_PRIVATE':
                if status!='VERIFIED_LIVE' or not external_receipt or external_receipt.get('privacy')!='private' or not external_receipt.get('video_id'):raise ValueError('REAL_PRIVATE_RECEIPT_REQUIRED')
            row=c.execute('SELECT attempts,input_hash,artifact_hash FROM extension_stages WHERE job_id=? AND stage=?',(job_id,stage)).fetchone()
            if row and (row['input_hash']!=digest(inputs) or row['artifact_hash']!=file_sha(path)):
                c.executemany('DELETE FROM extension_stages WHERE job_id=? AND stage=?',[(job_id,s) for s in STAGES[index+1:]])
            c.execute('INSERT OR REPLACE INTO extension_stages VALUES(?,?,?,?,?,?,?,?,?)',(job_id,stage,digest(inputs),str(path),file_sha(path),status,(row[0] if row else 0)+1,None,0))
    def hold(self,job_id,stage,error,retry_after=0):
        if stage not in STAGES:raise ValueError('UNKNOWN_STAGE')
        self.invalidate(job_id,stage)
        with self.connect() as c:
            c.execute('INSERT OR REPLACE INTO extension_stages VALUES(?,?,?,?,?,?,?,?,?)',(job_id,stage,'','','','HOLD',1,str(error)[:200],time.time()+max(0,retry_after)))
    def reserve_effect(self,job_id,operation,input_hash):
        key=digest([job_id,operation,input_hash])
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT * FROM external_intents WHERE key=?',(key,)).fetchone()
            if old:return {'key':key,'may_execute':False,'status':old['status'],'receipt':json.loads(old['receipt']) if old['receipt'] else None}
            c.execute('INSERT INTO external_intents VALUES(?,?,?,?,?)',(key,job_id,operation,'PENDING_RECONCILIATION',None))
        return {'key':key,'may_execute':True,'status':'PENDING_RECONCILIATION'}
    def lookup_effect(self,job_id,operation,input_hash):
        key=digest([job_id,operation,input_hash])
        with self.connect() as c:row=c.execute('SELECT * FROM external_intents WHERE key=?',(key,)).fetchone()
        return {'key':key,'status':row['status'],'receipt':json.loads(row['receipt']) if row['receipt'] else None} if row else None
    def acknowledge(self,key,receipt):
        if not isinstance(receipt,dict) or not receipt:raise ValueError('RECEIPT_REQUIRED')
        with self.connect() as c:
            row=c.execute('SELECT receipt FROM external_intents WHERE key=?',(key,)).fetchone()
            if not row:raise ValueError('INTENT_MISSING')
            if row[0] and json.loads(row[0])!=receipt:raise ValueError('RECEIPT_CONFLICT')
            c.execute("UPDATE external_intents SET status='ACKNOWLEDGED',receipt=? WHERE key=?",(json.dumps(receipt,sort_keys=True),key))
