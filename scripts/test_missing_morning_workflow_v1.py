"""Exercise workflow routing and persistence gates without external actions."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.load((ROOT / ".github/workflows/g11-free-runner.yml").read_text(),
                     Loader=yaml.BaseLoader)
JOB = WORKFLOW["jobs"]["run-private-runtime"]
STEPS = JOB["steps"]
ACTION = yaml.load((ROOT / ".github/actions/g11-publication-checkpoint/action.yml").read_text(),
                   Loader=yaml.BaseLoader)


def step(identity):
    return next(row for row in STEPS if identity in (row.get("id"), row.get("name")))


def evaluate(expression, values, *, cancelled=False, previous_success=True):
    """Evaluate the small GHA expression subset used by these selected gates."""
    wrapped = re.fullmatch(r"\s*\$\{\{(.*?)\}\}\s*", expression, re.S)
    expression = wrapped.group(1) if wrapped else expression
    expression = re.sub(
        r"\b(?:steps|env|inputs|github)(?:\.[A-Za-z0-9_-]+)+",
        lambda match: repr(values.get(match.group(), "")), expression)
    expression = re.sub(r"!(?!=)", " not ", expression.replace("&&", " and ").replace("||", " or "))
    return eval(expression.strip(), {"__builtins__": {}}, {
        "always": lambda: True, "cancelled": lambda: cancelled,
        "success": lambda: previous_success, "failure": lambda: not previous_success,
        "contains": lambda haystack, needle: needle in haystack,
        "hashFiles": lambda _path: values.get("feed_exists", "synthetic-feed-hash"),
        "true": True, "false": False,
    })


def permitted(identity, values, *, cancelled=False, previous_success=True):
    expression = step(identity).get("if", "success()")
    # GitHub inserts success() when there is no explicit status function.
    implicit = bool(re.search(r"\b(?:always|cancelled|success|failure)\s*\(", expression))
    return (implicit or previous_success) and bool(evaluate(
        expression, values, cancelled=cancelled, previous_success=previous_success))


def render(script, values):
    return re.sub(r"\$\{\{(.*?)\}\}", lambda match: str(evaluate(match.group(1), values)),
                  script, flags=re.S)


def context(phase="same-day-rescue", *, typed=True, day="2026-12-05"):
    continuation = typed and phase in ("predeadline", "night")
    return {
        "steps.scheduled.outputs.phase": phase,
        "steps.scheduled.outputs.operational_date": day,
        "steps.due.outputs.phase": phase,
        "steps.due.outputs.operational_date": day,
        "steps.authority.outcome": "success",
        "steps.authority.outputs.missing_morning_parent": "true" if typed else "",
        "steps.authority.outputs.frozen": "true",
        "steps.authority.outputs.rescue_bootstrap": "true" if continuation else "",
        "steps.authority.outputs.d16": "true" if continuation else "",
        "steps.critical.outputs.rescue": "true" if continuation else "",
        "steps.runtime.outcome": "success",
        "steps.publication-state-verified.outputs.ready": "true",
        "steps.publish.outcome": "success",
        "steps.readback.outcome": "success",
        "steps.delivery-state.outputs.ready": "true",
        "steps.missing-morning-delivery.outputs.full-ready": "true",
        "steps.night-ready.outputs.allowed": "true",
        "steps.deme-source.outcome": "skipped",
        "steps.deme-live.outcome": "skipped",
        "steps.checkpoint-choice.outputs.cache_key": "synthetic-exact-full-key",
        "github.event_name": "workflow_dispatch",
        "inputs.phase": phase,
        "inputs.operational_date": day,
        "inputs.missing_morning_parent": typed,
    }


class MissingMorningWorkflowTests(unittest.TestCase):
    def shell(self, script, values, *, selected="exact", restored="exact"):
        """Run real workflow shell branches with Python/gh replaced by call spies."""
        with tempfile.TemporaryDirectory() as directory:
            calls = Path(directory) / "calls"
            spies = (
                'python3() { printf "python3 %s\\n" "$*" >> "$G11_WORKFLOW_TEST_CALLS"; }\n'
                'gh() { printf "gh %s\\n" "$*" >> "$G11_WORKFLOW_TEST_CALLS"; }\n'
            )
            result = subprocess.run(["bash", "-eu", "-c", spies + render(script, values)],
                cwd=directory, env={"PATH": os.environ["PATH"],
                    "G11_WORKFLOW_TEST_CALLS": str(calls),
                    "SELECTED_CHECKPOINT": selected, "RESTORED_CHECKPOINT": restored},
                text=True, capture_output=True, timeout=5)
            return result, calls.read_text().splitlines() if calls.exists() else []

    def test_incident_opt_in_cannot_enable_other_days_phases_or_events(self):
        expression = JOB["env"]["G11_MISSING_MORNING_RESCUE"]
        values = context()
        self.assertEqual(evaluate(expression, values), "true")
        for key, value in (
            ("inputs.operational_date", "2026-12-06"), ("inputs.phase", "predeadline"),
            ("inputs.phase", "night"), ("inputs.missing_morning_parent", False),
            ("github.event_name", "schedule"), ("github.event_name", "push"),
        ):
            with self.subTest(key=key, value=value):
                self.assertEqual(evaluate(expression, {**values, key: value}), "false")

    def test_early_exact_restore_remains_before_decryption_and_dec5_dispatch_waits(self):
        self.assertLess(STEPS.index(step("prewarm")),
                        STEPS.index(step("Decrypt and validate restored state")))
        script = step("prewarm")["run"]
        for selected, restored in (("exact", "different"), ("", "")):
            result, calls = self.shell(script, context("predeadline"),
                                       selected=selected, restored=restored)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls, [])
        result, calls = self.shell(script, context("predeadline"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])
        self.assertIn("G11_SELECTED_CHECKPOINT_RESTORED=PASS", result.stdout)
        self.assertIn("DEFER_UNTIL_AUTHORITY_ROUTE", result.stdout)

    def test_other_days_keep_existing_early_prewarm_timing(self):
        for day in ("2026-12-04", "2026-12-06", "2027-01-01"):
            values = context("predeadline", typed=False, day=day)
            result, calls = self.shell(step("prewarm")["run"], values)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(calls), 1)
            self.assertIn("--day " + day + " --phase predeadline --prewarm", calls[0])
            self.assertFalse(permitted("deferred-prewarm", values))

    def test_dec5_deferred_prewarm_requires_verified_nonrescue_route(self):
        self.assertLess(STEPS.index(step("authority")), STEPS.index(step("deferred-prewarm")))
        self.assertLess(STEPS.index(step("deferred-prewarm")), STEPS.index(step("critical")))
        values = context("predeadline", typed=False)
        self.assertTrue(permitted("deferred-prewarm", values))
        result, calls = self.shell(step("deferred-prewarm")["run"], values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 1)
        for changes in (
            {"steps.authority.outputs.missing_morning_parent": "true"},
            {"steps.authority.outcome": "failure"},
            {"steps.authority.outcome": "skipped"},
            {"steps.checkpoint-choice.outputs.cache_key": ""},
        ):
            self.assertFalse(permitted("deferred-prewarm", {**values, **changes}))
        self.assertFalse(permitted("deferred-prewarm", values, previous_success=False))
        typed = context("predeadline")
        typed["inputs.missing_morning_parent"] = False
        self.assertFalse(permitted("deferred-prewarm", typed))
        expression = step("critical-save")["with"]["prewarm"]
        for early, late, expected in (("sent", "", "sent"), ("", "sent", "sent"),
                                     ("", "attempted", "attempted"), ("", "", "")):
            self.assertEqual(evaluate(expression, {
                "steps.prewarm.outputs.status": early,
                "steps.deferred-prewarm.outputs.status": late}), expected)

    def test_typed_delivery_save_is_exclusive_and_ordinary_full_path_has_no_wild_arguments(self):
        saved = step("missing-morning-delivery")
        self.assertEqual(saved["uses"], "./.github/actions/g11-rescue-checkpoint")
        self.assertEqual(set(saved["with"]), {"cache-key", "rescue-day", "stage", "encryption-secret"})
        self.assertEqual(saved["with"]["stage"], "post")
        typed_action = yaml.load((ROOT / ".github/actions/g11-rescue-checkpoint/action.yml").read_text(),
                                 Loader=yaml.BaseLoader)
        self.assertEqual(typed_action["inputs"]["rescue-day"]["default"], "")
        full = next(row for row in typed_action["runs"]["steps"] if row.get("id") == "full")
        self.assertEqual(full["uses"], "./.github/actions/g11-publication-checkpoint")
        self.assertEqual(set(full["with"]), {"cache-key", "warm-day"})
        for name, value in (("allow-compact", "false"), ("encrypt-full", "false"),
                            ("wild4-day", ""), ("warm-day", "")):
            self.assertEqual(ACTION["inputs"][name]["default"], value)
        for phase in ("same-day-rescue", "predeadline", "night"):
            for typed in (False, True):
                values = context(phase, typed=typed)
                self.assertEqual(permitted("missing-morning-delivery", values), typed)
                self.assertEqual(permitted("Save state", values), not typed)
                values["steps.delivery-state.outputs.ready"] = "false"
                self.assertFalse(permitted("missing-morning-delivery", values))
                self.assertFalse(permitted("Save state", values))
        self.assertFalse(permitted("missing-morning-delivery", context(), cancelled=True))

    def test_first_live_requires_every_successful_saved_publication_gate(self):
        values = context()
        self.assertTrue(permitted("missing-morning-first-live", values))
        for key in ("steps.runtime.outcome", "steps.publish.outcome", "steps.readback.outcome"):
            for value in ("failure", "skipped", ""):
                self.assertFalse(permitted("missing-morning-first-live", {**values, key: value}))
        for key in ("steps.authority.outputs.missing_morning_parent",
                    "steps.publication-state-verified.outputs.ready",
                    "steps.delivery-state.outputs.ready",
                    "steps.missing-morning-delivery.outputs.full-ready"):
            for value in ("false", ""):
                self.assertFalse(permitted("missing-morning-first-live", {**values, key: value}))
        for phase in ("morning", "predeadline", "night", "dry-run"):
            self.assertFalse(permitted("missing-morning-first-live", context(phase)))
        self.assertFalse(permitted("missing-morning-first-live", values, cancelled=True))
        for prior in ("runtime", "publication-state-verified", "publish", "delivery-state",
                      "missing-morning-delivery", "readback"):
            self.assertLess(STEPS.index(step(prior)), STEPS.index(step("missing-morning-first-live")))

    def test_initial_live_and_night_cannot_enter_ordinary_research(self):
        guarded = ("Read back verified WILD BET bootstrap evidence",
                   "Verify encrypted WILD CURRENT app projection", "Read sealed M1 NIGHT",
                   "P3 research source", "P3 research update",
                   "P3 research update after LIVE publication", "WILD4 shadow")
        for phase in ("same-day-rescue", "predeadline", "night"):
            values = context(phase)
            for identity in guarded:
                with self.subTest(phase=phase, step=identity):
                    self.assertFalse(permitted(identity, values))
        # The exact typed exclusions must preserve the ordinary routes.
        morning = context("morning", typed=False)
        for identity in guarded[:2] + ("P3 research source",):
            self.assertTrue(permitted(identity, morning))
        night = context("night", typed=False)
        self.assertTrue(permitted("Read sealed M1 NIGHT", night))
        self.assertTrue(permitted("WILD4 shadow", night))

    def test_delivery_wild4_fallback_never_dispatches_for_saved_typed_live(self):
        script = next(line for line in step("delivery-state")["run"].splitlines()
                      if "gh workflow run g11-morning-odds-footprint-4bet-shadow-v1.yml" in line)
        for typed, phase, needed, expected_calls in (
            (True, "predeadline", "", 0), (True, "predeadline", "true", 0),
            (False, "predeadline", "", 1), (False, "predeadline", "false", 0),
            (False, "night", "", 0),
        ):
            values = context(phase, typed=typed)
            values["steps.wild4-followup.outputs.needed"] = needed
            result, calls = self.shell(script, values)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(calls), expected_calls)

    def test_typed_runtime_failure_is_reported_after_salvage_and_never_optional(self):
        failure = "Propagate private runtime failure after state checkpoint"
        optional = "Classify optional PREDEADLINE relay failure"
        self.assertEqual(step("runtime")["continue-on-error"], "true")
        for phase in ("predeadline", "night", "morning"):
            for typed in (False, True):
                for outcome in ("success", "failure", "skipped"):
                    values = {**context(phase, typed=typed), "steps.runtime.outcome": outcome}
                    with self.subTest(phase=phase, typed=typed, outcome=outcome):
                        self.assertEqual(permitted(failure, values, previous_success=False),
                            outcome == "failure" and (phase != "predeadline" or typed))
                        self.assertEqual(permitted(optional, values, previous_success=False),
                            outcome == "failure" and phase == "predeadline" and not typed)
        failed = {**context("predeadline"), "steps.runtime.outcome": "failure",
                  "steps.encrypt-state.outputs.ready": "true"}
        self.assertTrue(permitted("encrypt-state", failed, previous_success=False))
        self.assertTrue(permitted("Save only encrypted runtime state", failed, previous_success=False))
        for salvage in ("encrypt-state", "Save only encrypted runtime state"):
            self.assertLess(STEPS.index(step(salvage)), STEPS.index(step(failure)))
        result, calls = self.shell(step(failure)["run"], failed)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(calls, [])
        normal = {**context("predeadline", typed=False), "steps.runtime.outcome": "failure"}
        result, calls = self.shell(step(optional)["run"], normal)
        self.assertEqual(result.returncode, 0)
        self.assertIn("CRITICAL_CHECKPOINT_RETAINED", result.stdout)


if __name__ == "__main__":
    unittest.main()
