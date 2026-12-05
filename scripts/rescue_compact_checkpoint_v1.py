"""Complete cumulative checkpoints for the admitted Dec 5 nonformal LIVE.

The original authenticated full ciphertext remains the physical base. A small
authenticated archive carries every replacement and complete inventories; no
parent, source, model, MORNING record, or previously saved LIVE is omitted.
Only an exact remote readback can produce ``ready=true``. This module neither
collects inputs nor invokes a predictor or a Site write.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile

import encrypt_runtime_state_v1 as checkpoint
import missing_morning_rescue_v1 as missing

DAY = "2026-12-05"
SOURCE = "d82ac5fc8aa785fdc68465f8264948113dc52c5a"
BOUNDARY = "dbc79312db0862726318f1ec57416bfa242305c70a3d46ee95adccb238945c71"
REPOSITORY = "tatsuuut/-g11-official-data-relay"
SCHEMA = "G11_NONFORMAL_RESCUE_COMPLETE_DELTA_V1"
BASE_SCHEMA = "G11_NONFORMAL_RESCUE_AUTHENTICATED_BASE_V1"
PROOF_SCHEMA = "G11_NONFORMAL_RESCUE_COMPLETE_READBACK_V1"
RECOVERY_SCHEMA = "G11_NONFORMAL_RESCUE_COMPACT_RECOVERY_V1"
STATE = Path(".relay-state")
OUT = Path(".relay-output")
CIPHER = Path(".relay-cache/state.tgz.gpg")
SOURCE_ROOT = Path(".g11-private")
LIVE_PREFIX = "rescue/store/snapshots/predeadline/"
TRANSPORT_FILES = frozenset({"rescue/predeadline-audit.json", "rescue/live-write-receipts.json",
    "rescue/predeadline-delivery.json", "rescue/predeadline-checkpoint-feed.json",
    "rescue/predeadline-public-readback.json"})


def require(ok, code):
    if not ok:
        raise ValueError("RESCUE_COMPACT_" + code)


def digest(value):
    return hashlib.sha256(checkpoint.canonical(value)).hexdigest()


def read(path):
    return missing.read(Path(path))


def _identity(path, info=None):
    info = info or Path(path).stat(follow_symlinks=False)
    require(stat.S_ISREG(info.st_mode), "REGULAR_FILE")
    return [info.st_dev, info.st_ino, info.st_size, info.st_mode,
            info.st_mtime_ns, info.st_ctime_ns]


def _scope(day, *, live=False):
    require(day == DAY, "DAY")
    now = missing.current_day(day, allow_night_rollover=not live)
    require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and re.fullmatch(r"[1-9][0-9]*", os.environ.get("GITHUB_RUN_ID", "")), "WORKFLOW_SCOPE")
    if live:
        require(os.environ.get("GITHUB_RUN_ATTEMPT") == "1", "FIRST_ATTEMPT")
    return now


def key_info(key):
    match = re.fullmatch(r"g11-state-v4-rescue-delta-(2026-12-05)-([1-9][0-9]*)(?:-warm)?-(pre|post)", key)
    require(match is not None, "DELTA_KEY")
    day, run, stage = match.groups()
    return day, run, stage


def capture_stage_from_key(key):
    key_info(key)
    return "warm" if "-warm-" in key else "critical"


def delta_key_for(day, run, stage, capture_stage):
    require(capture_stage in {"critical", "warm"} and stage in {"pre", "post"}, "CAPTURE_STAGE")
    return f"g11-state-v4-rescue-delta-{day}-{run}" + ("-warm" if capture_stage == "warm" else "") + "-" + stage


def checkpoint_key(day, run):
    require(day == DAY and re.fullmatch(r"[1-9][0-9]*", str(run)), "CHECKPOINT_KEY")
    return f"g11-state-v4-rescue-{day}-{run}"


def paths(stage, out=OUT, capture_stage="critical"):
    require(stage in {"pre", "post"} and capture_stage in {"critical", "warm"}, "STAGE")
    out = Path(out)
    prefix = "rescue-" + ("warm-" if capture_stage == "warm" else "") + stage
    return out / (prefix + "-delta.tgz.gpg"), out / (prefix + "-ready.json"), out / (prefix + "-proof.json")


def _outputs(value):
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as handle:
            for key, item in value.items():
                if isinstance(item, (str, bool, int)):
                    handle.write(key + "=" + (str(item).lower() if isinstance(item, bool) else str(item)) + "\n")
    return value


def _inventory(root, cache=None):
    """Reuse only bytes hashed earlier in this process's trusted restored tree.

    The complete extraction is rehashed once by retain-base. Later passes still
    stat every file and rehash any changed inode, size, mode, mtime or ctime.
    """
    root = Path(root)
    known = (cache or {}).get("identities", {})
    files = (cache or {}).get("inventory", {}).get("files", {})
    identities, mtimes = {}, {}

    def checksum(path, info):
        name = path.relative_to(root).as_posix()
        before = _identity(path, info)
        result = files[name]["sha256"] if known.get(name) == before and name in files else checkpoint.file_sha(path)
        require(_identity(path) == before, "FILE_ADVANCED_DURING_HASH")
        identities[name], mtimes[name] = before, info.st_mtime_ns
        return result

    inventory = checkpoint.snapshot_state(root, digest_file=checksum)
    return {"inventory": inventory, "mtimes_ns": mtimes, "identities": identities}


def _index(value):
    inventory = checkpoint.validate_inventory(value.get("inventory"))
    mtimes = value.get("mtimes_ns")
    require(isinstance(mtimes, dict) and mtimes.keys() == inventory["files"].keys()
            and all(type(v) is int and v >= 0 for v in mtimes.values()), "COMPLETE_FILE_TIMES")
    return inventory, mtimes


def _certificate(state, day, *, source=False):
    source_root = SOURCE_ROOT if source else None
    cert = missing.verify_boundary(Path(state) / "rescue", day, source_root=source_root,
                                   allow_night_rollover=not source)
    require(cert.get("authority_sha256") == BOUNDARY and cert.get("runtime_source_sha") == SOURCE
            and missing.is_missing_parent(cert), "EXACT_TYPED_BOUNDARY")
    metadata = read(Path(state) / "relay-state.json")
    require(metadata.get("OPERATIONAL_DATE_JST") == DAY
            and metadata.get("MORNING_COMPLETE") is False, "NONFORMAL_METADATA")
    return cert


def _baseline(state, cert):
    """Recheck the immutable, previously audited saved-only publication binding."""
    from saved_missing_morning_delivery_v1 import (
        SAVED_SCHEMA, validate_evidence, validate_projection,
    )
    state = Path(state)
    saved = read(state / "rescue/saved-projection.json")
    missing.signed(saved, "binding_sha256")
    require(saved.get("schema") == SAVED_SCHEMA, "SAVED_PUBLICATION_BINDING")
    evidence, receipt = saved["checkpoint_evidence"], saved["projection_receipt"]
    validate_evidence(evidence)
    feed = read(state / "rescue/feed.json")
    admitted = validate_projection(feed, receipt, evidence, cert)
    require((state / "rescue/feed.json").read_bytes() == checkpoint.canonical(feed) + b"\n",
            "ORIGINAL_FEED_BYTES")
    for key, lock in admitted.items():
        for name, field in (("current-growth-p3-", "p3_snapshot_sha256"),
                            ("abeken-v53-shadow-morning-", "v4_snapshot_sha256")):
            require(missing.file_sha(state / f"rescue/store/snapshots/morning/{name}{key}.json")
                    == lock[field], "ORIGINAL_MORNING_SNAPSHOT")
    return feed


def _live_receipts(state, baseline, *, full_base=None):
    path = Path(state) / "rescue/live-write-receipts.json"
    records = read(path) if path.exists() else {}
    deadlines = {r["key"]: datetime.fromisoformat(r["deadline_jst"])
                 for r in baseline["races"] if r.get("same_day_rescue_lock")}
    for name, record in records.items():
        match = re.search(r"20261205-\d{2}-\d{2}", name)
        require(match is not None and match.group() in deadlines and "/" not in name
                and name not in {"", ".", ".."}, "LIVE_RECEIPT_NAME")
        target = Path(state) / LIVE_PREFIX / (name + ".json")
        saved = datetime.fromisoformat(record["saved_at_jst"])
        actual_ns = target.stat().st_mtime_ns
        recorded_ns = round(saved.timestamp() * 1_000_000_000)
        exact_time = abs(actual_ns - recorded_ns) <= 1000
        # The authenticated ordinary full writer uses GNU tar's whole-second
        # metadata. Admit that exact floor only for this unchanged full-base
        # file AND its unchanged native receipt. New/delta LIVE stays exact.
        relative = LIVE_PREFIX + name + ".json"
        full_time = (full_base is not None
            and full_base.get("live_receipts", {}).get(name) == record
            and full_base.get("inventory", {}).get("files", {}).get(relative, {}).get("sha256")
                == record["snapshot_sha256"]
            and full_base.get("mtimes_ns", {}).get(relative) == actual_ns
            and actual_ns == int(saved.timestamp()) * 1_000_000_000)
        require(saved.utcoffset() == timedelta(hours=9) and saved.date().isoformat() == DAY
                and saved < deadlines[match.group()] and saved <= missing.clock()
                and missing.file_sha(target) == record["snapshot_sha256"]
                and (exact_time or full_time),
                "ACTUAL_LIVE_SAVE_BINDING")
    return records


def _feed_identity(feed, baseline, cert, state, *, full_base=None):
    from missing_morning_handoff_v1 import same_boundary
    require(same_boundary(feed, cert, DAY) and feed.get("source", {}).get("github_sha") == SOURCE
            and feed.get("stage") == "MORNING" and feed.get("status") == "PASS", "FEED_BOUNDARY")
    old = {row["key"]: row for row in baseline["races"]}
    rows = {row["key"]: row for row in feed["races"]}
    require(len(rows) == len(feed["races"]) and rows.keys() == old.keys(), "PUBLIC_RACE_SET")
    receipts = _live_receipts(state, baseline, full_base=full_base)
    for key, row in rows.items():
        for field in ("same_day_rescue_lock", "practical_bets", "p3_production_bets", "p3_snapshot_sha256",
                      "production_points", "formal_status", "research_eligible"):
            require(row.get(field) == old[key].get(field), "PUBLIC_MORNING_CHANGED")
        v4 = ((row.get("abeken_shadow") or {}).get("v53") or {})
        prior = ((old[key].get("abeken_shadow") or {}).get("v53") or {})
        require(v4.get("morning") == prior.get("morning"), "PUBLIC_V4_MORNING_CHANGED")
        for view, name in ((row.get("predeadline"), "current-growth-p3-live-" + key),
                           (v4.get("live"), "abeken-v53-shadow-live-" + key)):
            if view is not None:
                require(name in receipts and view.get("snapshot_sha256") == receipts[name]["snapshot_sha256"],
                        "PUBLIC_LIVE_SAVED_BINDING")
    return rows


def _public(state, baseline, cert, *, full_base=None):
    import hot_delta_transport_v1 as hot
    feed, headers, raw = hot.fetch_stored_rescue(missing.SITE, DAY)
    require(headers.get("x-g11-source-feed-sha256") == hashlib.sha256(raw).hexdigest(), "PUBLIC_SOURCE_SHA")
    _feed_identity(feed, baseline, cert, state, full_base=full_base)
    return feed, headers, raw


def _mutable(name):
    return (name in TRANSPORT_FILES or name == "relay-state.json"
            or name.startswith("rescue/store/ledger/")
            or name.startswith("rescue/store/g11/"))


def _new_allowed(name):
    return (_mutable(name) or name.startswith((LIVE_PREFIX, "rescue/store/responses/",
            "rescue/store/rejected-responses/", "rescue/live-delivery-history/")))


def _transition(before, after, cert):
    old, old_times = _index(before)
    new, new_times = _index(after)
    require(old["files"].keys() <= new["files"].keys()
            and old["directories"].keys() <= new["directories"].keys(), "STATE_DELETION")
    models = {prefix + name for prefix in ("store/", "rescue/store/") for name in cert["model_files"]}
    for name, item in old["files"].items():
        if not _mutable(name) or name in models:
            require(new["files"][name] == item and new_times[name] == old_times[name], "PROTECTED_FILE_CHANGED")
    require(all(_new_allowed(name) for name in new["files"].keys() - old["files"].keys()), "UNADMITTED_NEW_FILE")
    require(all(new["directories"][name] == mode for name, mode in old["directories"].items()),
            "DIRECTORY_MODE_CHANGED")
    require(all(name.startswith(("rescue/store/", "rescue/live-delivery-history"))
                for name in new["directories"].keys() - old["directories"].keys()), "UNADMITTED_NEW_DIRECTORY")


def _signed_write(path, value, field="proof_sha256"):
    value = dict(value)
    value[field] = digest(value)
    checkpoint.atomic_json(path, value)
    return value


def _signed_read(path, field="proof_sha256"):
    value = read(path)
    missing.signed(value, field)
    return value


def retain_base(day, base_key, *, state=STATE, cipher=CIPHER, out=OUT):
    _scope(day)
    require(checkpoint.checkpoint_day(base_key) == day, "BASE_DAY")
    state, cipher, out = map(Path, (state, cipher, out))
    cert = _certificate(state, day)
    baseline = _baseline(state, cert)
    extracted = read(out / "base-inventory.json")
    index = _inventory(state)
    require(extracted.get("schema") == checkpoint.DELTA_SCHEMA
            and extracted.get("inventory") == index["inventory"], "AUTHENTICATED_EXTRACTION_INVENTORY")
    receipt_path = state / "rescue/live-write-receipts.json"
    original_receipts = read(receipt_path) if receipt_path.exists() else {}
    live_receipts = _live_receipts(state, baseline,
        full_base={**index, "live_receipts": original_receipts})
    identity = _identity(cipher)
    cipher_sha = checkpoint.file_sha(cipher)
    require(_identity(cipher) == identity, "FULL_CIPHER_ADVANCED")
    value = {"schema": BASE_SCHEMA, "day": day, "base_key": base_key,
        "cipher_sha256": cipher_sha, "cipher_identity": identity,
        "boundary_sha256": cert["authority_sha256"], "runtime_source_sha": SOURCE,
        "live_receipts": live_receipts, **index}
    _signed_write(out / "rescue-authenticated-base.json", value)
    _signed_write(out / "rescue-working-index.json", {"schema": BASE_SCHEMA, "day": day,
        "base_key": base_key, "prior_delta_key": None, "prior_delta_cipher_sha256": None,
        "live_receipts": live_receipts, **index})
    return _outputs({"base_key": base_key, "retained": True})


def _base(day, base_key, *, cipher, out):
    base = _signed_read(Path(out) / "rescue-authenticated-base.json")
    _index(base)
    require(base.get("schema") == BASE_SCHEMA and base.get("day") == day
            and base.get("base_key") == base_key and base.get("boundary_sha256") == BOUNDARY
            and base.get("runtime_source_sha") == SOURCE
            and _identity(cipher) == base.get("cipher_identity"), "PHYSICAL_FULL_BASE_BINDING")
    return base


def _secret():
    from compact_publication_checkpoint_v1 import secret
    return secret()


def _decrypt(cipher, archive):
    require(Path(cipher).is_file() and not Path(cipher).is_symlink(), "DELTA_FILE")
    with checkpoint.secret_pipe(_secret()) as fd:
        result = subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
            "--passphrase-fd", str(fd), "--decrypt", "--output", str(archive), str(cipher)],
            pass_fds=(fd,), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=False)
    require(result.returncode == 0, "DELTA_AUTHENTICATION")


def _inspect(archive_path, day, delta_key):
    target_day, run, stage = key_info(delta_key)
    capture_stage = capture_stage_from_key(delta_key)
    require(target_day == day, "DELTA_DAY")
    with tarfile.open(archive_path, "r:gz") as archive:
        members = archive.getmembers()
        require(0 < len(members) <= 250001 and members[0].name == "manifest.json"
                and members[0].isfile() and 0 < members[0].size <= checkpoint.INDEX_LIMIT
                and sum(m.size for m in members) <= checkpoint.DELTA_LIMIT, "ARCHIVE_LIMIT")
        manifest = json.load(archive.extractfile(members[0]))
        require(manifest.get("schema") == SCHEMA and manifest.get("day") == day
                and manifest.get("run_id") == run and manifest.get("stage") == stage
                and manifest.get("capture_stage") == capture_stage
                and manifest.get("checkpoint_key") == checkpoint_key(day, run)
                and manifest.get("delta_key") == delta_key and manifest.get("boundary_sha256") == BOUNDARY
                and manifest.get("runtime_source_sha") == SOURCE
                and checkpoint.checkpoint_day(manifest.get("base_key", "")) == day
                and re.fullmatch("[a-f0-9]{64}", manifest.get("base_cipher_sha256", "")), "MANIFEST_BINDING")
        charged = _capture_budget(manifest.get("acquisition"))
        require(type(manifest.get("capture_budget")) is int and 1 <= manifest["capture_budget"] <= 8
                and len(charged) <= manifest["capture_budget"], "MANIFEST_CAPTURE_BUDGET")
        if capture_stage == "critical":
            require(manifest["capture_budget"] == 8, "CRITICAL_CAPTURE_BUDGET")
        if capture_stage == "warm":
            first = _capture_budget(manifest.get("critical_acquisition"))
            remaining = manifest["critical_acquisition"].get("WARM_REMAINING")
            require(type(remaining) is int and 1 <= remaining <= 7 and len(first) + remaining == 8
                    and manifest["capture_budget"] == remaining and len(charged) <= remaining and not charged & first
                    and all(re.fullmatch("[a-f0-9]{64}", str(manifest.get(k, ""))) for k in
                            ("critical_post_cipher_sha256", "critical_post_target_sha256")),
                    "WARM_MANIFEST_BUDGET")
        if stage == "post":
            require(all(re.fullmatch("[a-f0-9]{64}", str(manifest.get(k, ""))) for k in
                        ("pre_delta_cipher_sha256", "pre_target_sha256")), "POST_MANIFEST_BINDING")
        base, target = manifest["base"], manifest["target"]
        old, old_times = _index(base); new, new_times = _index(target)
        changed = sorted(name for name, item in new["files"].items()
                         if old["files"].get(name) != item or old_times.get(name) != new_times[name])
        require(manifest.get("changed") == changed
                and [m.name for m in members[1:]] == ["changes/" + n for n in changed], "EXACT_CHANGE_SET")
        for member, name in zip(members[1:], changed):
            item = new["files"][name]
            require(member.isfile() and member.size == item["size"] and stat.S_IMODE(member.mode) == item["mode"]
                    and abs(round(member.mtime * 1_000_000_000) - new_times[name]) <= 1000, "MEMBER_METADATA")
            value = hashlib.sha256()
            with archive.extractfile(member) as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    value.update(block)
            require(value.hexdigest() == item["sha256"], "MEMBER_BYTES")
    return manifest


def _archive_manifest(day, delta_key, cipher):
    with tempfile.TemporaryDirectory(prefix="g11-rescue-delta-") as folder:
        archive = Path(folder) / "delta.tgz"
        _decrypt(cipher, archive)
        return _inspect(archive, day, delta_key)


def _working(out, day, base_key):
    working = _signed_read(Path(out) / "rescue-working-index.json")
    require(working.get("schema") == BASE_SCHEMA and working.get("day") == day
            and working.get("base_key") == base_key, "WORKING_INDEX_BINDING")
    _index(working)
    return working


def _same_snapshot_index(a, b):
    return a["inventory"] == b["inventory"] and a["mtimes_ns"] == b["mtimes_ns"]


def _transport_state(state, out, stage, cert, baseline, capture_stage, full_base):
    state, out = Path(state), Path(out)
    candidate = read(out / "feed.json")
    _feed_identity(candidate, baseline, cert, state, full_base=full_base)
    run = os.environ["GITHUB_RUN_ID"]
    require(str(candidate.get("source", {}).get("run_id")) == run, "CANDIDATE_RUN")
    result = read(out / "result.json")
    require(result == read(state / "rescue/predeadline-audit.json")
            and result.get("STATUS") == "SAME_DAY_RESCUE_COMPLETE"
            and result.get("PHASE") == "PREDEADLINE_RESCUE"
            and result.get("OPERATIONAL_DATE_JST") == DAY and result.get("FEED_EMITTED") is True
            and all(result.get(name) is True for name in
                    ("MORNING_IMMUTABLE", "NORMAL_SNAPSHOTS_IMMUTABLE", "MODELS_IMMUTABLE"))
            and result.get("CANONICAL_MORNING_PROMOTED") is False, "NATIVE_RESULT_BINDING")
    actual, headers, raw = _public(state, baseline, cert, full_base=full_base)
    if stage == "pre":
        checkpoint.atomic_json(state / "rescue/predeadline-checkpoint-feed.json", candidate)
    else:
        require(read(state / "rescue/predeadline-checkpoint-feed.json") == candidate, "PRE_CANDIDATE_CHANGED")
        receipt = read(state / "rescue/predeadline-delivery.json")
        require(receipt.get("schema") == "G11_DELAYED_RESCUE_PREDEADLINE_DELIVERY_V1"
                and receipt.get("status") == "PASS" and receipt.get("site_get_readback") == "PASS"
                and receipt.get("operational_date_jst") == DAY and receipt.get("authority_sha256") == BOUNDARY
                and receipt.get("site_payload_sha256") == hashlib.sha256(raw).hexdigest()
                and str(actual.get("source", {}).get("run_id")) == run, "POST_DELIVERY_READBACK")
        received = datetime.fromisoformat(headers.get("x-g11-received-at", "").replace("Z", "+00:00"))
        generated = datetime.fromisoformat(actual["generated_at_jst"])
        verified = datetime.fromisoformat(receipt["publication_timing"]["verified_at"])
        require(received.tzinfo is not None and generated <= received <= verified <= missing.clock(),
                "ACTUAL_SERVER_TIME")
        rows = {row["key"]: row for row in actual["races"]}
        for key in set(receipt["new_live_locks"]) | set(receipt["new_v4_live_locks"]):
            require(key in rows and received < datetime.fromisoformat(rows[key]["deadline_jst"]),
                    "ACTUAL_PUBLICATION_AFTER_DEADLINE")
        history = {"schema": PROOF_SCHEMA, "day": DAY, "run_id": run, "capture_stage": capture_stage,
            "receipt": receipt,
            "site_payload_sha256": hashlib.sha256(raw).hexdigest(), "received_at": received.isoformat()}
        path = state / "rescue/live-delivery-history" / (run + ("-warm" if capture_stage == "warm" else "") + ".json")
        if path.exists():
            require(read(path) == history, "DELIVERY_HISTORY_CHANGED")
        else:
            checkpoint.atomic_json(path, history)
    checkpoint.atomic_json(state / "rescue/predeadline-public-readback.json", actual)
    return {"candidate_feed_sha256": digest(candidate), "public_feed_sha256": hashlib.sha256(raw).hexdigest()}


def _capture_budget(value):
    require(isinstance(value, dict), "CAPTURE_RESULT")
    acquired, late = value.get("ACQUIRED"), value.get("LATE_CAPTURED", [])
    require(isinstance(acquired, list) and isinstance(late, list)
            and all(isinstance(s, str) and re.fullmatch(r"(?:beforeinfo|odds3t)-20261205-\d{2}-\d{2}", s)
                    for s in acquired + late)
            and len(set(acquired + late)) == len(acquired) + len(late)
            and len(acquired + late) <= 8, "CAPTURE_REQUEST_BUDGET")
    return set(acquired + late)


def _proved_manifest(day, run, stage, capture_stage, out):
    encrypted, _, proof_path = paths(stage, out, capture_stage)
    proved = _signed_read(proof_path)
    require(proved.get("schema") == PROOF_SCHEMA and proved.get("run_id") == run
            and proved.get("stage") == stage and proved.get("capture_stage") == capture_stage
            and proved.get("delta_cipher_sha256") == checkpoint.file_sha(encrypted), "PRIOR_READBACK_REQUIRED")
    manifest = _archive_manifest(day, delta_key_for(day, run, stage, capture_stage), encrypted)
    require(digest(manifest) == proved.get("manifest_sha256"), "PRIOR_MANIFEST_BINDING")
    return manifest, proved


def capture(day, key, stage, *, capture_stage="critical", state=STATE, cipher=CIPHER, out=OUT):
    _scope(day, live=True)
    run = os.environ["GITHUB_RUN_ID"]
    require(key == checkpoint_key(day, run), "CURRENT_CHECKPOINT")
    encrypted, ready_path, proof_path = paths(stage, out, capture_stage)
    ready_path.unlink(missing_ok=True); proof_path.unlink(missing_ok=True)
    state, out, cipher = map(Path, (state, out, cipher))
    cert = _certificate(state, day, source=True)
    baseline = _baseline(state, cert)
    base = _signed_read(out / "rescue-authenticated-base.json")
    base = _base(day, base["base_key"], cipher=cipher, out=out)
    require(int(base["base_key"].split(day + "-")[1].split("-")[0]) < int(run), "BASE_RUN")
    working = _working(out, day, base["base_key"])
    before = _inventory(state, working)
    _transition(working, before, cert)
    old_records = working.get("live_receipts", {})
    current_records = _live_receipts(state, baseline, full_base=base)
    require(all(current_records.get(k) == v for k, v in old_records.items()), "PRIOR_LIVE_RECEIPT_CHANGED")
    native_result = read(out / "result.json")
    acquisition = native_result.get("ACQUISITION")
    charged = _capture_budget(acquisition)
    budget = native_result.get("CAPTURE_BUDGET")
    require(native_result.get("CAPTURE_STAGE") == capture_stage and type(budget) is int
            and 1 <= budget <= 8 and len(charged) <= budget
            and (capture_stage != "critical" or budget == 8), "NATIVE_CAPTURE_STAGE_AND_BUDGET")
    warm_parent = None
    if capture_stage == "warm":
        warm_parent, warm_proof = _proved_manifest(day, run, "post", "critical", out)
        first = _capture_budget(warm_parent["acquisition"])
        remaining = warm_parent["acquisition"].get("WARM_REMAINING")
        require(type(remaining) is int and 1 <= remaining <= 7 and len(first) + remaining == 8
                and budget == remaining and len(charged) <= remaining and not charged & first,
                "WARM_UNSPENT_REQUESTS_ONLY")
        _transition(warm_parent["target"], before, cert)
    prior = None
    if stage == "post":
        prior, proved = _proved_manifest(day, run, "pre", capture_stage, out)
        require(prior["acquisition"] == acquisition, "POST_CAPTURE_RESULT_CHANGED")
        _transition(prior["target"], before, cert)
    binding = _transport_state(state, out, stage, cert, baseline, capture_stage, base)
    target = _inventory(state, working)
    _transition(base, target, cert)
    _transition(working, target, cert)
    delta_key = delta_key_for(day, run, stage, capture_stage)
    manifest = {"schema": SCHEMA, "day": day, "run_id": run, "stage": stage, "capture_stage": capture_stage,
        "checkpoint_key": key, "delta_key": delta_key, "base_key": base["base_key"],
        "base_cipher_sha256": base["cipher_sha256"], "boundary_sha256": BOUNDARY,
        "runtime_source_sha": SOURCE, "base": {k: base[k] for k in ("inventory", "mtimes_ns")},
        "target": {k: target[k] for k in ("inventory", "mtimes_ns")},
        "previous_delta_key": working.get("prior_delta_key"),
        "previous_delta_cipher_sha256": working.get("prior_delta_cipher_sha256"),
        "previous_live": {name: {"file": item, "mtime_ns": working["mtimes_ns"][name]}
            for name, item in working["inventory"]["files"].items()
            if name.startswith((LIVE_PREFIX, "rescue/live-delivery-history/"))},
        "live_receipts": current_records, "acquisition": acquisition, "capture_budget": budget, **binding}
    if prior is not None:
        manifest["pre_delta_cipher_sha256"] = checkpoint.file_sha(paths("pre", out, capture_stage)[0])
        manifest["pre_target_sha256"] = digest(prior["target"])
    if warm_parent is not None:
        manifest["critical_post_cipher_sha256"] = warm_proof["delta_cipher_sha256"]
        manifest["critical_post_target_sha256"] = digest(warm_parent["target"])
        manifest["critical_acquisition"] = warm_parent["acquisition"]
    manifest["changed"] = sorted(name for name, item in target["inventory"]["files"].items()
        if base["inventory"]["files"].get(name) != item or base["mtimes_ns"].get(name) != target["mtimes_ns"][name])
    # The generic writer only packages named bytes; authority admission above is
    # explicitly typed and never alters the ordinary formal delta schema.
    with tempfile.TemporaryDirectory(prefix="g11-rescue-compact-") as folder:
        archive = Path(folder) / "delta.tgz"
        # Keep the typed manifest inside the archive, rather than the writer's
        # ordinary target shape. All file bytes retain their native tar mtime.
        raw = checkpoint.canonical(manifest)
        require(len(raw) <= checkpoint.INDEX_LIMIT
                and len(raw) + sum(target["inventory"]["files"][n]["size"] for n in manifest["changed"])
                    <= checkpoint.DELTA_LIMIT, "PAYLOAD_LIMIT")
        import io
        with tarfile.open(archive, "w:gz", compresslevel=1) as handle:
            info = tarfile.TarInfo("manifest.json"); info.size = len(raw); info.mode = 0o600
            handle.addfile(info, io.BytesIO(raw))
            for name in manifest["changed"]:
                require(_identity(state / name) == target["identities"][name], "CAPTURE_SOURCE_ADVANCED")
                handle.add(state / name, arcname="changes/" + name, recursive=False)
        _inspect(archive, day, delta_key)
        with checkpoint.secret_pipe(_secret()) as fd:
            checkpoint.encrypt_gzip_file(archive, encrypted, fd)
    _signed_write(ready_path, {"schema": SCHEMA, "day": day, "run_id": run, "stage": stage,
        "capture_stage": capture_stage,
        "checkpoint_key": key, "delta_key": delta_key, "base_key": base["base_key"],
        "delta_cipher_sha256": checkpoint.file_sha(encrypted), "manifest_sha256": digest(manifest)})
    return ready(day, key, stage, capture_stage=capture_stage, out=out)


def ready(day, key, stage, *, capture_stage="critical", out=OUT):
    _scope(day, live=True)
    encrypted, ready_path, _ = paths(stage, out, capture_stage)
    value = _signed_read(ready_path)
    require(value.get("schema") == SCHEMA and value.get("day") == day
            and value.get("run_id") == os.environ["GITHUB_RUN_ID"] and value.get("stage") == stage
            and value.get("capture_stage") == capture_stage
            and value.get("checkpoint_key") == key == checkpoint_key(day, value["run_id"])
            and key_info(value["delta_key"]) == (day, value["run_id"], stage)
            and capture_stage_from_key(value["delta_key"]) == capture_stage
            and value.get("delta_cipher_sha256") == checkpoint.file_sha(encrypted), "PREPARED_BINDING")
    return _outputs({"prepared": True, "base_key": value["base_key"], "checkpoint_key": key,
        "delta_key": value["delta_key"], "delta_path": str(encrypted), "stage": stage,
        "capture_stage": capture_stage})


def _validate_target(state, manifest, cert, baseline, *, cache=None, full_base=None):
    target = _inventory(state, cache)
    require(_same_snapshot_index(target, manifest["target"]), "COMPLETE_TARGET_INVENTORY")
    _transition(manifest["base"], manifest["target"], cert)
    for name, record in manifest["previous_live"].items():
        require(name.startswith((LIVE_PREFIX, "rescue/live-delivery-history/"))
                and target["inventory"]["files"].get(name) == record["file"]
                and target["mtimes_ns"].get(name) == record["mtime_ns"], "PREVIOUS_LIVE_CHANGED")
    require(_live_receipts(state, baseline, full_base=full_base) == manifest["live_receipts"], "LIVE_RECEIPT_INVENTORY")
    require(digest(read(Path(state) / "rescue/predeadline-checkpoint-feed.json"))
            == manifest["candidate_feed_sha256"], "CANDIDATE_FEED_BINDING")
    return target


def verify(day, key, stage, readback_hit, *, capture_stage="critical", state=STATE, cipher=CIPHER, out=OUT):
    _scope(day, live=True)
    require(readback_hit == "true", "EXACT_REMOTE_READBACK")
    prepared = ready(day, key, stage, capture_stage=capture_stage, out=out)
    encrypted, ready_path, proof_path = paths(stage, out, capture_stage)
    ready_value = _signed_read(ready_path)
    manifest = _archive_manifest(day, prepared["delta_key"], encrypted)
    require(digest(manifest) == ready_value["manifest_sha256"], "REMOTE_MANIFEST_CHANGED")
    base = _base(day, manifest["base_key"], cipher=cipher, out=out)
    require(base["cipher_sha256"] == manifest["base_cipher_sha256"]
            and _same_snapshot_index(base, manifest["base"]), "REMOTE_BASE_BINDING")
    cert = _certificate(state, day, source=True)
    baseline = _baseline(state, cert)
    target = _validate_target(state, manifest, cert, baseline,
        cache=_working(out, day, manifest["base_key"]), full_base=base)
    if capture_stage == "warm":
        parent, parent_proof = _proved_manifest(day, manifest["run_id"], "post", "critical", out)
        require(parent_proof["delta_cipher_sha256"] == manifest.get("critical_post_cipher_sha256")
                and digest(parent["target"]) == manifest.get("critical_post_target_sha256")
                and parent["acquisition"] == manifest.get("critical_acquisition"), "WARM_CRITICAL_POST_BINDING")
        _transition(parent["target"], target, cert)
    if stage == "post":
        prior, pre_proof = _proved_manifest(day, manifest["run_id"], "pre", capture_stage, out)
        require(pre_proof.get("delta_cipher_sha256") == manifest.get("pre_delta_cipher_sha256")
                and digest(prior["target"]) == manifest.get("pre_target_sha256"), "POST_PRE_READBACK_BINDING")
        _transition(prior["target"], target, cert)
    # Presence of the exact immutable remote full dependency is mandatory.
    from compact_publication_checkpoint_v1 import require_remote_base
    require_remote_base(manifest["base_key"])
    _public(state, baseline, cert, full_base=base)
    proof = _signed_write(proof_path, {"schema": PROOF_SCHEMA, "day": day,
        "run_id": manifest["run_id"], "stage": stage, "capture_stage": capture_stage, "checkpoint_key": key,
        "base_key": manifest["base_key"], "base_cipher_sha256": manifest["base_cipher_sha256"],
        "delta_key": manifest["delta_key"], "delta_cipher_sha256": checkpoint.file_sha(encrypted),
        "manifest_sha256": digest(manifest), "target_sha256": digest(manifest["target"]),
        "boundary_sha256": BOUNDARY, "runtime_source_sha": SOURCE})
    _signed_write(Path(out) / "rescue-working-index.json", {"schema": BASE_SCHEMA,
        "day": day, "base_key": manifest["base_key"], "prior_delta_key": manifest["delta_key"],
        "prior_delta_cipher_sha256": proof["delta_cipher_sha256"],
        "live_receipts": manifest["live_receipts"], **target})
    print("G11_NONFORMAL_COMPLETE_COMPACT_READBACK=PASS STAGE=" + stage, flush=True)
    return _outputs({"ready": True, **{k: prepared[k] for k in
        ("base_key", "checkpoint_key", "delta_key", "delta_path", "stage", "capture_stage")}})


def inspect_recovery(day, delta_key, readback_hit, full_key="", *, out=OUT):
    _scope(day)
    target_day, run, stage = key_info(delta_key)
    capture_stage = capture_stage_from_key(delta_key)
    require(target_day == day and readback_hit == "true", "RECOVERY_EXACT_READBACK")
    if full_key:
        require(checkpoint.checkpoint_day(full_key) == day
                and int(full_key.split(day + "-")[1].split("-")[0]) < int(run), "STALE_DELTA")
    encrypted = paths(stage, out, capture_stage)[0]
    manifest = _archive_manifest(day, delta_key, encrypted)
    require(int(manifest["base_key"].split(day + "-")[1].split("-")[0]) < int(run), "RECOVERY_BASE_RUN")
    value = _signed_write(Path(out) / "rescue-compact-recovery.json", {"schema": RECOVERY_SCHEMA,
        "day": day, "base_key": manifest["base_key"], "checkpoint_key": manifest["checkpoint_key"],
        "delta_key": delta_key, "stage": stage, "capture_stage": capture_stage,
        "delta_cipher_sha256": checkpoint.file_sha(encrypted),
        "base_cipher_sha256": manifest["base_cipher_sha256"], "manifest_sha256": digest(manifest)})
    return _outputs({k: value[k] for k in ("base_key", "checkpoint_key", "delta_key", "stage", "capture_stage")})


def restore(day, base_key, delta_key, *, state=STATE, cipher=CIPHER, out=OUT):
    _scope(day)
    state, cipher, out = map(Path, (state, cipher, out))
    proof = _signed_read(out / "rescue-compact-recovery.json")
    _, _, stage_name = key_info(delta_key)
    capture_stage = capture_stage_from_key(delta_key)
    encrypted = paths(stage_name, out, capture_stage)[0]
    require(proof.get("schema") == RECOVERY_SCHEMA and proof.get("day") == day
            and proof.get("base_key") == base_key and proof.get("delta_key") == delta_key
            and proof.get("delta_cipher_sha256") == checkpoint.file_sha(encrypted), "RECOVERY_BINDING")
    base = _base(day, base_key, cipher=cipher, out=out)
    require(base["cipher_sha256"] == proof["base_cipher_sha256"], "RECOVERY_BASE_CIPHER")
    current = _inventory(state, base)
    require(_same_snapshot_index(current, base), "PHYSICAL_BASE_INVENTORY")
    cert = _certificate(state, day)
    stage = Path(tempfile.mkdtemp(prefix=".g11-rescue-replay-", dir=state.absolute().parent))
    backup = stage.with_name(stage.name + ".base")
    committed = False
    try:
        with tempfile.TemporaryDirectory(prefix="g11-rescue-replay-archive-") as folder:
            archive = Path(folder) / "delta.tgz"
            _decrypt(encrypted, archive)
            manifest = _inspect(archive, day, delta_key)
            require(digest(manifest) == proof["manifest_sha256"]
                    and manifest["base_cipher_sha256"] == base["cipher_sha256"]
                    and _same_snapshot_index(manifest["base"], base), "RECOVERY_MANIFEST_BINDING")
            _transition(base, manifest["target"], cert)
            shutil.copytree(state, stage, dirs_exist_ok=True, copy_function=os.link)
            for name, mode in sorted(manifest["target"]["inventory"]["directories"].items(),
                                     key=lambda item: (len(Path(item[0]).parts), item[0])):
                path = stage / name
                path.mkdir(exist_ok=True); path.chmod(mode)
            with tarfile.open(archive, "r:gz") as source:
                for name in manifest["changed"]:
                    path = stage / name
                    path.unlink(missing_ok=True)
                    with source.extractfile("changes/" + name) as incoming, path.open("xb") as output:
                        shutil.copyfileobj(incoming, output, 1024 * 1024)
                    path.chmod(manifest["target"]["inventory"]["files"][name]["mode"])
                    ns = manifest["target"]["mtimes_ns"][name]
                    os.utime(path, ns=(ns, ns))
            cert = _certificate(stage, day)
            baseline = _baseline(stage, cert)
            target = _validate_target(stage, manifest, cert, baseline, full_base=base)
            _public(stage, baseline, cert, full_base=base)
        os.rename(state, backup)
        try:
            os.replace(stage, state)
            committed = True
        except BaseException:
            os.rename(backup, state)
            raise
        shutil.rmtree(backup)
        # Renames and unlinking the temporary hardlinks change inode metadata,
        # never content; bind the verified target to its final physical names.
        target["identities"] = {name: _identity(state / name) for name in target["inventory"]["files"]}
        _signed_write(out / "rescue-working-index.json", {"schema": BASE_SCHEMA,
            "day": day, "base_key": base_key, "prior_delta_key": delta_key,
            "prior_delta_cipher_sha256": proof["delta_cipher_sha256"],
            "live_receipts": manifest["live_receipts"], **target})
        print("G11_NONFORMAL_COMPLETE_DELTA_RECONSTRUCTION=PASS STAGE=" + stage_name, flush=True)
        return _outputs({"restored": True, "base_key": base_key, "delta_key": delta_key, "stage": stage_name})
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        if committed:
            shutil.rmtree(backup, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("retain-base", "capture", "ready", "verify", "inspect-recovery", "restore"))
    parser.add_argument("--day", required=True)
    parser.add_argument("--base-key", default="")
    parser.add_argument("--checkpoint-key", default="")
    parser.add_argument("--delta-key", default="")
    parser.add_argument("--full-key", default="")
    parser.add_argument("--stage", choices=("pre", "post"), default="pre")
    parser.add_argument("--capture-stage", choices=("critical", "warm"), default="critical")
    parser.add_argument("--readback-hit", default="")
    args = parser.parse_args()
    if args.mode == "retain-base":
        retain_base(args.day, args.base_key)
    elif args.mode == "capture":
        capture(args.day, args.checkpoint_key, args.stage, capture_stage=args.capture_stage)
    elif args.mode == "ready":
        ready(args.day, args.checkpoint_key, args.stage, capture_stage=args.capture_stage)
    elif args.mode == "verify":
        verify(args.day, args.checkpoint_key, args.stage, args.readback_hit, capture_stage=args.capture_stage)
    elif args.mode == "inspect-recovery":
        inspect_recovery(args.day, args.delta_key, args.readback_hit, args.full_key)
    else:
        restore(args.day, args.base_key, args.delta_key)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        code = str(error)
        print("G11_NONFORMAL_COMPACT=HELD REASON=" + (code if code.startswith("RESCUE_COMPACT_")
              and len(code) < 180 else type(error).__name__), flush=True)
        raise SystemExit(1) from None
