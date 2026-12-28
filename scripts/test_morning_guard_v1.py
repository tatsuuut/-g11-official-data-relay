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



class PublishedMorningReuse(unittest.TestCase):
    def write(self, dest, value, checksum=None):
        from encrypt_runtime_state_v1 import canonical
        if checksum:
            value.pop(checksum, None)
            value[checksum] = sha256(canonical(value)).hexdigest()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(canonical(value) + b'\n')

    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import morning_state_reuse_v1 as reuse
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(GITHUB_EVENT_NAME='schedule', GITHUB_RUN_ATTEMPT='1',
                        GITHUB_REF='refs/heads/main', BASE_KEY=f'g11-state-v4-published-{DAY}-999')
        self.state, self.out = self.root/'.relay-state', self.root/'.relay-output'
        self.daily = self.state/'daily-runtime'/DAY
        self.meta = self.state/'relay-state.json'
        self.bet = self.state/reuse.BET
        self.result = dict(STATUS='MORNING_ALREADY_PUBLISHED', OPERATIONAL_DATE_JST=DAY,
                           PHASE='MORNING', STATE_CHANGED=False, FEED_EMITTED=False,
                           PREDICTION_RECALCULATION=0)
        self.write(self.out/'result.json', self.result)
        self.write(self.meta, dict(OPERATIONAL_DATE_JST=DAY, MORNING_COMPLETE=True))
        authority = dict(schema='G11_DAILY_RUNTIME_AUTHORITY_V1', runtime_source_sha='a'*40,
                         operational_date_jst=DAY, immutable=True)
        self.write(self.daily/'authority.json', authority, 'authority_sha256')
        from encrypt_runtime_state_v1 import canonical
        b = dict(schema='G11_DAILY_PHASE_AUTHORITY_BINDING_V1', phase='MORNING',
                 operational_date_jst=DAY, runtime_source_sha='a'*40, executed=True,
                 authority_sha256=authority['authority_sha256'], lock_files={'lock':'verified'})
        self.binding = self.daily/'bindings/MORNING'/(sha256(canonical(b)).hexdigest()+'.json')
        self.write(self.binding, b, 'binding_sha256')
        self.receipt = self.daily/'delivery/MORNING'/('d'*64 + '.json')
        self.ack = dict(schema='G11_DAILY_SITE_DELIVERY_RECEIPT_V1', phase='MORNING',
                        operational_date_jst=DAY, runtime_source_sha='a'*40,
                        authority_sha256=authority['authority_sha256'], site_payload_sha256='d'*64,
                        site_get_sha256='e'*64, http_success=True, site_get_readback='PASS')
        self.write(self.receipt, self.ack, 'receipt_sha256')
        self.status = dict(PREDICTION_STAGE='MORNING', BET_ELIGIBLE_RACES=6020,
                           UPDATED_AT_UTC='2026-12-27T17:16:00+00:00')
        self.write(self.bet, self.status, 'CONTENT_SHA256')
        self.prior = self.out/'prior-bet.json'
        self.prior.write_bytes(self.bet.read_bytes())
        self.base()

    def base(self):
        from encrypt_runtime_state_v1 import save_base_inventory
        save_base_inventory(self.state, self.out/'base-inventory.json')

    def decision(self, clock='02:30', **env):
        from morning_state_reuse_v1 import decide
        return decide(self.root, DAY, {**self.env, **env}, at(clock))

    def tick(self, **fields):
        updated = dict(self.status, UPDATED_AT_UTC='2026-12-27T17:30:00+00:00')
        self.write(self.bet, {**updated, **fields}, 'CONTENT_SHA256')

    def test_only_after_successful_scheduled_guard(self):
        self.assertTrue(self.decision())
        self.assertTrue(self.decision('02:15'))
        self.assertTrue(self.decision('07:59'))
        for t in ('02:14', '08:00', '15:00'):
            self.assertFalse(self.decision(t))
        for opts in [dict(GITHUB_EVENT_NAME='push'), dict(GITHUB_EVENT_NAME='workflow_dispatch'),
                     dict(GITHUB_RUN_ATTEMPT='2'), dict(GITHUB_REF='refs/heads/dev')]:
            self.assertFalse(self.decision(**opts))

    def test_wrong_archive_never_reused(self):
        for key in ('', f'g11-state-v3-{DAY}-1', self.env['BASE_KEY']+'-1-checkpoint',
                    'g11-state-v4-published-2026-12-27-999', 'g11-delta-999'):
            self.assertFalse(self.decision(BASE_KEY=key))

    def test_verified_time_only_and_read_only(self):
        from encrypt_runtime_state_v1 import snapshot_state
        self.tick()
        before = snapshot_state(self.root)
        self.assertTrue(self.decision())
        self.assertEqual(before, snapshot_state(self.root))
        self.tick(BET_ELIGIBLE_RACES=6021)
        self.assertFalse(self.decision())
        self.tick(UPDATED_AT_UTC='2026-12-27T17:15:00+00:00')
        self.assertFalse(self.decision())

    def test_prior_and_new_bytes_verified(self):
        self.tick()
        self.prior.write_bytes(self.prior.read_bytes()+b' ')
        self.assertFalse(self.decision())
        self.prior.unlink()
        self.assertFalse(self.decision())
        self.write(self.prior, self.status)
        self.write(self.bet, dict(self.status, UPDATED_AT_UTC='2026-12-27T17:30:00+00:00'))
        self.assertFalse(self.decision())

    def test_status_never_enough(self):
        for update in (dict(STATUS='MORNING_SAVED_TRANSPORT_ONLY'), dict(STATE_CHANGED=True),
                       dict(FEED_EMITTED=True), dict(PREDICTION_RECALCULATION=1),
                       dict(PHASE='NIGHT'), dict(STATE_CHANGED=0), dict(OPERATIONAL_DATE_JST='2026-12-27')):
            self.write(self.out/'result.json', {**self.result, **update})
            self.assertFalse(self.decision())
        (self.out/'result.json').unlink()
        self.assertFalse(self.decision())

    def test_regular_files_directory_modes_and_links(self):
        self.tick()
        model = self.state/'model'
        model.write_bytes(b'one')
        self.assertFalse(self.decision())
        self.base()
        model.write_bytes(b'two')
        self.assertFalse(self.decision())
        model.write_bytes(b'one')
        model.chmod(model.stat().st_mode ^ 0o100)
        self.assertFalse(self.decision())
        model.unlink()
        self.assertFalse(self.decision())
        self.base()
        (self.state/'extra').mkdir()
        self.assertFalse(self.decision())
        (self.state/'extra').rmdir()
        model.symlink_to(self.meta)
        self.assertFalse(self.decision())

    def test_no_rescue_or_pending_delivery(self):
        self.write(self.out/'feed.json', {})
        self.assertFalse(self.decision())
        (self.out/'feed.json').unlink()
        self.write(self.state/'rescue/boundary.json', {})
        self.base()
        self.assertFalse(self.decision())

    def test_receipt_and_authority_independent_of_file_equality(self):
        for change in (dict(http_success=False), dict(site_get_readback='WAIT'),
                       dict(operational_date_jst='2026-12-27'), dict(runtime_source_sha='e'*40),
                       dict(authority_sha256='0'*64), dict(site_payload_sha256='f'*64)):
            self.write(self.receipt, {**self.ack, **change}, 'receipt_sha256')
            self.base()
            self.assertFalse(self.decision())
        self.write(self.receipt, dict(self.ack, receipt_sha256='f'*64))
        self.base()
        self.assertFalse(self.decision())
        self.receipt.unlink()
        self.base()
        self.assertFalse(self.decision())

    def test_incomplete_or_unsealed_even_in_original_archive(self):
        self.write(self.meta, dict(OPERATIONAL_DATE_JST=DAY, MORNING_COMPLETE=False))
        self.base()
        self.assertFalse(self.decision())
        self.write(self.meta, dict(OPERATIONAL_DATE_JST=DAY, MORNING_COMPLETE=True))
        self.binding.unlink()
        self.base()
        self.assertFalse(self.decision())

    def test_index_required(self):
        path = self.out/'base-inventory.json'
        path.write_bytes(b'{"schema":1,"schema":2}')
        self.assertFalse(self.decision())
        path.unlink()
        self.assertFalse(self.decision())

    def test_original_bootstrap_limits_and_safety_flags(self):
        from morning_state_reuse_v1 import validate_status
        flags = dict(FULLY_OOS_UPSTREAM=True, PREDICTION_TIME_ODDS=True,
                     FIRST_CURRENT_READY=False, APP_PRODUCTION_SOURCE_CHANGED=False, P3_MUTATED=False)
        ok = dict(flags, BET_ELIGIBLE_RACES=4020, TARGET_RACES=10000,
                  REMAINING_RACES=5980, PRODUCTION_MONETARY_ACTION='PROHIBITED')
        validate_status(ok)
        invalid = dict(BET_ELIGIBLE_RACES=4019, TARGET_RACES=9999, REMAINING_RACES=1,
                       PRODUCTION_MONETARY_ACTION='', **{k: not v for k,v in flags.items()})
        for key, value in invalid.items():
            with self.subTest(key=key), self.assertRaises(SystemExit):
                validate_status({**ok, key:value})

    def test_private_staging_is_optional_and_never_overwrites(self):
        from morning_state_reuse_v1 import remember_prior
        self.prior.unlink()
        with patch.dict(os.environ, GITHUB_EVENT_NAME='push'):
            remember_prior(self.bet, self.prior)
            self.assertFalse(self.prior.exists())
        with patch.dict(os.environ, GITHUB_EVENT_NAME='schedule'):
            remember_prior(self.bet, self.prior)
            data = self.bet.read_bytes()
            self.tick()
            remember_prior(self.bet, self.prior)
            self.assertEqual(data, self.prior.read_bytes())
            self.assertTrue(self.decision())

    def test_workflow_gates_saves_and_preserves_bootstrap(self):
        from pathlib import Path
        text = (Path(__file__).resolve().parents[1]/'.github/workflows/g11-free-runner.yml').read_text()
        step = text.split('        id: reuse\n')[1].split('      - name:')[0]
        for condition in ("steps.due.outputs.phase=='morning'", "steps.runtime.outcome=='success'",
                          "steps.authority.outputs.frozen=='true'", 'continue-on-error: true'):
            self.assertIn(condition, step)
        for name in ('Persist delivery receipts', 'Encrypt changed state before persistence'):
            self.assertIn("steps.reuse.outcome!='success'||steps.reuse.outputs.same!='true'", text.split('      - name: '+name+'\n')[1].split('      - name:')[0])
        self.assertIn("steps.encrypt-state.outputs.ready=='true'||(steps.reuse.outcome=='success'&&steps.reuse.outputs.same=='true')", text)
        self.assertEqual(text.count('steps.reuse.outputs.same'), 3)



class SavedMorningTransportBoundary(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        import saved_morning_transport_v1 as saved
        self.saved = saved
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.path = self.state/'relay-state.json'
        self.meta = dict(OPERATIONAL_DATE_JST=saved.SAVED_DAY, MORNING_COMPLETE=True,
                         LAST_PHASE='MORNING', LAST_PUBLISHED_FEED_SHA256=saved.SAVED_FEED)
        self.path.write_text(json.dumps(self.meta))
        self.argv = ['--phase','morning','--operational-date',saved.SAVED_DAY,'--state-root',str(self.state)]
        self.authority = MagicMock()
        self.authority.load.return_value = dict(authority_sha256=saved.SAVED_AUTHORITY,
                                                 runtime_source_sha=saved.SAVED_SOURCE)
        self.early = dict(MORNING=dict(executed=True,lock_files={'snapshot':'a'*64}),
                          PREDEADLINE=dict(executed=False,lock_files={}))
        self.authority.bindings.side_effect = lambda state, day, phase: [self.early[phase]]
        self.authority.verify_locks.side_effect = lambda state, day, phase, exact: self.early[phase]['lock_files']
        mock = patch.object(saved,'retained_module',return_value=self.authority)
        mock.start()
        self.addCleanup(mock.stop)

    def test_absent_partial_previous_and_wrong_feed_never_admit(self):
        for changes in [{'MORNING_COMPLETE':False},{'OPERATIONAL_DATE_JST':DAY},
                        {'LAST_PHASE':'PREDEADLINE'},{'LAST_PUBLISHED_FEED_SHA256':'c'*64}]:
            self.path.write_text(json.dumps({**self.meta, **changes}))
            with self.assertRaisesRegex(RuntimeError,'SAVED_STATE_IDENTITY'):
                self.saved.check_saved_day(self.state, self.saved.SAVED_DAY)
        self.path.unlink()
        with self.assertRaisesRegex(RuntimeError,'SAVED_STATE_MISSING'):
            self.saved.check_saved_day(self.state, self.saved.SAVED_DAY)
        self.assertFalse(self.saved.check_saved_day(self.state,'2026-12-30'))

    def test_only_the_original_authority_and_prior_bindings(self):
        self.assertTrue(self.saved.check_saved_day(self.state, self.saved.SAVED_DAY))
        self.early['PREDEADLINE']['executed']=True
        with self.assertRaisesRegex(RuntimeError,'SAVED_STATE_BINDINGS'):
            self.saved.check_saved_day(self.state, self.saved.SAVED_DAY)
        self.authority.load.return_value['authority_sha256']='d'*64
        with self.assertRaisesRegex(RuntimeError,'SAVED_STATE_AUTHORITY'):
            self.saved.check_saved_day(self.state, self.saved.SAVED_DAY)

    def test_neither_worker_can_fall_through_to_generation(self):
        import sys
        import rescue_night_result_parser_v1 as adapter
        for flag in ('true','false'):
            with patch.dict(os.environ,GITHUB_ACTIONS='true',G11_RESCUE_WORKER=flag), \
                 patch.object(sys,'argv',['adapter','--relay',*self.argv]), \
                 patch.object(sys,'path',sys.path[:]),patch.object(guard,'resume_or_admit') as resume, \
                 patch.object(adapter,'official_input_compatibility') as runtime:
                resume.return_value=False
                with self.assertRaisesRegex(RuntimeError,'SAVED_ONLY_ADMISSION_REQUIRED'):
                    adapter.run_relay()
                # A previously published same-day feed must not be reinterpreted as a new send.
                self.path.write_text(json.dumps({**self.meta, 'LAST_PHASE':'PREDEADLINE'}))
                resume.return_value=True
                adapter.run_relay()
                runtime.assert_not_called()

    def fixture(self, wire_size):
        import copy
        import hot_delta_transport_v1 as hot
        import tempfile
        from pathlib import Path
        saved = self.saved
        feed=publication()
        feed.update(schema='G11_PUBLIC_APP_FEED_V2',operational_date_jst=saved.SAVED_DAY,
                    counts=dict(races=216,pending=216,results=0,formal=216))
        feed['daily_runtime'].update(operational_date_jst=saved.SAVED_DAY,
            authority_sha256=saved.SAVED_AUTHORITY,runtime_source_sha=saved.SAVED_SOURCE)
        feed['source']['github_sha']=saved.SAVED_SOURCE
        shared=dict(score_only=True,result_feedback_to_model=False,p3_input_used=False,
                    true_ai_input_used=False,market_odds_input_used=False)
        feed['abeken']=dict(current_model_version='fixture',current_reproduction_estimate=45,**shared)
        pending=dict.fromkeys(('head_hit','second_evaluation_success','third_evaluation_success',
                               'trifecta_hit','investment','payout','profit','roi','miss_classification'))
        pending['status']='PENDING'
        schema='G11_THREE_ENGINE_COMPARISON_V1'
        feed['capabilities']={'three_engine_comparison':schema}
        empty=dict(settled_races=0,financial_races=0,investment=0,payout=0,profit=0)
        feed['three_engine_comparison']=dict(schema=schema,status='PREDICTIONS_ONLY',
           classifications=dict(PENDING=216),engines={k:empty.copy() for k in ['p3','true_ai','abeken']})
        row=feed['races'][0]
        row.update(practical_bets=['1-2-3'],p3_production_bets=['1-2-3'],three_engine_classification='PENDING',
           predeadline_exclusion_reason=None, prediction='朝の展開',caution='朝の注意事項',
           special_case_id=None,special_strength=None,strong_mark=None,
           three_engine_score=dict(p3=pending.copy(),true_ai=pending.copy(),abeken=dict(pending,authority='V53_MORNING')),
           abeken_score_breakdown=dict(authority='V53_MORNING',v53=pending.copy(),baseline45=pending.copy()),
           abeken_shadow=dict(immutable_prediction_snapshots=True,model_version='fixture',
              production_use=False,reproduction_estimate=45,**shared,morning=dict(bets=['3-2-1']),
              v53=dict(morning=dict(snapshot_sha256='f'*64,practical_bets=['1-3-2']))))
        feed['races']=[dict(copy.deepcopy(row),key=f'20261229-{i//12+1:02d}-{i%12+1:02d}') for i in range(216)]
        for r in feed['races']:
            r.update(p3_logic_id='CURRENT_GROWTH_P3',p3_status='PASS',p3_snapshot='MORNING',
                     p3_morning_snapshot_sha256=r['p3_snapshot_sha256'],
                     caution='CURRENT成長型P3 / WAVE V2 / 3連単信頼度:評価準備中 / 20.0%（未校正モデル指標）',
                     trifecta_confidence=dict(schema='G11_P3_TRIFECTA_CONFIDENCE_V2',
                         race_id=r['key'],morning_or_live='MORNING',status='CALIBRATION_NOT_READY',
                         raw_set_probability=0.2,display_label='評価準備中',formal_grade=None,is_formal=False,
                         display_kind='UNCALIBRATED_REFERENCE',raw_reference_label='20.0%（未校正モデル指標）'))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'sample'
            path.write_bytes(hot.compact(feed))
            hot.project_morning_base(path)
            pad=wire_size-(path.stat().st_size-1)
        assert pad>=0
        for i,r in enumerate(feed['races']):
            r['prediction']+='X'*(pad//216+int(i<pad%216))
        return feed

    def test_same_size_preserves_every_ticket_snapshot_and_morning_field(self):
        import copy
        import hot_delta_transport_v1 as hot
        import tempfile
        from pathlib import Path
        feed=self.fixture(2301512)
        before=copy.deepcopy(feed)
        view=self.saved.bounded_saved_view(feed,321)
        self.assertEqual(before,feed)
        for i,r in enumerate(view['races']):
            src=feed['races'][i]
            for k in ('key','prediction','caution','practical_bets','p3_production_bets','p3_snapshot_sha256'):
                self.assertEqual(r[k],src[k])
            self.assertEqual(r['abeken_shadow'],src['abeken_shadow'])
            for k,v in src['trifecta_confidence'].items():
                if k not in ('display_label','raw_reference_label','display_kind'):
                    self.assertEqual(r['trifecta_confidence'][k],v)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'small'
            path.write_bytes(hot.compact(view))
            hot.project_morning_base(path)
            self.assertLessEqual(path.stat().st_size,hot.BASE_BUDGET)
            self.assertGreater(path.stat().st_size,1_980_000)

    def test_small_unchanged_and_overflow_stops(self):
        small=self.fixture(1200000)
        self.assertIs(self.saved.bounded_saved_view(small,321),small)
        middle=self.fixture(2050000)
        kept=self.saved.bounded_saved_view(middle,321)
        self.assertEqual(kept['races'][0]['abeken_shadow'],middle['races'][0]['abeken_shadow'])
        with self.assertRaisesRegex(RuntimeError,'STILL_OVERSIZE'):
            self.saved.bounded_saved_view(self.fixture(2400000),321)

    def test_optional_null_triplet_only(self):
        feed=self.fixture(2301512)
        feed['races'][0].update(special_case_id='explicit',special_strength='STANDARD',strong_mark=False)
        view=self.saved.bounded_saved_view(feed,321)
        self.assertIs(view['races'][0]['strong_mark'],False)
        self.assertNotIn('strong_mark',view['races'][1])

    def test_guarded_caption_omission(self):
        feed=self.fixture(2301512)
        rows=feed['races']
        rows[0]['caution']='No duplicate'
        rows[1]['trifecta_confidence']['race_id']=rows[0]['key']
        rows[2]['p3_snapshot']='LIVE'
        rows[3]['p3_morning_snapshot_sha256']='1'*64
        rows[4].update(special_strength='STANDARD',strong_mark=False)
        rows[5]['trifecta_confidence']['raw_reference_label']='unexpected'
        rows[6]['trifecta_confidence']['schema']='OTHER'
        rows[7].pop('special_strength')
        rows[8]['trifecta_confidence']['raw_reference_label']='20.0%'
        view=self.saved.bounded_saved_view(feed,321)
        for i in range(9):
            self.assertEqual(rows[i]['trifecta_confidence'],view['races'][i]['trifecta_confidence'])
        self.assertNotIn('display_label',view['races'][9]['trifecta_confidence'])
        for r in rows:
            r['caution']='!' * len(r['caution'].encode())
        with self.assertRaisesRegex(RuntimeError,'STILL_OVERSIZE'):
            self.saved.bounded_saved_view(feed,321)

    def test_rejects_bad_provenance_actual_money_and_later_state(self):
        import copy
        base=self.fixture(2301512)
        for edit in (
          lambda f:f.update(SNAPSHOT_CLASS='RESCUE'),
          lambda f:f['daily_runtime'].update(authority_sha256='0'*64),
          lambda f:f['races'][0]['three_engine_score']['p3'].update(investment=0),
          lambda f:f['races'][1]['abeken_shadow'].update(p3_input_used=0),
          lambda f:f['races'][2].update(predeadline={'locked':True}),
          lambda f:f['races'][3].update(key=f['races'][4]['key']),
          lambda f:f['three_engine_comparison'].update(status='SCORED'),
          lambda f:f['source'].update(run_id=333)):
            x=copy.deepcopy(base)
            edit(x)
            with self.assertRaises(RuntimeError):
                self.saved.bounded_saved_view(x,321)


if __name__ == '__main__':
    unittest.main()
