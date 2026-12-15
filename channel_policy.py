"""Free-only channel routing and project-wide YouTube quota accounting.

This module performs no OAuth, network, upload, or publication operation.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CHANNELS = {
    'UCJLbAuOveOzeMdN5Zq94SYg': {
        'name':'KlippingSA','readiness':'active',
        'profile':'South African event-driven Shorts and context-preserving long-form highlights',
        'palette':['#17191e','#f9f5e9','#e6ad45'],
    },
    'UCWQzOn4vgTXRj0cbKOQDhSw': {
        'name': 'Paper Trail', 'readiness': 'active',
        'profile': 'public records, accountability, sourced documentary receipts',
        'palette': ['#162536', '#f1e6cd', '#b49349'],
    },
    'UCKddrIk8tdszpd8yYCahTVw': {
        'name': 'Cold Joburg', 'readiness': 'pending_connection',
        'profile': 'South African true-crime documentaries, investigations, disappearances, mysteries, trials and authentic incident-footage breakdowns',
        'palette': ['#17212b', '#d7e1e8', '#3987a8'],
    },
}


def destination_profile(channel_id):
    profile = CHANNELS.get(str(channel_id or '').strip())
    if profile is None:
        raise RuntimeError('YOUTUBE_DESTINATION_MISSING_OR_UNKNOWN')
    return dict(profile)


def verify_destination(yt, intended_channel_id, *, quota_ledger=None):
    """Check the authenticated identity immediately before an authorized upload.

    An upload-only OAuth token may not permit channels.list; that also blocks
    rather than guessing the user's destination from an email address.
    """
    intended = str(intended_channel_id or '').strip()
    if destination_profile(intended)['readiness'] != 'active':
        import os
        root=os.environ.get('SA_BOT_SHARED_QUOTA_ROOT')
        try:
            cfg=json.loads((Path(root)/'config/autonomous_production.json').read_text()) if root else {}
            connected=next((v for v in cfg.get('channels',{}).values() if v.get('youtube_channel_id')==intended and v.get('enabled') is True),None)
        except (OSError,ValueError,TypeError):connected=None
        if not connected:raise RuntimeError('YOUTUBE_CHANNEL_PENDING_CONNECTION')
    if quota_ledger is not None:
        quota_ledger.reserve('channels.list', channel_id=intended)
    try:
        result = yt.channels().list(part='id', mine=True, maxResults=50).execute()
    except Exception:
        raise RuntimeError('YOUTUBE_CHANNEL_IDENTITY_UNVERIFIED') from None
    items = result.get('items', []) if isinstance(result, dict) else []
    observed = [item.get('id') for item in items if isinstance(item, dict)]
    if observed != [intended]:
        raise RuntimeError('YOUTUBE_CHANNEL_IDENTITY_MISMATCH')
    return intended


class YouTubeQuotaLedger:
    """Atomic daily budgets shared by project/client, never by channel.

    Reserve before making a call; a failed call still consumes its reservation.
    Project identifiers are hashed, and no credential values are persisted.
    """
    def __init__(self, path, project_id, *, daily_units=10000, daily_searches=30, daily_uploads=100):
        if not str(project_id or '').strip():
            raise ValueError('YOUTUBE_PROJECT_ID_REQUIRED_FOR_SHARED_QUOTA')
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.project = hashlib.sha256(str(project_id).strip().encode()).hexdigest()
        self.daily_units = max(0, int(daily_units))
        self.daily_searches = min(30, max(0, int(daily_searches)))
        self.daily_uploads = max(0, int(daily_uploads))
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('CREATE TABLE IF NOT EXISTS youtube_quota ('
                         'project TEXT, day TEXT, units INTEGER NOT NULL, searches INTEGER NOT NULL, uploads INTEGER NOT NULL,'
                         'PRIMARY KEY(project,day))')
            conn.execute('CREATE TABLE IF NOT EXISTS youtube_operations ('
                         'project TEXT, day TEXT, method TEXT, units INTEGER, channel_id TEXT)')

    def reserve(self, method, *, channel_id='', now=None):
        # Current official quota calculator: search/insert use their own daily
        # call buckets; the other methods consume the project's unit bucket.
        costs = {'search.list': 0, 'videos.list': 1, 'playlistItems.list': 1,
                 'channels.list': 1, 'videos.insert': 0, 'videos.update': 50, 'thumbnails.set': 50}
        if method not in costs:
            raise ValueError('YOUTUBE_METHOD_COST_UNKNOWN')
        timestamp = now or dt.datetime.now(dt.timezone.utc)
        if timestamp.tzinfo is None:
            raise ValueError('YOUTUBE_QUOTA_TIMESTAMP_MUST_BE_AWARE')
        try:
            pacific = ZoneInfo('America/Los_Angeles')
        except ZoneInfoNotFoundError:
            raise RuntimeError('YOUTUBE_PACIFIC_TIMEZONE_DATA_UNAVAILABLE') from None
        day = timestamp.astimezone(pacific).date().isoformat()
        cost = costs[method]
        searches = int(method == 'search.list')
        uploads = int(method == 'videos.insert')
        import os
        central_root=os.environ.get('SA_BOT_SHARED_QUOTA_ROOT')
        if central_root:
            import uuid
            from quota_runtime import manager
            from shared_quota import identity
            ledger=manager(central_root);scope=identity('youtube',self.project)
            with closing(sqlite3.connect(self.path)) as legacy:
                baseline=legacy.execute('SELECT units,searches,uploads FROM youtube_quota WHERE project=? AND day=?',
                                        (self.project,day)).fetchone() or (0,0,0)
            limits={k:{'kind':'day','timezone':'America/Los_Angeles','cap':cap,'baseline':base}
                    for k,cap,base in [('units',self.daily_units,baseline[0]),('searches',self.daily_searches,baseline[1]),('uploads',self.daily_uploads,baseline[2])]}
            ledger.configure(scope,{'evidence':'CONFIGURED_CONSERVATIVE','origin':'YouTube project settings / default ceiling; not account-verified',
                'free_only':True,'valid_until':timestamp.timestamp()+3600,'limits':limits})
            result=ledger.reserve(scope,uuid.uuid4().hex,{'units':cost,'searches':searches,'uploads':uploads},
                                  priority='IN_PROGRESS_FINISH' if method!='search.list' else 'ROUTINE_DISCOVERY',now=timestamp.timestamp())
            # Fixed-unit API operations retain a reservation if the call fails;
            # provider consumption cannot be prematurely refunded by a crash.
            ledger.complete(result['id'])
            with ledger.db() as conn:
                rows=conn.execute('SELECT usage FROM attempts WHERE scope=? AND at>=? AND at<=?',
                    (scope,dt.datetime.combine(timestamp.astimezone(pacific).date(),dt.time(),pacific).timestamp(),timestamp.timestamp())).fetchall()
            values=[json.loads(row[0]) for row in rows]
            return {'units':baseline[0]+sum(v['units'] for v in values),
                    'searches':baseline[1]+sum(v['searches'] for v in values),
                    'uploads':baseline[2]+sum(v['uploads'] for v in values),'day':day}
        with closing(sqlite3.connect(self.path, timeout=10)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT units,searches,uploads FROM youtube_quota WHERE project=? AND day=?',
                               (self.project, day)).fetchone() or (0, 0, 0)
            if (row[0] + cost > self.daily_units or row[1] + searches > self.daily_searches
                    or row[2] + uploads > self.daily_uploads):
                raise RuntimeError('YOUTUBE_SHARED_PROJECT_QUOTA_EXHAUSTED')
            conn.execute('INSERT INTO youtube_quota VALUES (?,?,?,?,?) ON CONFLICT(project,day) '
                         'DO UPDATE SET units=excluded.units,searches=excluded.searches,uploads=excluded.uploads',
                         (self.project, day, row[0] + cost, row[1] + searches, row[2] + uploads))
            conn.execute('INSERT INTO youtube_operations VALUES (?,?,?,?,?)',
                         (self.project, day, method, cost, str(channel_id)))
        return {'units': row[0] + cost, 'searches': row[1] + searches,
                'uploads': row[2] + uploads, 'day': day}
