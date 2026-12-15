"""Optional observed, channel-specific metrics. No network or causal promises."""
import json
import pathlib
import sqlite3
from contextlib import closing
from newsroom.common import finite,utc

def ingest(root,channel,rows,*,enabled=False):
    if not enabled:return {'status':'disabled','rows':0}
    path=pathlib.Path(root)/'work/research/research.sqlite3';path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path)) as c,c:
        c.execute('CREATE TABLE IF NOT EXISTS extension_metrics(channel TEXT,video TEXT,at TEXT,payload TEXT,PRIMARY KEY(channel,video,at))')
        for row in rows:
            if row.get('channel_id')!=channel:raise ValueError('CROSS_CHANNEL_METRIC_LEAKAGE')
            if row.get('observed') is not True or not row.get('sample_size'):raise ValueError('OBSERVED_SAMPLE_REQUIRED')
            clean={k:row[k] for k in ('video_id','sample_size','average_view_percentage','watched_seconds','ctr') if k in row}
            for key in ('average_view_percentage','watched_seconds','ctr'):
                if key in clean:finite(clean[key],0,100 if key!='watched_seconds' else 1e12)
            c.execute('INSERT OR REPLACE INTO extension_metrics VALUES(?,?,?,?)',(channel,row['video_id'],row.get('observed_at') or utc(),json.dumps(clean)))
    return {'status':'VERIFIED_OFFLINE','rows':len(rows),'causal_improvement_claimed':False}

def recommend(root,channel):
    path=pathlib.Path(root)/'work/research/research.sqlite3'
    if not path.exists():return {'status':'UNAVAILABLE','reason':'NO_OBSERVATIONS'}
    try:
        with closing(sqlite3.connect(path)) as c:rows=[json.loads(r[0]) for r in c.execute('SELECT payload FROM extension_metrics WHERE channel=?',(channel,))]
    except sqlite3.OperationalError:rows=[]
    return {'status':'OBSERVED_TREND_ONLY' if len(rows)>=5 else 'INSUFFICIENT_SAMPLE','channel':channel,
            'video_count':len(rows),'recommendation':'Compare truthful variants in the same channel with larger samples.',
            'causation_proven':False,'ctr_available':any('ctr' in r for r in rows)}


def fetch_youtube_analytics_feedback(root, channel, *, days: int = 28, service=None):
    """Fetch observed channel-specific YouTube Analytics retention/views metrics (never cross-channel)."""
    import datetime as _dt
    import os as _os
    root_p = pathlib.Path(root).resolve()
    if _os.environ.get('SA_BOT_OFFLINE') == '1':
        return {'status': 'OFFLINE_SKIPPED', 'channel': channel, 'rows': 0}

    ch_folder = 'the_paper_trail' if channel in {'paper_trail', 'the_paper_trail'} else channel
    tok = root_p / 'config' / 'oauth' / ch_folder / 'token.local.json'
    if service is None and not tok.is_file():
        return {'status': 'TOKEN_MISSING', 'channel': channel, 'rows': 0}

    try:
        if service is None:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
            creds = Credentials.from_authorized_user_file(str(tok))
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            scopes = set(creds.scopes or [])
            if not any('yt-analytics' in s for s in scopes):
                return {'status': 'ANALYTICS_SCOPE_NOT_GRANTED', 'channel': channel, 'rows': 0}
            service = build('youtubeAnalytics', 'v2', credentials=creds, cache_discovery=False)

        end_d = _dt.date.today()
        start_d = end_d - _dt.timedelta(days=max(7, int(days)))
        resp = service.reports().query(
            ids='channel==MINE',
            startDate=start_d.isoformat(),
            endDate=end_d.isoformat(),
            metrics='views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage',
            dimensions='video',
            sort='-views',
            maxResults=15,
        ).execute()
        rows_out = []
        for r in resp.get('rows') or []:
            if len(r) >= 5:
                rows_out.append({
                    'channel_id': channel,
                    'video_id': str(r[0]),
                    'sample_size': max(1, int(r[1])),
                    'watched_seconds': float(r[2]) * 60.0,
                    'average_view_percentage': float(r[4]),
                    'observed': True,
                    'observed_at': end_d.isoformat(),
                })
        if rows_out:
            ingest(root_p, channel, rows_out, enabled=True)
        return {'status': 'SYNCED', 'channel': channel, 'rows': len(rows_out), 'summary': recommend(root_p, channel)}
    except Exception as exc:
        return {'status': 'UNAVAILABLE', 'channel': channel, 'reason': str(exc)[:180], 'rows': 0}
