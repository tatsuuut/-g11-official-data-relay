"""Exact cache selection, authenticated extraction and retained-verifier audit.

Set G11_AUTHORITY_TEST_MODULE to the actual d82 private authority module for the
positive trust-chain test. That source is never copied into this public repo.
The integration fixture is synthetic; it is not evidence of production recovery.
"""
from datetime import datetime
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

import audit_missing_morning_parent_v1 as audit
import missing_morning_rescue_v1 as recovery
from test_missing_morning_parent_fixture import (
    BASE_KEY, PARENT_DAY, SOURCE, build_parent_state, canonical, signed,
)

NOW = datetime.fromisoformat("2026-12-05T09:00:00+09:00")
CACHE_ID = 11584163501
CACHE_SIZE = 4089752816
MODULE_PATH = os.environ.get("G11_AUTHORITY_TEST_MODULE", "")


def selection():
    return {"parent_day": PARENT_DAY, "expected_source_sha": SOURCE,
            "cache_key": BASE_KEY, "cache_id": CACHE_ID, "cache_size": CACHE_SIZE}


def environment(root):
    return {"GITHUB_REPOSITORY": audit.REPOSITORY, "GITHUB_REF": "refs/heads/main",
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_OUTPUT": str(root / "output"), "RUNNER_TEMP": str(root),
            "SELECTED_CHECKPOINT": BASE_KEY, "RESTORED_CHECKPOINT": BASE_KEY,
            "RESTORED_HIT": "true", "G11_PRIVATE_REPO_TOKEN": "synthetic-test-secret"}


class ExactCacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.env = patch.dict(os.environ, environment(self.root), clear=True)
        self.env.start(); self.addCleanup(self.env.stop)
        self.row = {"id": CACHE_ID, "key": BASE_KEY, "ref": "refs/heads/main",
                    "size_in_bytes": CACHE_SIZE}

    def select(self, rows, total=None):
        response = types.SimpleNamespace(returncode=0, stdout=json.dumps({
            "actions_caches": rows, "total_count": len(rows) if total is None else total}))
        with patch.object(audit.subprocess, "run", return_value=response) as call:
            result = audit.select_checkpoint(selection())
        self.assertEqual(call.call_args.args[0][:2], ["gh", "api"])
        self.assertIn(BASE_KEY, call.call_args.args[0][2])
        return result

    def test_exact_observed_cache_is_selected_even_with_checkpoint_sibling(self):
        sibling = {**self.row, "key": BASE_KEY + "-1-checkpoint", "id": 11584048685,
                   "size_in_bytes": 4089751874}
        result = self.select([sibling, self.row])
        self.assertEqual(result["cache_id"], CACHE_ID)
        self.assertEqual((self.root / "output").read_text(), "cache_key=" + BASE_KEY + "\n")

    def test_prefix_sibling_cannot_replace_absent_exact_cache(self):
        with self.assertRaisesRegex(RuntimeError, "EXACT_CACHE_UNAVAILABLE"):
            self.select([{**self.row, "key": BASE_KEY + "-1-checkpoint"}])
        self.assertFalse((self.root / "output").exists())

    def test_changed_id_size_ref_duplicate_or_incomplete_metadata_is_rejected(self):
        for rows, total, error in (
            ([{**self.row, "id": CACHE_ID + 1}], 1, "IDENTITY_MISMATCH"),
            ([{**self.row, "size_in_bytes": CACHE_SIZE + 1}], 1, "IDENTITY_MISMATCH"),
            ([{**self.row, "ref": "refs/heads/unreviewed"}], 1, "UNAVAILABLE"),
            ([self.row, self.row], 2, "AMBIGUOUS"),
            ([self.row], 2, "METADATA_INCOMPLETE"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(RuntimeError, error):
                self.select(rows, total)

    def test_nonmanual_nonmain_and_replayed_attempt_never_read_cache_metadata(self):
        for change in ({"GITHUB_EVENT_NAME": "push"}, {"GITHUB_RUN_ATTEMPT": "2"},
                       {"GITHUB_REF": "refs/heads/research"}, {"GITHUB_REPOSITORY": "someone/fork"}):
            with self.subTest(change=change), patch.dict(os.environ, change), \
                    patch.object(audit.subprocess, "run") as call, \
                    self.assertRaisesRegex(RuntimeError, "MANUAL_MAIN_FIRST_ATTEMPT"):
                audit.select_checkpoint(selection())
            call.assert_not_called()

    def test_scope_rejects_old_day_unpinned_source_and_fallback_key(self):
        fake_clock = types.SimpleNamespace(now=lambda _: NOW)
        good = [PARENT_DAY, SOURCE, BASE_KEY, CACHE_ID, CACHE_SIZE]
        with patch.object(audit, "datetime", fake_clock):
            self.assertEqual(audit.scope(*good), selection())
            for index, value in ((0, "2026-12-03"), (1, "main"), (2, BASE_KEY + "-"),
                                 (3, 0), (4, True)):
                args = list(good); args[index] = value
                with self.subTest(index=index), self.assertRaises(RuntimeError):
                    audit.scope(*args)
            with patch.dict(os.environ, {"G11_RELAY_NOW_JST": NOW.isoformat()}), \
                    self.assertRaisesRegex(RuntimeError, "CLOCK_OVERRIDE"):
                audit.scope(*good)


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.env = patch.dict(os.environ, environment(self.root), clear=False)
        self.env.start(); self.addCleanup(self.env.stop)
        self.cipher = self.root / "state.tgz.gpg"
        self.cipher.write_bytes(b"synthetic-cipher")
        self.destination = self.root / "disposable-state"

    def test_partial_or_fallback_restore_cannot_be_decrypted(self):
        for change in ({"RESTORED_CHECKPOINT": BASE_KEY + "-1-checkpoint"},
                       {"RESTORED_HIT": "false"}):
            with self.subTest(change=change), patch.dict(os.environ, change), \
                    patch.object(audit.subprocess, "run") as call, self.assertRaises(RuntimeError):
                audit.extract_checkpoint(self.cipher, self.destination, selection())
            call.assert_not_called()

    def test_failed_authentication_never_extracts_and_removes_partial_plaintext(self):
        archive = self.root / audit.ARCHIVE_NAME
        def failed(*args, **kwargs):
            archive.write_bytes(b"unauthenticated plaintext")
            return types.SimpleNamespace(returncode=2)
        with patch.object(audit.subprocess, "run", side_effect=failed), \
                patch("extract_runtime_state_v1.extract_complete_state") as extract, \
                self.assertRaisesRegex(RuntimeError, "AUTHENTICATION_FAILED"):
            audit.extract_checkpoint(self.cipher, self.destination, selection())
        extract.assert_not_called()
        self.assertFalse(archive.exists())
        self.assertFalse(self.destination.exists())

    def test_changed_extractor_cannot_decrypt(self):
        with patch.object(audit, "EXTRACT_HELPER_SHA", "0" * 64), \
                patch.object(audit.subprocess, "run") as call, \
                self.assertRaisesRegex(RuntimeError, "EXTRACTION_HELPER_HASH"):
            audit.extract_checkpoint(self.cipher, self.destination, selection())
        call.assert_not_called()

    @unittest.skipUnless(shutil.which("gpg"), "GPG required for authenticated extraction integration")
    def test_authenticated_complete_extraction_preserves_previous_day_bytes(self):
        home = self.root / "gnupg"; home.mkdir(mode=0o700)
        archive = self.root / "input.tgz"
        content = {"relay-state.json": canonical({"OPERATIONAL_DATE_JST": PARENT_DAY,
                    "MORNING_COMPLETE": True}), "store/snapshots/morning/original.json": b"original-lock\n"}
        with tarfile.open(archive, "w:gz") as handle:
            for name, raw in content.items():
                item = tarfile.TarInfo(name); item.size = len(raw)
                handle.addfile(item, io.BytesIO(raw))
        with patch.dict(os.environ, {"GNUPGHOME": str(home)}):
            encrypted = subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                            "--symmetric", "--cipher-algo", "AES256", "--output", str(self.cipher), str(archive)],
                           input=b"synthetic-test-secret\n", capture_output=True, check=False, timeout=30)
            if encrypted.returncode and b"failed to start gpg-agent" in encrypted.stderr:
                self.skipTest("Local GPG agent unavailable; runner authentication remains mandatory")
            encrypted.check_returncode()
            result = audit.extract_checkpoint(self.cipher, self.destination, selection())
        self.assertEqual(result["status"], "PARENT_EXTRACTED_WITHOUT_RESET")
        self.assertEqual({p.relative_to(self.destination).as_posix(): p.read_bytes()
                          for p in self.destination.rglob("*") if p.is_file()}, content)
        self.assertFalse((self.root / audit.ARCHIVE_NAME).exists())


class IsolationRoutingTests(unittest.TestCase):
    def test_failed_os_isolation_never_loads_the_parent_verifier(self):
        args = ["audit", "check", "--parent-day", PARENT_DAY, "--expected-source-sha", SOURCE,
                "--cache-key", BASE_KEY, "--cache-id", str(CACHE_ID), "--cache-size", str(CACHE_SIZE),
                "--state", "/test/disposable-state", "--host-netns", "123"]
        output = io.StringIO()
        with patch.object(sys, "argv", args), patch.object(audit, "scope", return_value=selection()), \
                patch.object(audit, "enforce_checker_isolation", side_effect=RuntimeError("STATE_OS_READ_ONLY_REQUIRED")), \
                patch.object(audit, "audit_parent") as verify, redirect_stdout(output):
            self.assertEqual(audit.main(), 2)
        verify.assert_not_called()
        self.assertEqual(json.loads(output.getvalue()), {"status": "BLOCKED", "error_code": "STATE_OS_READ_ONLY_REQUIRED"})

    def test_workflow_has_only_manual_read_permissions_and_inventory_isolation(self):
        import yaml
        path = Path(__file__).resolve().parents[1] / ".github/workflows/g11-missing-morning-parent-audit.yml"
        workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        self.assertEqual(workflow["permissions"], {"contents": "read", "actions": "read"})
        steps = workflow["jobs"]["audit"]["steps"]
        restore = next(step for step in steps if step.get("id") == "restored")
        self.assertNotIn("restore-keys", restore["with"])
        self.assertEqual(restore["with"]["fail-on-cache-miss"], "true")
        check = next(step["run"] for step in steps if "read-only state" in step["name"])
        for boundary in ("unshare --mount --net --fork", "remount,bind,ro", "exec env -i", "PYTHONDONTWRITEBYTECODE=1", "python3 -B"):
            self.assertIn(boundary, check)
        self.assertFalse(any("actions/cache/save" in step.get("uses", "") for step in steps))


@unittest.skipUnless(MODULE_PATH, "Set G11_AUTHORITY_TEST_MODULE for the real retained private verifier")
class RealRetainedAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.state = self.root / "state"
        self.fixture = build_parent_state(self.state, Path(MODULE_PATH))
        self.clock = patch.object(recovery, "clock", return_value=NOW)
        self.clock.start(); self.addCleanup(self.clock.stop)

    def test_actual_retained_verifier_accepts_valid_night_with_no_writes_or_network(self):
        before = recovery.inventory(self.state)
        code = r'''
import json, os, socket, sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import audit_missing_morning_parent_v1 as audit
import missing_morning_rescue_v1 as recovery
state, selected = Path(sys.argv[1]), json.loads(sys.argv[2])
def guard(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen', 'os.system'):
        raise RuntimeError('TEST_NETWORK_OR_PROCESS_PROHIBITED')
    if event == 'open':
        _, mode, flags = args
        if (isinstance(mode, str) and any(c in mode for c in 'wax+')) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            raise RuntimeError('TEST_WRITE_PROHIBITED')
    if event in {'os.remove', 'os.rmdir', 'os.mkdir', 'os.rename', 'os.link', 'os.symlink', 'os.chmod', 'os.chown', 'os.utime', 'os.truncate'}:
        raise RuntimeError('TEST_WRITE_PROHIBITED')
sys.addaudithook(guard)
for forbidden in (lambda: (state/'forbidden-write').write_bytes(b'x'), lambda: socket.socket()):
    try:
        forbidden()
    except RuntimeError:
        pass
    else:
        raise AssertionError('READ_ONLY_TEST_GUARD_NOT_ACTIVE')
with patch.object(recovery, 'clock', return_value=datetime.fromisoformat('2026-12-05T09:00:00+09:00')):
    report = audit.audit_parent(state, selected)
print(json.dumps(report, sort_keys=True))
'''
        child = subprocess.run([sys.executable, "-B", "-c", code, str(self.state), json.dumps(selection())],
                               cwd=self.root, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                               "PYTHONPATH": str(Path(__file__).resolve().parent), "PYTHONDONTWRITEBYTECODE": "1"},
                               capture_output=True, text=True, check=True, timeout=30)
        report = json.loads(child.stdout)
        self.assertEqual(report["status"], "PREVIOUS_NIGHT_RESCUE_PARENT_VERIFIED")
        self.assertEqual(report["runtime_source_sha"], SOURCE)
        self.assertEqual(report["night_checkpoint_sha256"], self.fixture["checkpoint"]["checkpoint_sha256"])
        self.assertEqual(report["completion_receipt_sha256"], self.fixture["receipt"]["receipt_sha256"])
        self.assertEqual((report["morning_bound_files"], report["predeadline_bound_files"]), (1, 1))
        self.assertEqual(recovery.inventory(self.state), before)
        self.assertFalse((self.state / "daily-runtime/2026-12-05").exists())
        self.assertFalse((self.state / "missing-morning-parent").exists())
        self.assertFalse(list(self.state.rglob("__pycache__")))

    def test_missing_completion_receipt_is_not_replaced(self):
        receipt = self.state / "daily-runtime" / PARENT_DAY / "daily-operation-complete.json"
        receipt.unlink()
        before = recovery.inventory(self.state)
        with self.assertRaisesRegex(RuntimeError, "REGULAR_FILE_REQUIRED"):
            audit.audit_parent(self.state, selection())
        self.assertEqual(recovery.inventory(self.state), before)

    def test_rehashed_incomplete_receipt_cannot_pass(self):
        receipt = {**self.fixture["receipt"], "atomic_transaction": "PENDING"}
        path = self.state / "daily-runtime" / PARENT_DAY / "daily-operation-complete.json"
        path.write_bytes(canonical(signed(receipt, "receipt_sha256")))
        with self.assertRaisesRegex(RuntimeError, "PARENT_NIGHT_NOT_COMPLETED"):
            audit.audit_parent(self.state, selection())

    def test_wrong_source_mutated_lock_and_result_bytes_are_rejected_by_real_verifier(self):
        with self.assertRaisesRegex(RuntimeError, "APPROVED_PARENT_SOURCE"):
            audit.audit_parent(self.state, {**selection(), "expected_source_sha": "a" * 40})
        lock = self.fixture["lock_paths"]["MORNING"]
        saved = lock.read_bytes(); lock.write_bytes(b"mutated-lock")
        with self.assertRaisesRegex(RuntimeError, "MORNING_LOCK_MISMATCH"):
            audit.audit_parent(self.state, selection())
        lock.write_bytes(saved)
        response = self.state / "store/responses/result-k-20261204/response.bin"
        response.write_bytes(b"different-official-result-bytes")
        with self.assertRaisesRegex(RuntimeError, "OFFICIAL_RESULT_SOURCE_SHA_MISMATCH"):
            audit.audit_parent(self.state, selection())

    def test_cross_day_reset_state_is_not_accepted_as_retained_parent(self):
        (self.state / "relay-state.json").write_bytes(canonical({
            "OPERATIONAL_DATE_JST": "2026-12-05", "MORNING_COMPLETE": False}))
        with self.assertRaisesRegex(RuntimeError, "UNRESET_PREVIOUS_DAY_STATE_REQUIRED"):
            audit.audit_parent(self.state, selection())


if __name__ == "__main__":
    unittest.main()
