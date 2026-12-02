"""Exercise promotion of retained failed state without production IO."""
import hashlib
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import checkpoint_authority_eligibility_v1 as gate
from daily_runtime_bootstrap_v1 import canonical, retained_module, MODULE_PATH

DAY = "2026-12-02"


class EligibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "state"
        self.state.mkdir()
        self.owner = {"operational_date_jst": DAY, "immutable": True,
                      "authority_sha256": "a" * 64}
        self.metadata = {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False}
        self.write("relay-state.json", self.metadata)
        self.impl = SimpleNamespace(load=Mock(return_value=self.owner),
            json_file=lambda p: json.loads(p.read_bytes()),
            bindings=Mock(return_value=[]), lock_inventory=Mock(return_value={}),
            verify_locks=Mock())

    def write(self, name, value):
        path = self.state / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(canonical(value))
        return path

    def run_gate(self):
        return gate.eligible(self.state, DAY, load_retained=lambda *a: self.impl)

    def test_failed_morning_with_frozen_authority_is_retained_without_success_claim(self):
        before = {p: p.read_bytes() for p in self.state.rglob("*") if p.is_file()}
        value = self.run_gate()
        self.assertTrue(value["ready"])
        self.assertFalse(value["morning_complete"])
        self.assertFalse(value["operation_success_proven"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.state.rglob("*") if p.is_file()})

    def test_valid_failed_live_retains_new_bound_locks(self):
        self.metadata["MORNING_COMPLETE"] = True
        self.write("relay-state.json", self.metadata)
        self.impl.bindings.return_value = [{"existing": "binding"}]
        self.assertTrue(self.run_gate()["ready"])
        self.assertEqual([((self.state, DAY, phase), {"exact": True})
                          for phase in ("MORNING", "PREDEADLINE")],
                         [(c.args, c.kwargs) for c in self.impl.verify_locks.call_args_list])

    def test_completed_morning_before_first_live_requires_only_morning_binding(self):
        self.write("relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": True})
        self.impl.bindings.side_effect = lambda state, day, phase: (
            [{"existing": "morning binding"}] if phase == "MORNING" else [])
        self.assertTrue(self.run_gate()["ready"])
        self.impl.verify_locks.assert_called_once_with(self.state, DAY, "MORNING", exact=True)
        self.impl.lock_inventory.assert_called_once_with(self.state / "store", DAY, "PREDEADLINE")

    def test_missing_current_authority_cannot_promote_old_day_state(self):
        with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_UNKNOWN"):
            gate.eligible(self.state, DAY)

    def test_foreign_authority_or_state_never_promotes(self):
        self.owner["operational_date_jst"] = "2026-12-01"
        with self.assertRaisesRegex(RuntimeError, "DAY_BINDING"):
            self.run_gate()
        self.owner["operational_date_jst"] = DAY
        self.write("relay-state.json", {"OPERATIONAL_DATE_JST": "2026-12-01"})
        with self.assertRaisesRegex(RuntimeError, "STATE_DAY"):
            self.run_gate()

    def test_unsealed_prediction_and_false_complete_flag_are_rejected(self):
        self.impl.lock_inventory.return_value = {"snapshot.json": "b" * 64}
        with self.assertRaisesRegex(RuntimeError, "UNBOUND_MORNING"):
            self.run_gate()
        self.impl.lock_inventory.return_value = {}
        self.write("relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": True})
        with self.assertRaisesRegex(RuntimeError, "MISSING_MORNING_BINDING"):
            self.run_gate()

    def test_existing_lock_mismatch_stops_before_ready(self):
        self.impl.bindings.return_value = [{"existing": "binding"}]
        self.impl.verify_locks.side_effect = RuntimeError("DAILY_MORNING_LOCK_MISMATCH")
        with self.assertRaisesRegex(RuntimeError, "LOCK_MISMATCH"):
            self.run_gate()

    def test_rescue_remains_separate_and_requires_existing_certificate(self):
        self.write("rescue/boundary.json", {"not": "sufficient"})
        verify = Mock(side_effect=RuntimeError("DELAYED_LIVE:CERTIFICATE"))
        with self.assertRaisesRegex(RuntimeError, "CERTIFICATE"):
            gate.eligible(self.state, DAY, load_retained=lambda *a: self.impl,
                          verify_rescue=verify)
        verify.assert_called_once_with(self.state, DAY, allow_night_rollover=True)
        self.impl.verify_locks.assert_not_called()

    def test_existing_loader_rejects_tampered_source_archive_and_self_hash(self):
        # A deliberately tiny non-predictive module exercises the real public
        # archive/hash loader; no private authority implementation is copied.
        code = b"def load(state, day): return {}\n"
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            entry = tarfile.TarInfo(MODULE_PATH)
            entry.size = len(code)
            archive.addfile(entry, io.BytesIO(code))
        raw = stream.getvalue()
        digest = hashlib.sha256(raw).hexdigest()
        name = "source-" + digest + ".tgz"
        value = {"schema": "G11_DAILY_RUNTIME_AUTHORITY_V1", "immutable": True,
                 "operational_date_jst": DAY, "source_archive": name,
                 "source_archive_sha256": digest,
                 "source_files": {MODULE_PATH: hashlib.sha256(code).hexdigest()}}
        value["authority_sha256"] = hashlib.sha256(canonical(value)).hexdigest()
        owner = self.write("daily-runtime/" + DAY + "/authority.json", value)
        source = owner.parent / name
        source.write_bytes(raw)
        self.assertTrue(hasattr(retained_module(self.state, DAY), "load"))
        source.write_bytes(raw + b"corrupt")
        with self.assertRaisesRegex(RuntimeError, "SOURCE_ARCHIVE_SHA_MISMATCH"):
            retained_module(self.state, DAY)
        source.write_bytes(raw)
        value["immutable"] = False
        owner.write_bytes(canonical(value))
        with self.assertRaisesRegex(RuntimeError, "AUTHORITY_SHA_MISMATCH"):
            retained_module(self.state, DAY)

    def test_cli_does_not_open_the_enclosing_encryption_step_output(self):
        output = Path(self.temp.name) / "step-outputs"
        with patch.dict(os.environ, GITHUB_OUTPUT=str(output)), \
                patch("sys.argv", ["gate", "--state-root", str(self.state), "--day", DAY]), \
                patch.object(gate, "eligible", return_value={"ready": True}), \
                redirect_stdout(io.StringIO()):
            gate.main()
        self.assertFalse(output.exists())


@unittest.skipUnless(os.environ.get("G11_AUTHORITY_TEST_MODULE"),
                     "set G11_AUTHORITY_TEST_MODULE to the private authority file")
class RetainedAuthorityIntegrationTests(unittest.TestCase):
    """Use the real retained implementation with entirely synthetic records.

    The private source stays external to this repository. It is only placed in
    a disposable test archive, as the production bootstrap would retain it.
    No predictor, create/seal function, official request, or production state
    is involved.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "state"
        self.state.mkdir()
        raw_module = Path(os.environ["G11_AUTHORITY_TEST_MODULE"]).read_bytes()
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            member = tarfile.TarInfo(MODULE_PATH)
            member.size = len(raw_module)
            archive.addfile(member, io.BytesIO(raw_module))
        archive_bytes = stream.getvalue()
        archive_sha = hashlib.sha256(archive_bytes).hexdigest()
        archive_name = "source-" + archive_sha + ".tgz"
        models = {"g11/true-ai-models/fixture.bin": hashlib.sha256(b"synthetic model").hexdigest()}
        self.owner = {"schema": "G11_DAILY_RUNTIME_AUTHORITY_V1", "immutable": True,
            "operational_date_jst": DAY, "runtime_source_sha": "b" * 40,
            "source_archive": archive_name, "source_archive_sha256": archive_sha,
            "source_files": {MODULE_PATH: hashlib.sha256(raw_module).hexdigest()},
            "model_files": models,
            "model_set_sha256": hashlib.sha256(canonical(models)).hexdigest(),
            **{key: {"source_sha": "b" * 40} for key in ("p3", "abeken_v53", "wild", "true_ai")}}
        self.owner["authority_sha256"] = hashlib.sha256(canonical(self.owner)).hexdigest()
        self.put("daily-runtime/" + DAY + "/" + archive_name, archive_bytes)
        self.put("daily-runtime/" + DAY + "/authority.json", canonical(self.owner))
        self.put("store/g11/true-ai-models/fixture.bin", b"synthetic model")
        self.put("relay-state.json", canonical({"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": True}))
        self.morning = "snapshots/morning/workbook-projection.json"
        self.put("store/" + self.morning, canonical({"test_fixture": True}))
        self.bind("MORNING", [self.morning])

    def put(self, name, raw):
        target = self.state / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)

    def bind(self, phase, names):
        value = {"schema": "G11_DAILY_PHASE_AUTHORITY_BINDING_V1",
            "authority_sha256": self.owner["authority_sha256"],
            "runtime_source_sha": self.owner["runtime_source_sha"],
            "operational_date_jst": DAY, "phase": phase, "executed": True,
            "lock_files": {name: hashlib.sha256((self.state / "store" / name).read_bytes()).hexdigest()
                           for name in names}}
        digest = hashlib.sha256(canonical(value)).hexdigest()
        value["binding_sha256"] = digest
        self.put("daily-runtime/" + DAY + "/bindings/" + phase + "/" + digest + ".json",
                 canonical(value))

    def assert_read_only(self, action):
        before = {p.relative_to(self.state): p.read_bytes() for p in self.state.rglob("*") if p.is_file()}
        try:
            return action()
        finally:
            self.assertEqual(before, {p.relative_to(self.state): p.read_bytes()
                                      for p in self.state.rglob("*") if p.is_file()})

    def test_real_module_accepts_completed_morning_before_first_live(self):
        value = self.assert_read_only(lambda: gate.eligible(self.state, DAY))
        self.assertTrue(value["ready"])
        self.assertTrue(value["morning_complete"])
        self.assertFalse(value["operation_success_proven"])

    def test_real_module_preserves_existing_bound_live_from_a_failed_job(self):
        name = "snapshots/predeadline/fixture.json"
        self.put("store/" + name, canonical({"test_fixture": "bound live"}))
        self.bind("PREDEADLINE", [name])
        self.assertTrue(self.assert_read_only(lambda: gate.eligible(self.state, DAY))["ready"])

    def test_real_module_rejects_unbound_live_and_changed_saved_morning(self):
        self.put("store/snapshots/predeadline/fixture.json", canonical({"test_fixture": "unbound"}))
        with self.assertRaisesRegex(RuntimeError, "UNBOUND_PREDEADLINE"):
            self.assert_read_only(lambda: gate.eligible(self.state, DAY))
        (self.state / "store/snapshots/predeadline/fixture.json").unlink()
        self.put("store/" + self.morning, canonical({"test_fixture": "tampered"}))
        with self.assertRaisesRegex(RuntimeError, "MORNING_LOCK_MISMATCH"):
            self.assert_read_only(lambda: gate.eligible(self.state, DAY))


if __name__ == "__main__":
    unittest.main()
