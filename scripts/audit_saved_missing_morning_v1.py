"""Read one pinned failed rescue checkpoint, offline and without changing it.

The cache name does not prove publication. Extraction authenticates a disposable
full copy and preserves tar times. Check requires an OS read-only mount and an
empty network namespace. Reports contain counts, hashes and timing ranges only.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
from urllib.parse import urlencode

from audit_missing_morning_parent_v1 import EXTRACT_HELPER_SHA, run_scope
from recovery_inventory_v1 import (
    REPOSITORY, canonical, enforce_checker_isolation, file_sha, read_json,
    require, safe_error, sha,
)

JST = timezone(timedelta(hours=9))
DAY = "2026-12-05"
PARENT_DAY = "2026-12-04"
SOURCE = "d82ac5fc8aa785fdc68465f8264948113dc52c5a"
BOUNDARY_SHA256 = "dbc79312db0862726318f1ec57416bfa242305c70a3d46ee95adccb238945c71"
CACHE_KEY = "g11-state-v4-published-2026-12-05-47455755607"
CACHE_ID = 11606674199
CACHE_SIZE = 4643405862
CACHE_VERSION = "46ce5f7f79155d6ce67c125fbde42747e8302a1ee4bc9609b08cf3bcb98402b8"
FAILED_RUN = "47455755607"
EVIDENCE_SCHEMA = "G11_SAVED_RESCUE_AUTHENTICATED_FULL_CHECKPOINT_V1"
SNAPSHOT_PREFIX = "rescue/store/snapshots/morning/"
HEX = re.compile(r"[a-f0-9]{64}")
RACE = re.compile(r"20261205-\d{2}-(?:0[1-9]|1[0-2])")
MAX_FILES = 200000
MAX_JSON = 64 * 1024 * 1024


def timestamp(value):
    require(type(value) is str, "TIMESTAMP_REQUIRED")
    result = datetime.fromisoformat(value)
    require(result.utcoffset() == timedelta(hours=9), "TIMESTAMP_JST_REQUIRED")
    return result


def incident_scope(now=None):
    require(not os.environ.get("G11_RELAY_NOW_JST"), "CLOCK_OVERRIDE_PROHIBITED")
    now = now or datetime.now(JST)
    require(now.utcoffset() == timedelta(hours=9) and now.date().isoformat() == DAY
            and now.hour >= 8, "REVIEWED_CURRENT_DAY_ONLY")
    return now


def cache_identity():
    return {"cache_key": CACHE_KEY, "cache_id": CACHE_ID, "cache_size": CACHE_SIZE,
            "cache_version": CACHE_VERSION}


def select_checkpoint():
    incident_scope(); run_scope()
    query = urlencode({"key": CACHE_KEY, "ref": "refs/heads/main", "per_page": 100})
    result = subprocess.run(["gh", "api", "repos/" + REPOSITORY + "/actions/caches?" + query],
                            capture_output=True, text=True, timeout=40, check=False)
    require(result.returncode == 0, "CACHE_METADATA_READ_FAILED")
    value = json.loads(result.stdout)
    rows, total = value.get("actions_caches"), value.get("total_count")
    require(type(rows) is list and type(total) is int and 0 <= total <= 100
            and len(rows) == total and all(type(row) is dict for row in rows), "CACHE_METADATA_INCOMPLETE")
    exact = [row for row in rows if row.get("key") == CACHE_KEY and row.get("ref") == "refs/heads/main"]
    require(len(exact) == 1, "EXACT_FAILED_CACHE_REQUIRED")
    row = exact[0]
    require(type(row.get("id")) is int and row["id"] == CACHE_ID
            and type(row.get("size_in_bytes")) is int and row["size_in_bytes"] == CACHE_SIZE
            and row.get("version") == CACHE_VERSION, "EXACT_CACHE_IDENTITY_MISMATCH")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write("cache_key=" + CACHE_KEY + "\n")
    return {"status": "EXACT_FAILED_FULL_CACHE_VERIFIED", "cache_id": CACHE_ID,
            "cache_bytes": CACHE_SIZE, "cache_key_sha256": sha(CACHE_KEY.encode()),
            "publication_proven": False}


def archive_snapshots(archive):
    """Read authenticated tar headers and bytes, never extracted current times."""
    result, seen = {}, set()
    with tarfile.open(archive, "r|gz") as handle:
        for member in handle:
            path = PurePosixPath(member.name)
            require(not path.is_absolute() and ".." not in path.parts
                    and not member.issym() and not member.islnk()
                    and (member.isfile() or member.isdir()), "UNSAFE_ARCHIVE_MEMBER")
            name = str(path)
            require(name not in seen and len(seen) < MAX_FILES, "ARCHIVE_MEMBER_SET")
            seen.add(name)
            if not (member.isfile() and name.startswith(SNAPSHOT_PREFIX) and name.endswith(".json")):
                continue
            require(member.size <= MAX_JSON, "SNAPSHOT_SIZE_LIMIT")
            raw = handle.extractfile(member).read()
            require(len(raw) == member.size, "ARCHIVE_SNAPSHOT_TRUNCATED")
            ns = int(Decimal(str(member.mtime)) * 1000000000)
            result[name] = {"sha256": sha(raw), "size": member.size, "tar_mtime_ns": ns}
    require(bool(result), "SAVED_MORNING_SNAPSHOTS_MISSING")
    return result


def extract_checkpoint(cipher, destination, evidence_path, source_root):
    incident_scope(); run_scope()
    cipher, destination, evidence_path, source_root = map(Path, (cipher, destination, evidence_path, source_root))
    bundle = destination.parent.resolve(strict=True)
    require(bundle.parent == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            and not bundle.is_symlink(), "DISPOSABLE_BUNDLE_REQUIRED")
    require(destination.name == "state" and source_root.name == "source" and evidence_path.name == "evidence.json"
            and source_root.parent.resolve() == bundle and evidence_path.parent.resolve() == bundle,
            "DISPOSABLE_PATHS_REQUIRED")
    require(all(not p.exists() and not p.is_symlink() for p in (destination, source_root, evidence_path)),
            "DISPOSABLE_TARGET_EXISTS")
    require(os.environ.get("SELECTED_CHECKPOINT") == CACHE_KEY
            and os.environ.get("RESTORED_CHECKPOINT") == CACHE_KEY
            and os.environ.get("RESTORED_HIT") == "true", "EXACT_FULL_RESTORE_REQUIRED")
    require(cipher.is_file() and not cipher.is_symlink(), "CIPHER_REQUIRED")
    helper = Path(__file__).with_name("extract_runtime_state_v1.py")
    require(file_sha(helper) == EXTRACT_HELPER_SHA, "EXTRACTION_HELPER_HASH")
    token = os.environ.get("G11_PRIVATE_REPO_TOKEN", "")
    require(0 < len(token) <= 4096 and "\n" not in token and "\r" not in token, "DECRYPT_SECRET_REQUIRED")
    archive = bundle / "authenticated.tgz"
    require(not archive.exists() and not archive.is_symlink(), "ARCHIVE_EXISTS")
    encrypted_sha = file_sha(cipher)
    try:
        result = subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
            "--passphrase-fd", "0", "--decrypt", "--output", str(archive), str(cipher)],
            input=(token + "\n").encode(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=900, check=False)
        require(result.returncode == 0, "CHECKPOINT_AUTHENTICATION_FAILED")
        snapshots = archive_snapshots(archive)
        from extract_runtime_state_v1 import extract_complete_state
        with redirect_stdout(io.StringIO()):
            extract_complete_state(archive, destination, decompressor="python")
        for name, value in snapshots.items():
            path = destination / name
            require(path.is_file() and not path.is_symlink() and file_sha(path) == value["sha256"]
                    and path.stat().st_size == value["size"], "EXTRACTED_SNAPSHOT_BYTES_CHANGED")
            value["mtime_ns"] = path.stat().st_mtime_ns
            # tarfile restores POSIX timestamps through a float; tolerate only
            # sub-microsecond representation, never a changed whole lock second.
            require(abs(value["mtime_ns"] - value["tar_mtime_ns"]) <= 1000
                    and value["mtime_ns"] // 1000000000 == value["tar_mtime_ns"] // 1000000000,
                    "EXTRACTED_SNAPSHOT_TIME_CHANGED")
        import missing_morning_rescue_v1 as missing
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            cert = missing.verify_boundary(destination / "rescue", DAY)
            require(cert["authority_sha256"] == BOUNDARY_SHA256, "EXACT_FAILED_BOUNDARY_REQUIRED")
            missing.restore_source(destination, DAY, source_root)
        evidence = {"schema": EVIDENCE_SCHEMA, "day": DAY, "parent_day": PARENT_DAY,
            "source_sha": SOURCE, "boundary_sha256": BOUNDARY_SHA256, **cache_identity(),
            "encrypted_file_sha256": encrypted_sha, "encrypted_bytes": cipher.stat().st_size,
            "extractor_sha256": EXTRACT_HELPER_SHA, "snapshot_files": snapshots}
        evidence["evidence_sha256"] = sha(canonical(evidence))
        with evidence_path.open("x") as output:
            output.write(canonical(evidence).decode() + "\n")
    finally:
        archive.unlink(missing_ok=True)
    return {"status": "FAILED_FULL_CHECKPOINT_AUTHENTICATED_WITHOUT_RESET", "day": DAY,
            "cache_id": CACHE_ID, "encrypted_file_sha256": encrypted_sha,
            "encrypted_bytes": cipher.stat().st_size, "snapshot_files": len(snapshots),
            "evidence_sha256": evidence["evidence_sha256"], "publication_proven": False}


def validate_checkpoint_evidence(state, evidence):
    state = Path(state)
    require(type(evidence) is dict, "CHECKPOINT_EVIDENCE_REQUIRED")
    unsigned = dict(evidence); supplied = unsigned.pop("evidence_sha256", None)
    require(type(supplied) is str and HEX.fullmatch(supplied) and supplied == sha(canonical(unsigned)),
            "CHECKPOINT_EVIDENCE_HASH")
    require(evidence.get("schema") == EVIDENCE_SCHEMA and evidence.get("day") == DAY
            and evidence.get("parent_day") == PARENT_DAY and evidence.get("source_sha") == SOURCE
            and evidence.get("boundary_sha256") == BOUNDARY_SHA256
            and all(evidence.get(k) == v for k, v in cache_identity().items())
            and evidence.get("extractor_sha256") == EXTRACT_HELPER_SHA,
            "CHECKPOINT_EVIDENCE_SCOPE")
    require(type(evidence.get("encrypted_file_sha256")) is str
            and HEX.fullmatch(evidence["encrypted_file_sha256"])
            and type(evidence.get("encrypted_bytes")) is int and evidence["encrypted_bytes"] > 0,
            "AUTHENTICATED_CIPHER_BINDING")
    expected = evidence.get("snapshot_files")
    require(type(expected) is dict and 0 < len(expected) <= MAX_FILES, "SNAPSHOT_INVENTORY_REQUIRED")
    actual = {p.relative_to(state).as_posix() for p in (state / SNAPSHOT_PREFIX).glob("*.json")}
    require(actual == set(expected), "SNAPSHOT_INVENTORY_CHANGED")
    for name, value in expected.items():
        require(type(name) is str and name.startswith(SNAPSHOT_PREFIX) and "/" not in name[len(SNAPSHOT_PREFIX):]
                and type(value) is dict, "SNAPSHOT_INVENTORY_PATH")
        path = state / name
        require(path.is_file() and not path.is_symlink(), "SNAPSHOT_REGULAR_FILE_REQUIRED")
        info = path.stat()
        require(value.get("sha256") == file_sha(path) and value.get("size") == info.st_size
                and type(value.get("mtime_ns")) is int and value["mtime_ns"] == info.st_mtime_ns
                and type(value.get("tar_mtime_ns")) is int
                and abs(value["mtime_ns"] - value["tar_mtime_ns"]) <= 1000
                and value["mtime_ns"] // 1000000000 == value["tar_mtime_ns"] // 1000000000,
                "SNAPSHOT_BYTES_OR_TIME_CHANGED")
    return expected


def no_current_results(receipt):
    source_id = receipt.get("SOURCE_ID", "")
    urls = " ".join(str(receipt.get(k, "")) for k in ("URL", "FINAL_URL")).lower()
    require(source_id != "result-k-20261205" and "raceresult" not in urls
            and "k261205.lzh" not in urls, "CURRENT_RESULTS_PROHIBITED")


def verified_snapshot(state, name, snapshots, receipts):
    require(re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,159}", name) is not None, "SNAPSHOT_NAME")
    path = state / SNAPSHOT_PREFIX / (name + ".json")
    key = path.relative_to(state).as_posix()
    require(key in snapshots, "REQUIRED_SNAPSHOT_MISSING")
    value = read_json(path)
    require(set(value) == {"SCHEMA", "STAGE", "NAME", "SOURCE_SHA256", "SOURCE_RECEIPTS", "PAYLOAD"}
            and value.get("SCHEMA") == "G11_CANONICAL_PARSED_SNAPSHOT"
            and value.get("STAGE") == "MORNING" and value.get("NAME") == name
            and type(value.get("PAYLOAD")) is dict, "SNAPSHOT_ENVELOPE")
    sources = value["SOURCE_RECEIPTS"]
    require(type(sources) is list and bool(sources) and all(type(r) is dict for r in sources), "SNAPSHOT_RECEIPTS")
    ids = [r.get("SOURCE_ID") for r in sources]
    require(all(type(i) is str and re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,159}", i) for i in ids)
            and len(set(ids)) == len(ids) and value["SOURCE_SHA256"] == [r.get("SHA256") for r in sources],
            "SNAPSHOT_SOURCE_SET")
    for receipt in sources:
        no_current_results(receipt)
        require(receipts.get(receipt["SOURCE_ID"]) == receipt, "SNAPSHOT_RECEIPT_BYTES_CHANGED")
    return {"SNAPSHOT": value, "SNAPSHOT_SHA256": snapshots[key]["sha256"],
            "mtime_ns": snapshots[key]["tar_mtime_ns"]}


def verified_saved(state, source_root, checkpoint_evidence, now=None):
    """Return private in-memory row bindings and a safe inventory summary."""
    now = incident_scope(now)
    require(not Path(state).is_symlink() and not Path(source_root).is_symlink(), "AUDIT_ROOT_SYMLINK")
    state, source_root = Path(state).resolve(strict=True), Path(source_root).resolve(strict=True)
    snapshots = validate_checkpoint_evidence(state, checkpoint_evidence)
    import missing_morning_rescue_v1 as missing
    cert = missing.verify_boundary(state / "rescue", DAY, source_root=source_root)
    require(cert["authority_sha256"] == BOUNDARY_SHA256 and cert["runtime_source_sha"] == SOURCE
            and cert["parent_operational_date_jst"] == PARENT_DAY, "EXACT_FAILED_BOUNDARY_REQUIRED")
    created = timestamp(cert["created_at_jst"])
    failure = read_json(state / "recovery-failures" / DAY / (FAILED_RUN + ".json"))
    failed_at = timestamp(failure.get("at_jst"))
    require(failure.get("source_sha") == SOURCE and failure.get("reason") == "WILD_BET_RUNTIME_STATUS"
            and created <= failed_at <= now, "EXACT_FAILED_RUN_RECEIPT_REQUIRED")
    # Failure receipts use the original clock's whole-second precision.
    failure_upper = failed_at + timedelta(seconds=1)
    absent = {name: not (state / "rescue" / name).exists()
              for name in ("feed.json", "generation-evidence.json", "delivery.json")}
    require(all(absent.values()), "BASELINE_OR_DELIVERY_ALREADY_EXISTS")
    require(not any((state / "rescue/store/snapshots/predeadline").glob("*.json"))
            and not any((state / "rescue/store/snapshots/night").glob("*.json")), "LATER_PHASE_ALREADY_EXISTS")
    receipts = {}
    for path in sorted((state / "rescue/store/responses").glob("*/receipt.json")):
        receipt = read_json(path); source_id = path.parent.name
        require(not path.parent.is_symlink() and receipt.get("SOURCE_ID") == source_id
                and receipt.get("SCHEMA") == "G11_CANONICAL_OFFICIAL_RESPONSE_RECEIPT"
                and receipt.get("STATUS") == "HTTP_200_BYTE_EXACT_READBACK", "RESPONSE_RECEIPT_IDENTITY")
        raw = path.with_name("response.bin")
        require(raw.is_file() and not raw.is_symlink() and type(receipt.get("SIZE_BYTES")) is int
                and receipt["SIZE_BYTES"] == raw.stat().st_size
                and receipt.get("SHA256") == file_sha(raw), "OFFICIAL_RESPONSE_BYTES_CHANGED")
        captured = timestamp(receipt.get("CAPTURED_AT_JST"))
        require(created <= captured < failure_upper, "OFFICIAL_CAPTURE_TIME")
        no_current_results(receipt)
        receipts[source_id] = receipt
    require(bool(receipts), "OFFICIAL_RECEIPTS_MISSING")
    load = lambda name: verified_snapshot(state, name, snapshots, receipts)
    official = load("official-day-input")
    payload = official["SNAPSHOT"]["PAYLOAD"]
    require(payload.get("OPERATIONAL_DATE_JST") == DAY and type(payload.get("RACES")) is list
            and 0 < len(payload["RACES"]) <= 288, "OFFICIAL_INPUT_DAY_AND_SCOPE")
    deadlines = {}
    for race in payload["RACES"]:
        require(type(race) is dict and race.get("operational_date") == DAY
                and type(race.get("race_no")) is int, "OFFICIAL_RACE_IDENTITY")
        key = DAY.replace("-", "") + "-" + str(race.get("venue_code")) + "-" + f'{race["race_no"]:02d}'
        deadline = timestamp(race.get("deadline_jst"))
        require(RACE.fullmatch(key) and key not in deadlines and deadline.date().isoformat() == DAY,
                "OFFICIAL_RACE_DEADLINE")
        deadlines[key] = deadline
    workbook = load("workbook-projection")
    projection = workbook["SNAPSHOT"]["PAYLOAD"]
    require(projection.get("OPERATIONAL_DATE_JST") == DAY
            and type(projection.get("LOCK49_FIELDS")) is list
            and "標準レースキー" in projection["LOCK49_FIELDS"]
            and type(projection.get("LOCK49_ROWS")) is list, "SAVED_WORKBOOK_REQUIRED")
    field = projection["LOCK49_FIELDS"].index("標準レースキー")
    keys = [row[field] for row in projection["LOCK49_ROWS"]
            if type(row) is list and len(row) == len(projection["LOCK49_FIELDS"])]
    require(len(keys) == len(projection["LOCK49_ROWS"]) and len(set(keys)) == len(keys)
            and set(keys) == set(deadlines), "WORKBOOK_RACE_BINDING")
    current_keys = {Path(n).stem.removeprefix("current-growth-p3-") for n in snapshots
                    if Path(n).stem.startswith("current-growth-p3-")}
    v53_keys = {Path(n).stem.removeprefix("abeken-v53-shadow-morning-") for n in snapshots
               if Path(n).stem.startswith("abeken-v53-shadow-morning-")}
    require(current_keys <= deadlines.keys() and v53_keys <= deadlines.keys(), "SAVED_RACE_SCOPE")
    rows, p3_times, v53_times, verified_v53 = {}, [], [], {}
    for key in sorted(v53_keys):
        v53 = load("abeken-v53-shadow-morning-" + key); value = v53["SNAPSHOT"]["PAYLOAD"]
        result = value.get("RESULT")
        require(type(result) is dict and value.get("STATUS") == "ABEKEN_V53_MORNING_READY"
                and value.get("RACE_KEY") == key and value.get("INPUT_SNAPSHOT_SHA256") == official["SNAPSHOT_SHA256"]
                and result.get("STATUS") == "READY" and result.get("SNAPSHOT_TYPE") == "MORNING"
                and result.get("RACE_ID") == key and result.get("RACE_DATE") == DAY
                and result.get("RUNTIME_LOGIC_VERSION") == cert["abeken_v53"]["logic_version"]
                and result.get("LEGACY_45_FALLBACK") is False, "V53_SAVED_INPUT_CHAIN")
        v_at = timestamp(result.get("LOCKED_AT"))
        v_mtime = datetime.fromtimestamp(v53["mtime_ns"] / 1000000000, JST)
        require(created <= v_at <= v_mtime + timedelta(seconds=1) and v_mtime < failure_upper
                and max(v_at, v_mtime) < deadlines[key], "V53_ORIGINAL_LOCK_TIME")
        v53_times.append(v_at)
        verified_v53[key] = (v53, result)
    for key in sorted(current_keys):
        current = load("current-growth-p3-" + key); p3 = current["SNAPSHOT"]["PAYLOAD"]
        original = load("prediction-" + key); base = original["SNAPSHOT"]["PAYLOAD"]
        unsigned = dict(p3); content_sha = unsigned.pop("CONTENT_SHA256", None)
        require(p3.get("SCHEMA") == "G11_CURRENT_GROWTH_P3_RUNTIME_V1"
                and p3.get("STATUS") == "CURRENT_GROWTH_P3_MORNING_FORMAL_OUTPUT"
                and p3.get("RACE_ID") == key and p3.get("SNAPSHOT") == "MORNING"
                and content_sha == sha(canonical(unsigned) + b"\n")
                and p3.get("INPUT_PREDICTION_SNAPSHOT_SHA256") == original["SNAPSHOT_SHA256"]
                and base.get("STATUS") == "MORNING_PREDICTION_COMPLETE_NO_MARKET_ODDS"
                and base.get("RACE_KEY") == key and base.get("INPUT_SNAPSHOT_SHA256") == official["SNAPSHOT_SHA256"]
                and base.get("PURCHASE_EXECUTED") is False, "P3_SAVED_INPUT_CHAIN")
        at = datetime.fromtimestamp(current["mtime_ns"] / 1000000000, JST)
        require(created <= at < failure_upper and at < deadlines[key], "P3_ORIGINAL_LOCK_TIME")
        p3_times.append(at)
        if key not in v53_keys:
            continue
        v53, result = verified_v53[key]
        rows[key] = {"deadline_jst": deadlines[key].isoformat(),
            "p3_snapshot_sha256": current["SNAPSHOT_SHA256"], "v4_snapshot_sha256": v53["SNAPSHOT_SHA256"],
            "p3_locked_at_jst": at.replace(microsecond=0).isoformat(), "v4_locked_at_jst": result["LOCKED_AT"],
            "official_input_sha256": official["SNAPSHOT_SHA256"], "p3_prediction_sha256": original["SNAPSHOT_SHA256"]}
    require(bool(rows), "NO_VERIFIED_SAVED_PAIR")
    report = {"status": "SAVED_RESCUE_SNAPSHOT_INVENTORY_VERIFIED", "day": DAY,
        "cache_id": CACHE_ID, "encrypted_file_sha256": checkpoint_evidence["encrypted_file_sha256"],
        "boundary_sha256": BOUNDARY_SHA256, "runtime_source_sha": SOURCE,
        "parent_authority_sha256": cert["parent_authority_sha256"],
        "model_set_sha256": cert["model_set_sha256"], "model_files": len(cert["model_files"]),
        "source_files": len(cert["source_files"]), "official_input_sha256": official["SNAPSHOT_SHA256"],
        "official_receipts": len(receipts), "official_races": len(deadlines), "snapshot_files": len(snapshots),
        "saved_current_p3": len(current_keys), "saved_v53": len(v53_keys), "verified_saved_pairs": len(rows),
        "current_p3_without_v53": len(current_keys - v53_keys), "v53_without_current_p3": len(v53_keys - current_keys),
        "now_expired_saved_pairs": sum(now >= deadlines[key] for key in rows),
        "publication_margin_saved_pairs": sum(now + timedelta(seconds=300) < deadlines[key] for key in rows),
        "p3_first_saved_at_jst": min(p3_times).isoformat(), "p3_last_saved_at_jst": max(p3_times).isoformat(),
        "v53_first_locked_at_jst": min(v53_times).isoformat(), "v53_last_locked_at_jst": max(v53_times).isoformat(),
        "baseline_feed_absent": absent["feed.json"], "generation_evidence_absent": absent["generation-evidence.json"],
        "delivery_receipt_absent": absent["delivery.json"], "canonical_morning_promoted": False,
        "formal_authority_present": False, "normal_lock_files": 0, "current_results_used": False,
        "snapshot_inventory_sha256": sha(canonical(snapshots)),
        "production_mutated": False, "prediction_executed": False, "official_http": 0,
        "site_write": False, "publication_proven": False,
        "original_generation_start_times": "NOT_RECORDED_NO_BACKFILL"}
    return {"report": report, "certificate": cert, "rows": rows,
            "official_input_sha256": official["SNAPSHOT_SHA256"], "workbook_sha256": workbook["SNAPSHOT_SHA256"],
            "snapshot_inventory_sha256": report["snapshot_inventory_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("select")
    extract = commands.add_parser("extract")
    for name in ("cipher", "destination", "evidence", "source-root"):
        extract.add_argument("--" + name, type=Path, required=True)
    check = commands.add_parser("check")
    for name in ("state", "evidence", "source-root"):
        check.add_argument("--" + name, type=Path, required=True)
    check.add_argument("--host-netns", required=True)
    check.add_argument("--project", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "select":
            report = select_checkpoint()
        elif args.command == "extract":
            report = extract_checkpoint(args.cipher, args.destination, args.evidence, args.source_root)
        else:
            bundle = args.state.parent.resolve(strict=True)
            require(args.source_root.parent.resolve(strict=True) == bundle
                    and args.evidence.parent.resolve(strict=True) == bundle, "CHECK_BUNDLE_BINDING")
            enforce_checker_isolation(bundle, args.host_netns)
            evidence = read_json(args.evidence)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                checked = verified_saved(args.state, args.source_root, evidence)
            report = checked["report"]
            # Inventory remains separately visible if optional projection fails.
            print(json.dumps(report, sort_keys=True, separators=(",", ":")))
            if not args.project:
                return 0
            from saved_missing_morning_projection_v1 import project_saved
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                projected = project_saved(args.state, args.source_root, evidence)
            receipt = projected["receipt"]
            unsigned_receipt = dict(receipt); receipt_sha = unsigned_receipt.pop("receipt_sha256", None)
            require(receipt_sha == sha(canonical(unsigned_receipt))
                    and receipt.get("feed_sha256") == sha(canonical(projected["feed"]) + b"\n"),
                    "PROJECTION_REPORT_DIGEST_BINDING")
            report = {"status": "SAVED_RESCUE_READ_ONLY_PROJECTION_VERIFIED", "day": DAY,
                      "receipt_sha256": receipt_sha,
                      "feed_sha256": receipt["feed_sha256"],
                      "projected_races": len(projected["feed"]["races"]),
                      "rescued_races": projected["feed"]["same_day_rescue"]["rescued_race_count"],
                      "prediction_executed": False, "official_http": 0, "site_write": False,
                      "production_mutated": False, "publication_proven": False}
        print(json.dumps(report, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception as exc:
        code = str(exc).removeprefix("MISSING_MORNING_RESCUE:")
        print(json.dumps({"status": "BLOCKED", "error_code": safe_error(RuntimeError(code))}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
