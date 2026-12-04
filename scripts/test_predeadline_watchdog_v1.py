"""Fault injection for missing scheduler and failed self-chain."""
from datetime import datetime, timedelta
from contextlib import ExitStack
from pathlib import Path
import copy
import os
import tempfile
import predeadline_watchdog_v1 as W
from daily_runtime_delivery_v1 import ORIGIN
import unittest
from subprocess import CalledProcessError
from urllib.error import HTTPError
from unittest import mock
import json
from types import SimpleNamespace

from predeadline_watchdog_v1 import (_last_deadline, decide, main,
    runner_retry_decision, morning_watchdog_decision,
    morning_predeadline_handoff_decision, RUNNER_NOT_ACQUIRED,
    morning_arm_plan, arm_morning_handoff, REPOSITORY)


SCOPE_NOW = datetime.fromisoformat("2026-12-04T10:29:00+09:00")
SCOPE_DAY = "2026-12-04"
SCOPE_TITLE = "LIVE-predeadline-" + SCOPE_DAY
SCOPE_RID = 47239381384


class ScopeTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.run = dict(id=SCOPE_RID, run_number=18026, display_title=SCOPE_TITLE,
                        created_at="2026-12-04T00:54:16Z", head_branch="main",
                        event="workflow_dispatch", path=".github/workflows/g11-free-runner.yml",
                        head_repository={"full_name": W.REPOSITORY}, run_attempt=1,
                        status="completed", conclusion="cancelled")
        self.old = {**self.run, "id": SCOPE_RID-1, "run_number": 18025, "conclusion": "success"}
        self.jobs = {"total_count": 2, "jobs": [
            {"id": 144727518808, "run_id": SCOPE_RID, "name": "operational-day-scope", "status": "completed",
             "conclusion": "cancelled", "runner_id": 1000038427, "steps": []},
            {"id": 123, "run_id": SCOPE_RID, "name": SCOPE_TITLE, "status": "completed",
             "conclusion": "skipped", "runner_id": None, "steps": []}]}
        self.annotation = [{"annotation_level": "failure", "path": ".github",
                            "message": "The job has exceeded the maximum execution time of 2m0s"}]
        self.feed = dict(operational_date_jst=SCOPE_DAY, stage="PREDEADLINE", status="PASS",
            counts={"races": 1}, daily_runtime={"immutable": True, "operational_date_jst": SCOPE_DAY,
                "authority_sha256": "a"*64}, canonical_authorities={"growth_p3": {
                "status":"LOCKED", "app_readback_status": "PASS"}},
            races=[{"deadline_jst": SCOPE_DAY+"T20:00:00+09:00"}])
        self.runs = [self.run, self.old]
        self.minus = False
        self.calls = []
        self.owned = False
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.output = Path(tmp)/"out"
        self.stack.enter_context(mock.patch.dict(os.environ, {
            "GITHUB_RUN_ID":"42", "GITHUB_OUTPUT":str(self.output), "GITHUB_RUN_ATTEMPT":"1",
            "GH_TOKEN":"test","G11_SCOPE_AUTHORITY":"a"*64,"G11_APP_ORIGIN":ORIGIN}))
        self.stack.enter_context(mock.patch.object(W, "_get", side_effect=self.read))
        self.feed_get = self.stack.enter_context(mock.patch.object(W, "day_feed", return_value=self.feed))
        self.exclusion = self.stack.enter_context(mock.patch.object(W, "confirmed_excluded_day", return_value=False))
        self.pause = self.stack.enter_context(mock.patch.object(W, "check_published_official_inputs", return_value=0))
        self.active = self.stack.enter_context(mock.patch.object(W, "active_runtime_before_arm", return_value=False))
        self.post = self.stack.enter_context(mock.patch.object(W, "_post"))

    def read(self, url, token):
        self.calls.append(url)
        if f"/runs/{SCOPE_RID}/jobs?" in url: return self.jobs
        if "/annotations?" in url: return self.annotation
        if "/workflows/g11-free-runner.yml/runs?" in url:
            return {"total_count":len(self.runs) + self.minus, "workflow_runs": self.runs}
        if "/workflows/g11-predeadline-critical-watchdog.yml/runs?" in url:
            return {"total_count":2,"workflow_runs":[{"id":42,"head_branch":"main"},{"id":41,"head_branch":"main"}]}
        if "/runs/41/jobs?" in url:
            steps = [{"name":"Resume normal LIVE after scope timeout "+str(SCOPE_RID),
                      "status":"completed", "conclusion":"failure"}] if self.owned else []
            return {"total_count":1,"jobs":[{"steps":steps}]}
        self.fail(url)

    def repair(self, *, commit=False, at=SCOPE_NOW):
        return W.recover_scope_timeout(self.run, SCOPE_NOW, "token", W.REPOSITORY, ORIGIN,
                                       clock=lambda: at, commit=commit)

    def test_actual_scope_timeout_and_five_minute_variant(self):
        self.jobs["jobs"][1]["name"] = ("github.event_name == 'workflow_dispatch' && "
            "(inputs.phase == 'predeadline' || inputs.phase == 'night' || inputs.phase == 'night-transport') "
            "&& format('LIVE-{0}-{1}', inputs.phase, inputs.operational_date) || 'runtime'")
        self.assertEqual(self.repair(), "DISPATCH_STEP_ARMED")
        self.assertIn(f"scope_timeout_run={SCOPE_RID}", self.output.read_text())
        self.assertIn("scope_timeout_authority="+"a"*64, self.output.read_text())
        self.post.assert_not_called()
        self.annotation[0]["message"] = "The job has exceeded the maximum execution time of 5m0s"
        self.assertEqual(self.repair(commit=True), "DISPATCH_ACCEPTED")
        self.post.assert_called_once_with(
            f"https://api.github.com/repos/{W.REPOSITORY}/actions/workflows/g11-free-runner.yml/dispatches",
            "token", {"ref":"main","inputs":{"phase":"predeadline","operational_date":SCOPE_DAY}})

    def test_incomplete_manual_cancel_foreign_timeouts_never_authorize(self):
        for annotation in ([], [{"annotation_level":"failure","path":".github","message":"The operation was canceled."}],
                           [{**self.annotation[0], "path":"src/custom"}],
                           [{**self.annotation[0], "annotation_level":"warning"}]):
            with self.subTest(annotation=annotation):
                save, self.annotation = self.annotation, annotation
                self.assertEqual(self.repair(), "TIMEOUT_NOT_PROVED")
                self.annotation = save
        self.jobs["total_count"] = 3
        with self.assertRaisesRegex(ValueError, "JOBS_INCOMPLETE"): self.repair()
        self.post.assert_not_called()

    def test_wrong_run_or_runtime_touched(self):
        for changes in ({"conclusion":"failure"}, {"display_title":"LIVE-predeadline-"},
                        {"run_attempt":2}, {"head_branch":"dev"}, {"event":"push"},
                        {"head_repository":{"full_name":"fork/fork"}},
                        {"created_at":"2026-12-03T00:00:00Z"}):
            self.assertIsNone(W.cancelled_scope_job({**self.run,**changes}, self.jobs, SCOPE_NOW, W.REPOSITORY))
        for changes in ({"conclusion":"success"},{"runner_id":23},{"run_id":SCOPE_RID-1},
                        {"steps":[{"name":"Restore private checkpoint"}]},{"name":"unrecognized"}):
            jobs=copy.deepcopy(self.jobs); jobs["jobs"][1].update(changes)
            self.assertIsNone(W.cancelled_scope_job(self.run, jobs, SCOPE_NOW, W.REPOSITORY))

    def test_fresh_checks_preserve_holds_and_superseding_work(self):
        self.assertEqual(self.repair(), "DISPATCH_STEP_ARMED")
        self.pause.return_value=1
        self.assertEqual(self.repair(commit=True),"OFFICIAL_INPUT_HELD")
        self.pause.return_value=0; self.active.return_value=True
        self.assertEqual(self.repair(commit=True),"ACTIVE_RUNTIME")
        self.active.return_value=False; self.runs.insert(0,{**self.run,"id":SCOPE_RID+1,"conclusion":"success"})
        self.assertEqual(self.repair(commit=True),"ACTIVE_OR_SUPERSEDED")
        self.runs.pop(0); self.old["conclusion"]="cancelled"
        self.assertEqual(self.repair(commit=True),"REPEATED_CANCELLATION")
        self.exclusion.return_value=True
        self.assertEqual(self.repair(commit=True),"EXCLUDED_DAY")
        self.post.assert_not_called()

    def test_binding_age_and_final_deadline(self):
        self.assertEqual(self.repair(at=SCOPE_NOW.replace(hour=20)),"NIGHT_HANDOFF")
        self.assertEqual(self.repair(at=SCOPE_NOW+timedelta(days=1)),"OUTSIDE_WINDOW")
        self.feed["daily_runtime"]["authority_sha256"]="b"*64
        with self.assertRaisesRegex(ValueError,"MORNING_ARM_AUTHORITY"): self.repair(commit=True)
        self.feed_get.return_value={"stage":"NIGHT"}
        self.assertEqual(self.repair(commit=True),"NO_ACTIVE_DAY")
        self.post.assert_not_called()

    def test_ambiguous_post_requires_hold_even_on_next_trigger(self):
        self.assertEqual(self.repair(),"DISPATCH_STEP_ARMED")
        self.post.side_effect=TimeoutError
        with self.assertRaises(TimeoutError): self.repair(commit=True)
        self.owned=True
        self.assertEqual(self.repair(),"DISPATCH_ALREADY_ATTEMPTED")
        self.assertEqual(self.post.call_count,1)

    def test_missing_history_and_manual_retry_fail_closed(self):
        self.minus=1
        with self.assertRaisesRegex(ValueError,"HISTORY_INCOMPLETE"): self.repair()
        self.minus=False
        with mock.patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"2"}):
            self.assertEqual(self.repair(),"DISPATCH_ALREADY_ATTEMPTED")
        self.post.assert_not_called()


class OfficialInputWatchdogTests(unittest.TestCase):
    def test_real_hold_and_terminal_stop_fail_the_independent_check_even_with_saved_locks(self):
        from predeadline_watchdog_v1 import check_published_official_inputs
        from daily_runtime_delivery_v1 import ORIGIN
        day = "2026-11-18"
        at = lambda clock: day + "T" + clock + "+09:00"
        first = {"date":day, "observed_at_jst":at("13:45:30"), "retry_at_jst":at("14:15:30")}
        stop = {"date":day, "observed_at_jst":at("15:55:45"), "reason":"PIPELINE_STOPPED"}
        for clock, receipt, expected in [
            ("13:50:00", {"date":day,"pauses":[first],"stop":None}, 1),
            ("14:15:30", {"date":day,"pauses":[first],"stop":None}, 0),
            ("16:00:00", {"date":day,"pauses":[first],"stop":stop}, 1),
            ("16:00:00", {"date":day,"pauses":[]}, 1),
            ("16:00:00", {"date":day,"pauses":[dict(first, date="2026-11-17")],"stop":None}, 1),
            ("16:00:00", {"date":day,"pauses":[],"stop":dict(stop, retry_at_jst=at("17:00:00"))}, 1),
        ]:
            with self.subTest(clock=clock, receipt=receipt), mock.patch.dict("os.environ",{"G11_APP_ORIGIN":ORIGIN}), \
                    mock.patch("predeadline_watchdog_v1.subprocess.run", return_value=SimpleNamespace(stdout=json.dumps(receipt))) as get:
                self.assertEqual(check_published_official_inputs(day, datetime.fromisoformat(at(clock))),expected)
                self.assertEqual(get.call_args.args[0][-1], ORIGIN+"/api/g11-input-pause?date="+day)
        with mock.patch.dict("os.environ",{"G11_APP_ORIGIN":ORIGIN}), mock.patch("predeadline_watchdog_v1.subprocess.run", side_effect=OSError):
            self.assertEqual(check_published_official_inputs(day, datetime.fromisoformat(at("14:00:00"))),1)

DAY = "2026-10-01"
NOW = datetime.fromisoformat("2026-10-01T18:20:00+09:00")


def feed():
    return {"operational_date_jst": DAY, "stage": "PREDEADLINE", "status": "PASS",
            "counts": {"races": 1},
            "canonical_authorities": {"growth_p3": {"status": "LOCKED"}},
            "races": [{"deadline_jst": "2026-10-01T22:41:00+09:00"}]}


class MorningArmTests(unittest.TestCase):
    def setUp(self):
        self.day = '2026-11-18'
        self.authority = 'a' * 64
        self.feed = {'operational_date_jst': self.day, 'stage': 'MORNING', 'status': 'PASS',
            'counts': {'races': 2},
            'daily_runtime': {'immutable': True, 'operational_date_jst': self.day,
                              'authority_sha256': self.authority},
            'canonical_authorities': {'growth_p3': {'status': 'LOCKED', 'app_readback_status': 'PASS'}},
            'races': [{'deadline_jst': self.day + 'T08:35:00+09:00'},
                      {'deadline_jst': self.day + 'T08:58:00+09:00'}]}
        self.event = {'workflow_run': {'id': 43800000001, 'run_attempt': 1,
            'name': 'runtime sync', 'path': '.github/workflows/g11-free-runner.yml',
            'head_branch': 'main', 'head_repository': {'full_name': REPOSITORY}, 'status': 'completed',
            'conclusion': 'success', 'event': 'schedule', 'created_at': '2026-11-17T20:44:46Z'}}
        self.jobs = {'total_count': 1, 'jobs': [{'id': 130000000001,
            'run_id': self.event['workflow_run']['id'], 'run_attempt': 1,
            'name': 'runtime', 'status': 'completed', 'conclusion': 'success',
            'steps': [{'name': name, 'status': 'completed', 'conclusion': 'success'} for name in (
                'Run the private fail-closed relay',
                'Verify source identity and projected app readback',
                'Bootstrap PREDEADLINE after a verified public MORNING')]}]}

    def exercise(self, at='05:57:31', *, continuation=False, fresh=None, active=False,
                 incomplete=False, event=None, env_extra=None, jump_day=False, summary_stage='MORNING',
                 jobs=None, summary_error=None, feed_error=None):
        import copy, io, json, os, tempfile
        from contextlib import redirect_stdout
        from datetime import timedelta
        from pathlib import Path
        state = [datetime.fromisoformat(self.day + 'T' + at + '+09:00')]
        sleeps, urls = [], []
        def sleep(seconds):
            self.assertTrue(0 < seconds <= 60)
            sleeps.append(seconds)
            state[0] += timedelta(days=1) if jump_day else timedelta(seconds=seconds)
        full_reads = []
        def get(url, token=None):
            urls.append(url)
            if '/actions/runs/' in url and '/attempts/' in url:
                source = (event or self.event)['workflow_run']
                self.assertEqual(url, f'https://api.github.com/repos/{REPOSITORY}/actions/runs/'
                    f"{source['id']}/attempts/{source['run_attempt']}/jobs?per_page=100")
                self.assertEqual(token, 'fixture-only')
                return copy.deepcopy(self.jobs if jobs is None else jobs)
            if '/api/g11-feed?view=wild4-day-binding' in url:
                if summary_error is not None:
                    raise summary_error
                return {'operational_date_jst': self.day, 'status': 'PASS', 'stage': summary_stage}
            if '/api/g11-feed?date=' in url:
                if feed_error is not None:
                    raise feed_error
                full_reads.append(url)
                return copy.deepcopy(self.feed if len(full_reads) == 1 or fresh is None else fresh)
            self.assertIn('/actions/workflows/g11-free-runner.yml/runs?', url)
            self.assertIn('status=', url)
            if incomplete:
                return {'total_count': 1, 'workflow_runs': []}
            if active:
                status = url.split('status=')[1].split('&')[0]
                return {'total_count': 1, 'workflow_runs': [{'head_branch': 'main', 'status': status}]}
            return {'total_count': 0, 'workflow_runs': []}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'event.json';path.write_text(json.dumps(event or self.event))
            env = {'GITHUB_REPOSITORY': REPOSITORY, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_RUN_ATTEMPT': '1',
                'GITHUB_RUN_ID': '500', 'GITHUB_RUN_NUMBER': '12', 'GH_TOKEN': 'fixture-only',
                'G11_APP_ORIGIN': 'https://example.invalid', 'GITHUB_EVENT_NAME': 'workflow_run',
                'GITHUB_EVENT_PATH': str(path), 'G11_ARM_MORNING_DAY': '', 'G11_ARM_MORNING_AUTHORITY': ''}
            if continuation:
                env.update(GITHUB_EVENT_NAME='workflow_dispatch', G11_ARM_MORNING_DAY=self.day,
                           G11_ARM_MORNING_AUTHORITY=self.authority)
            env.update(env_extra or {})
            with mock.patch.dict(os.environ, env), mock.patch('predeadline_watchdog_v1._get', side_effect=get), \
                 mock.patch('predeadline_watchdog_v1._post') as post, \
                 mock.patch('predeadline_dispatch_v1.Client') as client, \
                 mock.patch('predeadline_dispatch_v1.dispatch', return_value={'status': 'DISPATCH_ACCEPTED'}) as dispatch, \
                 redirect_stdout(io.StringIO()):
                result = arm_morning_handoff(clock=lambda: state[0], sleep=sleep)
                return result, sleeps, post.call_args_list, dispatch.call_args_list, client.call_count, urls

    def test_actual_0557_morning_completion_wakes_before_first_race_without_cron(self):
        import copy
        before = copy.deepcopy(self.feed)
        result, sleeps, posts, dispatches, clients, urls = self.exercise()
        self.assertEqual(result, 'DISPATCH_ACCEPTED')
        self.assertEqual(sum(sleeps), (datetime.fromisoformat(self.day+'T08:15:00+09:00') -
                                      datetime.fromisoformat(self.day+'T05:57:31+09:00')).total_seconds())
        self.assertEqual(posts, []);self.assertEqual(clients, 1);self.assertEqual(len(dispatches), 1)
        self.assertEqual(dispatches[0].args[1:], (self.day, 500, 12, 'bootstrap'))
        self.assertEqual(self.feed, before)
        self.assertTrue(all('/api/g11-feed?' in u or '/actions/workflows/' in u
                            or '/actions/runs/43800000001/attempts/1/jobs?' in u for u in urls))

    def test_dec5_0539_scope_only_success_does_not_read_site_or_arm(self):
        self.day = '2026-12-05'
        self.event['workflow_run'].update(id=47420833509, created_at='2026-12-04T20:39:39Z')
        jobs = {'total_count': 2, 'jobs': [
            {'id': 145348616999, 'run_id': 47420833509, 'run_attempt': 1,
             'name': 'operational-day-scope', 'status': 'completed', 'conclusion': 'success',
             'steps': [{'name': 'Respect explicitly excluded day before private state restoration',
                        'status': 'completed', 'conclusion': 'success'}]},
            {'id': 145348696992, 'run_id': 47420833509, 'run_attempt': 1,
             'name': "github.event_name == 'workflow_dispatch' && inputs.phase || 'runtime'",
             'status': 'completed', 'conclusion': 'skipped', 'steps': None}]}
        # Site was actually 404. It must not be consulted for a scope-only success,
        # even if the completion event itself arrives after the morning opens.
        for at in ('05:39:57', '06:30:00'):
            with self.subTest(at=at):
                result, sleeps, posts, dispatches, clients, urls = self.exercise(at, jobs=jobs,
                    summary_error=HTTPError('unused', 404, 'DAY_FEED_NOT_YET_PUBLISHED', {}, None))
                self.assertEqual(result, 'NOT_VERIFIED_MORNING_COMPLETION')
                self.assertEqual((sleeps, posts, dispatches, clients), ([], [], [], 0))
                self.assertEqual(len(urls), 1)
                self.assertIn('/actions/runs/47420833509/attempts/1/jobs?', urls[0])

    def test_dec5_completed_runtime_with_saved_morning_still_arms(self):
        self.day = '2026-12-05'
        self.feed['operational_date_jst'] = self.day
        self.feed['daily_runtime']['operational_date_jst'] = self.day
        for row in self.feed['races']:
            row['deadline_jst'] = self.day + row['deadline_jst'][10:]
        self.event['workflow_run']['created_at'] = '2026-12-04T21:20:00Z'
        result, sleeps, posts, dispatches, clients, _ = self.exercise('06:35:00')
        self.assertEqual(result, 'DISPATCH_ACCEPTED')
        self.assertEqual(sum(sleeps), 100 * 60)
        self.assertEqual((posts, clients, len(dispatches)), ([], 1, 1))
        self.assertEqual(dispatches[0].args[1:], (self.day, 500, 12, 'bootstrap'))

    def test_runtime_or_morning_publication_step_must_really_complete(self):
        for index in range(2):
            for conclusion in ('skipped', 'failure'):
                jobs = copy.deepcopy(self.jobs)
                jobs['jobs'][0]['steps'][index]['conclusion'] = conclusion
                with self.subTest(step=index, conclusion=conclusion):
                    result, sleeps, posts, dispatches, clients, urls = self.exercise(jobs=jobs)
                    self.assertEqual(result, 'NOT_VERIFIED_MORNING_COMPLETION')
                    self.assertEqual((sleeps, posts, dispatches, clients), ([], [], [], 0))
                    self.assertEqual(len(urls), 1)

    def test_saved_morning_handoff_does_not_depend_on_earlier_bootstrap_dispatch(self):
        jobs = copy.deepcopy(self.jobs)
        jobs['jobs'][0]['steps'][2]['conclusion'] = 'skipped'
        result, _, posts, dispatches, clients, _ = self.exercise(jobs=jobs)
        self.assertEqual(result, 'DISPATCH_ACCEPTED')
        self.assertEqual((posts, clients, len(dispatches)), ([], 1, 1))

    def test_incomplete_or_wrong_attempt_job_proof_cannot_arm(self):
        candidates = []
        incomplete = copy.deepcopy(self.jobs); incomplete['total_count'] = 2
        candidates.append((incomplete, 'MORNING_ARM_JOB_LIST_INCOMPLETE'))
        for field, value in (('run_id', 99), ('run_attempt', 2)):
            jobs = copy.deepcopy(self.jobs); jobs['jobs'][0][field] = value
            candidates.append((jobs, 'MORNING_ARM_JOB_LIST_BINDING'))
        duplicate = copy.deepcopy(self.jobs)
        duplicate['jobs'].append(copy.deepcopy(duplicate['jobs'][0])); duplicate['total_count'] = 2
        candidates.append((duplicate, 'MORNING_ARM_JOB_LIST_BINDING'))
        for jobs, error in candidates:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.exercise(jobs=jobs)

    def test_missing_saved_morning_is_held_but_other_readback_errors_remain_errors(self):
        for argument in ('summary_error', 'feed_error'):
            with self.subTest(argument=argument):
                result, sleeps, posts, dispatches, clients, _ = self.exercise(**{
                    argument: HTTPError('unused', 404, 'DAY_FEED_NOT_YET_PUBLISHED', {}, None)})
                self.assertEqual(result, 'MORNING_NOT_PUBLISHED')
                self.assertEqual((sleeps, posts, dispatches, clients), ([], [], [], 0))
                for status in (403, 500):
                    with self.assertRaises(HTTPError) as raised:
                        self.exercise(**{argument: HTTPError('unused', status, 'unavailable', {}, None)})
                    self.assertEqual(raised.exception.code, status)
                with self.assertRaises(TimeoutError):
                    self.exercise(**{argument: TimeoutError('readback timeout')})

    def test_long_early_morning_wait_has_one_bounded_metadata_only_continuation(self):
        result, sleeps, posts, dispatches, clients, _ = self.exercise('02:20:00')
        self.assertEqual(result, 'ARM_CONTINUATION_ACCEPTED');self.assertEqual(sum(sleeps), 3*60*60)
        self.assertEqual(len(posts), 1);self.assertIn('g11-predeadline-critical-watchdog.yml/dispatches', posts[0].args[0])
        self.assertEqual(posts[0].args[2]['inputs'], {'morning_handoff_day': self.day,
                                                     'morning_handoff_authority': self.authority})
        self.assertEqual(dispatches, []);self.assertEqual(clients, 0)
        result, sleeps, posts, dispatches, _, _ = self.exercise('05:20:00', continuation=True)
        self.assertEqual(result, 'DISPATCH_ACCEPTED');self.assertEqual(sum(sleeps), 2*3600+55*60)
        self.assertEqual(posts, []);self.assertEqual(len(dispatches), 1)

    def test_active_or_already_live_runtime_is_never_dispatched_again(self):
        result, _, posts, dispatches, _, _ = self.exercise(active=True)
        self.assertEqual(result, 'ACTIVE_RUNTIME');self.assertEqual((posts, dispatches), ([], []))
        for stage in ('PREDEADLINE', 'NIGHT'):
            result, sleeps, posts, dispatches, _, urls = self.exercise(summary_stage=stage)
            self.assertEqual(result, 'ALREADY_LIVE_OR_CLOSED');self.assertEqual(sleeps, [])
            self.assertEqual((posts, dispatches), ([], []));self.assertEqual(len(urls), 2)

    def test_missing_or_changed_authority_and_wrong_morning_binding_are_held(self):
        import copy
        for field, value in (('immutable', False), ('operational_date_jst', '2026-11-17'),
                             ('authority_sha256', 'bad')):
            candidate = copy.deepcopy(self.feed);candidate['daily_runtime'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                morning_arm_plan(candidate, datetime.fromisoformat(self.day+'T05:57:31+09:00'))
        for field, value in (('stage','NIGHT'), ('status','FAIL'), ('counts',{'races':1}),
                             ('SNAPSHOT_CLASS','SAME_DAY_RESCUE_BOUNDARY')):
            candidate = copy.deepcopy(self.feed);candidate[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                morning_arm_plan(candidate, datetime.fromisoformat(self.day+'T05:57:31+09:00'))
        candidate = copy.deepcopy(self.feed);candidate['daily_runtime']['authority_sha256'] = 'b'*64
        with self.assertRaisesRegex(ValueError, 'MORNING_ARM_AUTHORITY'):self.exercise(fresh=candidate)
        candidate = copy.deepcopy(self.feed);candidate['races'][0]['deadline_jst'] = self.day+'T08:30:00+09:00'
        with self.assertRaisesRegex(ValueError, 'MORNING_ARM_DEADLINE_CHANGED'):self.exercise(fresh=candidate)

    def test_continuation_replay_rollover_and_incomplete_run_list_cannot_post(self):
        for extra in ({'G11_ARM_MORNING_DAY':'2026-11-17'}, {'G11_ARM_MORNING_AUTHORITY':'b'*64},
                      {'GITHUB_RUN_ATTEMPT':'2'}, {'GITHUB_REF':'refs/heads/unreviewed'}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.exercise(continuation=True, env_extra=extra)
        with self.assertRaisesRegex(ValueError,'MORNING_ARM_DAY'):self.exercise(jump_day=True)
        with self.assertRaisesRegex(ValueError,'MORNING_ARM_RUN_LIST_INCOMPLETE'):self.exercise(incomplete=True)

    def test_failure_fork_previous_day_and_other_workflow_do_not_arm(self):
        import copy
        for field, value in (('conclusion','failure'), ('head_branch','unreviewed'),
                             ('path','.github/workflows/other.yml'), ('created_at','2026-11-16T20:44:46Z'),
                             ('head_repository',{'full_name':'someone/fork'})):
            event = copy.deepcopy(self.event);event['workflow_run'][field] = value
            with self.subTest(field=field):
                result, sleeps, posts, dispatches, _, urls = self.exercise(event=event)
                self.assertEqual(result,'NOT_VERIFIED_MORNING_EVENT');self.assertEqual(sleeps, [])
                self.assertEqual((posts,dispatches,urls),([],[],[]))

    def test_delayed_wake_keeps_future_races_in_existing_runtime_and_night_stops(self):
        result, sleeps, posts, dispatches, _, _ = self.exercise('08:40:00')
        self.assertEqual(result,'DISPATCH_ACCEPTED');self.assertEqual(sleeps, [])
        self.assertEqual(posts,[]);self.assertEqual(len(dispatches),1)
        result, sleeps, posts, dispatches, _, _ = self.exercise('09:00:00')
        self.assertEqual(result,'NIGHT_HANDOFF');self.assertEqual((sleeps,posts,dispatches),([],[],[]))

    def test_timer_has_independent_concurrency_and_no_private_runtime(self):
        from pathlib import Path
        wf=(Path(__file__).resolve().parents[1]/'.github/workflows/g11-predeadline-critical-watchdog.yml').read_text()
        self.assertNotIn('\nconcurrency:', wf)
        inspect, arm = wf.split('  inspect:',1)[1].split('  arm-first-race:',1)
        self.assertIn('group: g11-predeadline-critical-watchdog', inspect)
        self.assertIn('group: g11-verified-morning-first-race-handoff', arm)
        self.assertIn('timeout-minutes: 190', arm)
        self.assertNotIn('PRIVATE_SOURCE', arm);self.assertNotIn('g11-free-official-data-runner', arm)


class WatchdogTests(unittest.TestCase):
    def allocation_case(self, path="g11-free-runner.yml"):
        return ({"id": 37370139190, "head_branch": "main",
                 "head_repository": {"full_name": "tatsuuut/-g11-official-data-relay"},
                 "path": ".github/workflows/" + path, "status": "completed",
                 "conclusion": "failure", "created_at": "2026-10-05T20:30:16Z", "run_attempt": 1},
                [{"conclusion": "cancelled", "runner_id": 0, "steps": []}],
                [{"message": RUNNER_NOT_ACQUIRED}])

    def retry(self, run, jobs, annotations, at="2026-10-06T05:46:00+09:00"):
        return runner_retry_decision(run, jobs, annotations, datetime.fromisoformat(at),
                                     "tatsuuut/-g11-official-data-relay")

    def test_observed_no_runner_failure_and_completion_dispatch(self):
        for path in ("g11-free-runner.yml", "g11-explicit-night-dispatcher.yml"):
            self.assertEqual(self.retry(*self.allocation_case(path)), "RETRY_ALLOCATION")

    def test_slow_morning_source_timeout_restore_and_decrypt_not_cancelled(self):
        for step in ("Restore only encrypted runtime state", "Decrypt and validate restored state",
                     "Run the private fail-closed relay"):
            run, jobs, annotations = self.allocation_case()
            jobs[0].update(runner_id=1, steps=[{"name": step, "conclusion": "failure"}])
            self.assertEqual(self.retry(run, jobs, annotations), "NOT_RUNNER_ALLOCATION_FAILURE")
        run, jobs, annotations = self.allocation_case()
        run.update(status="in_progress", conclusion=None)
        self.assertEqual(self.retry(run, jobs, annotations), "NOT_FAILED")

    def test_retry_requires_annotation_and_is_bounded(self):
        run, jobs, annotations = self.allocation_case()
        self.assertEqual(self.retry(run, jobs, []), "ALLOCATION_EVIDENCE_MISSING")
        run["run_attempt"] = 3
        self.assertEqual(self.retry(run, jobs, annotations), "RETRY_LIMIT")

    def test_wild4_failure_isolation_and_wrong_repo(self):
        self.assertEqual(self.retry(*self.allocation_case("g11-morning-odds-footprint-4bet-shadow-v1.yml")), "UNTRUSTED_RUN")
        run, jobs, annotations = self.allocation_case()
        run["head_repository"]["full_name"] = "someone/fork"
        self.assertEqual(self.retry(run, jobs, annotations), "UNTRUSTED_RUN")

    def test_no_late_or_previous_day_replay(self):
        self.assertEqual(self.retry(*self.allocation_case(), at="2026-10-06T07:45:00+09:00"), "STALE_RUN")
        self.assertEqual(self.retry(*self.allocation_case(), at="2026-10-07T05:46:00+09:00"), "STALE_RUN")
        run, jobs, annotations = self.allocation_case()
        run["created_at"] = "2026-10-05T22:30:16Z"
        self.assertEqual(self.retry(run, jobs, annotations, at="2026-10-06T07:46:00+09:00"), "MORNING_WINDOW_CLOSED")

    def test_normal_morning_is_idempotent_previous_night_is_not_today(self):
        now = datetime.fromisoformat("2026-10-06T05:46:00+09:00")
        today = {"operational_date_jst": "2026-10-06", "status": "PASS", "stage": "MORNING", "daily_runtime": {"immutable": True}}
        self.assertEqual(morning_watchdog_decision(today, [], now), "MORNING_ALREADY_PUBLISHED")
        today.update(operational_date_jst="2026-10-05", stage="NIGHT")
        self.assertEqual(morning_watchdog_decision(today, [], now), "DISPATCH_MORNING")
        self.assertEqual(morning_watchdog_decision({}, [{"status": "in_progress"}], now), "ACTIVE_RUNTIME")

    def test_december_floor_preserves_night_and_ignores_early_morning_allocation(self):
        run, jobs, annotations = self.allocation_case()
        run.update(created_at="2026-12-03T21:17:00Z", event="schedule")
        for now in ("06:19:59", "06:20:00"):
            self.assertEqual(self.retry(run, jobs, annotations, "2026-12-04T" + now + "+09:00"),
                             "MORNING_WINDOW_CLOSED")
        run.update(event="workflow_dispatch", display_title="LIVE-night-2026-12-03")
        self.assertEqual(self.retry(run, jobs, annotations, "2026-12-04T06:19:59+09:00"),
                         "RETRY_ALLOCATION")
        run.update(created_at="2026-12-03T21:20:00Z", display_title="LIVE-morning-2026-12-04")
        self.assertEqual(self.retry(run, jobs, annotations, "2026-12-04T06:22:00+09:00"),
                         "RETRY_ALLOCATION")

    def test_morning_retry_limit_and_closed_window(self):
        now = datetime.fromisoformat("2026-10-06T05:46:00+09:00")
        runs = [{"event": "workflow_dispatch", "created_at": "2026-10-05T20:00:00Z", "status": "completed"}] * 3
        self.assertEqual(morning_watchdog_decision({}, runs, now), "MORNING_RETRY_LIMIT")
        self.assertEqual(morning_watchdog_decision({}, [], datetime.fromisoformat("2026-10-06T08:00:00+09:00")), "OUTSIDE_MORNING_WINDOW")

    def test_deferred_morning_uses_bounded_retry_window_from_december_4(self):
        def at(clock):
            return datetime.fromisoformat("2026-12-04T" + clock + "+09:00")

        before = [{"event": "workflow_dispatch", "created_at": "2026-12-03T20:00:00Z"}] * 3
        current = [{"event": "workflow_dispatch", "created_at": "2026-12-03T21:20:00Z"}] * 3
        self.assertEqual(morning_watchdog_decision({}, [], at("06:19:59")), "OUTSIDE_MORNING_WINDOW")
        self.assertEqual(morning_watchdog_decision({}, before, at("06:20:00")), "DISPATCH_MORNING")
        self.assertEqual(morning_watchdog_decision({}, current, at("06:22:00")), "MORNING_RETRY_LIMIT")
        self.assertEqual(morning_watchdog_decision({}, [], at("07:35:00")), "OUTSIDE_MORNING_WINDOW")
        with mock.patch("predeadline_watchdog_v1._get") as get, mock.patch("predeadline_watchdog_v1._post") as post:
            from predeadline_watchdog_v1 import recover_morning
            recover_morning(at("06:19:59"), "token", REPOSITORY, "https://example.invalid")
            get.assert_not_called()
            post.assert_not_called()

    def test_verified_last_race_and_missing_scheduler(self):
        self.assertEqual(_last_deadline(feed(), DAY).hour, 22)
        self.assertEqual(decide([], lambda _: [], NOW, DAY), "NO_CRITICAL_RUN")

    def test_active_capture_suppresses_duplicate(self):
        self.assertEqual(decide([{"status": "queued"}], lambda _: [], NOW, DAY), "ACTIVE_CAPTURE")

    def test_stale_checkpoint_or_self_chain_failure_recovers(self):
        runs = [{"id": 1, "status": "completed", "display_title": "LIVE-predeadline-2026-10-01"}]
        jobs = [{"steps": [{"name": "Save early encrypted critical checkpoint",
                            "conclusion": "success", "completed_at": "2026-10-01T09:00:00Z"}]}]
        self.assertEqual(decide(runs, lambda _: jobs, NOW, DAY), "STALE_CRITICAL")

    def test_dispatch_after_missing_schedule_and_no_active_capture(self):
        def get(url, token=None):
            if "/api/g11-feed" in url:
                return feed()
            if url.endswith("/jobs?per_page=100"):
                return {"jobs": []}
            return {"workflow_runs": []}

        class Accepted:
            status = 204
            def __enter__(self): return self
            def __exit__(self, *args): return None

        with mock.patch("predeadline_watchdog_v1.check_published_official_inputs", return_value=0), mock.patch.dict("os.environ", {"GH_TOKEN": "test", "GITHUB_REPOSITORY": "tatsuuut/-g11-official-data-relay",
                                          "G11_APP_ORIGIN": "https://example.invalid"}), \
             mock.patch("predeadline_watchdog_v1._get", side_effect=get), \
             mock.patch("predeadline_watchdog_v1.urlopen", return_value=Accepted()) as post:
            main(NOW)
            self.assertEqual(post.call_count, 1)
            self.assertIn("/dispatches", post.call_args.args[0].full_url)


class MorningPredeadlineHandoffTests(unittest.TestCase):
    """No runtime execution: all reads and dispatches are isolated test doubles."""
    def setUp(self):
        self.now = datetime.fromisoformat("2026-10-11T06:31:47+09:00")
        self.feed = {
            "operational_date_jst": "2026-10-11", "stage": "MORNING", "status": "PASS",
            "daily_runtime": {"immutable": True, "operational_date_jst": "2026-10-11"},
            "counts": {"races": 1},
            "canonical_authorities": {"growth_p3": {"status": "LOCKED", "app_readback_status": "PASS"}},
            "races": [{"deadline_jst": "2026-10-11T08:35:00+09:00"}],
        }

    def decision(self, runs=None, jobs=None, at=None):
        return morning_predeadline_handoff_decision(
            self.feed, runs or [], lambda _: jobs or [], at or self.now)

    def exercise(self, feeds=None, run_reads=None, post_error=None, at=None):
        import copy
        feeds = list(feeds or [self.feed, self.feed])
        run_reads = list(run_reads or [[], []])
        original = copy.deepcopy(self.feed)
        def get(url, token=None):
            if "/api/g11-feed?date=" in url:
                return feeds.pop(0)
            if "/jobs?" in url:
                return {"jobs": []}
            return {"workflow_runs": run_reads.pop(0)}
        with mock.patch.dict("os.environ", {
            "GH_TOKEN": "test", "GITHUB_REPOSITORY": "tatsuuut/-g11-official-data-relay",
            "G11_APP_ORIGIN": "https://example.invalid", "GITHUB_EVENT_NAME": "schedule"
        }), mock.patch("predeadline_watchdog_v1._get", side_effect=get), \
             mock.patch("predeadline_watchdog_v1._post", side_effect=post_error) as post:
            if post_error:
                with self.assertRaises(type(post_error)):
                    main(at or self.now)
            else:
                main(at or self.now)
            calls = post.call_args_list
        self.assertEqual(self.feed, original)
        return calls

    def test_observed_0631_gap_seeds_existing_predeadline_once(self):
        self.assertEqual(self.decision(), "NO_CRITICAL_RUN")
        calls = self.exercise()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args, (
            "https://api.github.com/repos/tatsuuut/-g11-official-data-relay/actions/workflows/g11-free-runner.yml/dispatches",
            "test", {"ref": "main", "inputs": {"phase": "predeadline", "operational_date": "2026-10-11"}}))

    def test_handoff_window_preserves_morning_cutoff_and_night(self):
        for at in ("05:59:59", "08:00:00", "23:34:00"):
            with self.subTest(at=at):
                self.assertEqual(self.decision(at=datetime.fromisoformat("2026-10-11T"+at+"+09:00")), "OUTSIDE_HANDOFF_WINDOW")
        for at in ("06:00:00", "07:35:00", "07:59:59"):
            with self.subTest(at=at):
                now = datetime.fromisoformat("2026-10-11T"+at+"+09:00")
                self.assertEqual(self.decision(at=now), "NO_CRITICAL_RUN")
                self.assertEqual(len(self.exercise(at=now)), 1)
        self.assertEqual(self.decision(at=datetime.fromisoformat("2026-10-11T06:31:47+00:00")), "OUTSIDE_HANDOFF_WINDOW")

    def test_every_active_state_suppresses_duplicate(self):
        for status in ("queued", "in_progress", "requested", "waiting", "pending"):
            with self.subTest(status=status):
                self.assertEqual(self.decision(runs=[{"status": status}]), "ACTIVE_CAPTURE")
                self.assertEqual(self.exercise(run_reads=[[{"status": status}]]), [])

    def test_recheck_observes_parallel_chain_and_does_not_post(self):
        self.assertEqual(self.exercise(run_reads=[[], [{"status": "pending"}]]), [])

    def test_previous_day_history_does_not_consume_watchdog_budget(self):
        jobs = mock.Mock(side_effect=AssertionError("historical jobs must not be fetched"))
        runs = [{"id": i, "status": "completed", "created_at": "2026-10-10T10:00:00Z"}
                for i in range(100)]
        self.assertEqual(morning_predeadline_handoff_decision(self.feed, runs, jobs, self.now), "NO_CRITICAL_RUN")
        jobs.assert_not_called()
        runs.append({"id": 101, "status": "pending", "created_at": "2026-10-10T10:00:00Z"})
        self.assertEqual(morning_predeadline_handoff_decision(self.feed, runs, jobs, self.now), "ACTIVE_CAPTURE")

    def test_second_watchdog_run_is_idempotent_with_pending_chain(self):
        self.assertEqual(len(self.exercise()), 1)
        self.assertEqual(self.exercise(run_reads=[[{"status": "pending"}]]), [])

    def test_recent_checkpoint_defers_and_stale_checkpoint_recovers(self):
        runs = [{"id": 1, "status": "completed"}]
        def jobs(at):
            return [{"steps": [{"name": "Save early encrypted critical checkpoint",
                                "conclusion": "success", "completed_at": at}]}]
        self.assertEqual(self.decision(runs, jobs("2026-10-10T21:25:47Z")), "RECENT_CRITICAL")
        self.assertEqual(self.decision(runs, jobs("2026-10-10T21:25:46Z")), "STALE_CRITICAL")
        self.assertEqual(self.decision(runs, jobs("2026-10-09T21:31:00Z")), "NO_CRITICAL_RUN")

    def test_wrong_date_or_missing_authority_is_not_accepted(self):
        import copy
        original = copy.deepcopy(self.feed)
        for mutate in (
            lambda f: f.update(operational_date_jst="2026-10-10"),
            lambda f: f.update(stage="NIGHT"),
            lambda f: f.update(status="FAIL"),
            lambda f: f.update(daily_runtime=None),
            lambda f: f["daily_runtime"].update(immutable=False),
            lambda f: f["daily_runtime"].update(operational_date_jst="2026-10-10"),
            lambda f: f.update(canonical_authorities=None),
            lambda f: f["canonical_authorities"]["growth_p3"].update(status="UNLOCKED"),
            lambda f: f["canonical_authorities"]["growth_p3"].update(app_readback_status="FAIL"),
            lambda f: f["counts"].update(races=2),
            lambda f: f.update(races=[]),
            lambda f: f["races"][0].update(deadline_jst="2026-10-10T08:35:00+09:00"),
            lambda f: f["races"][0].update(deadline_jst="2026-10-11T08:35:00+00:00"),
            lambda f: f["races"][0].update(deadline_jst="invalid"),
        ):
            self.feed = copy.deepcopy(original)
            mutate(self.feed)
            self.assertEqual(self.decision(), "MORNING_NOT_VERIFIED")

    def test_first_deadline_is_exclusive(self):
        self.feed["races"][0]["deadline_jst"] = self.now.isoformat()
        self.assertEqual(self.decision(), "FIRST_DEADLINE_REACHED")
        self.assertEqual(self.exercise(), [])

    def test_recheck_feed_change_prevents_dispatch(self):
        import copy
        changed = copy.deepcopy(self.feed)
        changed["stage"] = "NIGHT"
        self.assertEqual(self.exercise(feeds=[self.feed, changed]), [])

    def test_morning_accepted_during_watchdog_inspection_blocks_second_launch(self):
        self.assertEqual(self.exercise(feeds=[{}, self.feed]), [])

    def test_ambiguous_post_failure_is_never_retried(self):
        self.assertEqual(len(self.exercise(post_error=TimeoutError("dispatch response unavailable"))), 1)

    def test_transport_access_failure_never_dispatches(self):
        for code in (403, 429):
            with mock.patch.dict("os.environ", {
                "GH_TOKEN": "test", "GITHUB_REPOSITORY": "tatsuuut/-g11-official-data-relay",
                "G11_APP_ORIGIN": "https://example.invalid", "GITHUB_EVENT_NAME": "schedule"
            }), mock.patch("predeadline_watchdog_v1._get", side_effect=HTTPError("url", code, "blocked", {}, None)), \
                 mock.patch("predeadline_watchdog_v1._post") as post:
                with self.assertRaises(HTTPError):
                    main(self.now)
                post.assert_not_called()

    def test_absent_morning_uses_original_recovery_not_predeadline(self):
        with mock.patch.dict("os.environ", {
            "GH_TOKEN": "test", "GITHUB_REPOSITORY": "tatsuuut/-g11-official-data-relay",
            "G11_APP_ORIGIN": "https://example.invalid", "GITHUB_EVENT_NAME": "schedule"
        }), mock.patch("predeadline_watchdog_v1._get", side_effect=[{}, {"workflow_runs": []}, {}, {"workflow_runs": []}]), \
             mock.patch("predeadline_watchdog_v1._post") as post:
            main(self.now)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.args[2]["inputs"]["phase"], "morning")


class FailedLiveRecoveryTests(unittest.TestCase):
    """Reproduce Nov 12 after the main job failed; all dispatch I/O is fake."""
    def setUp(self):
        self.now = datetime.fromisoformat('2026-11-12T17:57:00+09:00')
        self.run_id = 43186192542
        self.run = {
            'id': self.run_id, 'run_number': 15058, 'run_attempt': 1,
            'head_branch': 'main', 'head_repository': {'full_name': 'tatsuuut/-g11-official-data-relay'},
            'path': '.github/workflows/g11-free-runner.yml', 'event': 'workflow_dispatch',
            'display_title': 'LIVE-predeadline-2026-11-12',
            'created_at': '2026-11-12T08:50:03Z', 'status': 'in_progress',
        }
        self.jobs = {'total_count': 1, 'jobs': [{
            'name': self.run['display_title'], 'status': 'completed', 'conclusion': 'failure',
            'steps': [
                {'name': 'Save early encrypted critical checkpoint', 'conclusion': 'success'},
                {'name': 'Report failed continuation', 'conclusion': 'failure'},
            ],
        }]}
        self.feed = {
            'operational_date_jst': '2026-11-12', 'stage': 'PREDEADLINE', 'status': 'PASS',
            'counts': {'races': 1}, 'canonical_authorities': {'growth_p3': {'status': 'LOCKED'}},
            'races': [{'deadline_jst': '2026-11-12T20:45:00+09:00'}],
        }
        self.env = {
            'GH_TOKEN': 'test', 'GITHUB_REPOSITORY': 'tatsuuut/-g11-official-data-relay',
            'G11_APP_ORIGIN': 'https://example.invalid', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'GITHUB_REF': 'refs/heads/main', 'GITHUB_RUN_ID': str(self.run_id),
            'G11_FAILED_LIVE_RUN_ID': str(self.run_id),
        }

    def exercise(self, feeds=None, runs=None, client=None, at=None):
        import copy
        from test_predeadline_dispatch_v1 import FakeClient
        feeds = iter(feeds or [self.feed, self.feed])
        runs = iter(runs or [[self.run], [self.run]])
        client = client or FakeClient()
        original = copy.deepcopy((self.run, self.jobs, self.feed))
        def get(url, token=None):
            if '/api/g11-feed?' in url:
                return next(feeds)
            if '/jobs?' in url:
                return self.jobs
            if '/actions/runs/' in url:
                return self.run
            return {'workflow_runs': next(runs)}
        with mock.patch.dict('os.environ', self.env), \
             mock.patch('predeadline_watchdog_v1._get', side_effect=get), \
             mock.patch('predeadline_dispatch_v1.Client', return_value=client):
            main(at or self.now)
        self.assertEqual((self.run, self.jobs, self.feed), original)
        return client

    def test_verified_failed_main_is_not_its_own_active_successor(self):
        client = self.exercise()
        self.assertEqual(client.post_count, 1)
        self.assertEqual(client.calls[-1][2], {
            'ref': 'main', 'inputs': {'phase': 'predeadline', 'operational_date': '2026-11-12'}})
        self.assertTrue(all('/rerun' not in call[1] for call in client.calls))

    def short_capture_failure(self):
        self.jobs['jobs'][0]['steps']=[
            {'name':name,'conclusion':'success'} for name in (
                'Select newest same-day persisted checkpoint',
                'Require the selected checkpoint to be restored exactly',
                'Decrypt and validate restored state','Restore frozen daily source',
                'Resolve immutable private source identity')]
        self.jobs['jobs'][0]['steps'] += [
            {'name':'Capture and lock dependency-free PREDEADLINE critical lane','conclusion':'failure'},
            {'name':'Report short LIVE delivery failures after continuation','conclusion':'failure'}]

    def test_short_collector_failure_requests_one_fresh_verified_invocation_without_claiming_new_locks(self):
        self.short_capture_failure()
        self.assertEqual(self.exercise().post_count,1)

    def test_short_collector_failure_requires_every_retained_source_and_checkpoint_guard(self):
        import copy
        self.short_capture_failure();original=copy.deepcopy(self.jobs)
        for i in range(len(original['jobs'][0]['steps'])):
            self.jobs=copy.deepcopy(original)
            self.jobs['jobs'][0]['steps'][i]['conclusion']='skipped'
            self.assertEqual(self.exercise().post_count,0)

    def test_observed_persistent_filtered_mismatch_recovers_from_verified_complete_index(self):
        from test_predeadline_dispatch_v1 import DriftingStatusClient
        client = DriftingStatusClient(before=[self.run])
        self.assertEqual(self.exercise(client=client).post_count, 1)

    def test_an_incomplete_independent_index_still_never_dispatches(self):
        from predeadline_dispatch_v1 import DispatchError
        from test_predeadline_dispatch_v1 import DriftingStatusClient
        client = DriftingStatusClient(snapshot={'total_count': 2, 'workflow_runs': [self.run]})
        with self.assertRaisesRegex(DispatchError, 'RUN_LIST_INCOMPLETE'):
            self.exercise(client=client)
        self.assertEqual(client.post_count, 0)

    def test_all_other_active_states_on_either_read_block_recovery(self):
        for status in ('queued', 'in_progress', 'requested', 'waiting', 'pending'):
            for on_second_read in (False, True):
                active = {'id': self.run_id + 1, 'status': status}
                reads = [[self.run], [self.run, active]] if on_second_read else [[self.run, active]]
                self.assertEqual(self.exercise(runs=reads).post_count, 0)

    def test_late_or_night_feed_on_either_read_cannot_regenerate_predictions(self):
        import copy
        night = dict(self.feed, stage='NIGHT')
        self.assertEqual(self.exercise(feeds=[night]).post_count, 0)
        self.assertEqual(self.exercise(feeds=[self.feed, night]).post_count, 0)
        created = self.run['created_at']
        self.run['created_at'] = '2026-11-12T11:40:00Z'
        self.assertEqual(self.exercise(at=self.now.replace(hour=20, minute=45)).post_count, 0)
        self.run['created_at'] = created
        for at in (self.now.replace(hour=7), self.now.replace(hour=22)):
            self.assertEqual(self.exercise(at=at).post_count, 0)
        bad = copy.deepcopy(self.feed)
        bad['counts']['races'] = 2
        with self.assertRaisesRegex(ValueError, 'RACE_COVERAGE'):
            self.exercise(feeds=[bad])

    def test_bad_runtime_identity_running_or_unrelated_failure_cannot_schedule(self):
        import copy
        original_run, original_jobs = copy.deepcopy((self.run, self.jobs))
        mutations = (
            lambda: self.run.update(head_branch='fork'),
            lambda: self.run.update(event='push'),
            lambda: self.run.update(run_attempt=2),
            lambda: self.run.update(display_title='LIVE-night-2026-11-12'),
            lambda: self.run.update(created_at='2026-11-11T08:50:03Z'),
            lambda: self.run.update(path='.github/workflows/other.yml'),
            lambda: self.run['head_repository'].update(full_name='someone/fork'),
            lambda: self.jobs['jobs'][0].update(status='in_progress'),
            lambda: self.jobs['jobs'][0].update(conclusion='success'),
            lambda: self.jobs['jobs'][0].update(steps=[]),
            lambda: self.jobs['jobs'][0]['steps'][0].update(conclusion='failure'),
            lambda: self.jobs['jobs'][0]['steps'][1].update(conclusion='success'),
        )
        for mutate in mutations:
            self.run, self.jobs = copy.deepcopy((original_run, original_jobs))
            mutate()
            self.assertEqual(self.exercise().post_count, 0)

    def test_wrong_workflow_context_and_incomplete_jobs_fail_closed(self):
        self.env['GITHUB_RUN_ID'] = str(self.run_id + 1)
        with self.assertRaisesRegex(ValueError, 'FAILED_LIVE_CONTEXT'):
            self.exercise()
        self.env['GITHUB_RUN_ID'] = str(self.run_id)
        self.jobs['total_count'] = 2
        with self.assertRaisesRegex(ValueError, 'FAILED_LIVE_JOBS_INCOMPLETE'):
            self.exercise()

    def test_actual_workflow_recovers_only_failed_first_attempt_live_after_dependency(self):
        from pathlib import Path
        import yaml
        workflow = yaml.safe_load((Path(__file__).resolve().parents[1] /
                                  '.github/workflows/g11-free-runner.yml').read_text())
        job = workflow['jobs']['recover-failed-live-continuation']
        self.assertEqual(job['needs'], 'run-private-runtime')
        for guard in ("always()", "!cancelled()", "needs.run-private-runtime.result == 'failure'",
                      "inputs.phase == 'predeadline'", "github.run_attempt == '1'",
                      "github.ref == 'refs/heads/main'", "github.event_name == 'workflow_dispatch'"):
            self.assertIn(guard, job['if'])
        self.assertEqual(job['permissions'], {'contents': 'read', 'actions': 'write'})
        self.assertLessEqual(job['timeout-minutes'], 3)
        text = str(job['steps'])
        self.assertNotIn('PRIVATE_SOURCE_REPO', text)
        self.assertNotIn('actions/cache', text)
        self.assertNotIn('g11-sync', text)


class SiteTransportTests(unittest.TestCase):
    def test_site_uses_existing_hash_verified_readback(self):
        import predeadline_watchdog_v1 as watchdog
        from unittest.mock import patch
        with patch('hot_delta_transport_v1.fetch', return_value=({'status': 'PASS'}, {}, b'{}')) as fetch:
            self.assertEqual(watchdog._get('https://g11-race-lab.higatatsunori2.chatgpt.site/api/g11-feed?date=2026-10-07'), {'status': 'PASS'})
            fetch.assert_called_once()

    def test_only_missing_day_is_recoverable_not_access_failure(self):
        import predeadline_watchdog_v1 as watchdog
        from unittest.mock import patch
        with patch('hot_delta_transport_v1.fetch', side_effect=CalledProcessError(22, 'curl')), patch.object(watchdog.Path, 'exists', return_value=True):
            for status in (403, 404):
                with patch.object(watchdog.Path, 'read_text', return_value=f'HTTP/2 {status}\n'):
                    with self.assertRaises(HTTPError if status == 404 else RuntimeError):
                        watchdog._get('https://g11-race-lab.higatatsunori2.chatgpt.site/api/g11-feed?date=2026-10-07')

    def test_network_timeout_never_reuses_stale_404_headers(self):
        import predeadline_watchdog_v1 as watchdog
        from unittest.mock import patch
        with patch('hot_delta_transport_v1.fetch', side_effect=CalledProcessError(28, 'curl')), \
             patch.object(watchdog.Path, 'exists', return_value=True), \
             patch.object(watchdog.Path, 'read_text', return_value='HTTP/2 404\n'):
            with self.assertRaisesRegex(RuntimeError, 'WATCHDOG_SITE_READBACK_FAILED'):
                watchdog._get('https://g11-race-lab.higatatsunori2.chatgpt.site/api/g11-feed?date=2026-10-07')

if __name__ == "__main__":
    unittest.main()



class DaytimeMissingMorningTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.fromisoformat('2026-10-22T09:00:00+09:00')
        self.env = {'GH_TOKEN':'test','GITHUB_REPOSITORY':'tatsuuut/-g11-official-data-relay',
                    'G11_APP_ORIGIN':'https://example.invalid','GITHUB_EVENT_NAME':'schedule'}
    def run_missing(self, feeds, runs):
        reads=iter(feeds)
        def get(url, token=None):
            if '/api/g11-feed' in url:
                value=next(reads)
                if isinstance(value, Exception): raise value
                return value
            return {'workflow_runs':runs}
        with mock.patch.dict('os.environ',self.env), mock.patch('predeadline_watchdog_v1._get',side_effect=get), mock.patch('predeadline_watchdog_v1._post') as post:
            main(self.now)
        return post
    def test_missing_feed_404_recovers_once_with_current_day_and_main(self):
        error=HTTPError('url',404,'missing',{},None)
        post=self.run_missing([error,error],[])
        self.assertEqual(post.call_count,1)
        self.assertEqual(post.call_args.args[2],{'ref':'main','inputs':{'phase':'same-day-rescue','operational_date':'2026-10-22'}})
    def test_active_or_feed_appearing_on_recheck_never_dispatches(self):
        self.assertEqual(self.run_missing([{}],[{'status':'queued'}]).call_count,0)
        self.assertEqual(self.run_missing([{},feed()],[]).call_count,0)
    def test_non404_errors_never_become_missing_morning(self):
        with self.assertRaises(HTTPError): self.run_missing([HTTPError('url',503,'unavailable',{},None)],[])
    def test_two_attempts_cooldown_and_history_truncation(self):
        from predeadline_watchdog_v1 import daytime_recovery_decision as decide_recovery
        row={'status':'completed','event':'workflow_dispatch','display_title':'LIVE-same-day-rescue-2026-10-22',
             'created_at':'2026-10-21T23:00:00Z','updated_at':'2026-10-21T23:59:00Z'}
        self.assertEqual(decide_recovery({},[row],self.now),'RESCUE_RETRY_COOLDOWN')
        self.assertEqual(decide_recovery({},[row,row],self.now),'RESCUE_RETRY_LIMIT')
        self.assertEqual(decide_recovery({},[row]*100,self.now),'RECOVERY_HISTORY_INCOMPLETE')
        row['updated_at']='2026-10-21T23:40:00Z'
        self.assertEqual(decide_recovery({},[row],self.now),'DISPATCH_SAME_DAY_RESCUE')
        self.assertEqual(decide_recovery({},[],self.now.replace(hour=22)),'OUTSIDE_RESCUE_WINDOW')
    def test_saved_rescue_is_monitored_without_canonical_promotion(self):
        f=feed();f.pop('canonical_authorities');f['counts']['formal']=0
        f['SNAPSHOT_CLASS']='SAME_DAY_RESCUE_BOUNDARY'
        f['same_day_rescue']={'operational_date_jst':DAY,'immutable':True,'canonical_morning_promoted':False,
                             'research_eligible':False,'same_day_results_used':False}
        self.assertEqual(_last_deadline(f,DAY).hour,22)
        f['same_day_rescue']['canonical_morning_promoted']=True
        with self.assertRaises(ValueError): _last_deadline(f,DAY)


class PredeadlineChainTests(unittest.TestCase):
    """Run the actual workflow shell against stale GitHub responses; no network."""
    def exercise(self, runs, jobs=None, heartbeat='CONTINUE', post_status=0, after_runs=None):
        import json
        import os
        from pathlib import Path
        import subprocess
        import sys
        import tempfile
        import textwrap
        source = (Path(__file__).resolve().parents[1] /
                  '.github/workflows/g11-free-runner.yml').read_text()
        step = source.split('        id: predeadline-chain\n', 1)[1].split('\n      - ', 1)[0]
        script = step.split('        run: ', 1)[1].strip()
        self.assertIn('scripts/warm_publication_orchestrator_v1.py chain', script)
        # Keep jq and the real shell control flow. Replace only external I/O
        # and the deliberate delay; POST is recorded rather than sent.
        stubs = '''
python3() {
  case "$1" in
    -S) command "$TEST_PYTHON" "$TEST_CHAIN_DRIVER" ;;
    scripts/dynamic_last_race_heartbeat.py) printf '%s\\n' "$TEST_HEARTBEAT" ;;
    scripts/critical_saved_publication_v1.py) printf '0\\n' ;;
    scripts/predeadline_dispatch_v1.py) command "$TEST_PYTHON" "$TEST_DISPATCH_DRIVER" "$@" ;;
    *) return 99 ;;
  esac
}
sleep() { :; }
curl() {
  case "$*" in
    *"-X POST"*) printf 'POST\\n' >> "$TEST_POSTS"; return "$TEST_POST_STATUS" ;;
    *"/jobs?"*) printf '%s' "$TEST_JOBS" ;;
    *) printf '%s' "$TEST_RUNS" ;;
  esac
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            posts = Path(tmp) / 'posts'
            driver = Path(tmp) / 'dispatch_driver.py'
            driver.write_text(textwrap.dedent('''\
                import json, os, sys
                from datetime import datetime
                from pathlib import Path
                from urllib.parse import parse_qs, urlsplit
                import predeadline_dispatch_v1 as live

                class FixedDatetime(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return datetime.fromisoformat(os.environ['OPERATIONAL_DATE'] + 'T12:00:00+09:00')

                class SchedulingClient:
                    def request(self, method, path, body=None):
                        if method == 'POST':
                            assert path == '/actions/workflows/g11-free-runner.yml/dispatches'
                            assert body == {'ref': 'main', 'inputs': {
                                'phase': 'predeadline', 'operational_date': os.environ['OPERATIONAL_DATE']}}
                            with open(os.environ['TEST_POSTS'], 'a') as handle:
                                handle.write('POST\\n')
                            if int(os.environ['TEST_POST_STATUS']):
                                raise live.ApiError(500)
                            return None
                        assert method == 'GET'
                        assert path.startswith('/actions/workflows/g11-free-runner.yml/runs?')
                        query = parse_qs(urlsplit(path).query)
                        rows = json.loads(os.environ['TEST_RUNS'])['workflow_runs']
                        if Path(os.environ['TEST_POSTS']).exists() and os.environ['TEST_AFTER_RUNS'] != 'null':
                            rows = json.loads(os.environ['TEST_AFTER_RUNS'])
                        rows = [r for r in rows if r['status'] == query['status'][0]]
                        page = int(query['page'][0])
                        return {'workflow_runs': rows[(page-1)*100:page*100], 'total_count': len(rows)}

                live.Client = lambda token: SchedulingClient()
                live.datetime = FixedDatetime
                live.dispatch.__kwdefaults__['sleep'] = lambda seconds: None
                sys.argv = sys.argv[1:]
                try:
                    live.main()
                except live.DispatchError as exc:
                    print('G11_SAFE_PREDEADLINE_DISPATCH=HELD REASON=' + str(exc))
                    raise SystemExit(1)
                '''))
            chain_driver = Path(tmp) / 'chain_driver.py'
            chain_driver.write_text(textwrap.dedent('''\
                import os, sys
                from unittest.mock import patch
                import warm_publication_orchestrator_v1 as warm
                actual_run = warm.subprocess.run
                def run(command, **kwargs):
                    assert command[1] == 'scripts/predeadline_dispatch_v1.py'
                    return actual_run([sys.executable, os.environ['TEST_DISPATCH_DRIVER'],
                                       *command[1:]], **kwargs)
                with patch('dynamic_last_race_heartbeat.decision', return_value=os.environ['TEST_HEARTBEAT']), \\
                     patch('critical_saved_publication_v1.continuation_delay', return_value=0), \\
                     patch.object(warm, 'read', return_value={}), \\
                     patch.object(warm.time, 'sleep'), \\
                     patch.object(warm.subprocess, 'run', side_effect=run):
                    warm.chain(os.environ['OPERATIONAL_DATE'])
                '''))
            env = dict(os.environ, GH_TOKEN='test', GITHUB_RUN_ID='39915815315',
                       GITHUB_RUN_NUMBER='200', GITHUB_REPOSITORY='tatsuuut/-g11-official-data-relay',
                       GITHUB_REF='refs/heads/main', TEST_PYTHON=sys.executable,
                       TEST_DISPATCH_DRIVER=str(driver),
                       TEST_CHAIN_DRIVER=str(chain_driver), GITHUB_OUTPUT=str(Path(tmp)/'output'),
                       PYTHONPATH=str(Path(__file__).resolve().parent),
                       OPERATIONAL_DATE='2026-10-23', TEST_HEARTBEAT=heartbeat,
                       TEST_POST_STATUS=str(post_status), TEST_POSTS=str(posts),
                       TEST_AFTER_RUNS=json.dumps(after_runs),
                       TEST_RUNS=json.dumps({'workflow_runs': runs}),
                       TEST_JOBS=json.dumps({'jobs': jobs or []}))
            result = subprocess.run(['bash', '-c', stubs + script], env=env,
                                    capture_output=True, text=True, timeout=10)
            return result, posts.read_text().count('POST') if posts.exists() else 0

    def run_row(self, number, day='2026-10-23'):
        return {'id': 39915815315 + number - 200, 'run_number': number,
                'head_branch': 'main', 'event': 'workflow_dispatch',
                'status': 'in_progress', 'display_title': 'LIVE-predeadline-' + day}

    def job(self, day='2026-10-23'):
        return {'name': 'LIVE-predeadline-' + day, 'status': 'in_progress'}

    def test_observed_stale_predecessor_cannot_end_chain(self):
        result, posts = self.exercise([self.run_row(199), self.run_row(200)], [self.job()])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(posts, 1)
        self.assertIn('DISPATCH_ACCEPTED', result.stdout)
        self.assertNotIn('DEFER_', result.stdout)

    def test_newer_live_successor_prevents_duplicate(self):
        result, posts = self.exercise([self.run_row(201)], [self.job()])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(posts, 0)
        self.assertIn('EXISTING_ACTIVE', result.stdout)

    def test_newer_successor_before_job_allocation_prevents_duplicate(self):
        result, posts = self.exercise([self.run_row(201)])
        self.assertEqual(posts, 0)
        self.assertIn('EXISTING_ACTIVE', result.stdout)

    def test_wrong_day_or_branch_cannot_own_current_continuation(self):
        for row, jobs in [(self.run_row(201, '2026-10-22'), [self.job('2026-10-22')]),
                          (dict(self.run_row(201), head_branch='experiment'), [self.job()])]:
            result, posts = self.exercise([row], jobs)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(posts, 1)

    def test_last_deadline_and_closed_window_never_dispatch(self):
        for heartbeat in ('HANDOFF', 'RESCUE_HANDOFF', 'OUTSIDE_WINDOW'):
            result, posts = self.exercise([], heartbeat=heartbeat)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(posts, 0)

    def test_persistent_dispatch_failure_is_bounded_and_not_reported_accepted(self):
        result, posts = self.exercise([], post_status=22)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(posts, 3)
        self.assertIn('DISPATCH_RETRY_EXHAUSTED', result.stdout)
        self.assertNotIn('DISPATCH_ACCEPTED', result.stdout)

    def test_ambiguous_dispatch_acceptance_is_reconciled_without_reposting(self):
        result, posts = self.exercise([], post_status=22, after_runs=[self.run_row(201)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(posts, 1)
        self.assertIn('ACCEPTED_AFTER_AMBIGUOUS_RESPONSE', result.stdout)


class PushRoutingTests(unittest.TestCase):
    def route(self, hour, event='push', message='runtime repair', phase='', schedule=''):
        import os
        from pathlib import Path
        import subprocess
        import tempfile
        import textwrap
        source = (Path(__file__).resolve().parents[1] /
                  '.github/workflows/g11-free-runner.yml').read_text()
        step = source.split('        id: scheduled\n', 1)[1].split(
            '\n      - ', 1)[0]
        script = textwrap.dedent(step.split('        run: |\n', 1)[1])
        stubs = '''
date() {
  case "$*" in
    +%H) printf '%s' "$TEST_HOUR" ;;
    +%M) printf '24' ;;
    +%H%M) printf '%02d24' "$TEST_HOUR" ;;
    +%FT%T) printf '2026-10-24T%02d:24:00' "$TEST_HOUR" ;;
    *yesterday*) printf '2026-10-23' ;;
    *) printf '2026-10-24' ;;
  esac
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'output'
            env = dict(os.environ, TEST_HOUR=str(hour), EVENT_NAME=event,
                       COMMIT_MESSAGE=message, REQUESTED_PHASE=phase,
                       REQUESTED_DATE='', SCHEDULE_EXPRESSION=schedule,
                       GITHUB_OUTPUT=str(out))
            r = subprocess.run(['bash', '-c', stubs + script], env=env,
                               capture_output=True, text=True, timeout=10)
            self.assertEqual(r.returncode, 0, r.stderr)
            return dict(line.split('=', 1) for line in out.read_text().splitlines())

    def test_midnight_push_is_validation_only_and_daytime_push_still_captures(self):
        for hour in (0, 1, 2, 7, 23):
            self.assertEqual(self.route(hour)['phase'], 'dry-run')
        for hour in (8, 16, 22):
            self.assertEqual(self.route(hour)['phase'], 'predeadline')

    def test_explicit_recovery_and_regular_schedule_keep_their_contract(self):
        self.assertEqual(self.route(0, message='[night-current] repair')['phase'], 'night')
        self.assertEqual(self.route(6, message='[morning-current] repair')['phase'], 'morning')
        self.assertEqual(self.route(6, event='schedule', schedule='*/5 18-21 * * *')['phase'], 'morning')
        self.assertEqual(self.route(8, event='schedule', schedule='*/5 23 * * *')['phase'], 'predeadline')
        self.assertEqual(self.route(0, event='workflow_dispatch', phase='night')['phase'], 'night')

