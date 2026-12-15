"""Durable, deduplicated ntfy alerts using the owner's existing destination."""
import datetime as dt
import contextlib
import hashlib
import json
import pathlib
import re
import sqlite3
import time
import urllib.parse
from newsroom.common import guard_write


class Notifier:
    def __init__(self,root,session=None):
        self.root=pathlib.Path(root).resolve();self.session=session
        self.path=guard_write(self.root/'work/autonomous/notifications.sqlite3');self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:c.executescript('''
          CREATE TABLE IF NOT EXISTS health(key TEXT PRIMARY KEY,status TEXT,changed REAL);
          CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,title TEXT,body TEXT,priority INTEGER,state TEXT,
              attempts INTEGER DEFAULT 0,next_at REAL DEFAULT 0,provider_id TEXT);
          CREATE TABLE IF NOT EXISTS rights_decisions(key TEXT PRIMARY KEY,fingerprint TEXT,attention INTEGER,changed REAL);
        ''')

    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()

    def deadman(self,*,enabled=True,delay_seconds=2700):
        """ntfy holds this alert remotely if Windows/controller stops heartbeating."""
        url=self.configured()
        if not url:return {'status':'NTFY_DESTINATION_UNAVAILABLE'}
        if not 600<=delay_seconds<=86400:raise ValueError('BOUNDED_HEARTBEAT_DELAY_REQUIRED')
        if self.session is None:
            import requests
            self.session=requests.Session()
        endpoint=url.rstrip('/')+'/sa-viral-bot-controller-heartbeat'
        try:
            if enabled:
                response=self.session.post(endpoint,data=b'The bot has stopped checking in. Your PC may be off, asleep or offline. Open SA Viral Bot Control on your desktop and check the status before expecting new videos.',
                    headers={'Title':'SA Viral Bot heartbeat missing','Delay':str(delay_seconds)+'s','Priority':'4','Tags':'warning'},timeout=8,allow_redirects=False)
                body=response.json()
                if response.status_code!=200 or body.get('event')!='message' or body.get('time',0)<time.time()+delay_seconds-30:
                    raise ValueError('SERVER_SCHEDULE_RECEIPT_REQUIRED')
                return {'status':'REMOTE_WATCHDOG_ARMED','provider_id':body.get('id'),'due_at':body['time']}
            response=self.session.delete(endpoint,timeout=8,allow_redirects=False)
            if response.status_code not in {200,204,404}:raise ValueError('CANCEL_FAILED')
            return {'status':'REMOTE_WATCHDOG_CANCELLED'}
        except Exception:return {'status':'REMOTE_WATCHDOG_UNVERIFIED'}

    def configured(self):
        try:value=json.loads((self.root/'config.json').read_text(encoding='utf-8-sig')).get('notify_url','')
        except (OSError,ValueError):return None
        p=urllib.parse.urlsplit(value)
        return value if p.scheme=='https' and p.hostname and not p.username and not p.password else None

    def rights_event(self,job,asset,category,version,reason,*,requires_attention,now=None):
        """Persist exact decision changes independently of scheduler attempts."""
        from newsroom.common import digest
        now=time.time() if now is None else now
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}',str(job)):raise ValueError('SAFE_RIGHTS_JOB_ID_REQUIRED')
        if category not in {'APPROVED_LICENSED','ASSESSED_EDITORIAL_USE','REPLACE_ASSET','REVIEW_REQUIRED','BLOCKED'}:
            raise ValueError('RIGHTS_DECISION_CATEGORY_REQUIRED')
        if not re.fullmatch(r'[A-Z0-9_]{1,100}',reason):raise ValueError('SAFE_RIGHTS_REASON_REQUIRED')
        prefix=str(job)+':'
        key=prefix+digest([asset,version]);fingerprint=digest([category,reason])
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT * FROM rights_decisions WHERE key=?',(key,)).fetchone()
            if old and old['fingerprint']==fingerprint and bool(old['attention'])==bool(requires_attention):
                return {'status':'UNCHANGED'}
            # Existing generic alerts have already informed the owner. Seed the
            # more precise ledger without replaying those historical holds.
            historical=c.execute('SELECT status FROM health WHERE key=?',('episode:'+str(job),)).fetchone()
            known=c.execute('SELECT 1 FROM rights_decisions WHERE substr(key,1,?)=? LIMIT 1',(len(prefix),prefix)).fetchone()
            suppress_history=not old and not known and historical and historical[0]=='BLOCKED_RIGHTS'
            c.execute('INSERT OR REPLACE INTO rights_decisions VALUES(?,?,?,?)',(key,fingerprint,int(requires_attention),now))
            if not requires_attention or suppress_history:return {'status':'RECORDED_FOR_SUMMARY'}
            identity=digest(['rights',key,fingerprint,now])
            from notification_copy import context
            body=context(self.root,'episode:'+str(job))+': A source needs review. This story is waiting; other stories can continue. Open the desktop dashboard Stories & holds tab for details.'
            c.execute('INSERT INTO outbox(id,title,body,priority,state) VALUES(?,?,?,?,?)',
                (identity,'SA Viral Bot rights review',body,4,'pending'))
        return {'status':'QUEUED','id':identity}

    def daily_summary(self,counts,*,now=None):
        now=time.time() if now is None else now
        local=dt.datetime.fromtimestamp(now,dt.timezone(dt.timedelta(hours=2)))
        if local.hour<18:return {'status':'NOT_DUE'}
        values={k:max(0,int(counts.get(k,0))) for k in ('blocked','recovered','completed','deferred')}
        return self.observe('daily:'+local.date().isoformat(),'DAILY_SUMMARY',now=now,
            message='Production summary: '+str(values['completed'])+' videos uploaded, '+str(values['recovered'])+' stories recovered, '+str(values['blocked'])+' stories waiting for review, and '+str(values['deferred'])+' waiting for API allowance. Open the desktop dashboard for details.')

    def observe(self,key,status,*,message=None,now=None):
        now=time.time() if now is None else now
        if not re.fullmatch(r'[A-Za-z0-9_:.-]{1,120}',key) or not re.fullmatch(r'[A-Z0-9_]{1,100}',status):raise ValueError('SAFE_HEALTH_CODE_REQUIRED')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT * FROM health WHERE key=?',(key,)).fetchone()
            if old and old['status']==status:return {'status':'UNCHANGED'}
            c.execute('INSERT OR REPLACE INTO health VALUES(?,?,?)',(key,status,now))
            healthy=status in {'OK','RECOVERED','READY','COMPLETED','DAILY_SUMMARY','OPERATOR_PAUSED'}
            if healthy and not old and status not in {'COMPLETED','DAILY_SUMMARY'}:return {'status':'INITIAL_HEALTHY'}
            title='SA Viral Bot daily production summary' if status=='DAILY_SUMMARY' else 'SA Viral Bot Private upload complete' if status=='COMPLETED' else 'SA Viral Bot recovered' if healthy else 'SA Viral Bot needs attention'
            if key.startswith('public:') and status=='COMPLETED':title='SA Viral Bot Public video live'
            from notification_copy import compose
            friendly_title,friendly_body=compose(self.root,key,status)
            if status!='DAILY_SUMMARY':title=friendly_title
            body=message or friendly_body
            # Runtime callers use reason codes, not exception strings, provider
            # responses, credentials, notification URLs or unreviewed story text.
            if len(body)>1000 or re.search(r'https?://|AIza[\w-]{20,}|gsk_[\w]{20,}|Bearer\s+',body,re.I):raise ValueError('NOTIFICATION_CONTENT_REFUSED')
            identity=hashlib.sha256(json.dumps([key,status,now]).encode()).hexdigest()
            c.execute('INSERT INTO outbox(id,title,body,priority,state) VALUES(?,?,?,?,?)',(identity,title,body,3 if healthy else 4,'pending'))
        return {'status':'QUEUED','id':identity}

    def flush(self,now=None):
        now=time.time() if now is None else now;url=self.configured()
        if not url:return {'status':'NTFY_DESTINATION_UNAVAILABLE'}
        if self.session is None:
            import requests
            self.session=requests.Session()
        events=[]
        with self.db() as c:
            # One serialized delivery worker, bounded attempts per wake.
            c.execute('BEGIN IMMEDIATE')
            rows=c.execute("SELECT * FROM outbox WHERE state='pending' AND next_at<=? ORDER BY rowid LIMIT 3",(now,)).fetchall()
            for row in rows:
                try:
                    response=self.session.post(url,data=row['body'].encode(),headers={'Title':row['title'],'Priority':str(row['priority']),
                        'Tags':'white_check_mark' if row['priority']==3 else 'warning'},timeout=8,allow_redirects=False)
                    if response.status_code!=200:raise ValueError('NTFY_DELIVERY_FAILED')
                    receipt=response.json()
                    if receipt.get('event')!='message' or not receipt.get('id'):raise ValueError('NTFY_RECEIPT_REQUIRED')
                    c.execute("UPDATE outbox SET state='sent',provider_id=?,attempts=attempts+1 WHERE id=?",(receipt['id'],row['id']))
                    events.append({'status':'DELIVERED','provider_id':receipt['id']})
                except Exception:
                    attempt=row['attempts']+1;delay=min(21600,30*2**min(attempt,9))
                    c.execute('UPDATE outbox SET attempts=?,next_at=? WHERE id=?',(attempt,now+delay,row['id']))
                    events.append({'status':'RETRY_QUEUED','retry_after_seconds':delay})
        return {'status':'DELIVERY_CHECK_COMPLETE','events':events}
