"""Plain-language notification text; raw provider errors never enter messages."""
import json
import pathlib
import sqlite3

NAMES={'klippingsa':'KlippingSA','the_paper_trail':'Paper Trail','cold_joburg':'Cold Joburg'}
REASONS={
 'PIPELINE_STALLED_WARNING':('Production is stalled','The scheduler is running but no production progress was made.','Open Stories and notifications for the exact blocker.'),
 'RECONCILED_COMPLETED':('Cloud narration recovered','The bot recovered a verified narration file and will continue production.','No action needed.'),
 'RECONCILED_NOT_EXECUTED':('Cloud work is safe to retry','The original cloud worker confirmed the saved job did not run. The bot can retry it safely.','No action needed.'),
 'RECONCILED_FAILED_NARRATION':('Narration retry recovered','The bot confirmed the previous narration computation stopped. It will retry within its attempt and spending limits.','No approval needed; no uncertain upload is replayed.'),
 'DEFERRED_RECOVERY':('Waiting to verify cloud narration','A narration result is waiting for verification on its original cloud machine. The bot will retry automatically after cooldown; finished videos can continue.','No approval is needed. The bot will not send a duplicate job.'),
 'BLOCKED_RIGHTS':('Source needs review','A source cannot be used yet. The story is waiting for suitable material; other stories can continue.','No action is needed unless you want to supply or review the source.'),
 'BLOCKED_EXTERNAL':('Story is waiting','This story is missing a required source or production input. Other stories can continue.','Open the dashboard Jobs tab for the reason.'),
 'NEEDS_HUMAN_AUTH':('YouTube sign-in needed','YouTube access needs to be reconnected. Uploads for this channel are paused.','Reconnect this channel before expecting new uploads.'),
 'NEEDS_PUBLICATION_OAUTH':('Public publishing sign-in needed','The current YouTube connection cannot make videos Public.','Reconnect the channel with publishing permission.'),
 'DEFERRED_QUOTA':('Waiting for API allowance','A provider limit has been reached. The bot will retry after the allowance resets.','No action needed. Do not buy an upgrade.'),
 'FAILED_RECOVERABLE':('Production step will retry','A production step failed. The work is saved for another attempt.','Check the dashboard if this continues.'),
 'CONTROLLER_FAILED':('Bot run failed','The latest controller run failed. Existing videos are unaffected.','Open the dashboard and check recent activity before restarting.'),
 'CONTROLLER_HEARTBEAT_MISSING':('Bot has stopped checking in','The PC may be off, asleep or offline, or the scheduler may have stopped.','Wake the PC, connect to the internet and open the dashboard.'),
 'CUSTOM_THUMBNAIL_PERMISSION_REQUIRED':('Thumbnail permission needed','YouTube rejected a custom thumbnail. The video and thumbnail file are saved.','Check YouTube Studio > Settings > Channel > Feature eligibility.'),
 'OPERATOR_PAUSED':('Bot stopped safely','You stopped new production work. Any operation already underway may finish first.','Use Start bot in the desktop dashboard when ready.'),
 'READY':('Bot is responding','The controller is checking its queues. Individual stories may still be waiting for sources.','No action needed.'),
 'RECOVERED':('Working again','A previously reported problem has cleared.','No action needed.'),
 'COMPLETED':('Video uploaded privately','A finished video was uploaded privately. Public publishing checks come next.','No action needed.'),
}

def context(root,key):
    parts=key.split(':',1);value=parts[-1]
    if value in NAMES:return NAMES[value]
    if parts[0]=='thumbnail':
        try:
            cfg=json.loads((pathlib.Path(root)/'config/autonomous_production.json').read_text())
            return next((NAMES[k] for k,v in cfg['channels'].items() if v.get('youtube_channel_id')==value),'YouTube')
        except (OSError,ValueError,KeyError):return 'YouTube'
    if parts[0]=='episode':
        path=pathlib.Path(root)/'work/research/shared_quota.sqlite3'
        try:
            with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1) as c:
                row=c.execute('SELECT channel FROM episodes WHERE id=?',(value,)).fetchone()
            if row:return NAMES.get(row[0],'A channel')
        except sqlite3.Error:pass
    return 'SA Viral Bot'

def compose(root,key,status):
    name=context(root,key)
    if key.startswith('public:') and status=='COMPLETED':
        return 'Video is now Public','A finished production video is live on YouTube. Open the dashboard Videos list to watch it. No action needed.'
    if any(word in status for word in ('BUDGET','SPEND','CREDIT','FINANCIAL')):
        return name+' - Spending protection paused paid work','The bot could not confirm enough approved budget for paid processing. Open the dashboard and review the spending status. No automatic top-up will be made.'
    if any(word in status for word in ('CAPACITY','GPU_UNAVAILABLE')):
        return name+' - Waiting for a GPU','An approved GPU is temporarily unavailable. Your queued work is saved. The bot will retry within the approved spending limits; no action is needed.'
    title,what,action=REASONS.get(status,('A production step needs attention','A production step is waiting or could not finish.','Open the dashboard for details; saved work is retained.'))
    return name+' - '+title,what+' '+action
