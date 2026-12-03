"""Protect real morning/validation work while skipping explicitly black days."""
from contextlib import redirect_stdout
from datetime import datetime
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import excluded_operational_day_v1 as scope


class DayScopeTests(unittest.TestCase):
    def at(self, time, *, environment=None, check=None):
        environment = {"EVENT_NAME": "schedule"} if environment is None else environment
        return scope.evaluate(environment, now=datetime.fromisoformat(time), check=check)

    def test_scheduled_daytime_skips_only_confirmed_black_date(self):
        check = Mock(return_value=True)
        value = self.at("2026-12-02T16:00:00+09:00", check=check)
        self.assertTrue(value["skip"])
        check.assert_called_once_with(scope.ORIGIN, "2026-12-02")
        self.assertEqual(value["reason"], "CONFIRMED_NO_CANONICAL_MORNING")

    def test_scheduled_night_rollover_uses_previous_operational_day(self):
        check = Mock(return_value=True)
        self.assertTrue(self.at("2026-12-03T01:59:59+09:00", check=check)["skip"])
        check.assert_called_once_with(scope.ORIGIN, "2026-12-02")

    def test_scheduled_utc_clock_is_converted_to_jst_before_rollover(self):
        check = Mock(return_value=True)
        self.at("2026-12-02T15:30:00+00:00", check=check)
        check.assert_called_once_with(scope.ORIGIN, "2026-12-02")

    def test_current_morning_window_never_checks_or_skips(self):
        for time in ("02:00:00", "02:14:59", "02:15:00", "07:59:59"):
            for env in ({"EVENT_NAME": "schedule"},
                        {"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": "predeadline"}):
                with self.subTest(time=time, env=env):
                    check = Mock(return_value=True)
                    self.assertFalse(self.at("2026-12-02T" + time + "+09:00",
                        environment=env, check=check)["skip"])
                    check.assert_not_called()

    def test_first_new_morning_window_skips_early_runs_before_restore(self):
        for env in ({"EVENT_NAME": "schedule"},
                    {"EVENT_NAME": "push", "COMMIT_MESSAGE": "[morning-current]"},
                    {"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": "auto"},
                    {"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": "morning"}):
            check = Mock()
            result = self.at("2026-12-04T06:19:59+09:00", environment=env, check=check)
            self.assertEqual(result, {"skip": True, "reason": "BEFORE_MORNING_START"})
            self.assertFalse(self.at("2026-12-04T06:20:00+09:00", environment=env, check=check)["skip"])
            check.assert_not_called()

    def test_previous_night_and_unrelated_dispatch_keep_their_existing_routes(self):
        check = Mock(return_value=False)
        self.at("2026-12-04T01:30:00+09:00", check=check)
        check.assert_called_once_with(scope.ORIGIN, "2026-12-03")
        for phase in ("night", "predeadline", "dry-run"):
            env = {"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": phase}
            self.assertFalse(self.at("2026-12-04T03:00:00+09:00", environment=env, check=check)["skip"])

    def test_eight_oclock_begins_daytime_preflight(self):
        check = Mock(return_value=True)
        self.assertTrue(self.at("2026-12-02T08:00:00+09:00", check=check)["skip"])
        check.assert_called_once()

    def test_explicit_historical_night_does_not_block_todays_morning(self):
        check = Mock(return_value=True)
        env = {"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": "night", "REQUESTED_DATE": "2026-12-01"}
        self.assertTrue(self.at("2026-12-03T03:00:00+09:00", environment=env, check=check)["skip"])
        check.assert_called_once_with(scope.ORIGIN, "2026-12-01")

    def test_all_allowed_explicit_phases_preserve_manual_date(self):
        for phase in scope.EXPLICIT_PHASES:
            check = Mock(return_value=True)
            env = {"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": phase,
                   "REQUESTED_DATE": "2026-11-30"}
            self.assertTrue(self.at("2026-12-02T16:00:00+09:00", environment=env, check=check)["skip"])
            check.assert_called_once_with(scope.ORIGIN, "2026-11-30")

    def test_validation_pushes_dry_run_and_morning_never_check(self):
        for env in ({"EVENT_NAME": "push", "COMMIT_MESSAGE": "[daily-runtime-freeze] fix"},
                    {"EVENT_NAME": "push", "COMMIT_MESSAGE": "validation-only"},
                    {"EVENT_NAME": "push", "COMMIT_MESSAGE": "[predeadline-current]"},
                    *({"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": phase}
                      for phase in ("dry-run", "morning", "night-transport", "repair-20260928", ""))):
            check = Mock(return_value=True)
            self.assertFalse(self.at("2026-12-02T16:00:00+09:00", environment=env, check=check)["skip"])
            check.assert_not_called()

    def test_bad_dates_cannot_reach_url_lookup(self):
        for day in ("2026-12-02&date=2026-12-01", "2026-02-30", "20261202", "../../2026-12-02", "２０２６-12-02", "2026-12-2", "2026-12-02\n"):
            check = Mock(return_value=True)
            env = {"EVENT_NAME": "workflow_dispatch", "REQUESTED_PHASE": "night", "REQUESTED_DATE": day}
            self.assertFalse(self.at("2026-12-02T16:00:00+09:00", environment=env, check=check)["skip"])
            check.assert_not_called()

    def test_unverified_or_failed_lookup_keeps_native_runtime_gates(self):
        for check in (Mock(return_value=False), Mock(return_value=None), Mock(return_value="true"),
                      Mock(side_effect=OSError("unreachable")), Mock(side_effect=ValueError("invalid payload"))):
            self.assertFalse(self.at("2026-12-02T16:00:00+09:00", check=check)["skip"])

    def test_scheduled_inputs_cannot_override_current_operational_date(self):
        check = Mock(return_value=True)
        env = {"EVENT_NAME": "schedule", "REQUESTED_DATE": "2026-11-30"}
        self.at("2026-12-02T16:00:00+09:00", environment=env, check=check)
        check.assert_called_once_with(scope.ORIGIN, "2026-12-02")

    def test_cli_sets_explicit_skip_output_and_returns_success(self):
        for skip in (True, False):
            with self.subTest(skip=skip), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "outputs"
                with patch.dict(os.environ, GITHUB_OUTPUT=str(output)), \
                        patch.object(scope, "evaluate", return_value={"skip": skip}), \
                        redirect_stdout(io.StringIO()):
                    scope.main()
                self.assertEqual(output.read_text(), "skip=" + str(skip).lower() + "\n")


if __name__ == "__main__":
    unittest.main()
