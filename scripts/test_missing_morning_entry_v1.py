"""Cold CLI entry through the real retained relay package and authority gate.

Private source is supplied externally and hash checked, never copied here.
The public main, compatibility context, typed scope, package __init__, native
bootstrap and daily authority all run unchanged. Parser work, legacy runtime
hooks and the phase body after admission are explicit non-network doubles.
"""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime
import importlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import daily_predeadline_authority_recovery_v1 as live
import missing_morning_rescue_v1 as missing
import rescue_night_result_parser_v1 as parser
from test_missing_morning_parent_fixture import (
    AUTHORITY_PATH, BASE_KEY, DAY, OFFICIAL_PATH, RESCUE_PATH, SOURCE,
    build_parent_state, digest, load_store_initializer, put,
)

SOURCE_ROOT = os.environ.get("G11_SAVED_PROJECTION_SOURCE_ROOT", "")
INIT_PATH = "g11/relay/__init__.py"
BOOTSTRAP_PATH = "g11/relay/bootstrap_v1.py"
PINNED = {
    INIT_PATH: "1f0d4a9ccfb0c4509c9f19fae7e63aa33c7506857efd964e7dbce275fa50aaaa",
    BOOTSTRAP_PATH: "3e77f2b2fd6c5aad7f9e08b537eba2d4de19aef46b96bad45dac303b40d4630a",
}


@unittest.skipUnless(SOURCE_ROOT, "supply exact external G11_SAVED_PROJECTION_SOURCE_ROOT")
class ColdMissingMorningEntryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.state = self.root / "state"
        self.now = datetime.fromisoformat(DAY + "T11:40:00+09:00")
        self.phase_calls = []
        self.legacy_calls = []
        for active in (
            patch.object(missing, "clock", side_effect=lambda: self.now),
            patch.object(live, "clock", side_effect=lambda: self.now),
            patch.object(sys, "dont_write_bytecode", True),
            patch.dict(os.environ, {"G11_MISSING_MORNING_RESCUE": "true",
                "G11_MISSING_MORNING_APPROVED_SOURCE_SHA": SOURCE,
                "GITHUB_EVENT_NAME": "workflow_dispatch", "G11_RELAY_NOW_JST": ""}),
        ):
            active.start(); self.addCleanup(active.stop)
        external = Path(SOURCE_ROOT).resolve()
        extras = {name: (external / name).read_bytes() for name in PINNED}
        self.assertEqual({name: digest(raw) for name, raw in extras.items()}, PINNED)
        self.fixture = build_parent_state(self.state,
            Path(os.environ.get("G11_AUTHORITY_TEST_MODULE", str(external / AUTHORITY_PATH))),
            rescue_module_path=Path(os.environ.get("G11_RESCUE_TEST_MODULE", str(external / RESCUE_PATH))),
            official_module_path=Path(os.environ.get("G11_OFFICIAL_TEST_MODULE", str(external / OFFICIAL_PATH))),
            extra_source_files=extras)
        missing.preserve_previous_night(self.state, DAY, BASE_KEY, SOURCE)
        for name in ("snapshots", "responses"):
            shutil.rmtree(self.state / "store" / name)
        put(self.state, "relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False})
        self.source = self.root / "restored-runtime"
        missing.restore_source(self.state, DAY, self.source)
        self._install_runtime_doubles()
        previous = deepcopy(self.fixture["feed"])
        previous["transport"] = {"canonical_feed_sha256": self.fixture["checkpoint"]["feed_sha256"]}
        with patch("predeadline_watchdog_v1._get", side_effect=[previous,
                HTTPError("synthetic-test", 404, "absent", {}, None)]):
            self.cert = missing.freeze(self.state, DAY, SOURCE, self.source)
        put(self.state, "rescue/feed.json", {"synthetic_test_only": True})
        # Saved continuation must not depend on initial bootstrap permission.
        os.environ["G11_MISSING_MORNING_RESCUE"] = "false"
        os.environ["G11_MISSING_MORNING_APPROVED_SOURCE_SHA"] = ""
        self.prior_cwd = Path.cwd()
        os.chdir(self.source)
        self.addCleanup(os.chdir, self.prior_cwd)
        self.argv_patch = patch.object(sys, "argv", ["entry-test"])
        self.argv_patch.start(); self.addCleanup(self.argv_patch.stop)
        self.path_patch = patch.object(sys, "path", [str(self.source), *sys.path])
        self.path_patch.start(); self.addCleanup(self.path_patch.stop)
        self.output = self.root / "feed.json"
        self.before = self._inventory()

    def _install_runtime_doubles(self):
        # Remove every preloaded private package so ordinary Python import
        # executes the hash-verified __init__ with the real CLI arguments.
        modules = patch.dict(sys.modules)
        modules.start(); self.addCleanup(modules.stop)
        for name in list(sys.modules):
            if name == "g11" or name.startswith("g11."):
                del sys.modules[name]
        for name in ("g11", "g11.canonical"):
            package = types.ModuleType(name)
            package.__path__ = [str(self.source / name.replace(".", "/"))]
            sys.modules[name] = package
        official = load_store_initializer(self.source / OFFICIAL_PATH)
        official.__name__ = "g11.canonical.official_pipeline"
        official.parse_result_text = lambda *_args, **_kwargs: []
        official.parse_schedule_text = lambda *_args, **_kwargs: []
        official.FORMAL_GATE = types.SimpleNamespace(build_canonical_official_morning_input=lambda value: value)
        official.FORMAL_ADAPTER = types.SimpleNamespace(verify_formal_p3_invocation=lambda *_args, **_kwargs: None)
        official.CanonicalRunner = type("SyntheticUnusedRunner", (), {"run_morning": lambda *_args, **_kwargs: None})
        official._night_sg_race_keys_from_saved_b = lambda *_args, **_kwargs: set()
        sys.modules[official.__name__] = official
        sys.modules["g11.canonical"].official_pipeline = official
        self.official = official
        self.relay_body = types.ModuleType("g11.relay.v1")
        self.relay_body._display_research = lambda *_args, **_kwargs: (None, {})
        self.original_display = self.relay_body._display_research
        sys.modules[self.relay_body.__name__] = self.relay_body

        def unused_hook():
            self.legacy_calls.append(list(sys.argv))
            self.assertEqual(len(sys.argv), 1, "typed import must not invoke a legacy CLI")
            return False

        for name, error, hook in (
            ("rescue_entry_v2", "RescueError", "maybe_run_cli_rescue"),
            ("rescue_night_v1", "RescueNightError", "maybe_run_cli_rescue_night"),
            ("rescue_night_recovery_v1", "RescueNightRecoveryError", "maybe_run_historical_republish"),
        ):
            module = types.ModuleType("g11.relay." + name)
            setattr(module, error, type(error, (RuntimeError,), {}))
            setattr(module, hook, unused_hook)
            if name == "rescue_night_recovery_v1":
                module.install_nonresearch_feed_patch = lambda: None
            sys.modules[module.__name__] = module
        # Keep the real compatibility context and its optional-display import.
        # These parser adapters would only affect acquisition, excluded here.
        for active in (
            patch('missing_morning_live_capture_v1.capture_scope',
                side_effect=lambda *_args, **_kwargs: nullcontext(lambda *_a, **_k: None)),
            patch("morning_race_isolation_v1.adapted_morning", side_effect=lambda obj, _parser: obj.CanonicalRunner.run_morning),
            patch("morning_race_isolation_v1.adapted_night_binding", side_effect=lambda obj, _parser: obj._night_sg_race_keys_from_saved_b),
            patch("morning_race_isolation_v1.adapted_schedule", side_effect=lambda obj: obj.parse_schedule_text),
            patch("racer_period_source_v1.adapted_period_morning", side_effect=lambda _obj, function: function),
            patch.object(parser, "morning_metadata_bridge", side_effect=lambda gate: gate.build_canonical_official_morning_input),
            patch.object(parser, "invocation_receipt_bridge", side_effect=lambda function, _admitted: function),
        ):
            active.start(); self.addCleanup(active.stop)

    def _inventory(self):
        return {str(path.relative_to(self.root)): digest(path.read_bytes())
                for path in self.root.rglob("*") if path.is_file()}

    def _arguments(self, phase):
        return ["daily_predeadline_authority_recovery_v1.py", phase,
            "--phase", phase, "--operational-date", DAY,
            "--state-root", str(self.state), "--feed-output", str(self.output),
            "--public-run-id", "47468130065", "--app-origin", missing.SITE]

    def _admitted_body(self, phase, *args):
        self.assertEqual(args[:2], (self.state, DAY))
        self.assertEqual(sys.argv, self._arguments(phase)[0:1] + self._arguments(phase)[2:])
        package = sys.modules["g11.relay"]
        self.assertEqual(Path(package.__file__).resolve(), self.source / INIT_PATH)
        bootstrap = sys.modules["g11.relay.bootstrap_v1"]
        self.assertEqual(Path(bootstrap.__file__).resolve(), self.source / BOOTSTRAP_PATH)
        self.assertFalse(package.use_daily_authority)
        daily = importlib.import_module("g11.relay.daily_runtime_authority_v1")
        recovery = importlib.import_module("g11.relay.delayed_morning_recovery_v1")
        self.assertEqual(recovery.verify_boundary(self.state / "rescue", DAY), self.cert)
        self.assertEqual(daily.load(self.state / "rescue", DAY), self.cert)
        self.assertEqual(live.certificate(self.state, DAY,
            allow_night_rollover=phase == "night"), self.cert)
        self.phase_calls.append(phase)
        return None

    def _invoke(self, phase, *, fail_body=False):
        self.assertNotIn("g11.relay", sys.modules)
        sys.argv = self._arguments(phase)
        def body(*args, **kwargs):
            if phase == 'predeadline':
                self.assertTrue(callable(kwargs.get('capture')))
            result = self._admitted_body(phase, *args)
            if fail_body:
                raise RuntimeError("SYNTHETIC_PHASE_BODY_FAILURE")
            return result
        name = "_run_delayed_predeadline" if phase == "predeadline" else "_run_delayed_night"
        with patch.object(live, name, side_effect=body):
            return live.main()

    def _assert_restored(self, phase):
        self.assertEqual(sys.argv, self._arguments(phase)[0:1] + self._arguments(phase)[2:])
        self.assertIs(self.relay_body._display_research, self.original_display)
        self.assertEqual(self._inventory(), self.before)
        self.assertFalse((self.state / "daily-runtime" / DAY).exists())
        recovery = importlib.import_module("g11.relay.delayed_morning_recovery_v1")
        self.assertEqual(recovery.freeze.__name__, "freeze")
        self.assertEqual(recovery.verify_boundary.__name__, "verify_boundary")
        self.assertEqual(Path(recovery.verify_boundary.__code__.co_filename).resolve(), self.source / RESCUE_PATH)
        # No lasting rescue bypass in either retained native authority reader.
        with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_FILE_MISSING"):
            recovery.verify_boundary(self.state / "rescue", DAY)
        daily = importlib.import_module("g11.relay.daily_runtime_authority_v1")
        with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_FILE_MISSING"):
            daily.verify_runtime(self.state, DAY, self.source)

    def test_cold_predeadline_main_enters_typed_scope_before_real_compatibility(self):
        self.assertEqual(self._invoke("predeadline"), 0)
        self.assertEqual(self.phase_calls, ["predeadline"])
        self.assertEqual(len(self.legacy_calls), 3)
        self._assert_restored("predeadline")

    def test_original_compatibility_before_typed_scope_reproduces_observed_failure(self):
        # This is the former main's exact order after it removed the mode:
        # enter compatibility first, then call run() and its typed scope.
        # The genuine cold package gate must fail before run() is reachable.
        sys.argv = self._arguments("predeadline")[0:1] + self._arguments("predeadline")[2:]
        original_argv = sys.argv
        with self.assertRaisesRegex(SystemExit,
                "G11_RELAY_AUTHORITY_BOOTSTRAP_FAILED:DAILY_AUTHORITY_FILE_MISSING"):
            with parser.official_input_compatibility():
                self.fail("old entry unexpectedly passed the native CLI gate")
        self.assertIs(sys.argv, original_argv)
        self.assertNotIn("g11.relay", sys.modules)
        self.assertEqual(self.phase_calls, [])
        self.assertEqual(self.legacy_calls, [])
        self.assertIs(self.relay_body._display_research, self.original_display)
        self.assertEqual(self._inventory(), self.before)
        self.assertEqual(missing.verify_boundary(self.state / "rescue", DAY,
            source_root=self.source), self.cert)

    def test_cold_night_main_keeps_native_authority_and_result_scope(self):
        self.now = datetime.fromisoformat(DAY + "T23:00:00+09:00")
        self.assertEqual(self._invoke("night"), 0)
        self.assertEqual(self.phase_calls, ["night"])
        self._assert_restored("night")

    def test_cold_next_day_night_replay_is_bounded_before_two(self):
        self.now = datetime.fromisoformat("2026-12-06T01:00:00+09:00")
        self.assertEqual(self._invoke("night"), 0)
        self._assert_restored("night")

    def test_next_day_night_at_two_rejects_before_private_import(self):
        self.now = datetime.fromisoformat("2026-12-06T02:00:00+09:00")
        with self.assertRaises(RuntimeError):
            self._invoke("night")
        self.assertNotIn("g11.relay", sys.modules)
        self.assertEqual(self.phase_calls, [])
        self.assertEqual(sys.argv, self._arguments("night")[0:1] + self._arguments("night")[2:])
        self.assertEqual(self._inventory(), self.before)

    def test_ordinary_missing_authority_still_fails_at_exact_native_package_gate(self):
        (self.state / "rescue/boundary.json").unlink()
        before = self._inventory()
        with self.assertRaisesRegex(SystemExit,
                "G11_RELAY_AUTHORITY_BOOTSTRAP_FAILED:DAILY_AUTHORITY_FILE_MISSING"):
            self._invoke("predeadline")
        self.assertNotIn("g11.relay", sys.modules)
        self.assertEqual(self.phase_calls, [])
        self.assertEqual(self.legacy_calls, [])
        self.assertEqual(self._inventory(), before)

    def test_bad_parent_rejects_before_private_package_import(self):
        model = self.state / "store" / self.fixture["model_name"]
        model.write_bytes(b"SYNTHETIC MODEL TAMPER")
        before = self._inventory()
        with self.assertRaisesRegex(RuntimeError, "CURRENT_MODELS_CHANGED"):
            self._invoke("predeadline")
        self.assertNotIn("g11.relay", sys.modules)
        self.assertEqual(self.legacy_calls, [])
        self.assertEqual(self.phase_calls, [])
        self.assertEqual(sys.argv, self._arguments("predeadline")[0:1] + self._arguments("predeadline")[2:])
        self.assertEqual(self._inventory(), before)

    def test_phase_exception_restores_argv_native_verifier_and_compatibility(self):
        with self.assertRaisesRegex(RuntimeError, "SYNTHETIC_PHASE_BODY_FAILURE"):
            self._invoke("predeadline", fail_body=True)
        self._assert_restored("predeadline")

    def test_cold_import_exception_restores_production_arguments(self):
        module = sys.modules["g11.relay.rescue_entry_v2"]
        with patch.object(module, "maybe_run_cli_rescue", side_effect=RuntimeError("SYNTHETIC_IMPORT_FAILURE")):
            with self.assertRaisesRegex(RuntimeError, "SYNTHETIC_IMPORT_FAILURE"):
                self._invoke("predeadline")
        self.assertNotIn("g11.relay", sys.modules)
        self.assertEqual(sys.argv, self._arguments("predeadline")[0:1] + self._arguments("predeadline")[2:])
        self.assertEqual(self.phase_calls, [])
        self.assertEqual(self._inventory(), self.before)


if __name__ == "__main__":
    unittest.main()
