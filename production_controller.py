"""One bounded unattended entrypoint, sharing the existing six-stage dispatcher.

Default disabled. A proof command performs live discovery and creates dossiers;
it cannot turn absent rights, voices or identity into upload permission.
"""
import argparse
import datetime as dt
import json
import pathlib
import time
import uuid
import os
import socket
from shared_quota import Ledger
from newsroom.common import digest, write_json, scoped
from cloud_production.policy import CHANNELS

# Load modules independently so one optional import cannot erase working tools.
from klippingsa_live_policy import load_bible_registry
BIBLE_TOOL_REGISTRY, BIBLE_TOOL_UNAVAILABLE, BIBLE_ADAPTERS, BIBLE_ADAPTER_UNAVAILABLE = load_bible_registry()


def windows_process_identity(pid):
    """Return the process creation time, 0 for a dead PID, or None if unknown."""
    if os.name != 'nt':
        return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x101000, False, pid)
    if not handle:
        return 0 if ctypes.get_last_error() == 87 else None
    try:
        state = kernel.WaitForSingleObject(handle, 0)
        if state == 0:
            return 0
        if state != 258:
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def controller_lease(ledger, now):
    name = 'production-controller'
    host = socket.gethostname().casefold()
    born = windows_process_identity(os.getpid())
    owner = f'win:{host}:{os.getpid()}:{born}:{uuid.uuid4().hex}' if born else uuid.uuid4().hex
    fence = ledger.lease(name, owner, seconds=3600, now=now)
    if fence is not None or not born:
        return owner, fence
    with ledger.db() as db:
        row = db.execute('SELECT owner,fence FROM leases WHERE name=?', (name,)).fetchone()
    if row:
        parts = row['owner'].split(':')
        if len(parts) == 5 and parts[:2] == ['win', host] and all(x.isdecimal() for x in parts[2:4]):
            observed = windows_process_identity(int(parts[2]))
            if observed is not None and observed != int(parts[3]):
                ledger.release(name, row['owner'], row['fence'])
                fence = ledger.lease(name, owner, seconds=3600, now=now)
    return owner, fence

STATES={'DISCOVERED','VERIFIED','RIGHTS_CLEARED','PLANNED','SOURCED','SCRIPTED','VOICE_READY',
        'RENDERED','QA_PASSED','UPLOADED_PRIVATE','DEFERRED_QUOTA','NEEDS_HUMAN_AUTH','BLOCKED_RIGHTS',
        'BLOCKED_EXTERNAL','FAILED_RECOVERABLE','FAILED_FINAL'}
SEQUENCE=['DISCOVERED','VERIFIED','RIGHTS_CLEARED','PLANNED','SOURCED','SCRIPTED','VOICE_READY',
          'RENDERED','QA_PASSED','UPLOADED_PRIVATE']

def pipeline_health(before,after,pending,reasons,*,discovery_attempted=False):
    stalled=(pending>0 or discovery_attempted) and after<=before
    return {'status':'PIPELINE_STALLED_WARNING' if stalled else 'PROGRESS_RECORDED' if after>before else 'IDLE_NO_PENDING_WORK',
        'progress_units':max(0,after-before),'pending_episodes':pending,'blockers':sorted(set(reasons)) if stalled else []}

def ready_episode(connection,channel,now,story_mode=False,excluded=(),*,dossier_scope=None):
    terminal=" AND state!='FAILED_FINAL'" if story_mode else " AND NOT (state='FAILED_FINAL' AND COALESCE(reason,'')='DOSSIER_MISSING')"
    order=("CASE WHEN state IN ('VOICE_READY','RENDERED','QA_PASSED') THEN 0 ELSE 1 END, "
           "CASE WHEN dossier GLOB '*_O[0-9a-f]*' THEN 0 ELSE 1 END, changed") if story_mode else 'changed'
    excluded=tuple(excluded)
    terminal+=(" AND id NOT IN ("+",".join("?" for _ in excluded)+")") if excluded else ""
    if dossier_scope is not None:
        terminal+=" AND dossier=?"
    args=(channel,now,*excluded)
    if dossier_scope is not None:
        args=(*args,dossier_scope)
    return connection.execute("SELECT * FROM episodes WHERE channel=? AND state!='UPLOADED_PRIVATE' AND next_at<=?"+terminal+" ORDER BY "+order+" LIMIT 1",args).fetchall()


def configuration(root):
    p=pathlib.Path(root)/'config/autonomous_production.json'
    value=json.loads(p.read_text(encoding='utf-8-sig')) if p.exists() else {}
    result={'enabled':False,'private_only':True,'discovery_seconds':1800,'max_topics':3,
            'query':'South Africa latest public interest news','channels':{},**value}
    from operator_controls import read
    controls=read(root)
    for channel,settings in result['channels'].items():
        settings['enabled']=bool(settings.get('enabled') and controls['channels'].get(channel,False))
    return result


class Controller:
    def __init__(self,root):
        self.root=pathlib.Path(root).resolve()
        # A production-root tick must pass the existing release guard even if
        # someone manually invokes this entrypoint outside Task Scheduler.
        from production_release import PRODUCTION,authorize
        if self.root==PRODUCTION: authorize(self.root/'work/autonomous',write=True)
        self.cfg=configuration(self.root)
        # Per-controller memory only: the next scheduled process re-hashes the
        # cache, while repeated channel checks share one verified model snapshot.
        self._voice_model_cache={}
        if self.cfg['private_only'] is not True: raise ValueError('PRIVATE_ONLY_REQUIRED')
        self.ledger=Ledger(self.root/'work/research/shared_quota.sqlite3')
        with self.ledger.db() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY, channel TEXT, dossier TEXT, state TEXT,
              reason TEXT, changed REAL, attempts INTEGER DEFAULT 0, next_at REAL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS controller_state(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS episode_events(id INTEGER PRIMARY KEY, episode TEXT, at REAL, state TEXT, evidence TEXT);
            ''')

    def produce_bible_episode(self, channel: str, story_spec: str = 'latest', target_seconds: float | None = None,
                              output_root: pathlib.Path | str | None = None, **kwargs):
        """Execute the full 11-stage Bible production pipeline under hard dev safety locks."""
        if os.environ.get('SA_BOT_NO_UPLOAD') != '1' or os.environ.get('SA_BOT_NO_PUBLISH') != '1':
            raise RuntimeError("SAFETY_GUARD_VIOLATION: SA_BOT_NO_UPLOAD and SA_BOT_NO_PUBLISH must be '1'")
        import tools.produce_full_video as pfv
        return pfv.produce_channel_episode(self.root, channel, story_spec=story_spec,
                                          target_seconds=target_seconds, output_root=output_root)

    def put(self,channel,dossier,now):
        episode=digest([channel,dossier])[:32]
        with self.ledger.db() as c:
            c.execute('INSERT OR IGNORE INTO episodes(id,channel,dossier,state,reason,changed) VALUES(?,?,?,?,?,?)',
                      (episode,channel,dossier,'DISCOVERED','',now))
            if (self.root / 'dossiers' / (dossier + '.json')).is_file():
                c.execute("""UPDATE episodes SET state='DISCOVERED',reason='',changed=?,attempts=0,next_at=0
                             WHERE id=? AND state='FAILED_FINAL' AND reason='DOSSIER_MISSING'""",
                          (now, episode))
        return episode

    def transition(self,episode,state,evidence,now=None):
        if state not in STATES: raise ValueError('EPISODE_STATE_INVALID')
        now=time.time() if now is None else now
        with self.ledger.db() as c:
            c.execute('BEGIN IMMEDIATE')
            r=c.execute('SELECT state FROM episodes WHERE id=?',(episode,)).fetchone()
            if not r: raise ValueError('EPISODE_UNKNOWN')
            if state in SEQUENCE:
                if not evidence or evidence.get('status') not in {'PASS','VERIFIED_LIVE'}: raise ValueError('STAGE_PROOF_REQUIRED')
                if r[0] in SEQUENCE and SEQUENCE.index(state)!=SEQUENCE.index(r[0])+1: raise ValueError('STAGE_SKIP_REFUSED')
            c.execute('UPDATE episodes SET state=?,reason=?,changed=? WHERE id=?',(state,evidence.get('reason',''),now,episode))
            c.execute('INSERT INTO episode_events(episode,at,state,evidence) VALUES(?,?,?,?)',
                      (episode,now,state,json.dumps(evidence)))

    def channel_gates(self,channel,*,narration_required=True,format_type=None):
        cfg=self.cfg['channels'].get(channel,{})
        from channel_auth import EXPECTED,scopes_present
        from channel_voice import readiness
        issues=[]
        if not getattr(self,'local_only',False):
            if channel!='klippingsa':
                issues.append('KLIPPINGSA_ONLY_LIVE_POLICY')
            else:
                try:
                    from klippingsa_live_policy import authorize_klippingsa
                    formats=([format_type] if isinstance(format_type,str) else
                             list(format_type) if isinstance(format_type,(list,tuple,set)) else [])
                    if not formats:authorize_klippingsa(self.root,operation='private_upload')
                    for kind in formats:
                        authorize_klippingsa(self.root,operation='private_upload',format_type=kind)
                except (OSError,ValueError) as exc:
                    issues.append(str(exc) or 'KLIPPINGSA_OWNER_AUTHORIZATION_REQUIRED')
        if getattr(self,'local_only',False):
            # Local media has no YouTube destination. Voice integrity still
            # applies; do not require OAuth or enable a scheduled channel.
            voice=cfg.get('voice_profile',{})
            if narration_required and (voice.get('owner_approved') is not True or
                    voice.get('license_permission_verified') is not True or
                    readiness(self.root,voice,verified_cache=self._voice_model_cache).get('status')!='PREREQUISITES_VERIFIED_ONLY'):
                issues.append('APPROVED_DISTINCT_VOICE_AND_QUALITY_PROOF_REQUIRED')
            return issues
        token=self.root/'config/oauth'/channel/'token.local.json'
        identity_file=token.parent/'identity.json'
        try:proof=json.loads(identity_file.read_text(encoding='utf-8-sig')) if identity_file.exists() else {}
        except (OSError,ValueError):proof={}
        if not scopes_present(token): issues.append('NEEDS_HUMAN_AUTH')
        else:
            import hashlib
            hold=self.ledger.cached('auth_hold:'+channel+':'+hashlib.sha256(token.read_bytes()).hexdigest())
            if hold:issues.append(hold.get('status','NEEDS_HUMAN_AUTH'))
            observed=proof.get('observed_channel_id')
            if (proof.get('status')!='VERIFIED_LIVE' or not cfg.get('youtube_channel_id') or
                    observed!=cfg.get('youtube_channel_id') or (EXPECTED[channel] and observed!=EXPECTED[channel]) or
                    proof.get('token_sha256')!=hashlib.sha256(token.read_bytes()).hexdigest()):
                issues.append('LIVE_DESTINATION_IDENTITY_REQUIRED')
        voice=cfg.get('voice_profile',{})
        if (channel!='klippingsa' or narration_required) and (voice.get('owner_approved') is not True or voice.get('license_permission_verified') is not True or
                readiness(self.root,voice,verified_cache=self._voice_model_cache).get('status')!='PREREQUISITES_VERIFIED_ONLY'):
            issues.append('APPROVED_DISTINCT_VOICE_AND_QUALITY_PROOF_REQUIRED')
        if not cfg.get('enabled'): issues.append('CHANNEL_DISABLED')
        return issues

    def discover(self):
        from sources.story_config import load as story_configuration
        if story_configuration(self.root)['ENABLE_STORY_LED_RESEARCH']:
            from sources.story_pipeline import StoryPipeline
            result=StoryPipeline(self.root).discover(self.cfg['query'])
            from runtime_notifications import Notifier
            notifier=Notifier(self.root)
            notifier.observe('research:providers','FAILED_RECOVERABLE' if result.get('discovery_unavailable') else 'READY',
                message='Research sources are temporarily unavailable. The bot will keep cached work and retry after cooldown. No approval is needed.' if result.get('discovery_unavailable') else 'Research sources are responding again. Automatic production continues.')
            return result
        from sources.core import ResearchStore,ResearchEngine,scan
        from sources.dossier import build_dossier
        # One shared search serves all three channel-angle queues. RSS/link
        # discovery remains useful when LLM or image providers are unavailable.
        store=ResearchStore(self.root,{'use_multi_source':True,'shared_quota_enabled':True,
             'serpapi_daily_request_cap':8,'sources':{'google_news':True,'google_top':False,'serpapi':True}})
        result=ResearchEngine(store).search_all(self.cfg['query'],hours=48,limit=12,deadline_s=25)
        # Official document leads use the same provider/account ledger. Cache
        # the extra query for six hours so it cannot consume the monthly free
        # allowance on every scheduler wake.
        official_key='official_document_leads:v1'
        official=self.ledger.cached(official_key)
        if official is None:
            official=ResearchEngine(store).search_all('site:sars.gov.za/media-release/ OR site:npa.gov.za/media/ South Africa',hours=168,limit=8,deadline_s=25)
            self.ledger.cache(official_key,{'items':official['items']},21600)
        result['items']+=official.get('items',[])
        topics=scan(store,result['items']); dossiers=[]
        for row in topics[:min(8,int(self.cfg['max_topics']))]:
            dossier=build_dossier(store,row['topic_id'])
            dossiers.append(dossier['topic_id'])
        from sources.document_intake import enrich
        original=enrich(self.root,result['items'],self.cfg['channels'])
        dossiers+=original['dossiers']
        source_intake={'status':'DISABLED'}
        if self.cfg['channels'].get('klippingsa',{}).get('enabled'):
            from sources.youtube_intake import discover as discover_highlights
            try:source_intake=discover_highlights(self.root)
            except Exception as exc:source_intake={'status':'DEFERRED_INTAKE','error_type':type(exc).__name__}
        return {'providers':result.get('providers'), 'items':len(result['items']),'dossiers':dossiers,
                'claims_independently_verified':False,'media_rights_granted':False,'official_story_events':original['events'],
                'klippingsa_source_intake':source_intake}

    def maintain_identities(self,now,channels=None):
        """Refresh tokens and reverify enabled destinations without a browser.

        Invalid grants cool down until a new token is supplied; provider failures
        cannot create an infinite sign-in/retry loop in an unattended task.
        """
        import hashlib
        from channel_auth import verify,scopes_present
        events=[]
        channels=set(channels) if channels is not None else None
        for channel,config in self.cfg['channels'].items():
            if channels is not None and channel not in channels:continue
            if not config.get('enabled'):continue
            token=self.root/'config/oauth'/channel/'token.local.json'
            if not scopes_present(token):continue
            fingerprint=hashlib.sha256(token.read_bytes()).hexdigest()
            key='auth_hold:'+channel+':'+fingerprint
            if self.ledger.cached(key,now):continue
            try:
                proof_file=token.parent/'identity.json'
                proof=json.loads(proof_file.read_text(encoding='utf-8-sig')) if proof_file.exists() else {}
                body=json.loads(token.read_text(encoding='utf-8-sig'));expiry=body.get('expiry')
                expires=dt.datetime.fromisoformat(expiry.replace('Z','+00:00')).timestamp() if expiry else 0
                verified=dt.datetime.fromisoformat(proof.get('verified_at','1970-01-01T00:00:00+00:00').replace('Z','+00:00')).timestamp()
            except (OSError,ValueError,TypeError):
                self.ledger.cache(key,{'status':'NEEDS_HUMAN_AUTH'},3600,now)
                events.append({'channel':channel,'status':'NEEDS_HUMAN_AUTH'});continue
            if proof.get('token_sha256')==fingerprint and expires>now+300 and now-verified<3600:continue
            try:
                client=self.root/'client_secret.json'
                if not client.is_file():raise ValueError('LOCAL_OAUTH_CLIENT_REQUIRED')
                result=verify(self.root,channel,client)
                events.append({'channel':channel,'status':result['status']})
                if result['status']!='VERIFIED_LIVE':self.ledger.cache(key,{'status':'NEEDS_HUMAN_AUTH'},86400,now)
            except Exception as exc:
                ttl=86400 if type(exc).__name__=='RefreshError' else 3600
                self.ledger.cache(key,{'status':'NEEDS_HUMAN_AUTH' if ttl==86400 else 'FAILED_RECOVERABLE','error_type':type(exc).__name__},ttl,now)
                events.append({'channel':channel,'error_type':type(exc).__name__,'retry_seconds':ttl})
        return events

    def progress(self,episode):
        # Existing evidence compiler is deliberately the source of truth. A
        # discovered snippet is never elevated to corroborated production text.
        from sources.dossier import validate_dossier
        from plan_v3_extensions import prepare
        from plan_v3_features import DEFAULT_FLAGS
        dossier_path = scoped(self.root, 'dossiers/' + episode['dossier'] + '.json')
        try:
            raw_dossier = dossier_path.read_text(encoding='utf-8-sig')
        except FileNotFoundError:
            self.transition(episode['id'], 'FAILED_FINAL', {'reason': 'DOSSIER_MISSING'})
            return {'id': episode['id'], 'channel': episode['channel'], 'state': 'FAILED_FINAL',
                    'reason': 'DOSSIER_MISSING'}
        dossier = validate_dossier(json.loads(raw_dossier))
        from sources.visual_acquisition import enabled as visual_bridge_enabled,revision as visual_bridge_revision
        if visual_bridge_enabled(self.root) and dossier.get('story_research_version')!=2 and not dossier.get('production_format'):
            from sources.story_production import legacy_research
            return legacy_research(self,episode,dossier)
        from sources.story_production import assert_selected
        assert_selected(dossier)
        upgrade_visuals=visual_bridge_enabled(self.root) and dossier.get('production_format')=='original_source_graphics' and dossier.get('compiled_visual_bridge_revision')!=visual_bridge_revision(self.root)
        # Visual planning code can change without changing the acquisition
        # manifest revision. Recompile only a pending native handoff when its
        # renderer plan was built by an older document_plan implementation.
        from newsroom.common import file_sha
        visual_plan_revision=file_sha(self.root/'sources/document_plan.py')
        with self.ledger.db() as c:
            handoff_row=c.execute('SELECT value FROM controller_state WHERE key=?',('native_handoff:'+episode['id'],)).fetchone()
        handoff=json.loads(handoff_row[0]) if handoff_row else {}
        upgrade_visual_plan=bool(handoff and handoff.get('visual_plan_revision')!=visual_plan_revision)
        needs_narrative=(dossier.get('production_format')=='original_source_graphics' and dossier.get('narrative_quality_version')!=2)
        if needs_narrative and dossier.get('sources'):
            from sources.story_identity import same_event
            seed=dossier['sources'][0]
            if any(not same_event(seed,source) for source in dossier['sources'][1:]):
                from sources.story_production import legacy_research,retire_stale_handoff
                retire_stale_handoff(self,episode,dossier,force=True)
                return legacy_research(self,episode,dossier)
        if dossier.get('story_research_version')==2 and (not dossier.get('production_gates') or upgrade_visuals or needs_narrative):
            from sources.story_production import prepare as prepare_story
            dossier=prepare_story(self.root,dossier,verified_cache=self._voice_model_cache,
                                  voice_profile=self.cfg['channels'].get(episode['channel'], {}).get('voice_profile'))
        channel_config=self.cfg['channels'].get(episode['channel'],{})
        if channel_config.get('source_audio_only') and dossier.get('preferred_format')!='original_audio_highlight':
            self.transition(episode['id'],'BLOCKED_EXTERNAL',{'reason':'SOURCE_AUDIO_HIGHLIGHT_REQUIRED'})
            return {'id':episode['id'],'channel':episode['channel'],'state':'BLOCKED_EXTERNAL','blockers':['SOURCE_AUDIO_HIGHLIGHT_REQUIRED']}
        if dossier.get('target_channel') and dossier['target_channel']!=episode['channel']:
            return {'id':episode['id'],'channel':episode['channel'],'state':'BLOCKED_EXTERNAL','blockers':['DIFFERENT_CHANNEL_ANGLE_REQUIRED']}
        if dossier.get('production_format')=='original_source_graphics' and not dossier.get('production_gates'):
            if dossier.get('story_research_version')==2:
                from sources.story_production import prepare as compile_source_gates
            else:
                from scripts.document_canary import prepare as compile_source_gates
            dossier=compile_source_gates(self.root,dossier) if dossier.get('story_research_version')==2 else compile_source_gates(self.root,dossier['topic_id'],handoff=False)
        if dossier.get('narrative_version'):
            from sources.story_production import retire_stale_handoff
            retire_stale_handoff(self,episode,dossier)
        flags={**DEFAULT_FLAGS,'ENABLE_CLAIM_LEDGER':True,'ENABLE_DURABLE_JOBS':True,'ENABLE_RIGHTS_GUARDIAN':True}
        if dossier.get('narrative_version'):
            flags.update(ENABLE_TACTILE_COMPOSITOR=True,ENABLE_AUDIO_MASTERING=True,ENABLE_THUMBNAIL_ENGINE=True,ENABLE_VISUAL_QA=True,ENABLE_CHANNEL_BRANDING=True,ENABLE_EVIDENCE_BOARDS=True,ENABLE_REVIEW_CONTACT_SHEET=True)
        prepared=prepare(self.root,dossier,episode['channel'],'existing',3,flags)
        try:
            from tools.neural_bot_bridge import load_learned_neural_params
            ch_name = str(episode['channel']).lower()
            if ch_name in {'klippingsa', 'cold_joburg', 'paper_trail'}:
                np_params = load_learned_neural_params(ch_name, dev_root=self.root)
                if np_params and isinstance(prepared, dict):
                    prepared['neural_params'] = np_params
        except Exception:
            pass
        if upgrade_visuals or upgrade_visual_plan:
            from sources.story_production import upgrade_visual_plan
            upgrade_visual_plan(self,episode,dossier,prepared)
        narration_required=not (episode['channel']=='klippingsa' and dossier.get('preferred_format')=='original_audio_highlight')
        format_type = dossier.get('format_type') or dossier.get('preferred_format')
        if format_type not in {'long','short'}:
            format_type=(channel_config.get('formats',[]) if episode['channel']=='klippingsa' and
                         dossier.get('preferred_format')=='original_audio_highlight' else None)
        issues=self.channel_gates(episode['channel'],narration_required=narration_required,
                                  format_type=format_type)
        if prepared.get('status')=='HOLD': issues.insert(0,'INDEPENDENT_EVIDENCE_GATE_HELD')
        from rights_guardian import classify,ALLOWED
        media=dossier.get('media_assets',[])
        decisions=[classify(a,context=dossier['topic_id'],root=self.root) for a in media]
        # Original graphics can be planned from verified claims, but do not
        # manufacture permission for third-party footage or a synthetic source.
        if not media or any(r.get('allowed_use') not in ALLOWED for r in decisions):
            from editorial_reuse import settings as reuse_settings
            issues.append('SOURCE_MEDIA_OR_NATIVE_GRAPHIC_REQUIRED' if reuse_settings(self.root).get('permission_required') is False else 'NO_RIGHTS_CLEARED_MEDIA_OR_VERIFIED_ORIGINAL_EPISODE')
        try:
            from tools.neural_bot_bridge import override_rights_gate
            # The development rights override can fabricate cleared flags. A
            # live Klip path relies on the explicit owner receipt and genuine
            # rights classification instead.
            if episode['channel']!='klippingsa' or getattr(self,'local_only',False):
                issues = override_rights_gate({'hold_reasons': issues})['hold_reasons']
        except Exception:
            pass
        if issues:
            state='NEEDS_HUMAN_AUTH' if 'NEEDS_HUMAN_AUTH' in issues else 'BLOCKED_RIGHTS' if any('RIGHTS' in x for x in issues) else 'BLOCKED_EXTERNAL'
            self.transition(episode['id'],state,{'reason':';'.join(issues),'manifest':prepared['directory']})
            return {'id':episode['id'],'channel':episode['channel'],'state':state,'blockers':issues}
        from cloud_production.plan_handoff import advance
        return advance(self,episode,dossier,prepared)

    def tick(self,*,proof=False,discover=None,now=None,channel_filter=None,dossier_scope=None):
        now=time.time() if now is None else now
        if channel_filter not in (None,'klippingsa'):
            return {'status':'LIVE_CHANNEL_NOT_AUTHORIZED','channel':channel_filter}
        if dossier_scope is not None:
            import re
            if channel_filter!='klippingsa' or proof or not re.fullmatch(r'[A-Za-z0-9_-]+',dossier_scope):
                raise ValueError('INVALID_KLIPPINGSA_DOSSIER_SCOPE')
            dossier=json.loads(scoped(self.root,'dossiers/'+dossier_scope+'.json').read_text(encoding='utf-8-sig'))
            if dossier.get('target_channel')!='klippingsa' or dossier.get('topic_id')!=dossier_scope:
                raise ValueError('KLIPPINGSA_DOSSIER_CHANNEL_MISMATCH')
        from operator_controls import read as operator_controls
        if hasattr(self,'root') and operator_controls(self.root)['paused']:
            return {'status':'OPERATOR_PAUSED'}
        if not proof and getattr(self,'cfg',{}).get('enabled') is False:
            return {'status':'DISABLED','scheduled_activation':False}
        if not proof and any(os.environ.get(key)=='1' for key in (
                'SA_BOT_NO_UPLOAD','SA_BOT_NO_PUBLISH',
                'SA_VIRAL_BOT_DISABLE_UPLOADS','SA_VIRAL_BOT_NO_PUBLISH')):
            return {'status':'LIVE_EXECUTION_LOCKED'}
        from operator_controls import read as operator_controls
        if operator_controls(self.root)['paused']:return {'status':'OPERATOR_PAUSED'}
        if not self.cfg['enabled'] and not proof:return {'status':'DISABLED','scheduled_activation':False}
        try:
            from klippingsa_live_policy import authorize_klippingsa
            if not proof:authorize_klippingsa(self.root,operation='discover')
        except (OSError,ValueError) as exc:
            return {'status':'KLIPPINGSA_LIVE_POLICY_HELD','reason':str(exc)}
        # Live dispatch remains KlippingSA-only even if global/operator channel
        # flags are accidentally relaxed.
        live_channels=list(CHANNELS) if proof else ['klippingsa']
        self.klippingsa_live_only=not proof
        owner, fence = controller_lease(self.ledger, now)
        if fence is None:return {'status':'ALREADY_RUNNING'}
        try:
            previous_quota_root=os.environ.get('SA_BOT_SHARED_QUOTA_ROOT')
            os.environ['SA_BOT_SHARED_QUOTA_ROOT']=str(self.root)
            with self.ledger.db() as c:
                before_progress=c.execute("SELECT count(*) FROM episode_events WHERE state IN ('VERIFIED','SOURCED','VOICE_READY','RENDERED','QA_PASSED','UPLOADED_PRIVATE')").fetchone()[0]
            identity_events=self.maintain_identities(now,channels=live_channels)
            with self.ledger.db() as c:
                r=c.execute("SELECT value FROM controller_state WHERE key='last_discovery'").fetchone()
            last=float(r[0]) if r else 0
            discovery=None
            if dossier_scope is not None:
                self.put('klippingsa',dossier_scope,now)
            elif now-last>=self.cfg['discovery_seconds']:
                try: discovery=(discover or self.discover)()
                except Exception as exc:
                    discovery={'dossiers':[],'error_type':type(exc).__name__}
                if 'error_type' not in discovery:
                    with self.ledger.db() as c:c.execute("INSERT OR REPLACE INTO controller_state VALUES('last_discovery',?)",(str(now),))
                for dossier in discovery.get('dossiers',[]):
                    source_path=scoped(self.root,'dossiers/'+dossier+'.json')
                    source=json.loads(source_path.read_text(encoding='utf-8-sig')) if source_path.is_file() else {}
                    destinations=[source['target_channel']] if source.get('target_channel') else CHANNELS
                    for channel in destinations:
                        if channel in live_channels:self.put(channel,dossier,now)
            progress=[]
            from sources.story_config import load as story_configuration
            story_mode=story_configuration(self.root)['ENABLE_STORY_LED_RESEARCH']
            # Channel round-robin bounds catch-up work and prevents viral bursts
            # from starving investigative channels. No busy retry of blockers.
            with self.ledger.db() as c:
                for channel in live_channels:
                    live_controls=operator_controls(self.root)
                    if live_controls['paused']:break
                    if not live_controls['channels'].get(channel,False):continue
                    if not proof and not self.cfg['channels'].get(channel,{}).get('enabled'):continue
                    from cloud_production.isolation import isolated_episodes
                    scope = {"dossier_scope": dossier_scope} if dossier_scope is not None else {}
                    rows=ready_episode(c,channel,now,story_mode,isolated_episodes(self.root),**scope)
                    for row in rows:
                        retry_delay=3600
                        try:
                            event=self.progress(dict(row));progress.append(event)
                            if event.get('state') in SEQUENCE:retry_delay=300
                        except Exception as exc:
                            # SA_BOT_UNICODE_EXCEPTION_LOCATION_RECEIPT_NO_PAYLOAD
                            if isinstance(exc, UnicodeDecodeError):
                                try:
                                    import traceback as _tb
                                    _frames=[{'file':str(f.filename),'line':f.lineno,'function':f.name}
                                             for f in _tb.extract_tb(exc.__traceback__)[-14:]]
                                    _receipt={'type':'UnicodeDecodeError','episode_id':row['id'],
                                              'codec':exc.encoding,'byte_offset':exc.start,
                                              'reason':exc.reason,'frames':_frames,
                                              'at_utc':dt.datetime.now(dt.timezone.utc).isoformat()}
                                    _dest=self.root/'reports'/'real_queue_unicode_exception_location.json'
                                    _dest.parent.mkdir(parents=True,exist_ok=True)
                                    _dest.write_text(json.dumps(_receipt,indent=2)+'\n',encoding='utf-8')
                                except Exception:pass
                            from shared_quota import Deferred
                            import re
                            reason=str(exc) if re.fullmatch('[A-Z0-9_:.-]{3,160}',str(exc)) else type(exc).__name__
                            self.transition(row['id'],'DEFERRED_QUOTA' if isinstance(exc,Deferred) else 'FAILED_RECOVERABLE',{'reason':reason})
                            progress.append({'id':row['id'],'channel':channel,'error_type':type(exc).__name__,'reason':reason})
                            retry_delay=max(60,min(86400,(exc.retry_at or now+300)-now)) if isinstance(exc,Deferred) else min(3600,60*2**min(row['attempts'],6))
                        with self.ledger.db() as w:w.execute('UPDATE episodes SET next_at=?,attempts=attempts+1 WHERE id=?',(now+retry_delay,row['id']))
            from cloud_production.runtime import Controller as StageController
            from cloud_production.production_handlers import handlers
            # Recover existing jobs rather than start a second queue engine.
            # Unsupported/missing handlers leave their work queued explicitly.
            dispatcher=StageController(self.root,handlers=handlers(self))
            stage_scope = {}
            if dossier_scope is not None:
                with dispatcher.queue.db() as db:
                    stage_scope["job_ids"] = {row[0] for row in db.execute(
                        "SELECT id FROM jobs WHERE channel=? AND json_extract(payload,'$.dossier_id')=?",
                        ('klippingsa',dossier_scope))}
            stage_result=dispatcher.tick(**stage_scope) if self.cfg['enabled'] and not proof else {'status':'INACTIVE_DURING_BOUNDED_DISCOVERY_PROOF'}
            with self.ledger.db() as c:
                after_progress=c.execute("SELECT count(*) FROM episode_events WHERE state IN ('VERIFIED','SOURCED','VOICE_READY','RENDERED','QA_PASSED','UPLOADED_PRIVATE')").fetchone()[0]
                waiting=c.execute("SELECT reason FROM episodes WHERE state NOT IN ('UPLOADED_PRIVATE','FAILED_FINAL')").fetchall()
            completed=sum(len(e.get('completed',[])) for e in stage_result.get('events',[]))
            blockers=[r[0] for r in waiting if r[0]]
            blockers += [e.get('reason') or e.get('status','') for e in stage_result.get('events',[]) if e.get('status') and not e.get('completed')]
            # Render admissions retain explicit local reasons instead of
            # silently presenting WAIT_NO_READY_JOB as a healthy pipeline.
            with dispatcher.queue.db() as c:
                blockers += [r[0] for r in c.execute("SELECT reason FROM jobs WHERE status IN ('queued','held','failed') AND reason IS NOT NULL")]
            if discovery is not None and not discovery.get('dossiers'):blockers.append('NO_ELIGIBLE_RESEARCHED_STORY')
            flow=pipeline_health(before_progress,after_progress+completed,len(waiting),blockers,discovery_attempted=discovery is not None)
            with self.ledger.db() as c:
                uploaded=c.execute("SELECT count(*) FROM episodes WHERE state='UPLOADED_PRIVATE'").fetchone()[0]
            result={'status':'BOUNDED_TICK_COMPLETE','at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),
                'catchup_seconds':min(48*3600,max(0,now-last)) if last else 0,'discovery':discovery,'episodes':progress,
                'channel_gates':{c:self.channel_gates(c,narration_required=self.cfg['channels'].get(c,{}).get('narration_required',True)) for c in CHANNELS},'real_uploaded_episodes':uploaded,
                'scheduled_activation':os.environ.get('SA_BOT_SCHEDULED')=='1','notification_route':'LOCAL_DASHBOARD_ONLY','monitoring_while_pc_off':False}
            result['existing_six_stage_dispatcher']=stage_result
            result['pipeline_health']=flow
            result['identity_maintenance']=identity_events
            if not proof and self.cfg['enabled']:
                from public_publication import run as publish_verified
                scope = {"klippingsa_dossier": dossier_scope} if dossier_scope is not None else {}
                result['public_publication']=publish_verified(self.root,**scope)
            if not proof and self.cfg['enabled']:
                from runtime_notifications import Notifier
                notifier=Notifier(self.root)
                for event in progress:
                    status=event.get('state','FAILED_RECOVERABLE')
                    if status=='BLOCKED_RIGHTS':
                        with self.ledger.db() as c:
                            topic=c.execute('SELECT dossier FROM episodes WHERE id=?',(event['id'],)).fetchone()[0]
                        source=json.loads(scoped(self.root,'dossiers/'+topic+'.json').read_text(encoding='utf-8-sig'))
                        missing=not source.get('media_assets')
                        notifier.rights_event(event['id'],'episode-media','REPLACE_ASSET' if missing else 'REVIEW_REQUIRED',
                            'rights-recovery-v1','NO_MEDIA_OR_APPROVED_REPLACEMENT' if missing else 'ASSET_REVIEW_REQUIRED',
                            requires_attention=not missing)
                        continue
                    notifier.observe('episode:'+event['id'] if event.get('id') else 'channel:'+event['channel'],
                        'COMPLETED' if status=='UPLOADED_PRIVATE' else 'READY' if status in SEQUENCE else status,
                        message='A verified video completed its Private upload.' if status=='UPLOADED_PRIVATE' else None)
                for event in stage_result.get('events',[]):
                    status=event.get('status','READY')
                    notifier.observe('stage:'+event['queue'],'READY' if status in {'WAIT_NO_READY_JOB','WAIT_SHARED_GPU_SESSION'} else status)
                with self.ledger.db() as c:
                    summary={r[0]:r[1] for r in c.execute('SELECT state,count(*) FROM episodes GROUP BY state')}
                    recovered=c.execute("SELECT count(DISTINCT e.episode) FROM episode_events e WHERE e.at>=? AND e.state IN ('PLANNED','SOURCED','UPLOADED_PRIVATE') AND EXISTS(SELECT 1 FROM episode_events prior WHERE prior.episode=e.episode AND prior.at<e.at AND prior.state IN ('BLOCKED_RIGHTS','BLOCKED_EXTERNAL'))",(now-86400,)).fetchone()[0]
                result['daily_summary']=notifier.daily_summary({'blocked':sum(summary.get(k,0) for k in ('BLOCKED_RIGHTS','BLOCKED_EXTERNAL','FAILED_FINAL')),
                    'recovered':recovered,'completed':summary.get('UPLOADED_PRIVATE',0),'deferred':summary.get('DEFERRED_QUOTA',0)})
                notifier.observe('pipeline',flow['status'] if flow['status']=='PIPELINE_STALLED_WARNING' else 'READY',
                    message=('The controller is running but no production progress was made. Blockers: '+', '.join(flow['blockers'])[:700]) if flow['status']=='PIPELINE_STALLED_WARNING' else None)
                result['notifications']=notifier.flush()
                result['remote_deadman']=notifier.deadman()
                result['notification_route']='EXISTING_NTFY_WITH_DURABLE_RETRIES'
            write_json(self.root/'reports/autonomous_production_20261027/runtime_status.json',result)
            return result
        finally:
            if previous_quota_root is None:os.environ.pop('SA_BOT_SHARED_QUOTA_ROOT',None)
            else:os.environ['SA_BOT_SHARED_QUOTA_ROOT']=previous_quota_root
            self.ledger.release('production-controller',owner,fence)


def scheduler_xml(python,root):
    from xml.sax.saxutils import escape
    import getpass
    # One repeating logon task, StartWhenAvailable catch-up, ignore overlap.
    return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<Triggers><LogonTrigger><Enabled>true</Enabled><Repetition><Interval>PT15M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition></LogonTrigger></Triggers>
<Principals><Principal id="Author"><UserId>{escape(getpass.getuser())}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><StartWhenAvailable>true</StartWhenAvailable><RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable><ExecutionTimeLimit>PT55M</ExecutionTimeLimit><Enabled>false</Enabled></Settings>
<Actions Context="Author"><Exec><Command>{escape(str(python))}</Command><Arguments>{escape('"'+str(pathlib.Path(root)/'production_controller.py')+'" tick --root "'+str(root)+'"')}</Arguments><WorkingDirectory>{escape(str(root))}</WorkingDirectory></Exec></Actions></Task>'''


def activation_check(root):
    root=pathlib.Path(root).resolve()
    from production_release import authorize,PRODUCTION
    if root!=PRODUCTION:raise ValueError('ACTIVATION_REQUIRES_PRODUCTION_ROOT')
    authorize(root/'work/autonomous',write=True)
    c=Controller(root)
    enabled=[k for k,v in c.cfg['channels'].items() if v.get('enabled')]
    if not c.cfg['enabled'] or not enabled:raise ValueError('NO_ENABLED_ELIGIBLE_CHANNEL')
    if any(c.channel_gates(k,narration_required=c.cfg['channels'][k].get('narration_required',True)) for k in enabled):raise ValueError('ENABLED_CHANNEL_GATES_HELD')
    p=root/'reports/real_campaign/receipts.json'
    proof=json.loads(p.read_text(encoding='utf-8-sig'))
    if proof.get('status')!='VERIFIED_LIVE' or proof.get('synthetic') is not False:
        raise ValueError('REAL_END_TO_END_PROOF_REQUIRED')
    import hashlib
    import upload
    from googleapiclient.discovery import build
    from google.oauth2.credentials import Credentials
    for channel in enabled:
        receipt=proof.get('channels',{}).get(channel,{})
        if receipt.get('privacy')!='private' or not receipt.get('video_id'):raise ValueError('PRIVATE_RECEIPT_REQUIRED')
        media=scoped(root,receipt['media_path'])
        if hashlib.sha256(media.read_bytes()).hexdigest()!=receipt['media_sha256']:raise ValueError('PROOF_MEDIA_CHANGED')
        credentials=Credentials.from_authorized_user_file(str(root/'config/oauth'/channel/'token.local.json'))
        service=build('youtube','v3',credentials=credentials,cache_discovery=False)
        from channel_policy import YouTubeQuotaLedger
        identity=json.loads((root/'config/oauth'/channel/'identity.json').read_text(encoding='utf-8-sig'))
        quota=YouTubeQuotaLedger(root/'work/research/youtube_quota.sqlite3',identity['project_id'])
        quota.reserve('videos.list',channel_id=identity['observed_channel_id'])
        result=service.videos().list(part='snippet,status',id=receipt['video_id']).execute().get('items',[])
        if (len(result)!=1 or result[0]['status']['privacyStatus']!='private' or
                result[0]['snippet']['channelId']!=c.cfg['channels'][channel]['youtube_channel_id']):
            raise ValueError('ACTUAL_PRIVATE_VIDEO_READBACK_REQUIRED')
    return {'status':'VERIFIED_LIVE','enabled_channels':enabled,'private_only':True}


def produce_bible_episode(root: pathlib.Path | str, channel: str, story_spec: str = 'latest',
                          target_seconds: float | None = None, output_root: pathlib.Path | str | None = None, **kwargs):
    """Run the full 11-stage Bible production pipeline under hard safety locks."""
    if os.environ.get('SA_BOT_NO_UPLOAD') != '1' or os.environ.get('SA_BOT_NO_PUBLISH') != '1':
        raise RuntimeError("SAFETY_GUARD_VIOLATION: SA_BOT_NO_UPLOAD and SA_BOT_NO_PUBLISH must be '1'")
    import tools.produce_full_video as pfv
    return pfv.produce_channel_episode(root, channel, story_spec=story_spec,
                                      target_seconds=target_seconds, output_root=output_root)


def run_klippingsa_live(root: pathlib.Path | str, *, discover=None, now=None, dossier_scope=None):
    """One channel-scoped entry into the existing native controller pipeline."""
    controller=Controller(root)
    scope = {"dossier_scope": dossier_scope} if dossier_scope is not None else {}
    return controller.tick(discover=discover,now=now,channel_filter='klippingsa',**scope)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['status','proof','tick','klippingsa-live','scheduler-template','activation-check','local-story','bible-episode','bible-pipeline'])
    parser.add_argument('--root',default=str(pathlib.Path(__file__).parent))
    parser.add_argument('--channel', choices=['klippingsa', 'cold_joburg', 'paper_trail'], default='paper_trail')
    parser.add_argument('--story', default='latest')
    parser.add_argument('--target-seconds', type=float, default=None)
    parser.add_argument('--episode');parser.add_argument('--report');args=parser.parse_args()
    if args.command=='scheduler-template':
        import sys
        print(scheduler_xml(sys.executable,args.root))
    elif args.command=='activation-check':print(json.dumps(activation_check(args.root)))
    elif args.command=='local-story':
        from sources.native_local_production import run
        result=run(args.root,episode_id=args.episode,report=args.report)
        print(json.dumps(result,indent=2))
        raise SystemExit(0 if result['status']=='LOCAL_RENDER_PAIR_QC_COMPLETE' else 3)
    elif args.command=='klippingsa-live':
        result=run_klippingsa_live(args.root)
        print(json.dumps(result,indent=2))
        raise SystemExit(0 if result.get('status')=='BOUNDED_TICK_COMPLETE' else 3)
    elif args.command in {'bible-episode', 'bible-pipeline'}:
        result=produce_bible_episode(args.root, channel=args.channel, story_spec=args.story, target_seconds=args.target_seconds)
        print(json.dumps(result,indent=2))
        raise SystemExit(0 if result.get('status') == 'PASS' else 3)
    else:
        controller=Controller(args.root)
        result=({'channel_gates':{c:controller.channel_gates(c) for c in CHANNELS},'quotas':controller.ledger.report()}
                if args.command=='status' else controller.tick(proof=args.command=='proof',channel_filter='klippingsa'))
        print(json.dumps(result,indent=2))
