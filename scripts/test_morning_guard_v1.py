"""Offline checks for the two MORNING entry points. No live I/O."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError

import morning_guard_v1 as guard
from predeadline_dispatch_v1 import ApiError

DAY = '2026-12-28'
NORMAL, RESCUE = guard.NORMAL, guard.RESCUE
IDS = {NORMAL: 356761626, RESCUE: 2}
VALIDITY = dict(schema='G11_DAY_VALIDITY_V1', date=DAY, display_only=True,
                canonical_records_mutated=False, status='UNVERIFIED',
                normal_operation_eligible=None, evidence=[])


def at(clock):
    return datetime.fromisoformat(DAY + 'T' + clock + '+09:00')


def publication():
    return dict(operational_date_jst=DAY, status='PASS', stage='MORNING',
                generated_at_jst=at('06:28').isoformat(),
                daily_runtime=dict(immutable=True, operational_date_jst=DAY, phase='MORNING',
                                   schema='G11_DAILY_RUNTIME_AUTHORITY_V1',
                                   authority_sha256='a' * 64, runtime_source_sha='b' * 40),
                source=dict(github_sha='b' * 40, run_id=321),
                canonical_authorities=dict(growth_p3=dict(status='LOCKED', app_readback_status='PASS')),
                counts=dict(races=1, formal=1),
                races=[dict(key='20261228-01-01', formal_status='FORMAL',
                            p3_snapshot_sha256='c' * 64, p3_production_bets=['fixture'])])


def row(workflow, **override):
    title = 'LIVE-morning-' + ('rescue-' if workflow == RESCUE else '') + DAY
    value = dict(id=100, head_branch='main', workflow_id=IDS[workflow], status='completed',
                 conclusion='failure', display_title=title, event='workflow_dispatch',
                 created_at='2026-12-27T21:22:00Z', updated_at='2026-12-27T21:23:00Z')
    return dict(value, **override)


class GuardTests(unittest.TestCase):
    def patched(self, context):
        value = context.start()
        self.addCleanup(context.stop)
        return value

    def setUp(self):
        env = dict(GITHUB_REPOSITORY=guard.REPOSITORY, GITHUB_REF='refs/heads/main',
                   GITHUB_RUN_ATTEMPT='1', G11_MORNING_ENABLED='true', G11_APP_ORIGIN=guard.ORIGIN)
        self.patched(patch.dict(os.environ, env, clear=True))
        self.patched(patch.object(guard, 'print', create=True))
        self.patched(patch('socket.create_connection', side_effect=AssertionError('network')))
        self.patched(patch.object(guard.Client, 'request', side_effect=self.api))
        self.site = self.patched(patch.object(guard, 'read_site', side_effect=self.read))
        self.history = {NORMAL: [], RESCUE: []}
        self.posts = []
        self.listings = []
        self.validity = VALIDITY
        self.disabled = {}

    def read(self, origin, name, day):
        self.assertEqual((origin, day), (guard.ORIGIN, DAY))
        return {'feed': None, 'day-validity': self.validity}[name]

    def api(self, method, path, body=None):
        if method == 'POST':
            self.posts.append((path, body))
            return
        self.assertEqual(method, 'GET')
        workflow = path.split('/')[3]
        base = '/actions/workflows/' + workflow
        if path == base:
            state = self.disabled.get(workflow, 'active')
            return dict(id=IDS[workflow], path='.github/workflows/' + workflow, state=state)
        self.assertEqual(path, base + '/runs?branch=main&per_page=100')
        self.listings.append(workflow)
        records = self.history[workflow]
        return dict(workflow_runs=records, total_count=len(records))

    def request(self, lane='rescue', when='06:30', **kwargs):
        return guard.request_morning(at(when), 'fixture', guard.ORIGIN, lane,
                                     clock=kwargs.get('clock', lambda: at(when)))

    def test_zero_runs_dispatches_only_selected_lane_after_two_checks(self):
        for lane, workflow, when in [('normal', NORMAL, '02:15'), ('rescue', RESCUE, '02:17')]:
            with self.subTest(lane=lane):
                self.posts.clear()
                self.site.reset_mock()
                self.listings.clear()
                self.assertEqual(self.request(lane, when), 'DISPATCH_MORNING')
                self.assertEqual(self.site.call_count, 4)
                self.assertEqual(self.listings, [NORMAL, RESCUE] * 2)
                self.assertEqual(self.posts, [('/actions/workflows/' + workflow + '/dispatches',
                    {'ref': 'main', 'inputs': {'phase': 'morning', 'operational_date': DAY}})])

    def test_active_on_either_side_blocks_both(self):
        for lane in ('normal', 'rescue'):
            for workflow in IDS:
                for state in guard.ACTIVE:
                    with self.subTest(lane=lane, workflow=workflow, state=state):
                        self.history[workflow] = [row(workflow, status=state, conclusion=None)]
                        self.assertEqual(self.request(lane), 'ACTIVE_RUNTIME_OR_PAUSED')
                self.history[workflow] = []
        self.assertFalse(self.posts)

    def test_disabled_dispatch_target_remains_stopped(self):
        for lane, target in [('normal', NORMAL), ('rescue', RESCUE)]:
            self.disabled = {target: 'disabled_manually'}
            self.assertEqual(self.request(lane), 'ACTIVE_RUNTIME_OR_PAUSED')
        self.assertFalse(self.posts)

    def test_manual_normal_stop_inherits_but_inactivity_does_not(self):
        self.disabled = {NORMAL: 'disabled_manually'}
        self.assertEqual(self.request('rescue'), 'ACTIVE_RUNTIME_OR_PAUSED')
        self.assertFalse(self.posts)
        self.disabled = {NORMAL: 'disabled_inactivity'}
        self.assertEqual(self.request('rescue'), 'DISPATCH_MORNING')
        self.disabled = {RESCUE: 'disabled_manually'}
        self.assertEqual(self.request('normal'), 'DISPATCH_MORNING')
        self.assertEqual([post[0].split('/')[3] for post in self.posts], [RESCUE, NORMAL])

    def test_failed_normal_does_not_consume_rescue_budget(self):
        self.history[NORMAL] = [row(NORMAL)]
        self.assertEqual(self.request('normal'), 'MORNING_RETRY_LIMIT')
        self.assertFalse(self.posts)
        self.assertEqual(self.request(), 'DISPATCH_MORNING')
        self.assertEqual(len(self.posts), 1)
        self.assertIn(RESCUE, self.posts[0][0])

    def test_early_dispatch_counts_toward_limits_after_six(self):
        for lane, workflow, count, minute in [('normal', NORMAL, 1, 15), ('rescue', RESCUE, 3, 17)]:
            self.history[workflow] = [
                row(workflow, id=n+1, created_at=f'2026-12-27T17:{minute+10*n}:00Z',
                    updated_at=f'2026-12-27T17:{minute+10*n+1}:00Z') for n in range(count)]
            self.assertEqual(self.request(lane, '06:30'), 'MORNING_RETRY_LIMIT')
        self.assertFalse(self.posts)

    def test_dry_runs_and_prior_day_do_not_count_as_morning(self):
        for workflow in IDS:
            self.history[workflow] = [row(workflow, id=n, display_title='LIVE-dry-run-' + DAY,
                                          conclusion='success') for n in range(4)]
        self.history[RESCUE].append(row(RESCUE, created_at='2026-12-26T21:22:00Z',
                                       display_title='LIVE-morning-rescue-2026-12-27'))
        for lane in ('normal', 'rescue'):
            self.assertEqual(self.request(lane), 'DISPATCH_MORNING')

    def test_rescue_retry_limit_success_and_cooldown(self):
        self.history[RESCUE] = [row(RESCUE, id=n) for n in range(3)]
        self.assertEqual(self.request(), 'MORNING_RETRY_LIMIT')
        self.history[RESCUE] = [row(RESCUE, conclusion='success')]
        with self.assertRaisesRegex(RuntimeError, 'MORNING_SUCCESS_WITHOUT_READBACK'):
            self.request()
        self.history[RESCUE] = [row(RESCUE)]
        self.assertEqual(self.request(when='06:27:59'), 'MORNING_REQUEST_HELD')
        self.assertFalse(self.posts)
        self.assertEqual(self.request(when='06:28:00'), 'DISPATCH_MORNING')

    def test_publication_or_exclusion_between_checks(self):
        for lane in ('normal', 'rescue'):
            self.site.side_effect = [None, VALIDITY, publication()]
            self.assertEqual(self.request(lane), 'MORNING_ALREADY_PUBLISHED')
            self.site.side_effect = [None, VALIDITY, None, dict(VALIDITY, normal_operation_eligible=False)]
            self.assertEqual(self.request(lane), 'EXCLUDED_DAY')
        self.assertFalse(self.posts)

    def test_queued_between_checks(self):
        def observe(origin, name, day):
            if self.listings:
                self.history[NORMAL] = [row(NORMAL, status='queued', conclusion=None)]
            return self.read(origin, name, day)
        self.site.side_effect = observe
        self.assertEqual(self.request(), 'ACTIVE_RUNTIME_OR_PAUSED')
        self.assertFalse(self.posts)

    def test_history_incomplete_wrong_identity_or_unknown_status_fails_closed(self):
        for values in ([row(RESCUE, head_branch='test')], [row(RESCUE, workflow_id=0)],
                       [row(RESCUE, status='unknown')], [row(RESCUE, id=i) for i in range(100)]):
            self.history[RESCUE] = values
            with self.assertRaisesRegex(RuntimeError, 'MORNING_RUN'):
                self.request()
        self.assertFalse(self.posts)

    def test_second_listing_missing_rows_is_not_idle(self):
        def incomplete(method, path, body=None):
            data = self.api(method, path, body)
            if '/runs?' in path and len(self.listings) == 4:
                data['total_count'] = 1
            return data
        with patch.object(guard.Client, 'request', side_effect=incomplete):
            with self.assertRaisesRegex(RuntimeError, 'MORNING_RUNS_INCOMPLETE'):
                self.request()
        self.assertFalse(self.posts)

    def test_rate_limit_or_unacknowledged_post_never_replayed(self):
        for method, code in [('GET', 403), ('GET', 429), ('POST', 0), ('POST', 503)]:
            def fail(action, path, body=None):
                if action == method:
                    raise ApiError(code)
                return self.api(action, path, body)
            with patch.object(guard.Client, 'request', side_effect=fail) as api:
                with self.assertRaisesRegex(ApiError, 'GITHUB_HTTP_' + str(code)):
                    self.request()
                self.assertEqual(sum(c.args[0] == method for c in api.call_args_list), 1)

    def test_auth_stop_and_ref(self):
        for field, value in [('G11_MORNING_ENABLED', 'false'), ('GITHUB_REPOSITORY', 'other'),
                             ('GITHUB_REF', 'refs/heads/other')]:
            with patch.dict(os.environ, {field: value}), self.assertRaisesRegex(RuntimeError, 'MORNING_DISABLED'):
                self.request()
        with self.assertRaisesRegex(RuntimeError, 'TOKEN_MISSING'):
            guard.request_morning(at('02:17'), '', guard.ORIGIN, 'rescue')
        self.site.assert_not_called()
        self.assertFalse(self.posts)

    def test_exclusion_and_validity_conflict(self):
        with patch.dict(os.environ, {'G11_EXCLUDED_DATES': '2026-12-27,' + DAY}):
            self.assertEqual(self.request('normal'), 'EXCLUDED_DAY')
            self.assertEqual(self.request(), 'EXCLUDED_DAY')
        self.validity = dict(VALIDITY, status='NO_CANONICAL_MORNING')
        self.assertEqual(self.request(), 'EXCLUDED_DAY')
        for changed in [dict(date='2026-12-27'), dict(display_only=False), dict(evidence=['unknown']),
                        dict(canonical_records_mutated=True), dict(normal_operation_eligible=True)]:
            self.validity = dict(VALIDITY, **changed)
            with self.assertRaisesRegex(RuntimeError, 'MORNING_DAY_'):
                self.request()
        self.assertFalse(self.posts)

    def test_clock_start_expiry_and_rollover(self):
        for lane, when in [('normal', '02:14:59'), ('rescue', '02:16:59'), ('rescue', '07:35'),
                           ('normal', '07:35'), ('normal', '08:00'), ('rescue', '08:00')]:
            self.assertEqual(self.request(lane, when), 'OUTSIDE_MORNING_WINDOW')
        self.site.assert_not_called()
        for lane in ('normal', 'rescue'):
            for late in (at('07:35'), at('02:17') + timedelta(days=1)):
                ticks = iter([at('07:34:59'), late])
                self.assertEqual(self.request(lane, '07:34:59', clock=lambda: next(ticks)),
                                 'OUTSIDE_MORNING_WINDOW')
        self.assertTrue(guard.window(at('07:59:59'), DAY, 'rescue', begin=False))
        self.assertFalse(guard.window(at('08:00'), DAY, 'rescue', begin=False))
        with self.assertRaisesRegex(RuntimeError, 'MORNING_CLOCK'):
            guard.window(at('02:17').astimezone(timezone.utc), DAY, 'rescue')
        self.assertFalse(self.posts)

    def test_worker_rechecks_after_status(self):
        with patch.object(guard, 'now_jst', side_effect=[at('07:34:59'), at('07:35')]):
            with self.assertRaisesRegex(RuntimeError, 'MORNING_WORKER_WINDOW'):
                guard.worker(DAY, 'rescue')
        with patch.object(guard, 'now_jst', return_value=at('07:50')):
            self.assertEqual(guard.worker(DAY, 'rescue', begin=False), 'ABSENT')
            self.validity = dict(VALIDITY, normal_operation_eligible=False)
            with self.assertRaisesRegex(RuntimeError, 'MORNING_EXCLUDED'):
                guard.worker(DAY, 'rescue', begin=False)

    def test_marker_identity_day_and_attempt(self):
        for lane, tag in [('normal', 'start'), ('rescue', 'wake')]:
            subject = '[g11-morning-' + tag + '] ' + DAY
            with patch.object(guard, 'Path') as path:
                marker = path.return_value
                marker.is_symlink.return_value = False
                marker.read_bytes.return_value = (DAY + '\n').encode()
                guard.marker(lane, subject, at('02:17'))
                path.assert_called_with('ops/morning-' + tag + '.txt')
                for attempt, message, when, linked, body in [
                        ('2', subject, '02:17', False, DAY), ('1', 'other', '02:17', False, DAY),
                        ('1', subject, '02:14', False, DAY), ('1', subject, '02:17', True, DAY),
                        ('1', subject, '02:17', False, '2026-12-27')]:
                    marker.is_symlink.return_value = linked
                    marker.read_bytes.return_value = (body + '\n').encode()
                    with patch.dict(os.environ, GITHUB_RUN_ATTEMPT=attempt), self.assertRaisesRegex(
                            RuntimeError, 'MORNING_MARKER_NOT_CURRENT'):
                        guard.marker(lane, message, at(when))

    def test_unverified_or_empty_publication_blocks_dispatch(self):
        self.assertEqual(guard.verified(publication(), DAY, '321'), 321)
        with self.assertRaisesRegex(RuntimeError, 'MORNING_FEED_IDENTITY'):
            guard.verified(publication(), DAY, '322')
        for changed in [dict(operational_date_jst='2026-12-27'), dict(SNAPSHOT_CLASS='dry-run'),
                        dict(races=[]), dict(races=[dict(publication()['races'][0], p3_production_bets=[])]),
                        dict(counts=dict(formal=0, races=1)), dict(status='WAITING_FOR_FIRST_VERIFIED_FEED')]:
            self.site.side_effect = [dict(publication(), **changed)]
            with self.assertRaisesRegex(RuntimeError, 'MORNING_'):
                self.request()
        self.assertFalse(self.posts)


class SiteTests(unittest.TestCase):
    @patch.object(guard, 'build_opener')
    def test_only_exact_waiting_404_allows_missing_feed(self, opener):
        waiting = {'status': 'WAITING_FOR_FIRST_VERIFIED_FEED'}
        for name, status, value, suffix, absent in [
                ('feed', 404, waiting, '', True), ('feed', 403, waiting, '', False),
                ('feed', 404, {}, '', False), ('feed', 404, waiting, '/other', False),
                ('day-validity', 404, waiting, '', False), ('feed', 429, waiting, '', False)]:
            url = guard.ORIGIN + '/api/g11-' + name + '?date=' + DAY + suffix
            opener.return_value.open.side_effect = HTTPError(
                url, status, '', {}, BytesIO(json.dumps(value).encode()))
            if absent:
                self.assertIsNone(guard.read_site(guard.ORIGIN, name, DAY))
            else:
                with self.assertRaisesRegex(RuntimeError, 'MORNING_SITE_HTTP_'):
                    guard.read_site(guard.ORIGIN, name, DAY)

    @patch.object(guard, 'build_opener')
    def test_origin_and_digest(self, opener):
        with self.assertRaisesRegex(RuntimeError, 'MORNING_DESTINATION'):
            guard.read_site('https://example.invalid', 'feed', DAY)
        opener.assert_not_called()
        raw = json.dumps(publication()).encode()
        response = MagicMock(status=200, headers={})
        response.geturl.return_value = guard.ORIGIN + '/api/g11-feed?date=' + DAY
        response.read.return_value = raw
        opener.return_value.open.return_value.__enter__.return_value = response
        with self.assertRaisesRegex(RuntimeError, 'MORNING_GET_DIGEST'):
            guard.read_site(guard.ORIGIN, 'feed', DAY)
        response.headers['x-g11-feed-sha256'] = sha256(raw).hexdigest()
        self.assertEqual(guard.read_site(guard.ORIGIN, 'feed', DAY), publication())



class WorkerGateTests(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.out = self.state / 'feed.json'
        self.argv = ['--operational-date', DAY, '--state-root', str(self.state),
                     '--feed-output', str(self.out), '--public-run-id', '123']
        self.authority = MagicMock()
        self.authority.load.return_value = publication()['daily_runtime']
        self.authority.bindings.return_value = []
        self.authority.lock_inventory.return_value = {}
        self.env = {'GITHUB_REPOSITORY':guard.REPOSITORY,'GITHUB_REF':'refs/heads/main',
                    'G11_APP_ORIGIN':guard.ORIGIN,'G11_PRIVATE_SOURCE_SHA':'b'*40}
        self.result = 'ABSENT'

    def run_guard(self, lane):
        with patch.dict(os.environ, {**self.env,'G11_RESCUE_WORKER':lane}, clear=True), \
                patch('daily_runtime_bootstrap_v1.retained_module',return_value=self.authority), \
                patch.object(guard,'now_jst',return_value=at('06:28')), \
                patch.object(guard,'status',return_value=self.result), \
                patch.object(guard,'read_site',return_value=publication()):
            return guard.resume_or_admit(self.argv)

    def seal(self):
        self.authority.bindings.return_value = [1]
        (self.state/'relay-state.json').write_text(json.dumps({'OPERATIONAL_DATE_JST':DAY,'MORNING_COMPLETE':True}))

    def test_either_lane_can_start_without_a_predecessor(self):
        for lane in ('false','true'):
            self.assertFalse(self.run_guard(lane))

    def test_late_normal_cannot_predict_after_rescue(self):
        self.seal()
        self.result='MORNING_ALREADY_PUBLISHED'
        self.assertTrue(self.run_guard('false'))
        self.assertEqual(self.authority.verify_locks.call_count,2)
        self.assertFalse(self.out.exists())

    def test_partial_lock_cannot_be_recomputed(self):
        self.authority.lock_inventory.return_value={'fixture':'locked'}
        with self.assertRaisesRegex(RuntimeError,'PARTIAL'):
            self.run_guard('true')

    def test_restore_only(self):
        self.seal()
        with patch('saved_morning_transport_v1.project') as restore:
            self.assertTrue(self.run_guard('true'))
            restore.assert_called_once()
            self.assertEqual(restore.call_args.args[-1],123)

    def test_shared_worker_lock_and_distinct_entry(self):
        from pathlib import Path
        wf=Path(__file__).resolve().parents[1]/'.github/workflows'
        normal=(wf/guard.NORMAL).read_text()
        rescue=(wf/guard.RESCUE).read_text()
        self.assertNotIn(guard.NORMAL,rescue)
        for text in (normal,rescue):
            self.assertIn('g11-free-official-data-runner',text)
            self.assertIn('cancel-in-progress: false',text)
            self.assertIn('vars.G11_RELAY_ENABLED',text)
            for item in ('g11-daily-runtime-approved','rescue_night_result_parser_v1.py --relay',
                         'daily_runtime_bootstrap_v1.py freeze','from daily_runtime_delivery_v1 import deliver',
                         'Verify encrypted WILD CURRENT app projection','g11-publication-checkpoint'):
                self.assertIn(item,text)


if __name__ == '__main__':
    unittest.main()
