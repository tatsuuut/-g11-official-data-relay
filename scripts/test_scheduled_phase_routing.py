"""Run the production shell resolver against delayed cron and day boundaries."""
import os
import ast
import re
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/g11-free-runner.yml"
MORNING_CRONS = ("20-55/5 21 * * *", "15-55/5 17 * * *", "*/5 18-21 * * *", "0-5/5 22 * * *")
DAY_CRONS = ("*/5 23 * * *", "*/5 0-11 * * *", "0-55/5 0-11 * * *", "0-10/5 12 * * *")


def production_resolver():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    step = workflow.split("      - name: Resolve the bounded phase and race day\n", 1)[1]
    step = step.split("\n      - name:", 1)[0]
    return textwrap.dedent(step.split("        run: |\n", 1)[1])


class ScheduledPhaseRoutingTests(unittest.TestCase):
    def resolve(self, at, *, event="schedule", cron=MORNING_CRONS[-1],
                phase="", day="", commit="", succeeds=True):
        # Only the clock is replaced. The workflow's actual shell, input checks,
        # operational-date rollover and GITHUB_OUTPUT are executed unchanged.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            date_command = root / "date"
            date_command.write_text(textwrap.dedent("""\
                #!/usr/bin/env python3
                from datetime import datetime, timedelta
                import os
                import sys
                current = datetime.fromisoformat(os.environ["G11_TEST_NOW"])
                arguments = sys.argv[1:]
                if arguments == ["--date=yesterday", "+%F"]:
                    current -= timedelta(days=1)
                elif len(arguments) != 1:
                    raise SystemExit("unexpected date arguments")
                requested = arguments[-1]
                formats = {"+%H": "%H", "+%M": "%M", "+%H%M": "%H%M", "+%F": "%Y-%m-%d",
                           "+%FT%T": "%Y-%m-%dT%H:%M:%S"}
                if requested not in formats:
                    raise SystemExit("unexpected date format")
                print(current.strftime(formats[requested]))
                """), encoding="utf-8")
            date_command.chmod(0o700)
            output = root / "outputs"
            environment = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"],
                TZ="Asia/Tokyo", G11_TEST_NOW=at, GITHUB_OUTPUT=str(output),
                GITHUB_WORKSPACE=str(ROOT),
                EVENT_NAME=event, SCHEDULE_EXPRESSION=cron, REQUESTED_PHASE=phase,
                REQUESTED_DATE=day, COMMIT_MESSAGE=commit)
            result = subprocess.run(["bash", "-e", "-o", "pipefail"],
                input=production_resolver(), env=environment, cwd=root,
                text=True, capture_output=True, timeout=10)
            if not succeeds:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(output.exists())
                return None
            self.assertEqual(result.returncode, 0, result.stderr)
            return dict(line.split("=", 1) for line in output.read_text().splitlines())

    def assert_route(self, at, expected_phase, expected_day="2026-11-01", **kwargs):
        self.assertEqual(self.resolve(at, **kwargs), {
            "phase": expected_phase, "operational_date": expected_day})

    def test_delayed_morning_crons_use_the_live_lane_at_naruto_incident_time(self):
        for cron in MORNING_CRONS:
            with self.subTest(cron=cron):
                self.assert_route("2026-11-01T09:45:00+09:00", "predeadline", cron=cron)

    def test_new_morning_window_and_saved_checkpoint_selection(self):
        for clock in ("06:20:00", "06:59:59", "07:09:00"):
            for event, phase in (("schedule", ""), ("workflow_dispatch", "auto"),
                                 ("workflow_dispatch", "morning")):
                with self.subTest(clock=clock, event=event, phase=phase):
                    self.assert_route("2026-12-04T" + clock + "+09:00", "morning", "2026-12-04",
                                      event=event, phase=phase)
        for options in ({"event": "schedule"},
                        {"event": "workflow_dispatch", "phase": "auto"},
                        {"event": "workflow_dispatch", "phase": "morning"},
                        {"event": "push", "commit": "[morning-current]"}):
            self.resolve("2026-12-04T06:19:59+09:00", succeeds=False, **options)
        self.assert_route("2026-12-04T01:59:00+09:00", "night", "2026-12-03")
        self.assert_route("2026-12-04T08:00:00+09:00", "predeadline", "2026-12-04")
        crons = re.findall(r'^    - cron: "(.+)"$', WORKFLOW.read_text(), re.MULTILINE)
        self.assertIn("20-55/5 21 * * *", crons)
        self.assertNotIn("15-55/5 17 * * *", crons)
        self.assertNotIn("*/5 18-21 * * *", crons)

    def test_schedule_only_validation_push_cannot_start_live_operations(self):
        self.assert_route("2026-12-03T10:00:00+09:00", "dry-run", "2026-12-03",
                          event="push", commit="[daily-runtime-freeze] schedule only")
        watchdog = (WORKFLOW.parent / "g11-predeadline-critical-watchdog.yml").read_text()
        inspect = watchdog.split("  inspect:", 1)[1].split("    concurrency:", 1)[0]
        arm = watchdog.split("  arm-first-race:", 1)[1].split("    concurrency:", 1)[0]
        self.assertIn("!(github.event_name == 'push' && contains(github.event.head_commit.message, '[daily-runtime-freeze]'))", inspect)
        self.assertIn("!(github.event.workflow_run.event == 'push' && contains(github.event.workflow_run.head_commit.message, '[daily-runtime-freeze]'))", arm)

    def test_current_morning_window_wins_over_every_recognized_cron(self):
        for clock in ("02:15:00", "07:59:59"):
            for cron in MORNING_CRONS + DAY_CRONS:
                with self.subTest(clock=clock, cron=cron):
                    self.assert_route(f"2026-11-01T{clock}+09:00", "morning", cron=cron)

    def test_eight_oclock_is_predeadline_including_delayed_morning_crons(self):
        for cron in MORNING_CRONS + DAY_CRONS:
            with self.subTest(cron=cron):
                self.assert_route("2026-11-01T08:00:00+09:00", "predeadline", cron=cron)

    def test_daytime_schedule_keeps_normal_and_late_race_continuation(self):
        for clock in ("12:00:00", "21:10:00", "21:59:59"):
            for cron in MORNING_CRONS + DAY_CRONS:
                with self.subTest(clock=clock, cron=cron):
                    self.assert_route(f"2026-11-01T{clock}+09:00", "predeadline", cron=cron)

    def test_after_midnight_scheduled_runs_settle_the_previous_operational_date(self):
        for clock in ("00:00:00", "01:03:00", "01:59:59"):
            for cron in MORNING_CRONS + DAY_CRONS:
                with self.subTest(clock=clock, cron=cron):
                    self.assert_route(f"2026-11-01T{clock}+09:00", "night", "2026-10-31", cron=cron)

    def test_early_rollover_preserves_current_date_cron_policy(self):
        for clock, day in (("02:00:00", "2026-11-01"), ("02:14:59", "2026-11-01")):
            for cron in MORNING_CRONS + DAY_CRONS:
                with self.subTest(clock=clock, cron=cron):
                    phase = "morning" if cron in MORNING_CRONS else "predeadline"
                    self.assert_route(f"2026-11-01T{clock}+09:00", phase, day, cron=cron)

    def test_late_hours_preserve_policy_without_imposing_a_fixed_night_start(self):
        # Saved race deadlines can extend past 22:00; this daytime hotfix must
        # not change the verified last-race NIGHT dispatcher or LIVE heartbeat.
        for clock in ("22:00:00", "23:59:59"):
            for cron in MORNING_CRONS + DAY_CRONS:
                with self.subTest(clock=clock, cron=cron):
                    phase = "morning" if cron in MORNING_CRONS else "predeadline"
                    self.assert_route(f"2026-11-01T{clock}+09:00", phase, cron=cron)

    def test_yesterdays_daytime_cron_at_next_morning_targets_current_day(self):
        for cron in DAY_CRONS:
            with self.subTest(cron=cron):
                self.assert_route("2026-11-02T02:15:00+09:00", "morning", "2026-11-02", cron=cron)

    def test_unknown_cron_does_not_gain_daytime_authority(self):
        self.assert_route("2026-11-01T09:45:00+09:00", "auto", cron="unrecognized")

    def test_explicit_manual_phase_and_date_are_preserved(self):
        for phase in ("morning", "predeadline", "night", "dry-run", "auto", "same-day-rescue"):
            with self.subTest(phase=phase):
                self.assert_route("2026-11-01T09:45:00+09:00", phase, "2026-10-31",
                    event="workflow_dispatch", cron="", phase=phase, day="2026-10-31")
        self.assert_route("2026-11-01T09:45:00+09:00", "dry-run", event="workflow_dispatch", cron="")

    def test_night_transport_stays_scoped_to_the_existing_historical_date(self):
        self.assert_route("2026-11-01T09:45:00+09:00", "night", "2026-10-13",
            event="workflow_dispatch", cron="", phase="night-transport", day="2026-10-13")
        self.resolve("2026-11-01T09:45:00+09:00", event="workflow_dispatch", cron="",
            phase="night-transport", day="2026-10-31", succeeds=False)

    def test_manual_invalid_phase_and_date_remain_rejected(self):
        for phase, day in (("unsafe", "2026-11-01"), ("night", "2026-02-30"),
                           ("night", "20261101")):
            with self.subTest(phase=phase, day=day):
                self.resolve("2026-11-01T09:45:00+09:00", event="workflow_dispatch", cron="",
                    phase=phase, day=day, succeeds=False)

    def test_predeadline_dispatches_reconcile_before_retries(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        for name, mode in (
            ("Keep the predeadline relay alive between delayed cron starts", "continuation"),
            ("Bootstrap PREDEADLINE after a verified public MORNING", "bootstrap"),
        ):
            with self.subTest(step=name):
                step = workflow.split(f"      - name: {name}\n",1)[1].split("\n      - name:",1)[0]
                if mode == "bootstrap":
                    self.assertIn("run: bash scripts/bootstrap_after_morning.sh", step)
                    step += (WORKFLOW.parents[2] / "scripts/bootstrap_after_morning.sh").read_text()
                    self.assertIn('python3 scripts/predeadline_dispatch_v1.py',step)
                    self.assertIn('--mode '+mode,step)
                else:
                    self.assertIn('scripts/warm_publication_orchestrator_v1.py chain', step)
                    source = (ROOT / 'scripts/warm_publication_orchestrator_v1.py').read_text()
                    chain = next(node for node in ast.parse(source).body
                                 if isinstance(node, ast.FunctionDef) and node.name == 'chain')
                    dispatch = next(node for node in ast.walk(chain)
                        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == 'subprocess'
                        and node.func.attr == 'run')
                    argv = dispatch.args[0].elts
                    self.assertEqual([ast.literal_eval(argv[i]) for i in (1, 2, 4, 5)],
                                     ['scripts/predeadline_dispatch_v1.py', '--day', '--mode', mode])
                    self.assertEqual(argv[3].id, 'day')
                    self.assertTrue(any(item.arg == 'check' and ast.literal_eval(item.value) is True
                                        for item in dispatch.keywords))
                    step += ast.get_source_segment(source, chain)
                self.assertNotIn('-X POST',step)

    def test_live_rerun_cannot_reuse_runtime_cache_identity(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("!(github.event_name == 'workflow_dispatch' && inputs.phase == 'predeadline' && github.run_attempt != '1')",workflow)
        retry=re.split(r'\n  [A-Za-z0-9_-]+:\n',workflow.split('  reroute-predeadline-rerun:\n',1)[1],maxsplit=1)[0]
        self.assertIn('--mode rerun',retry)
        self.assertIn("github.run_attempt != '1'",retry)
        self.assertNotIn('.relay-state',retry)
        self.assertNotIn('actions/cache',retry)
        self.assertIn('cancel-in-progress: false',workflow)

    def test_other_predeadline_reruns_fail_before_state_restore(self):
        workflow=WORKFLOW.read_text(encoding="utf-8")
        guard=workflow.index('      - name: Reject reused PREDEADLINE cache identity')
        restore=workflow.index('      - name: Restore only encrypted runtime state')
        self.assertLess(guard,restore)
        end=workflow.index('      - name: Select newest same-day persisted checkpoint')
        self.assertIn("steps.scheduled.outputs.phase == 'predeadline'",workflow[guard:end])
        self.assertIn('exit 1',workflow[guard:end])

    def test_existing_explicit_push_recovery_routes_are_preserved(self):
        for commit, phase in (("[morning-current]", "morning"),
                              ("[night-current]", "night"),
                              ("[daily-runtime-freeze]", "dry-run")):
            with self.subTest(commit=commit):
                self.assert_route("2026-11-01T09:45:00+09:00", phase,
                    event="push", cron="", commit=commit)


if __name__ == "__main__":
    unittest.main()
