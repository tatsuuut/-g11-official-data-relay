"""Read-only audit of one exact retained previous-NIGHT checkpoint.

Selection reads cache metadata. Extraction authenticates a disposable complete
copy without resetting its day. Check runs the retained authority verifier only
after the inventory workflow's read-only/offline OS isolation is enforced.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode

from recovery_inventory_v1 import (
    REPOSITORY, enforce_checker_isolation, file_sha,
    read_json, require, safe_error, sha,
)

JST = timezone(timedelta(hours=9))
ARCHIVE_NAME = "g11-missing-morning-parent.authenticated.tgz"
# Current reviewed full-state extractor. The older inventory workflow retains
# its historical pin; this audit does not change or relax either hash gate.
EXTRACT_HELPER_SHA = "2346e9fd0e40432ae4cee24071f752daebf6f8fc905dc8d304270599baa39c18"


def scope(parent_day, expected_source_sha, cache_key, cache_id, cache_size):
    require(not os.environ.get("G11_RELAY_NOW_JST"), "CLOCK_OVERRIDE_PROHIBITED")
    previous = (datetime.now(JST).date() - timedelta(days=1)).isoformat()
    require(parent_day == previous, "PREVIOUS_DAY_ONLY")
    require(re.fullmatch(r"[a-f0-9]{40}", expected_source_sha or "") is not None,
            "EXPECTED_SOURCE_SHA_REQUIRED")
    require(re.fullmatch(r"g11-state-v4-published-" + re.escape(parent_day)
                        + r"-[1-9][0-9]*(?:-[1-9][0-9]*-checkpoint)?", cache_key or "") is not None,
            "EXACT_PREVIOUS_PUBLISHED_CACHE_REQUIRED")
    require(type(cache_id) is int and cache_id > 0 and type(cache_size) is int and cache_size > 0,
            "EXACT_CACHE_ID_AND_SIZE_REQUIRED")
    return {"parent_day": parent_day, "expected_source_sha": expected_source_sha,
            "cache_key": cache_key, "cache_id": cache_id, "cache_size": cache_size}


def run_scope():
    require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_RUN_ATTEMPT") == "1", "MANUAL_MAIN_FIRST_ATTEMPT_REQUIRED")


def select_checkpoint(selected):
    """Match the full observed identity; prefix siblings are never candidates."""
    run_scope()
    query = urlencode({"key": selected["cache_key"], "ref": "refs/heads/main", "per_page": 100})
    result = subprocess.run(["gh", "api", "repos/" + REPOSITORY + "/actions/caches?" + query],
                            capture_output=True, text=True, timeout=40, check=False)
    require(result.returncode == 0, "CACHE_METADATA_READ_FAILED")
    value = json.loads(result.stdout)
    rows, total = value.get("actions_caches"), value.get("total_count")
    require(isinstance(rows, list) and type(total) is int and 0 <= total <= 100
            and len(rows) == total and all(type(row) is dict for row in rows),
            "CACHE_METADATA_INCOMPLETE")
    exact = [row for row in rows if row.get("key") == selected["cache_key"]
             and row.get("ref") == "refs/heads/main"]
    require(len(exact) == 1, "EXACT_CACHE_UNAVAILABLE_OR_AMBIGUOUS")
    row = exact[0]
    require(type(row.get("id")) is int and row["id"] == selected["cache_id"]
            and type(row.get("size_in_bytes")) is int
            and row["size_in_bytes"] == selected["cache_size"], "EXACT_CACHE_IDENTITY_MISMATCH")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write("cache_key=" + selected["cache_key"] + "\n")
    return {"status": "EXACT_PARENT_CACHE_ID_VERIFIED", "day": selected["parent_day"],
            "cache_id": selected["cache_id"], "cache_bytes": selected["cache_size"],
            "cache_key_sha256": sha(selected["cache_key"].encode())}


def extract_checkpoint(cipher, destination, selected):
    """Use the inventory job's authenticated extraction, with no cross-day reset."""
    run_scope()
    require(destination.parent.resolve() == Path(os.environ["RUNNER_TEMP"]).resolve(),
            "DISPOSABLE_DESTINATION_REQUIRED")
    require(not destination.exists() and not destination.is_symlink(), "DESTINATION_EXISTS")
    require(os.environ.get("SELECTED_CHECKPOINT") == selected["cache_key"]
            and os.environ.get("RESTORED_CHECKPOINT") == selected["cache_key"],
            "EXACT_RESTORE_REQUIRED")
    require(os.environ.get("RESTORED_HIT") == "true", "EXACT_CACHE_HIT_REQUIRED")
    require(cipher.is_file() and not cipher.is_symlink(), "CIPHER_REQUIRED")
    helper = Path(__file__).resolve().with_name("extract_runtime_state_v1.py")
    require(file_sha(helper) == EXTRACT_HELPER_SHA, "EXTRACTION_HELPER_HASH")
    token = os.environ.get("G11_PRIVATE_REPO_TOKEN", "")
    require(0 < len(token) <= 4096 and "\n" not in token and "\r" not in token,
            "DECRYPT_SECRET_REQUIRED")
    archive = destination.with_name(ARCHIVE_NAME)
    require(not archive.exists() and not archive.is_symlink(), "ARCHIVE_EXISTS")
    encrypted_sha = file_sha(cipher)
    try:
        result = subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
                                 "--passphrase-fd", "0", "--decrypt", "--output", str(archive), str(cipher)],
                                input=(token + "\n").encode(), stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=900, check=False)
        require(result.returncode == 0, "CHECKPOINT_AUTHENTICATION_FAILED")
        from extract_runtime_state_v1 import extract_complete_state
        with redirect_stdout(io.StringIO()):
            extract_complete_state(archive, destination, decompressor="python")
    finally:
        archive.unlink(missing_ok=True)
    return {"status": "PARENT_EXTRACTED_WITHOUT_RESET", "day": selected["parent_day"],
            "cache_id": selected["cache_id"], "cache_bytes": selected["cache_size"],
            "cache_key_sha256": sha(selected["cache_key"].encode()),
            "encrypted_file_sha256": encrypted_sha, "encrypted_bytes": cipher.stat().st_size}


def audit_parent(state, selected):
    """No acquisition, prediction, restoration into production, or Site writes."""
    metadata = read_json(state / "relay-state.json")
    require(metadata.get("OPERATIONAL_DATE_JST") == selected["parent_day"]
            and metadata.get("MORNING_COMPLETE") is True, "UNRESET_PREVIOUS_DAY_STATE_REQUIRED")
    from missing_morning_rescue_v1 import audit_previous_night
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        report = audit_previous_night(state, selected["parent_day"], selected["expected_source_sha"])
    require(report.get("status") == "PREVIOUS_NIGHT_RESCUE_PARENT_VERIFIED"
            and report.get("day") == selected["parent_day"]
            and report.get("runtime_source_sha") == selected["expected_source_sha"]
            and all(report.get(key) is False for key in
                    ("production_mutated", "prediction_executed", "site_write")),
            "PARENT_AUDIT_REPORT_BINDING")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    commands = [sub.add_parser(name) for name in ("select", "extract", "check")]
    for command in commands:
        command.add_argument("--parent-day", required=True)
        command.add_argument("--expected-source-sha", required=True)
        command.add_argument("--cache-key", required=True)
        command.add_argument("--cache-id", required=True, type=int)
        command.add_argument("--cache-size", required=True, type=int)
    commands[1].add_argument("--cipher", required=True, type=Path)
    commands[1].add_argument("--destination", required=True, type=Path)
    commands[2].add_argument("--state", required=True, type=Path)
    commands[2].add_argument("--host-netns", required=True)
    args = parser.parse_args()
    try:
        selected = scope(args.parent_day, args.expected_source_sha, args.cache_key, args.cache_id, args.cache_size)
        if args.command == "select":
            report = select_checkpoint(selected)
        elif args.command == "extract":
            report = extract_checkpoint(args.cipher, args.destination, selected)
        else:
            enforce_checker_isolation(args.state, args.host_netns)
            report = audit_parent(args.state, selected)
        print(json.dumps(report, ensure_ascii=True, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception as exc:
        # Never expose private file paths, URLs, payloads, secrets or source text.
        code = str(exc)
        if code.startswith("MISSING_MORNING_RESCUE:"):
            code = code.removeprefix("MISSING_MORNING_RESCUE:")
        print(json.dumps({"status": "BLOCKED", "error_code": safe_error(RuntimeError(code))}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
