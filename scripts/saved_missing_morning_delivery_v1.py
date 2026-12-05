"""One explicitly admitted transport of the audited, already saved Dec5 LOCKs.

Rendering is an offline read-only process. A different process validates its
capsule, retains only a distinct projection receipt and feeds the existing
transport. This module never invokes the prediction or acquisition runner.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

import missing_morning_rescue_v1 as missing
import missing_morning_handoff_v1 as handoff

DAY = "2026-12-05"
SOURCE = "d82ac5fc8aa785fdc68465f8264948113dc52c5a"
FAILED_RUN = 47455755607
# Authenticated by run 47461969457; merge requires corrected audit 47462972938 PASS.
AUDITED_CIPHER_SHA256 = "fe80bcfd71c094b16e6bea03ea6eda045ff5ea220797774237fbd579408ca811"
CAPSULE_SCHEMA = "G11_SAVED_MISSING_MORNING_CAPSULE_V1"
SAVED_SCHEMA = "G11_SAVED_MISSING_MORNING_DELIVERY_BINDING_V1"
BUNDLE_NAME = "g11-saved-missing-morning-bundle"
NEW_FILES = {"rescue/feed.json", "rescue/saved-projection.json"}
MAX_CAPSULE_BYTES = 24 * 1024 * 1024
PUBLICATION_RESERVE_SECONDS = 900


def require(ok, reason):
    if not ok:
        raise RuntimeError("SAVED_MISSING_MORNING_DELIVERY:" + reason)


def canonical(value):
    return missing.canonical(value)


def digest(value):
    return missing.sha(canonical(value))


def feed_bytes(feed):
    return canonical(feed) + b"\n"


def pin():
    require(re.fullmatch(r"[a-f0-9]{64}", AUDITED_CIPHER_SHA256) is not None,
            "ACTUAL_READ_ONLY_AUDIT_REQUIRED")


def scope():
    pin()
    require(os.environ.get("GITHUB_REPOSITORY") == handoff.dispatcher.REPOSITORY
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_RUN_ATTEMPT") == "1"
            and os.environ.get("G11_MISSING_MORNING_SAVED") == "true"
            and os.environ.get("G11_MISSING_MORNING_APPROVED_SOURCE_SHA") == SOURCE
            and os.environ.get("GITHUB_RUN_ID", "").isdecimal()
            and not os.environ.get("G11_RELAY_NOW_JST"), "EXPLICIT_FIRST_ATTEMPT_REQUIRED")
    now = missing.clock()
    require(now.utcoffset() == timedelta(hours=9) and now.date().isoformat() == DAY
            and now.hour >= 8, "CURRENT_REVIEWED_DAY_REQUIRED")
    return now


def read_object(path, *, private=False):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "REGULAR_FILE_REQUIRED")
    info = path.stat()
    require(0 < info.st_size <= MAX_CAPSULE_BYTES, "OBJECT_SIZE")
    if private:
        require(stat.S_IMODE(info.st_mode) == 0o600 and info.st_uid == os.getuid(),
                "PRIVATE_CAPSULE_REQUIRED")
    value = json.loads(path.read_bytes())
    require(isinstance(value, dict), "OBJECT_REQUIRED")
    return value


def tree_digest(state, excluded=()):
    return digest({k: v for k, v in missing.inventory(Path(state)).items() if k not in excluded})


def validate_evidence(evidence):
    pin()
    require(evidence.get("encrypted_file_sha256") == AUDITED_CIPHER_SHA256,
            "AUDITED_CIPHERTEXT_CHANGED")


def validate_projection(feed, receipt, evidence, cert, rows=None):
    from saved_missing_morning_projection_v1 import RECEIPT_SCHEMA
    require(handoff.same_boundary(feed, cert, DAY), "NONFORMAL_FEED_BINDING")
    require(feed.get("source", {}).get("run_id") == FAILED_RUN
            and feed.get("ACCOUNTING_CLASS") == "TODAY_RESCUE"
            and feed.get("research_db", {}).get("available") is False,
            "SAVED_SOURCE_AND_ACCOUNTING")
    unsigned = dict(receipt)
    supplied = unsigned.pop("receipt_sha256", None)
    require(supplied == digest(unsigned) and receipt.get("schema") == RECEIPT_SCHEMA
            and receipt.get("operational_date_jst") == DAY
            and receipt.get("runtime_source_sha") == SOURCE
            and receipt.get("source_run_id") == FAILED_RUN
            and receipt.get("boundary_sha256") == cert["authority_sha256"]
            and receipt.get("checkpoint_evidence_sha256") == digest(evidence)
            and receipt.get("feed_sha256") == missing.sha(feed_bytes(feed)),
            "PROJECTION_RECEIPT_BINDING")
    require(all(receipt.get(k) is False for k in ("generation_evidence_created", "acquisition_executed",
                "canonical_morning_promoted", "site_write"))
            and all(type(receipt.get(k)) is int and receipt[k] == 0
                    for k in ("prediction_recalculation", "normal_locks_written", "research_writes"))
            and receipt.get("state_unchanged") is True
            and receipt.get("publication_safety_margin_seconds") == PUBLICATION_RESERVE_SECONDS,
            "PROJECTION_READ_ONLY_CONTRACT")
    admitted = {}
    for row in feed["races"]:
        require(row.get("result_trifecta") is None and row.get("payout") is None
                and not row.get("predeadline") and row.get("research_eligible") is False,
                "MORNING_RESULT_OR_LIVE_PRESENT")
        proof = row.get("same_day_rescue_lock")
        if not proof:
            require(not row.get("practical_bets") and not row.get("abeken_shadow"),
                    "UNADMITTED_PREDICTION_PRESENT")
            continue
        key = row["key"]
        require(key not in admitted and isinstance(proof, dict), "DUPLICATE_LOCK")
        require(row.get("p3_snapshot_sha256") == proof.get("p3_snapshot_sha256")
                and ((row.get("abeken_shadow") or {}).get("v53") or {}).get("morning", {}).get("snapshot_sha256")
                    == proof.get("v4_snapshot_sha256"), "VISIBLE_SNAPSHOT_BINDING")
        if rows is not None:
            expected = rows.get(key)
            require(expected is not None and row["deadline_jst"] == expected["deadline_jst"]
                    and all(proof.get(k) == expected[k] for k in
                            ("p3_snapshot_sha256", "p3_locked_at_jst", "v4_snapshot_sha256",
                             "v4_locked_at_jst", "official_input_sha256")), "ORIGINAL_SAVED_LOCK_BINDING")
        admitted[key] = proof
    require(bool(admitted) and len(admitted) == receipt.get("rescued_races")
            == feed["same_day_rescue"].get("rescued_race_count")
            and digest(admitted) == receipt.get("original_lock_evidence_sha256"), "ADMITTED_LOCK_SET")
    return admitted


def render(state, source, evidence_path, host_netns):
    """Return a capsule on stdout only; workflow redirects to a private file."""
    from recovery_inventory_v1 import enforce_checker_isolation
    from audit_saved_missing_morning_v1 import validate_checkpoint_evidence
    from saved_missing_morning_projection_v1 import project_saved
    pin()
    state, source, evidence_path = map(Path, (state, source, evidence_path))
    bundle = state.parent.resolve(strict=True)
    require(source.parent.resolve(strict=True) == bundle and evidence_path.parent.resolve(strict=True) == bundle,
            "RENDER_BUNDLE_BINDING")
    enforce_checker_isolation(bundle, host_netns)
    evidence = read_object(evidence_path)
    validate_evidence(evidence)
    validate_checkpoint_evidence(state, evidence)
    before = tree_digest(state)
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        projected = project_saved(state, source, evidence, publication_margin_seconds=PUBLICATION_RESERVE_SECONDS)
    require(tree_digest(state) == before, "RENDER_STATE_CHANGED")
    return {"schema": CAPSULE_SCHEMA, "feed": projected["feed"], "receipt": projected["receipt"],
            "checkpoint_evidence": evidence, "original_state_inventory_sha256": before}


def exclusive(path, data):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())


def wire_digest(feed):
    """Exercise the actual transport projection before checkpoint transfer."""
    import daily_runtime_delivery_v1 as delivery
    hot = delivery.hot
    # The actual sender reads the immutable, canonically serialized feed file.
    feed = json.loads(feed_bytes(feed))
    with tempfile.TemporaryDirectory(prefix="g11-saved-wire-") as temporary:
        path = Path(temporary) / "feed.json"
        path.write_bytes(feed_bytes(feed))
        with redirect_stdout(io.StringIO()):
            hot.project_morning_base(path)
        projected = read_object(path)
    for field in ("SNAPSHOT_CLASS", "CANONICAL_MORNING_PROMOTED", "RESEARCH_ELIGIBLE_AS_MORNING",
                  "MORNING_HISTORY_BACKFILL", "ACCOUNTING_CLASS", "same_day_rescue"):
        projected[field] = feed[field]
    original = {row["key"]: row for row in feed["races"]}
    require(len(projected["races"]) == len(original)
            and {row["key"] for row in projected["races"]} == set(original), "WIRE_RACE_SET_CHANGED")
    for row in projected["races"]:
        before = original[row["key"]]
        if before.get("same_day_rescue_lock"):
            row["same_day_rescue_lock"] = before["same_day_rescue_lock"]
        for field in ("same_day_rescue_lock", "practical_bets", "p3_production_bets", "p3_snapshot_sha256",
                      "production_points", "p3_head", "axis", "abeken_shadow"):
            require(row.get(field) == before.get(field), "WIRE_LOCK_CHANGED:" + field)
    delivery.recount_rescue_abeken(projected)
    data = hot.compact(projected)
    require(len(data) <= hot.BASE_BUDGET, "WIRE_BUDGET")
    return hot.hash_bytes(data)


def stage(bundle, capsule_path, cipher, workspace):
    """Validate before any move; write only the two distinct saved documents."""
    scope()
    from audit_saved_missing_morning_v1 import verified_saved
    bundle, workspace = Path(bundle), Path(workspace).resolve(strict=True)
    require(not bundle.is_symlink() and bundle.name == BUNDLE_NAME
            and bundle.parent.resolve(strict=True) == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True),
            "DISPOSABLE_BUNDLE_REQUIRED")
    bundle = bundle.resolve(strict=True)
    state, source = bundle / "state", bundle / "source"
    evidence = read_object(bundle / "evidence.json")
    validate_evidence(evidence)
    require(Path(cipher).is_file() and not Path(cipher).is_symlink()
            and missing.file_sha(Path(cipher)) == AUDITED_CIPHER_SHA256, "ACTUAL_CIPHER_READBACK")
    capsule = read_object(capsule_path, private=True)
    require(capsule.get("schema") == CAPSULE_SCHEMA and capsule.get("checkpoint_evidence") == evidence
            and capsule.get("original_state_inventory_sha256") == tree_digest(state), "CAPSULE_STATE_BINDING")
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        checked = verified_saved(state, source, evidence)
    feed, receipt = capsule["feed"], capsule["receipt"]
    validate_projection(feed, receipt, evidence, checked["certificate"], checked["rows"])
    require(receipt.get("snapshot_inventory_sha256") == checked["snapshot_inventory_sha256"],
            "SNAPSHOT_INVENTORY_BINDING")
    require(tree_digest(state) == capsule["original_state_inventory_sha256"], "STAGING_STATE_CHANGED")
    wire_sha = wire_digest(feed)
    target, private, output = workspace / ".relay-state", workspace / ".g11-private", workspace / ".relay-output"
    require(all(not p.exists() and not p.is_symlink() for p in (target, private, output)), "WORKSPACE_TARGET_EXISTS")
    require(state.stat().st_dev == source.stat().st_dev == workspace.stat().st_dev, "SAME_FILESYSTEM_REQUIRED")
    saved = {"schema": SAVED_SCHEMA, "checkpoint_evidence": evidence, "projection_receipt": receipt,
             "original_state_inventory_sha256": capsule["original_state_inventory_sha256"],
             "delivery_run_id": os.environ["GITHUB_RUN_ID"], "wire_payload_sha256": wire_sha}
    saved["binding_sha256"] = digest(saved)
    state.rename(target)
    source.rename(private)
    exclusive(target / "rescue/feed.json", feed_bytes(feed))
    exclusive(target / "rescue/saved-projection.json", feed_bytes(saved))
    output.mkdir(mode=0o700)
    exclusive(output / "feed.json", feed_bytes(feed))
    require(tree_digest(target, NEW_FILES) == capsule["original_state_inventory_sha256"],
            "STAGED_ORIGINAL_STATE_CHANGED")
    return {"status": "AUDITED_SAVED_PROJECTION_STAGED", "rescued_races": receipt["rescued_races"],
            "feed_sha256": receipt["feed_sha256"], "prediction_executed": False, "site_write": False}


def verify_staged(state, source, feed_path, *, delivered=False):
    scope()
    from audit_saved_missing_morning_v1 import validate_checkpoint_evidence
    state, source, feed_path = map(Path, (state, source, feed_path))
    saved = read_object(state / "rescue/saved-projection.json")
    unsigned = dict(saved); expected = unsigned.pop("binding_sha256", None)
    require(saved.get("schema") == SAVED_SCHEMA and expected == digest(unsigned)
            and saved.get("delivery_run_id") == os.environ["GITHUB_RUN_ID"], "STAGED_BINDING_CHANGED")
    evidence, receipt = saved["checkpoint_evidence"], saved["projection_receipt"]
    validate_evidence(evidence)
    validate_checkpoint_evidence(state, evidence)
    cert = missing.verify_boundary(state / "rescue", DAY, source_root=source)
    feed = read_object(feed_path)
    require(feed_path.read_bytes() == (state / "rescue/feed.json").read_bytes() == feed_bytes(feed),
            "SAVED_FEED_BYTES_CHANGED")
    validate_projection(feed, receipt, evidence, cert)
    require(wire_digest(feed) == saved.get("wire_payload_sha256"), "WIRE_PROJECTION_CHANGED")
    require(not (state / "rescue/generation-evidence.json").exists(), "GENERATION_EVIDENCE_PROHIBITED")
    allowed = NEW_FILES | ({"rescue/delivery.json"} if delivered else set())
    require(tree_digest(state, allowed) == saved["original_state_inventory_sha256"], "SAVED_STATE_CHANGED")
    if delivered:
        delivery = read_object(state / "rescue/delivery.json")
        require(delivery.get("status") == "PASS" and delivery.get("site_get_readback") == "PASS"
                and delivery.get("authority_sha256") == cert["authority_sha256"], "SUCCESSFUL_DELIVERY_REQUIRED")
    else:
        require(not (state / "rescue/delivery.json").exists(), "DELIVERY_ALREADY_ATTEMPTED")
    return feed, cert


def require_live_margin(feed):
    now = scope()
    rows = [row for row in feed["races"] if row.get("same_day_rescue_lock")]
    require(rows and all(datetime.fromisoformat(row["deadline_jst"]) > now + timedelta(seconds=60)
                         for row in rows), "PUBLICATION_MARGIN_EXPIRED")


def received_before_deadlines(feed, projection_receipt, headers):
    value = headers.get("x-g11-received-at")
    require(isinstance(value, str) and value, "ACTUAL_SERVER_RECEIPT_TIME_REQUIRED")
    received = datetime.fromisoformat(value.replace("Z", "+00:00"))
    projected = datetime.fromisoformat(projection_receipt["projected_at_jst"])
    require(received.tzinfo is not None and projected.tzinfo is not None
            and projected <= received and received.astimezone(projected.tzinfo).date().isoformat() == DAY
            and all(received < datetime.fromisoformat(row["deadline_jst"])
                    for row in feed["races"] if row.get("same_day_rescue_lock")),
            "ACTUAL_PUBLICATION_NOT_BEFORE_DEADLINE")
    return received.astimezone(projected.tzinfo).isoformat()


def publish(state, source, feed_path, origin):
    """One existing OIDC POST, only after saved-state and actual absence checks."""
    require(origin.rstrip("/") == missing.SITE, "SITE_ORIGIN")
    require(os.environ.get("G11_SAVED_PREPUBLICATION_FULL_READY") == "true",
            "EXACT_PREPUBLICATION_FULL_READBACK_REQUIRED")
    feed, cert = verify_staged(state, source, feed_path)
    require_live_margin(feed)
    _parent_root, _daily, owner, proof = missing._parent(Path(state), DAY)
    missing._confirm_site_absence(origin, DAY, owner, proof)
    require_live_margin(feed)
    import daily_runtime_delivery_v1 as delivery
    receipt = delivery.deliver(Path(state), Path(feed_path), origin, attempts=1, include_optional_inputs=False)
    verify_staged(state, source, feed_path, delivered=True)
    saved = read_object(Path(state) / "rescue/saved-projection.json")
    require(receipt.get("site_payload_sha256") == saved["wire_payload_sha256"], "PUBLISHED_WIRE_CHANGED")
    actual, headers, _raw = delivery.hot.fetch(origin + "/api/g11-feed?date=" + DAY)
    require(headers.get("x-g11-source-feed-sha256") == saved["wire_payload_sha256"]
            and handoff.same_boundary(actual, cert, DAY)
            and actual.get("same_day_rescue") == feed["same_day_rescue"], "ACTUAL_SERVER_RECEIPT_BINDING")
    received = received_before_deadlines(feed, saved["projection_receipt"], headers)
    return {"status": "SAVED_RESCUE_DELIVERY_VERIFIED", "site_payload_sha256": receipt["site_payload_sha256"],
            "rescued_races": receipt["rescued_race_count"], "prediction_executed": False,
            "site_get_readback": "PASS", "actual_received_at_jst": received,
            "all_admitted_predictions_received_before_deadline": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("preflight")
    rendering = commands.add_parser("render")
    for name in ("state", "source", "evidence"):
        rendering.add_argument("--" + name, type=Path, required=True)
    rendering.add_argument("--host-netns", required=True)
    staging = commands.add_parser("stage")
    for name in ("bundle", "capsule", "cipher", "workspace"):
        staging.add_argument("--" + name, type=Path, required=True)
    publishing = commands.add_parser("publish")
    for name in ("state", "source", "feed"):
        publishing.add_argument("--" + name, type=Path, required=True)
    publishing.add_argument("--origin", required=True)
    args = parser.parse_args()
    try:
        if args.command == "preflight":
            scope(); result = {"status": "SAVED_ONLY_CONTEXT_VERIFIED"}
        elif args.command == "render":
            result = render(args.state, args.source, args.evidence, args.host_netns)
        elif args.command == "stage":
            result = stage(args.bundle, args.capsule, args.cipher, args.workspace)
        else:
            result = publish(args.state, args.source, args.feed, args.origin)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception as error:
        from recovery_inventory_v1 import safe_error
        print(json.dumps({"status": "BLOCKED", "error_code": safe_error(error)}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
