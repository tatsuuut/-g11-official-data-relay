"""An isolated late start pinned to a fully verified previous NIGHT.

This module NEVER creates today's canonical daily authority. The caller must
restore an authenticated checkpoint before preserve_previous_night(), and must
keep the normal 08:00 authority / MORNING guards unchanged. Only the existing
nonresearch rescue entrypoints may run inside scoped_runtime().
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
import types
from urllib.error import HTTPError

JST = timezone(timedelta(hours=9))
MODE = "MISSING_MORNING_FROM_PREVIOUS_NIGHT_V1"
SCHEMA = "G11_DELAYED_MORNING_RECOVERY_BOUNDARY_V1"
PARENT_SCHEMA = "G11_MISSING_MORNING_RETAINED_PARENT_V1"
PARENT_ROOT = "missing-morning-parent"
SOURCE_MODULE = "g11/relay/daily_runtime_authority_v1.py"
SITE = "https://g11-race-lab.higatatsunori2.chatgpt.site"
INITIAL_DAY = "2026-12-05"
INITIAL_APPROVED_SOURCE_SHA = "d82ac5fc8aa785fdc68465f8264948113dc52c5a"
# Additional headroom for filesystem allocation, metadata and small temporary
# artifacts. This admits the immediate independent copies, not every possible
# later full encrypted checkpoint; ordinary checkpoint gates still apply.
COPY_RESERVE_BYTES = 512 * 1024 * 1024
_FILE_HASHES = {}
_VERIFIED_PARENTS = {}


def require(ok, reason):
    if not ok:
        raise RuntimeError("MISSING_MORNING_RESCUE:" + reason)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "REGULAR_FILE_REQUIRED")
    def identity():
        item = path.stat()
        return item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns
    before = identity()
    cache_key = str(path.absolute())
    cached = _FILE_HASHES.get(cache_key)
    if cached and cached[0] == before:
        return cached[1]
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    require(identity() == before, "FILE_CHANGED_DURING_HASH")
    result = digest.hexdigest()
    _FILE_HASHES[cache_key] = before, result
    return result


def read(path):
    file_sha(path)
    value = json.loads(Path(path).read_bytes())
    require(type(value) is dict, "JSON_OBJECT_REQUIRED")
    return value


def signed(value, field):
    unsigned = dict(value)
    digest = unsigned.pop(field, None)
    require(type(digest) is str and digest == sha(canonical(unsigned)), "HASH:" + field)
    return digest


def relative(name):
    require(isinstance(name, str), "PATH_TYPE")
    path = PurePosixPath(name)
    require(not path.is_absolute() and ".." not in path.parts and str(path) == name
            and name not in {"", "."}, "RELATIVE_PATH_REQUIRED")
    return name


def inventory(root):
    root = Path(root)
    require(not root.is_symlink(), "ROOT_SYMLINK")
    result = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "STATE_SYMLINK")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = file_sha(path)
    return result


def files_bytes(root, names):
    """Count actual logical bytes of the already verified independent files."""
    root = Path(root)
    total = 0
    for name in set(names):
        path = root / relative(name)
        file_sha(path)
        total += path.stat().st_size
    return total


def require_copy_capacity(state, copy_bytes):
    """Fail before copying; do not prune, link, or substitute retained state.

    Leave 512 MiB plus 5% of the planned copy bytes for allocation/metadata and
    small temporary files. This observes free space rather than reserving it;
    an unrelated concurrent disk consumer can still make an OS write fail.
    """
    require(type(copy_bytes) is int and copy_bytes >= 0, "COPY_SIZE")
    reserve = COPY_RESERVE_BYTES + (copy_bytes + 19) // 20
    require(shutil.disk_usage(Path(state)).free >= copy_bytes + reserve,
            "INSUFFICIENT_COPY_SPACE")


def clock():
    require(not os.environ.get("G11_RELAY_NOW_JST"), "CLOCK_OVERRIDE_PROHIBITED")
    return datetime.now(JST).replace(microsecond=0)


def current_day(day, *, allow_night_rollover=False):
    require(type(day) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day), "DAY")
    target = date.fromisoformat(day)
    now = clock()
    same = target == now.date()
    rollover = allow_night_rollover and now.date() == target + timedelta(days=1) and now.hour < 2
    require(day >= "2026-12-05" and (same or rollover), "CURRENT_DAY_ONLY")
    require(not same or now.hour >= 8, "LATE_START_ONLY")
    return now


def previous_day(day):
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def is_missing_parent(cert):
    return isinstance(cert, dict) and cert.get("bootstrap_mode") == MODE


def initial_enabled(day):
    """Only the separately reviewed incident may create a new rescue parent."""
    if os.environ.get("G11_MISSING_MORNING_RESCUE") != "true":
        return False
    require(day == INITIAL_DAY, "INITIAL_DAY_NOT_AUTHORIZED")
    require(os.environ.get("G11_MISSING_MORNING_APPROVED_SOURCE_SHA")
            == INITIAL_APPROVED_SOURCE_SHA, "INITIAL_SOURCE_NOT_AUTHORIZED")
    current_day(day)
    return True


def has_retained_parent(state, day):
    """Detection only: callers must verify before acting on this marker."""
    return (Path(state) / PARENT_ROOT / previous_day(day) / "provenance.json").exists()


def no_canonical_day(state, day, *, reset):
    state = Path(state)
    target = state / "daily-runtime" / day
    require(not target.exists(), "CURRENT_AUTHORITY_OR_PARTIAL_AUTHORITY_EXISTS")
    if reset:
        meta = read(state / "relay-state.json")
        require(meta.get("OPERATIONAL_DATE_JST") == day
                and meta.get("MORNING_COMPLETE") is False, "CURRENT_METADATA")
        require(not inventory(state / "store/snapshots"), "CURRENT_CANONICAL_LOCK_EXISTS")
    for path in (state / "store").rglob("*"):
        require(not path.is_symlink(), "STATE_SYMLINK")
        require(not path.is_file() or (day not in path.relative_to(state).as_posix()
                and day.replace("-", "") not in path.relative_to(state).as_posix()),
                "CURRENT_DATED_STATE_EXISTS")


def _authority_module(state, day, expected_source_sha):
    """Load only the already hash-verified, stdlib-only authority verifier."""
    state = Path(state)
    root = state / "daily-runtime" / day
    owner = read(root / "authority.json")
    signed(owner, "authority_sha256")
    require(re.fullmatch(r"[a-f0-9]{40}", expected_source_sha or "") is not None
            and owner.get("schema") == "G11_DAILY_RUNTIME_AUTHORITY_V1"
            and owner.get("operational_date_jst") == day and owner.get("immutable") is True
            and owner.get("runtime_source_sha") == expected_source_sha, "APPROVED_PARENT_SOURCE")
    sources = owner.get("source_files")
    require(isinstance(sources, dict) and SOURCE_MODULE in sources, "PARENT_SOURCE_INVENTORY")
    name = owner.get("source_archive", "")
    require(re.fullmatch(r"source-[a-f0-9]{64}\.tgz", name) is not None, "SOURCE_ARCHIVE_NAME")
    archive = root / name
    require(file_sha(archive) == owner.get("source_archive_sha256"), "SOURCE_ARCHIVE_HASH")
    implementation = None
    with tarfile.open(archive, "r:gz") as handle:
        members = handle.getmembers()
        require(0 < len(members) <= 100000 and sum(m.size for m in members) < 2**31,
                "SOURCE_ARCHIVE_LIMIT")
        require(len({m.name for m in members}) == len(members)
                and {m.name for m in members} == set(sources), "SOURCE_ARCHIVE_CONTENTS")
        for member in members:
            relative(member.name)
            require(member.isfile() and not member.issym() and not member.islnk(), "SOURCE_ARCHIVE_TYPE")
            data = handle.extractfile(member).read()
            require(sha(data) == sources[member.name], "SOURCE_FILE_HASH")
            if member.name == SOURCE_MODULE:
                implementation = data
    require(implementation is not None, "AUTHORITY_VERIFIER_MISSING")
    module = types.ModuleType("_g11_retained_missing_morning_authority")
    module.__file__ = str(root / SOURCE_MODULE)
    exec(compile(implementation, module.__file__, "exec"), module.__dict__)
    return module, module.load(state, day)


def _verified_night(state, day, expected_source_sha):
    """Repeat the retained runtime's complete NIGHT / LOCK / source checks."""
    state = Path(state)
    daily, owner = _authority_module(state, day, expected_source_sha)
    require(daily.model_inventory(state / "store") == owner["model_files"], "PARENT_MODELS_CHANGED")
    checkpoint = daily.read_checkpoint(state, day)
    root = state / "daily-runtime" / day
    receipt = read(root / "daily-operation-complete.json")
    signed(receipt, "receipt_sha256")
    require(receipt.get("schema") == "G11_DAILY_SITE_DELIVERY_RECEIPT_V1"
            and receipt.get("operational_date_jst") == day and receipt.get("phase") == "NIGHT"
            and receipt.get("authority_sha256") == owner["authority_sha256"]
            and receipt.get("runtime_source_sha") == expected_source_sha
            and receipt.get("checkpoint_sha256") == checkpoint["checkpoint_sha256"]
            and receipt.get("canonical_feed_sha256") == checkpoint["feed_sha256"]
            and receipt.get("http_success") is True and receipt.get("site_get_readback") == "PASS"
            and receipt.get("atomic_transaction") == "PASS"
            and receipt.get("daily_operation_complete") == "PASS"
            and receipt.get("pending") == 0
            and receipt.get("races") == receipt.get("results") == checkpoint["races"] > 0,
            "PARENT_NIGHT_NOT_COMPLETED")
    required = {"relay-state.json"}
    required.update(p.relative_to(state).as_posix() for p in root.rglob("*") if p.is_file())
    required.update("store/" + n for n in owner["model_files"])
    for phase in ("MORNING", "PREDEADLINE"):
        required.update("store/" + n for n in daily.verify_locks(state, day, phase, exact=True))
    required.update("store/" + n for n in checkpoint["official_source_files"])
    required.update({"store/snapshots/night/official-day-results.json",
                     "store/snapshots/night/workbook-ledger-projection.json"})
    for name in required:
        relative(name)
        file_sha(state / name)
    return daily, owner, checkpoint, receipt, required


def audit_previous_night(state, parent_day, expected_source_sha):
    """Read-only feasibility check; run under the inventory job's OS isolation.

    The caller supplies a fully authenticated, unreset disposable copy. This
    function acquires no inputs, creates no recovery boundary and prints no
    private source, model, ticket, URL, credential, or input values.
    """
    state = Path(state)
    require(parent_day == previous_day(clock().date().isoformat()), "AUDIT_PREVIOUS_DAY_ONLY")
    daily, owner, checkpoint, receipt, required = _verified_night(state, parent_day, expected_source_sha)
    return {"status": "PREVIOUS_NIGHT_RESCUE_PARENT_VERIFIED", "day": parent_day,
            "runtime_source_sha": owner["runtime_source_sha"],
            "authority_sha256": owner["authority_sha256"],
            "night_checkpoint_sha256": checkpoint["checkpoint_sha256"],
            "night_feed_sha256": checkpoint["feed_sha256"],
            "completion_receipt_sha256": receipt["receipt_sha256"],
            "morning_bound_files": len(daily.verify_locks(state, parent_day, "MORNING", exact=True)),
            "predeadline_bound_files": len(daily.verify_locks(state, parent_day, "PREDEADLINE", exact=True)),
            "model_files": len(owner["model_files"]), "required_files": len(required),
            "required_bytes": files_bytes(state, required),
            "model_bytes": files_bytes(state / "store", owner["model_files"]),
            "production_mutated": False, "prediction_executed": False, "site_write": False}


def preserve_previous_night(state, day, base_key, expected_source_sha):
    """Call after authenticated full extraction, BEFORE the existing day reset."""
    state = Path(state)
    require(initial_enabled(day) and expected_source_sha == INITIAL_APPROVED_SOURCE_SHA,
            "EXPLICIT_INITIAL_ADMISSION_REQUIRED")
    now = current_day(day)
    no_canonical_day(state, day, reset=False)
    previous = previous_day(day)
    require(re.fullmatch(r"g11-state-v4-published-" + re.escape(previous)
                         + r"-\d+(?:-\d+-checkpoint)?", base_key or "") is not None,
            "EXACT_PREVIOUS_PUBLISHED_CACHE_REQUIRED")
    meta = read(state / "relay-state.json")
    require(meta.get("OPERATIONAL_DATE_JST") == previous and meta.get("MORNING_COMPLETE") is True,
            "PREVIOUS_DAY_METADATA_REQUIRED")
    daily, owner, checkpoint, receipt, required = _verified_night(state, previous, expected_source_sha)
    destination = state / PARENT_ROOT / previous
    require(not destination.exists(), "PARENT_RETENTION_ALREADY_EXISTS")
    # Preserve enough room for this full parent subset and the later isolated
    # model copy before the existing reset removes any previous-day inputs.
    require_copy_capacity(state, files_bytes(state, required)
                          + files_bytes(state / "store", owner["model_files"]))
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".missing-parent-", dir=destination.parent))
    try:
        for name in sorted(required):
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(state / name, target)
        _verified_night(stage, previous, expected_source_sha)
        proof = {"schema": PARENT_SCHEMA, "operational_date_jst": day,
                 "parent_operational_date_jst": previous, "base_checkpoint_key": base_key,
                 "runtime_source_sha": expected_source_sha,
                 "parent_authority_sha256": owner["authority_sha256"],
                 "parent_night_checkpoint_sha256": checkpoint["checkpoint_sha256"],
                 "parent_night_feed_sha256": checkpoint["feed_sha256"],
                 "parent_night_receipt_sha256": receipt["receipt_sha256"],
                 "created_at_jst": now.isoformat(), "immutable": True,
                 "files": inventory(stage)}
        proof["provenance_sha256"] = sha(canonical(proof))
        daily.immutable(stage / "provenance.json", canonical(proof) + b"\n")
        os.rename(stage, destination)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return proof


def _parent(state, day):
    state = Path(state)
    previous = previous_day(day)
    root = state / PARENT_ROOT / previous
    proof = read(root / "provenance.json")
    signed(proof, "provenance_sha256")
    require(day == INITIAL_DAY and proof.get("runtime_source_sha") == INITIAL_APPROVED_SOURCE_SHA
            and proof.get("schema") == PARENT_SCHEMA and proof.get("operational_date_jst") == day
            and proof.get("parent_operational_date_jst") == previous
            and proof.get("immutable") is True, "PARENT_PROVENANCE")
    created = datetime.fromisoformat(proof.get("created_at_jst", ""))
    require(created.tzinfo is not None and created.utcoffset() == timedelta(hours=9)
            and created.date().isoformat() == day and created.hour >= 8 and created <= clock()
            and re.fullmatch(r"g11-state-v4-published-" + re.escape(previous)
                             + r"-\d+(?:-\d+-checkpoint)?", proof.get("base_checkpoint_key", "")) is not None,
            "PARENT_INITIAL_ADMISSION")
    observed = inventory(root)
    observed.pop("provenance.json", None)
    require(observed == proof.get("files"), "RETAINED_PARENT_CHANGED")
    cache_key = (str(root.resolve()), proof["provenance_sha256"])
    if cache_key in _VERIFIED_PARENTS:
        return _VERIFIED_PARENTS[cache_key]
    daily, owner, checkpoint, receipt, _ = _verified_night(root, previous, proof["runtime_source_sha"])
    require(owner["authority_sha256"] == proof["parent_authority_sha256"]
            and checkpoint["checkpoint_sha256"] == proof["parent_night_checkpoint_sha256"]
            and checkpoint["feed_sha256"] == proof["parent_night_feed_sha256"]
            and receipt["receipt_sha256"] == proof["parent_night_receipt_sha256"], "PARENT_PROVENANCE_BINDING")
    result = root, daily, owner, proof
    _VERIFIED_PARENTS[cache_key] = result
    return result


def verify_parent(state, day, cert=None, *, allow_night_rollover=False):
    state = Path(state)
    now = current_day(day, allow_night_rollover=allow_night_rollover)
    no_canonical_day(state, day, reset=True)
    _, daily, owner, proof = _parent(state, day)
    require(daily.model_inventory(state / "store") == owner["model_files"], "CURRENT_MODELS_CHANGED")
    if cert is not None:
        require(is_missing_parent(cert), "WRONG_BOOTSTRAP_MODE")
        signed(cert, "authority_sha256")
        created = datetime.fromisoformat(cert.get("created_at_jst", ""))
        require(created.tzinfo is not None and created.utcoffset() == timedelta(hours=9)
                and created.date().isoformat() == day and created.hour >= 8 and created <= now,
                "ACTUAL_CREATION_TIME")
        absence = cert.get("public_absence_evidence") or {}
        require(absence.get("schema") == "G11_EXPLICIT_DAY_FEED_ABSENCE_V1"
                and absence.get("operational_date_jst") == day and absence.get("status") == 404
                and re.fullmatch(r"[a-f0-9]{64}", absence.get("parent_feed_sha256", "")) is not None,
                "PUBLIC_ABSENCE_EVIDENCE")
        observed_at = datetime.fromisoformat(absence.get("observed_at_jst", ""))
        require(observed_at.tzinfo is not None and observed_at.utcoffset() == timedelta(hours=9)
                and timedelta(0) <= created - observed_at <= timedelta(seconds=120),
                "PUBLIC_ABSENCE_FRESHNESS")
        require(cert.get("schema") == SCHEMA and cert.get("operational_date_jst") == day
                and cert.get("immutable") is True and cert.get("canonical_morning_promoted") is False
                and cert.get("research_eligible") is False and cert.get("same_day_results_used") is False
                and cert.get("safety_margin_seconds") == 300
                and cert.get("source_delta") == [] and cert.get("preserved_canonical_lock_files") == {},
                "NONFORMAL_RESCUE_BOUNDARY")
        for key in ("parent_operational_date_jst", "parent_authority_sha256",
                    "parent_night_checkpoint_sha256", "parent_night_feed_sha256",
                    "parent_night_receipt_sha256"):
            require(cert.get(key) == proof[key], "PARENT_BINDING:" + key)
        require(cert.get("parent_provenance_sha256") == proof["provenance_sha256"], "PARENT_PROOF_BINDING")
        for key in ("runtime_source_sha", "source_files", "model_files", "model_set_sha256",
                    "p3", "abeken_v53", "wild", "true_ai"):
            require(cert.get(key) == owner.get(key), "PINNED_RUNTIME_CHANGED:" + key)
    return owner


def restore_source(state, day, destination, *, allow_night_rollover=False):
    verify_parent(state, day, allow_night_rollover=allow_night_rollover)
    root, daily, owner, _ = _parent(state, day)
    daily.restore_source(root, previous_day(day), Path(destination))
    return owner


def _confirm_site_absence(origin, day, owner, proof):
    """Only the real day-feed's 404 counts as absence; 403 / timeout fail."""
    require(origin.rstrip("/") == SITE, "SITE_ORIGIN")
    from predeadline_watchdog_v1 import _get
    previous = _get(SITE + "/api/g11-feed?date=" + previous_day(day))
    binding = previous.get("daily_runtime") or {}
    require(previous.get("operational_date_jst") == previous_day(day)
            and previous.get("stage") == "NIGHT" and previous.get("status") == "PASS"
            and binding.get("authority_sha256") == owner["authority_sha256"]
            and binding.get("runtime_source_sha") == owner["runtime_source_sha"]
            and (previous.get("transport") or {}).get("canonical_feed_sha256")
                == proof["parent_night_feed_sha256"], "SITE_PARENT_NIGHT_BINDING")
    try:
        _get(SITE + "/api/g11-feed?date=" + day)
    except HTTPError as error:
        require(error.code == 404, "DAY_ABSENCE_UNVERIFIED")
    else:
        require(False, "CURRENT_PUBLICATION_EXISTS")
    return {"schema": "G11_EXPLICIT_DAY_FEED_ABSENCE_V1", "operational_date_jst": day,
            "status": 404, "parent_feed_sha256": sha(canonical(previous)),
            "observed_at_jst": clock().isoformat()}


def verify_boundary(recovery_root, day, *, source_root=None, allow_night_rollover=False):
    recovery_root = Path(recovery_root)
    require(recovery_root.name == "rescue" and not recovery_root.is_symlink(), "ISOLATED_ROOT")
    cert = read(recovery_root / "boundary.json")
    owner = verify_parent(recovery_root.parent, day, cert, allow_night_rollover=allow_night_rollover)
    _, daily, _, _ = _parent(recovery_root.parent, day)
    require(daily.model_inventory(recovery_root / "store") == owner["model_files"], "ISOLATED_MODELS_CHANGED")
    if source_root is not None:
        require(daily.source_inventory(Path(source_root)) == owner["source_files"], "INFERENCE_SOURCE_CHANGED")
    return cert


def freeze(state, day, source_sha, source_root, *, origin=SITE):
    state, source_root = Path(state), Path(source_root)
    owner = verify_parent(state, day)
    _, daily, _, proof = _parent(state, day)
    require(source_sha == owner["runtime_source_sha"]
            and daily.source_inventory(source_root) == owner["source_files"], "INFERENCE_SOURCE_CHANGED")
    root = state / "rescue"
    if (root / "boundary.json").exists():
        return verify_boundary(root, day, source_root=source_root)
    require(initial_enabled(day), "EXPLICIT_INITIAL_ADMISSION_REQUIRED")
    require(not (root / "feed.json").exists() and not inventory(root / "store/snapshots"),
            "UNBOUND_RESCUE_DATA_EXISTS")
    store = root / "store"
    missing_models = []
    for name, expected in owner["model_files"].items():
        relative(name)
        destination = store / name
        if destination.exists():
            require(file_sha(destination) == expected, "ISOLATED_MODEL_CONFLICT")
        else:
            missing_models.append(name)
    require_copy_capacity(state, files_bytes(state / "store", missing_models))
    absence = _confirm_site_absence(origin, day, owner, proof)
    now = current_day(day)
    from g11.canonical.official_pipeline import OfficialArtifactStore
    # The retained initializer creates store itself, but requires its parent
    # to exist already as a canonical, nonsymlink directory.
    require(state.is_dir() and not state.is_symlink() and state.resolve(strict=True) == state
            and not root.is_symlink() and (not root.exists() or root.is_dir()), "ISOLATED_ROOT")
    root.mkdir(mode=0o700, exist_ok=True)
    require(root.resolve(strict=True) == root, "ISOLATED_ROOT")
    if not (store / "manifest.json").exists():
        OfficialArtifactStore.initialize(store, day, None, now.isoformat())
    for name, expected in owner["model_files"].items():
        relative(name)
        destination = store / name
        if destination.exists():
            require(file_sha(destination) == expected, "ISOLATED_MODEL_CONFLICT")
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(state / "store" / name, destination)
    require(daily.model_inventory(store) == owner["model_files"], "ISOLATED_MODELS_CHANGED")
    cert = {"schema": SCHEMA, "operational_date_jst": day, "immutable": True,
            "bootstrap_mode": MODE, "created_at_jst": now.isoformat(),
            "canonical_morning_promoted": False, "research_eligible": False,
            "same_day_results_used": False, "safety_margin_seconds": 300,
            "source_delta": [], "preserved_canonical_lock_files": {},
            "parent_provenance_sha256": proof["provenance_sha256"],
            "public_absence_evidence": absence}
    for key in ("parent_operational_date_jst", "parent_authority_sha256",
                "parent_night_checkpoint_sha256", "parent_night_feed_sha256",
                "parent_night_receipt_sha256"):
        cert[key] = proof[key]
    for key in ("runtime_source_sha", "source_files", "model_files", "model_set_sha256",
                "p3", "abeken_v53", "wild", "true_ai"):
        cert[key] = owner[key]
    cert["authority_sha256"] = sha(canonical(cert))
    daily.immutable(root / "boundary.json", canonical(cert) + b"\n")
    return verify_boundary(root, day, source_root=source_root)


@contextmanager
def scoped_runtime(state, day, source_root, *, origin=SITE, allow_night_rollover=False):
    """Adapt only rescue parent validation; prediction/time methods are untouched."""
    state, source_root = Path(state).resolve(), Path(source_root).resolve()
    owner = verify_parent(state, day, allow_night_rollover=allow_night_rollover)
    from g11.relay import delayed_morning_recovery_v1 as recovery
    _, daily, _, _ = _parent(state, day)
    require(Path(recovery.SOURCE).resolve() == source_root
            and daily.source_inventory(source_root) == owner["source_files"], "RUNTIME_MODULE_SOURCE")
    module_path = Path(recovery.__file__).resolve()
    require(module_path.is_relative_to(source_root)
            and file_sha(module_path) == owner["source_files"].get(module_path.relative_to(source_root).as_posix()),
            "RUNTIME_MODULE_HASH")
    original_freeze, original_verify = recovery.freeze, recovery.verify_boundary

    def bounded_freeze(root, target, source_sha):
        require(Path(root).resolve() == state and target == day, "RUNTIME_STATE_SCOPE")
        return freeze(state, day, source_sha, source_root, origin=origin)

    def bounded_verify(root, target):
        require(Path(root).resolve() == state / "rescue" and target == day, "RUNTIME_STATE_SCOPE")
        return verify_boundary(root, day, source_root=source_root, allow_night_rollover=allow_night_rollover)

    recovery.freeze, recovery.verify_boundary = bounded_freeze, bounded_verify
    try:
        yield recovery
    finally:
        recovery.freeze, recovery.verify_boundary = original_freeze, original_verify
