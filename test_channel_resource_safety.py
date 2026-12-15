"""Synthetic-only destination, quota, failure, and resource-policy checks."""
import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from channel_policy import CHANNELS, YouTubeQuotaLedger, verify_destination
from gemini_request_scheduler import (GeminiRequestBudget, GeminiRequestBudgetExceeded,
                                      ScheduledHTTPTransport, ScheduledAsyncHTTPTransport,
                                      request_budget_scope, classify_exception, classify_http_response)

SUPERVISOR = (Path(__file__).parent / 'work/experiments/plan_v3_editing_director/'
              'channel_director_v2_weekly_supervisor_v1_0')
sys.path.insert(0, str(SUPERVISOR))
import resource_guard
import weekly_supervisor
from weekly_supervisor_core import production_window
sys.path.remove(str(SUPERVISOR))

PAPER = 'UCWQzOn4vgTXRj0cbKOQDhSw'
COLD = 'UCKddrIk8tdszpd8yYCahTVw'
NOW = dt.datetime(2026, 10, 28, 12, tzinfo=dt.timezone.utc)


def synthetic_quota():
    quota = Mock()
    quota.project = hashlib.sha256(b'synthetic-project').hexdigest()
    return quota


def safe_snapshot():
    record = {'pid': 123, 'created_at': '2026-10-28T08:00:00Z',
              'name': 'EmulatorAutomation.exe', 'path': r'C:\EmulatorAutomation\EmulatorAutomation.exe',
              'owner': 'synthetic-owner', 'session_id': 1, 'app': 'ESB'}
    return {'available': True, 'observed_at': NOW.isoformat(), 'idle_seconds': 600,
            'owner': 'synthetic-owner', 'session_id': 1, 'foreground_pid': 999,
            'foreground_known': True, 'window_state_known': True, 'save_dialog': False,
            'unsaved_windows': False, 'enumeration_complete': True, 'targets': [record]}


class ChannelTests(unittest.TestCase):
    def test_paper_trail_exact_identity(self):
        yt = Mock()
        yt.channels.return_value.list.return_value.execute.return_value = {'items': [{'id': PAPER}]}
        self.assertEqual(verify_destination(yt, PAPER), PAPER)

    def test_pending_channel_never_contacts_identity_api(self):
        yt = Mock()
        with self.assertRaisesRegex(RuntimeError, 'PENDING_CONNECTION'):
            verify_destination(yt, COLD)
        yt.channels.assert_not_called()

    def test_missing_destination_fails_before_api(self):
        yt = Mock()
        with self.assertRaisesRegex(RuntimeError, 'MISSING_OR_UNKNOWN'):
            verify_destination(yt, '')
        yt.channels.assert_not_called()

    def test_mismatch_and_ambiguous_identity_block(self):
        for entries in ([], [{'id': COLD}], [{'id': PAPER}, {'id': COLD}]):
            yt = Mock()
            yt.channels.return_value.list.return_value.execute.return_value = {'items': entries}
            with self.assertRaisesRegex(RuntimeError, 'IDENTITY_MISMATCH'):
                verify_destination(yt, PAPER)

    def test_identity_error_does_not_leak_provider_details(self):
        yt = Mock()
        yt.channels.return_value.list.return_value.execute.side_effect = RuntimeError('secret=synthetic')
        with self.assertRaisesRegex(RuntimeError, '^YOUTUBE_CHANNEL_IDENTITY_UNVERIFIED$'):
            verify_destination(yt, PAPER)

    def test_upload_cannot_request_public_or_unlisted(self):
        import upload
        for visibility in ('public', 'unlisted', 'PRIVATE', None):
            yt = Mock()
            with self.assertRaisesRegex(RuntimeError, 'MUST_BE_PRIVATE'):
                upload.upload(yt, 'synthetic.mp4', 'title', 'description', [], visibility,
                              intended_channel_id=PAPER)
            yt.videos.assert_not_called()

    def test_private_upload_identity_verified_before_media(self):
        import upload
        yt = Mock()
        yt.channels.return_value.list.return_value.execute.return_value = {'items': [{'id': COLD}]}
        with patch.object(upload, 'MediaFileUpload') as media:
            with self.assertRaisesRegex(RuntimeError, 'IDENTITY_MISMATCH'):
                upload.upload(yt, 'synthetic.mp4', 't', 'd', [], intended_channel_id=PAPER,
                              project_id='synthetic-project', quota_ledger=synthetic_quota())
            media.assert_not_called()

    def test_channel_profiles_remain_distinct_and_pending_explicit(self):
        self.assertNotEqual(CHANNELS[PAPER]['profile'], CHANNELS[COLD]['profile'])
        self.assertEqual(CHANNELS[COLD]['readiness'], 'pending_connection')

    def test_authorized_private_upload_uses_mock_media_only(self):
        import upload
        yt = Mock()
        yt.channels.return_value.list.return_value.execute.return_value = {'items': [{'id': PAPER}]}
        yt.videos.return_value.insert.return_value.next_chunk.return_value = (None, {'id': 'synthetic-id'})
        quota = synthetic_quota()
        with patch.object(upload, 'MediaFileUpload'):
            video_id = upload.upload(yt, 'synthetic.mp4', 't', 'd', [], intended_channel_id=PAPER,
                                     project_id='synthetic-project', quota_ledger=quota)
        self.assertEqual(video_id, 'synthetic-id')
        self.assertEqual(yt.videos.return_value.insert.call_args.kwargs['body']['status']['privacyStatus'], 'private')
        self.assertEqual([call.args[0] for call in quota.reserve.call_args_list], ['channels.list', 'videos.insert'])

    def test_upload_missing_project_makes_no_identity_or_media_calls(self):
        import upload
        yt = Mock()
        with patch.dict(os.environ, {'SA_VIRAL_BOT_YOUTUBE_PROJECT_ID': ''}), \
             patch.object(upload, 'MediaFileUpload') as media:
            with self.assertRaisesRegex(RuntimeError, 'SHARED_PROJECT_QUOTA_UNCONFIGURED'):
                upload.upload(yt, 'synthetic.mp4', 't', 'd', [], intended_channel_id=PAPER)
        yt.channels.assert_not_called()
        yt.videos.assert_not_called()
        media.assert_not_called()

    def test_quota_project_mismatch_blocks_identity_and_media(self):
        import upload
        yt = Mock()
        with patch.object(upload, 'MediaFileUpload') as media:
            with self.assertRaisesRegex(RuntimeError, 'QUOTA_IDENTITY_MISMATCH'):
                upload.upload(yt, 'synthetic.mp4', 't', 'd', [], intended_channel_id=PAPER,
                              project_id='other-project', quota_ledger=synthetic_quota())
        yt.channels.assert_not_called()
        media.assert_not_called()

    def test_failed_identity_consumes_shared_project_reservation(self):
        import upload
        yt = Mock()
        yt.channels.return_value.list.return_value.execute.return_value = {'items': [{'id': COLD}]}
        with tempfile.TemporaryDirectory() as directory:
            quota = YouTubeQuotaLedger(Path(directory)/'q.db', 'synthetic-project', daily_units=1)
            with self.assertRaisesRegex(RuntimeError, 'IDENTITY_MISMATCH'):
                upload.upload(yt, 'synthetic.mp4', 't', 'd', [], intended_channel_id=PAPER,
                              project_id='synthetic-project', quota_ledger=quota)
            with self.assertRaisesRegex(RuntimeError, 'SHARED_PROJECT_QUOTA_EXHAUSTED'):
                upload.upload(yt, 'synthetic.mp4', 't', 'd', [], intended_channel_id=PAPER,
                              project_id='synthetic-project', quota_ledger=quota)
        self.assertEqual(yt.channels.call_count, 1)
        yt.videos.assert_not_called()

    def test_failed_insert_consumes_upload_bucket(self):
        import upload
        yt = Mock()
        yt.channels.return_value.list.return_value.execute.return_value = {'items': [{'id': PAPER}]}
        yt.videos.return_value.insert.side_effect = RuntimeError('synthetic-upload-failure')
        with tempfile.TemporaryDirectory() as directory:
            quota = YouTubeQuotaLedger(Path(directory)/'q.db', 'synthetic-project', daily_uploads=1)
            with patch.object(upload, 'MediaFileUpload'):
                with self.assertRaisesRegex(RuntimeError, 'synthetic-upload-failure'):
                    upload.upload(yt, 'synthetic.mp4', 't', 'd', [], intended_channel_id=PAPER,
                                  project_id='synthetic-project', quota_ledger=quota)
            with self.assertRaisesRegex(RuntimeError, 'SHARED_PROJECT_QUOTA_EXHAUSTED'):
                quota.reserve('videos.insert')

    def test_thumbnail_metadata_missing_fails_without_api_call(self):
        import upload
        yt = Mock()
        with patch.dict(os.environ, {'SA_VIRAL_BOT_YOUTUBE_PROJECT_ID': ''}), \
             patch.object(upload, 'MediaFileUpload') as media:
            with self.assertRaisesRegex(RuntimeError, 'SHARED_PROJECT_QUOTA_UNCONFIGURED'):
                upload.set_thumbnail(yt, 'synthetic-id', 'synthetic.jpg')
        yt.thumbnails.assert_not_called()
        media.assert_not_called()

    def test_thumbnail_reserves_same_project_quota(self):
        import upload
        yt = Mock()
        quota = synthetic_quota()
        yt.thumbnails.return_value.set.return_value.execute.return_value={'items':[{}]}
        with tempfile.TemporaryDirectory() as directory, patch.object(upload, 'MediaFileUpload'):
            image=Path(directory)/'synthetic.jpg';image.write_bytes(b'fixture image bytes')
            upload.set_thumbnail(yt, 'synthetic-id', image,
                                 project_id='synthetic-project', quota_ledger=quota,
                                 intended_channel_id=PAPER)
        quota.reserve.assert_called_once_with('thumbnails.set', channel_id=PAPER)


class QuotaAndFailureTests(unittest.TestCase):
    def test_shared_project_search_cap_persists_across_channels_and_clients(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'quota.sqlite3'
            first = YouTubeQuotaLedger(path, 'synthetic-project')
            second = YouTubeQuotaLedger(path, 'synthetic-project')
            for i in range(30):
                (first if i % 2 else second).reserve('search.list', channel_id=PAPER if i % 2 else COLD, now=NOW)
            with self.assertRaisesRegex(RuntimeError, 'SHARED_PROJECT_QUOTA_EXHAUSTED'):
                second.reserve('search.list', channel_id=COLD, now=NOW)
            self.assertEqual(first.reserve('playlistItems.list', now=NOW)['units'], 1)

    def test_quota_uses_pacific_day_and_separate_buckets(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = YouTubeQuotaLedger(Path(directory) / 'q.db', 'synthetic', daily_units=1,
                                        daily_searches=1, daily_uploads=1)
            first = dt.datetime(2026, 10, 29, 6, 59, tzinfo=dt.timezone.utc)
            second = first + dt.timedelta(minutes=1)
            self.assertEqual(ledger.reserve('search.list', now=first)['day'], '2026-10-28')
            self.assertEqual(ledger.reserve('search.list', now=second)['day'], '2026-10-29')
            ledger.reserve('videos.insert', now=first)
            ledger.reserve('channels.list', now=first)
            with self.assertRaisesRegex(RuntimeError, 'QUOTA_EXHAUSTED'):
                ledger.reserve('videos.list', now=first)

    def test_zero_budget_means_zero_requests(self):
        budget = GeminiRequestBudget(max_requests=0)
        self.assertEqual(budget.remaining_operations, 0)
        with self.assertRaises(GeminiRequestBudgetExceeded):
            budget.consume()
        self.assertEqual(budget.operations, 0)

    def test_zero_budget_never_enters_sync_or_async_queue_or_transport(self):
        import asyncio
        import httpx
        scheduler=Mock()
        inner=Mock()
        request=httpx.Request('POST','https://generativelanguage.googleapis.com/v1beta/models/synthetic:generateContent')
        with request_budget_scope(GeminiRequestBudget(max_requests=0)):
            with self.assertRaises(GeminiRequestBudgetExceeded):
                ScheduledHTTPTransport(scheduler,'synthetic',inner=inner).handle_request(request)
            with self.assertRaises(GeminiRequestBudgetExceeded):
                asyncio.run(ScheduledAsyncHTTPTransport(scheduler,'synthetic',inner=inner).handle_async_request(request))
        scheduler.acquire.assert_not_called()
        inner.handle_request.assert_not_called()
        inner.handle_async_request.assert_not_called()

    def test_every_5xx_transient_and_not_daily_quota(self):
        for status in range(500, 600):
            failure = classify_http_response(status)
            self.assertTrue(failure.retryable)
            self.assertEqual(failure.category, 'TRANSIENT_PROVIDER_FAILURE')

    def test_network_marker_and_built_in_connection_error(self):
        for error in (RuntimeError('NETWORK_FAILURE'), ConnectionError('synthetic')):
            self.assertEqual(classify_exception(error).category, 'NETWORK_FAILURE')
        self.assertEqual(classify_exception(TimeoutError('synthetic')).category, 'NETWORK_TIMEOUT')


class ResourcePolicyTests(unittest.TestCase):
    def test_complete_idle_evidence_passes_policy_only(self):
        snapshot = safe_snapshot()
        self.assertEqual(resource_guard.evaluate(snapshot, snapshot['targets'], now=NOW), [])

    def test_unsafe_or_unknown_states_defer(self):
        changes = [{'idle_seconds': 1}, {'foreground_pid': 123}, {'save_dialog': True},
                   {'idle_seconds': float('nan')},
                   {'unsaved_windows': None}, {'window_state_known': False},
                   {'enumeration_complete': False}, {'observed_at': (NOW-dt.timedelta(seconds=3)).isoformat()}]
        for change in changes:
            snapshot = safe_snapshot()
            allowlist = [dict(snapshot['targets'][0])]
            snapshot.update(change)
            self.assertTrue(resource_guard.evaluate(snapshot, allowlist, now=NOW))

    def test_unconfigured_and_malformed_allowlist_fail_closed(self):
        for allowlist in ([], [None], ['substring-name']):
            self.assertTrue(resource_guard.evaluate(safe_snapshot(), allowlist, now=NOW))

    def test_third_mumu_instance_refused(self):
        snapshot = safe_snapshot()
        snapshot['targets'][0].update(app='MuMu', instance='Instance 3')
        self.assertIn('MUMU_INSTANCE_NOT_ALLOWLISTED', resource_guard.evaluate(snapshot, snapshot['targets'], now=NOW))

    def test_owner_session_and_exact_path_cannot_be_guessed(self):
        for key, value in [('owner', 'other'), ('session_id', 2), ('path', r'C:\other\EmulatorAutomation.exe')]:
            snapshot = safe_snapshot()
            allowlist = [dict(snapshot['targets'][0])]
            snapshot['targets'][0][key] = value
            self.assertTrue(resource_guard.evaluate(snapshot, allowlist, now=NOW))

    def test_durable_ledger_and_pid_reuse_refusal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            snapshot = safe_snapshot()
            ledger = resource_guard.ShutdownLedger(path)
            self.assertTrue(ledger.begin(snapshot, snapshot['targets'], now=NOW))
            changed = dict(snapshot['targets'][0], created_at='2026-10-28T09:00:00Z')
            self.assertFalse(ledger.request_close(123, changed))
            self.assertTrue(ledger.request_close(123, snapshot['targets'][0]))
            reopened = resource_guard.ShutdownLedger(path)
            self.assertEqual(reopened.data['processes'][0]['state'], 'stop_requested')
            self.assertEqual(reopened.confirm(dict(snapshot, targets=[]), now=NOW), ['ESB'])
            saved = json.loads(path.read_text())
            self.assertTrue(saved['shutdown_performed'])
            self.assertFalse(saved['automatic_restart'])

    def test_remaining_child_or_replacement_prevents_restart_notice(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = safe_snapshot()
            ledger = resource_guard.ShutdownLedger(Path(directory) / 'state.json')
            ledger.begin(snapshot, snapshot['targets'], now=NOW)
            ledger.request_close(123, snapshot['targets'][0])
            self.assertEqual(ledger.confirm(snapshot, now=NOW), [])
            self.assertFalse(ledger.data['shutdown_performed'])

    def test_supervisor_missing_os_evidence_never_invokes_controller(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(weekly_supervisor.subprocess, 'run') as run:
                ok, status = weekly_supervisor.run_shutdown(root/'controller.ps1', root, root/'log')
            self.assertFalse(ok)
            self.assertEqual(status, 'SHUTDOWN_DEFERRED_RESOURCE_SAFETY')
            run.assert_not_called()
            self.assertFalse(json.loads((root/'shutdown_controller_result.json').read_text())['shutdown_attempted'])

    def test_window_converts_aware_utc_to_south_african_time(self):
        start, end, state = production_window(dt.datetime(2026,10,28,10,tzinfo=dt.timezone.utc))
        self.assertEqual(start, dt.datetime(2026,10,28,12))
        self.assertEqual(end, dt.datetime(2026,10,29,6))
        self.assertEqual(state, 'ACTIVE')


if __name__ == '__main__':
    unittest.main()
