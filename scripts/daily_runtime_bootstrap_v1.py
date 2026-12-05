"""Source-selection adapter for the private immutable daily authority.

The public repository has no prediction code. It verifies the retained bundle
before loading the private authority implementation, without fetching main.
"""
from __future__ import annotations
from contextlib import contextmanager
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import tarfile
import tempfile
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone

EFFECTIVE_FROM = "2026-10-04"
MODULE_PATH = "g11/relay/daily_runtime_authority_v1.py"
from daily_predeadline_authority_recovery_v1 import is_delayed_day


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode()


def module(path):
    spec = importlib.util.spec_from_file_location("_g11_daily_runtime_authority", path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


@contextmanager
def source_module(source_root):
    # This is an explicit authority-library call, not the prediction CLI.
    # Lazy imports must resolve in the selected checkout without interpreting
    # this adapter's already-parsed flags as a request to run the relay.
    old_path, old_argv = sys.path[:], sys.argv
    sys.path.insert(0, str(source_root.resolve()))
    sys.argv = [old_argv[0]]
    try:
        yield module(source_root.resolve() / MODULE_PATH)
    finally:
        sys.argv = old_argv
        sys.path[:] = old_path


def retained_module(state, day):
    root = state / "daily-runtime" / day
    path = root / "authority.json"
    if not path.is_file() or path.is_symlink():
        raise RuntimeError("DAILY_AUTHORITY_UNKNOWN")
    authority = json.loads(path.read_bytes())
    unsigned = dict(authority)
    sha = unsigned.pop("authority_sha256", None)
    if (sha != hashlib.sha256(canonical(unsigned)).hexdigest()
            or authority.get("schema") != "G11_DAILY_RUNTIME_AUTHORITY_V1"
            or authority.get("operational_date_jst") != day or authority.get("immutable") is not True):
        raise RuntimeError("DAILY_AUTHORITY_SHA_MISMATCH")
    name = authority.get("source_archive", "")
    if not re.fullmatch(r"source-[a-f0-9]{64}\.tgz", name):
        raise RuntimeError("DAILY_SOURCE_ARCHIVE_NAME")
    archive = root / name
    if (archive.is_symlink() or not archive.is_file()
            or hashlib.sha256(archive.read_bytes()).hexdigest() != authority["source_archive_sha256"]):
        raise RuntimeError("DAILY_SOURCE_ARCHIVE_SHA_MISMATCH")
    with tarfile.open(archive, "r:gz") as handle:
        data = handle.extractfile(MODULE_PATH).read()
    if hashlib.sha256(data).hexdigest() != authority["source_files"].get(MODULE_PATH):
        raise RuntimeError("DAILY_AUTHORITY_IMPLEMENTATION_HASH")
    with tempfile.TemporaryDirectory() as temporary:
        implementation = Path(temporary) / "authority.py"
        implementation.write_bytes(data)
        result = module(implementation)
    if day == "2026-10-04":
        from daily_predeadline_authority_recovery_v1 import apply
        apply(result, day)
    return result


def prepare(state: Path, day: str, phase: str, source: Path) -> dict:
    from missing_morning_rescue_v1 import has_retained_parent, initial_enabled, verify_parent, verify_boundary, restore_source
    if has_retained_parent(state, day) and phase != "dry-run":
        if phase not in {"same-day-rescue", "predeadline", "night"}:
            raise RuntimeError("MISSING_PARENT_REQUIRES_RESCUE_PHASE")
        boundary = state / "rescue/boundary.json"
        if boundary.exists():
            cert = verify_boundary(state / "rescue", day, allow_night_rollover=(phase == "night"))
            authority = verify_parent(state, day, cert, allow_night_rollover=(phase == "night"))
        else:
            if phase != "same-day-rescue":
                raise RuntimeError("MISSING_PARENT_BASELINE_NOT_ESTABLISHED")
            if not initial_enabled(day):
                raise RuntimeError("MISSING_PARENT_INITIAL_ADMISSION_REQUIRED")
            authority = verify_parent(state, day)
        if phase in {"predeadline", "night"} and not (state / "rescue/feed.json").is_file():
            raise RuntimeError("MISSING_PARENT_BASELINE_NOT_ESTABLISHED")
        restore_source(state, day, source, allow_night_rollover=(phase == "night"))
        result = {"checkout_candidate": "false", "frozen": "true",
                  "source_sha": authority["runtime_source_sha"], "missing_morning_parent": "true"}
        if phase in {"predeadline", "night"}:
            result.update(rescue_bootstrap="true", d16="true")
        return result
    if phase == "same-day-rescue":
        if day != datetime.now(timezone(timedelta(hours=9))).date().isoformat():
            raise RuntimeError("RESCUE_CURRENT_DAY_ONLY")
        if day == "2026-10-06":
            return {"checkout_candidate":"true", "frozen":"false", "source_sha":"cd7fdb3133e2d57c7443973eb6bd5f67cc8e4344"}
        if day < "2026-10-16":
            raise RuntimeError("RESCUE_EFFECTIVE_DATE")
        authority = retained_module(state, day).load(state, day)
        boundary = state / "rescue/boundary.json"
        if day == "2026-10-21":
            # B acquisition-only repair (156 official races verified). Never rewrite today's frozen source or
            # any generated prediction. Preserve the failed, empty rescue as evidence.
            source_sha = "e0e192dd8e34df628439ccdd332748848aaf7725"
            if boundary.exists():
                failed = json.loads(boundary.read_bytes())
                if failed["runtime_source_sha"] != source_sha:
                    unsigned = dict(failed)
                    certificate_sha = unsigned.pop("authority_sha256", None)
                    if (certificate_sha != hashlib.sha256(canonical(unsigned)).hexdigest()
                            or failed.get("parent_authority_sha256") != authority["authority_sha256"]
                            or failed.get("runtime_source_sha") != "3485f3252b7703714756508e141903e04173e9b9"
                            or failed.get("operational_date_jst") != day
                            or failed.get("canonical_morning_promoted") is not False
                            or failed.get("research_eligible") is not False):
                        raise RuntimeError("B_RATE_REPAIR_FAILED_BOUNDARY_IDENTITY")
                    rescue = state / "rescue"
                    if ((rescue / "feed.json").exists()
                            or any(p.is_file() for p in (rescue / "store/snapshots").rglob("*"))
                            or any(p.is_file() for p in (state / "store/snapshots/morning").rglob("*"))):
                        raise RuntimeError("B_RATE_REPAIR_EXISTING_LOCK_PROHIBITED")
                    preserved = state / "recovery-attempts" / day / certificate_sha
                    preserved.parent.mkdir(parents=True, exist_ok=True)
                    if preserved.exists():
                        raise RuntimeError("B_RATE_REPAIR_PRESERVED_ATTEMPT_EXISTS")
                    rescue.rename(preserved)
        elif boundary.exists():
            source_sha = json.loads(boundary.read_bytes())["runtime_source_sha"]
        elif day >= "2026-10-19":
            # A new recovery must retain the day's already approved source.
            # Selecting the old incident revision can undo acquisition fixes
            # and fail the unchanged private source-delta safety check.
            source_sha = authority["runtime_source_sha"]
        else:
            source_sha = ("122a785806395b43145a0189c5f6724d5e8e8d4a" if day == "2026-10-18"
                          else "e508a0be5267349beb0d1bda425de9d828671d47")
        return {"checkout_candidate":"true", "frozen":"true", "source_sha":source_sha}
    if day < EFFECTIVE_FROM or phase == "dry-run":
        return {"checkout_candidate": "true", "frozen": "false"}
    if phase in {"predeadline", "night"} and is_delayed_day(day) and (state / "rescue/feed.json").is_file():
        from daily_predeadline_authority_recovery_v1 import certificate
        cert = certificate(state, day, allow_night_rollover=(phase == "night"))
        return {"checkout_candidate": "true", "frozen": "true", "rescue_bootstrap": "true",
                "d16": "true", "source_sha": cert["runtime_source_sha"]}
    path = state / "daily-runtime" / day / "authority.json"
    if phase in {"predeadline", "night"} and not path.exists() and day == "2026-10-06":
        from daily_predeadline_authority_recovery_v1 import rescue_certificate
        cert = rescue_certificate(state, day, allow_night_rollover=(phase == "night"))
        return {"checkout_candidate": "true", "frozen": "false",
                "rescue_bootstrap": "true", "source_sha": cert["runtime_source_sha"]}
    if not path.exists():
        if phase != "morning":
            raise RuntimeError("DAILY_AUTHORITY_UNKNOWN")
        if any((state / "store/snapshots/morning").glob("*.json")):
            raise RuntimeError("DAILY_AUTHORITY_EXISTING_MORNING_LOCK_PROHIBITED")
        return {"checkout_candidate": "true", "frozen": "false"}
    authority_module = retained_module(state, day)
    authority = authority_module.restore_source(state, day, source)
    authority_module.verify_runtime(state, day, source)
    return {"checkout_candidate": "false", "frozen": "true",
            "source_sha": authority["runtime_source_sha"],
            "authority_sha256": authority["authority_sha256"]}


def recovery_route(state, day, phase, now=None):
    now = now or datetime.now(timezone(timedelta(hours=9)))
    result = {"operational_date":day, "phase":phase, "recovery_route":"UNCHANGED"}
    from missing_morning_rescue_v1 import has_retained_parent, initial_enabled, verify_parent, verify_boundary
    if has_retained_parent(state, day) and phase in {"morning", "predeadline", "auto", "same-day-rescue"}:
        # The helper uses the real clock; the legacy now parameter cannot
        # backdate this new boundary or manufacture a normal MORNING.
        verify_parent(state, day)
        boundary = state / "rescue/boundary.json"
        if boundary.exists():
            verify_boundary(state / "rescue", day)
        elif not initial_enabled(day):
            raise RuntimeError("MISSING_PARENT_INITIAL_ADMISSION_REQUIRED")
        if (state / "rescue/feed.json").is_file():
            return {**result, "phase": "predeadline", "missing_morning_parent": "true",
                    "recovery_route": "SAVED_MISSING_MORNING_RESCUE_CONTINUATION"}
        if len(list((state / "recovery-failures" / day).glob("*.json"))) >= 2:
            raise RuntimeError("DELAYED_RECOVERY:BOUNDED_ATTEMPTS_EXHAUSTED")
        return {**result, "phase": "same-day-rescue", "missing_morning_parent": "true",
                "recovery_route": "PREVIOUS_NIGHT_MISSING_MORNING_RESCUE"}
    if day < "2026-10-17" or day != now.date().isoformat() or now.hour < 8 or phase not in {"morning","predeadline","auto"}:
        return result
    path = state / "relay-state.json"
    if not path.is_file():
        return {**result,"recovery_route":"NO_SAVED_DAY_AUTHORITY"}
    metadata = json.loads(path.read_bytes())
    if metadata.get("OPERATIONAL_DATE_JST") != day or metadata.get("MORNING_COMPLETE") is True:
        return result
    if (state / "rescue/feed.json").is_file():
        # A delayed MORNING cron must continue the saved rescue, not enter
        # the closed MORNING window and strand the predeadline self-chain.
        from daily_predeadline_authority_recovery_v1 import certificate
        if is_delayed_day(day) and phase in {"morning", "auto"}:
            certificate(state, day, now=now)
            return {**result, "phase":"predeadline",
                    "recovery_route":"SAVED_RESCUE_PREDEADLINE_CONTINUATION"}
        return {**result,"recovery_route":"ALREADY_SAVED_NO_REGENERATION"}
    if any((state / "store/snapshots/morning").glob("*.json")):
        return {**result,"recovery_route":"PARTIAL_CANONICAL_LOCK_REQUIRES_REVIEW"}
    if len(list((state / "recovery-failures" / day).glob("*.json"))) >= 2:
        return {**result,"recovery_route":"BOUNDED_ATTEMPTS_EXHAUSTED"}
    if not (state / "daily-runtime" / day / "authority.json").is_file():
        return {**result,"recovery_route":"NO_SAVED_DAY_AUTHORITY"}
    return {**result,"phase":"same-day-rescue","recovery_route":"MISSING_MORNING_AFTER_NORMAL_WINDOW"}


def read_accepted_day(day):
    """Use only the existing date-specific Site GET; 404 is the absent-day contract."""
    from urllib.error import HTTPError, URLError
    from urllib.parse import urlencode
    from urllib.request import Request, build_opener
    from predeadline_dispatch_v1 import NoRedirect
    from daily_runtime_delivery_v1 import ORIGIN

    if os.environ.get("G11_APP_ORIGIN", "").rstrip("/") != ORIGIN:
        raise RuntimeError("MORNING_SITE_ORIGIN_MISMATCH")
    if date.fromisoformat(day).isoformat() != day:
        raise RuntimeError("MORNING_SITE_DAY_FORMAT")
    url = ORIGIN + "/api/g11-feed?" + urlencode({"date": day})
    req = Request(url, headers={"Accept": "application/json", "Accept-Encoding": "identity",
                                "User-Agent": "G11-Relay/1.0 (+https://github.com/tatsuuut/-g11-official-data-relay)"})
    try:
        with build_opener(NoRedirect()).open(req, timeout=30) as response:
            raw = response.read(32 * 1024 * 1024 + 1)
            if (response.status != 200 or response.geturl() != url
                    or len(raw) > 32 * 1024 * 1024
                    or hashlib.sha256(raw).hexdigest() != response.headers.get("x-g11-feed-sha256")):
                raise RuntimeError("MORNING_SITE_READBACK_INVALID")
    except HTTPError as exc:
        status = exc.code
        exact = exc.geturl() == url
        exc.close()
        if status == 404 and exact:
            return None
        raise RuntimeError("MORNING_SITE_READBACK_HTTP_" + str(status)) from None
    except (URLError, OSError, TimeoutError):
        raise RuntimeError("MORNING_SITE_READBACK_UNAVAILABLE") from None
    try:
        return json.loads(raw)
    except (UnicodeError, ValueError):
        raise RuntimeError("MORNING_SITE_READBACK_JSON") from None


def guard_accepted_morning(state, day, phase, *, read_site=None, load_retained=None):
    """Do not start a second daily authority after Site accepted the first."""
    if phase != "morning" or day < "2026-11-28":
        return {"status": "OUTSIDE_MORNING_GUARD_SCOPE"}
    if read_site is None:
        read_site = read_accepted_day
    if load_retained is None:
        load_retained = retained_module
    accepted = read_site(day)
    if accepted is None:
        return {"status": "NO_ACCEPTED_DAY_FEED"}
    if (type(accepted) is not dict or accepted.get("operational_date_jst") != day
            or accepted.get("status") != "PASS"
            or accepted.get("stage") not in ("MORNING", "PREDEADLINE", "NIGHT")):
        raise RuntimeError("MORNING_SITE_DAY_IDENTITY")
    binding = accepted.get("daily_runtime")
    if (type(binding) is not dict
            or binding.get("schema") != "G11_DAILY_RUNTIME_AUTHORITY_V1"
            or binding.get("operational_date_jst") != day
            or binding.get("phase") != accepted["stage"]
            or binding.get("immutable") is not True
            or re.fullmatch(r"[a-f0-9]{64}", str(binding.get("authority_sha256", ""))) is None
            or re.fullmatch(r"[a-f0-9]{40}", str(binding.get("runtime_source_sha", ""))) is None):
        raise RuntimeError("MORNING_ACCEPTED_AUTHORITY_UNKNOWN")
    source = accepted.get("source")
    rows = accepted.get("races")
    counts = accepted.get("counts")
    if (type(source) is not dict or source.get("github_sha") != binding["runtime_source_sha"]
            or type(rows) is not list or not rows or type(counts) is not dict
            or counts.get("races") != len(rows)):
        raise RuntimeError("MORNING_SITE_FEED_BINDING")
    if accepted["stage"] != "MORNING":
        raise RuntimeError("MORNING_ALREADY_ADVANCED_NO_REGENERATION")
    authority_path = state / "daily-runtime" / day / "authority.json"
    if not authority_path.is_file() or authority_path.is_symlink():
        raise RuntimeError("MORNING_ACCEPTED_CHECKPOINT_MISSING_NO_REGENERATION")
    implementation = load_retained(state, day)
    local = implementation.load(state, day)
    if implementation.feed_binding(local, "MORNING") != binding:
        raise RuntimeError("MORNING_ACCEPTED_AUTHORITY_CONFLICT_NO_REGENERATION")
    metadata = implementation.json_file(state / "relay-state.json")
    if (metadata.get("OPERATIONAL_DATE_JST") != day or metadata.get("MORNING_COMPLETE") is not True
            or not (state / "store/snapshots/morning/workbook-projection.json").is_file()):
        raise RuntimeError("MORNING_ACCEPTED_LOCKS_MISSING_NO_REGENERATION")
    implementation.verify_locks(state, day, "MORNING", exact=True)
    implementation.verify_locks(state, day, "PREDEADLINE", exact=True)
    return {"status": "ACCEPTED_MORNING_CHECKPOINT_VERIFIED"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "freeze", "checkpoint-export", "candidate-dry-run", "route", "guard-morning"))
    parser.add_argument("--state-root", required=True, type=Path)
    parser.add_argument("--operational-date", required=True)
    parser.add_argument("--phase", default="morning")
    parser.add_argument("--source-root", type=Path, default=Path(".g11-private"))
    parser.add_argument("--source-sha")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "route":
        value = recovery_route(args.state_root, args.operational_date, args.phase)
    elif args.action == "guard-morning":
        value = guard_accepted_morning(args.state_root, args.operational_date, args.phase)
    elif args.action == "prepare":
        value = prepare(args.state_root, args.operational_date, args.phase, args.source_root)
    elif args.action == "freeze":
        if args.phase == "same-day-rescue" and args.operational_date >= "2026-10-16":
            value = {"status":"DELAYED_RECOVERY_FREEZE_IN_ISOLATED_RUNTIME"}
        elif args.operational_date < EFFECTIVE_FROM or args.phase == "dry-run":
            value = {"status": "PRE_ACTIVATION_UNCHANGED"}
        else:
            with source_module(args.source_root) as implementation:
                authority = (implementation.create(args.state_root, args.operational_date,
                             args.source_root, args.source_sha) if args.phase == "morning"
                             else implementation.load(args.state_root, args.operational_date))
                implementation.verify_runtime(args.state_root, args.operational_date, args.source_root)
                value = {"status": "PASS", "source_sha": authority["runtime_source_sha"],
                         "authority_sha256": authority["authority_sha256"]}
    elif args.action == "candidate-dry-run":
        subprocess.run([sys.executable, "-m", "unittest", "g11.relay.test_delayed_morning_recovery_v1"], check=True)
        with source_module(args.source_root) as implementation:
            candidate_day = (date.fromisoformat(args.operational_date) + timedelta(days=1)).isoformat()
            with tempfile.TemporaryDirectory(prefix="g11-next-morning-") as directory:
                state = Path(directory) / "state"
                for name in implementation.MODEL_ROOTS:
                    source = args.state_root / "store" / name
                    if source.is_dir():
                        shutil.copytree(source, state / "store" / name)
                authority = implementation.create(state, candidate_day, args.source_root, args.source_sha,
                    now=datetime.fromisoformat(candidate_day + "T02:15:00+09:00"))
                frozen = Path(directory) / "frozen"
                implementation.restore_source(state, candidate_day, frozen)
                implementation.verify_runtime(state, candidate_day, frozen)
                value = {"status": "PASS", "test": "NEXT_OPERATIONAL_DAY_AUTHORITY_DRY_RUN",
                         "operational_date_jst": candidate_day,
                         "authority_sha256": authority["authority_sha256"],
                         "runtime_source_sha": authority["runtime_source_sha"],
                         "p3_version": authority["p3"]["version"],
                         "abeken_v53_version": authority["abeken_v53"]["version"],
                         "source_file_count": len(authority["source_files"]), "model_file_count": len(authority["model_files"]),
                         "production_state_mutated": False, "prediction_executed": False, "site_write": False}
            if (args.state_root / "rescue/feed.json").exists():
                subprocess.run([sys.executable, "-m", "g11.relay.delayed_morning_recovery_v1", "--audit-only",
                    "--state", str(args.state_root.resolve()), "--date", args.operational_date,
                    "--source-sha", args.source_sha, "--output", str(args.state_root.resolve() / "unused-audit-output"),
                    "--run-id", "0"], check=True)
                if args.operational_date == "2026-10-16":
                    from hot_delta_transport_v1 import fetch
                    Path(".relay-output").mkdir(parents=True, exist_ok=True)
                    prior, _, _ = fetch("https://g11-race-lab.higatatsunori2.chatgpt.site/api/g11-feed?date=2026-10-15")
                    expected = "8232632c377913f1ee674e4b0f441d75e8807b4baa8ca2d79a20a3aae3fcb5c2"
                    if not (prior["stage"] == "NIGHT" and prior["counts"]["results"] == prior["counts"]["races"] == 156
                            and prior["transport"]["canonical_feed_sha256"] == expected):
                        raise RuntimeError("PREVIOUS_NIGHT_READBACK_CHANGED")
                    print(json.dumps({"PREVIOUS_NIGHT_READBACK":"PASS", "date":"2026-10-15", "races":156,
                        "canonical_feed_sha256":expected, "site_write":False}, sort_keys=True))
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_bytes(canonical(value) + b"\n")
    else:
        implementation = retained_module(args.state_root, args.operational_date)
        value = implementation.emit_checkpoint(args.state_root, args.operational_date, args.output)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            for key, item in value.items():
                if isinstance(item, (str, int, bool)):
                    output.write(f"{key}={item}\n")
    print(json.dumps(value, sort_keys=True))


if __name__ == "__main__":
    main()



