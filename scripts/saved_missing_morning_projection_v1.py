"""Read-only projection of the one authenticated December 5 rescue checkpoint.

This is not a producer or a transport. It returns an in-memory, nonformal feed
and a separate projection receipt. It never calls the failed producer, creates
generation evidence, restores authority, or writes state. The caller first
authenticates the exact checkpoint and runs the checker in a read-only mount
and an empty network namespace.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
import importlib
import inspect
import os
from pathlib import Path
import sys
import types

import missing_morning_rescue_v1 as missing

DAY = missing.INITIAL_DAY
SOURCE = missing.INITIAL_APPROVED_SOURCE_SHA
FAILED_RUN = 47455755607
RECEIPT_SCHEMA = "G11_SAVED_MISSING_MORNING_PROJECTION_V1"
SYSTEM_LIBARCHIVE = Path("/usr/lib/x86_64-linux-gnu/libarchive.so.13")
# Exact public decoder used by failed producer ea77d7ad351a9fb6571c18f0b2c379cab7701c21.
PRODUCER_INPUT_ADAPTER_SHA256 = "6f75a75d67fd1323d12e951ec86ff1f05048e41b02cb1adb57ef4f8d219b0deb"
ABEKEN_PROJECTION_SOURCE_SHA256 = "699918f56f79b136a1ce1224e41c3a7060f8074453cd7e6bf9a26b5c164696e5"
_GUARD_ACTIVE = 0
_GUARD_INSTALLED = False


def require(ok, reason):
    if not ok:
        raise RuntimeError("SAVED_MISSING_MORNING_PROJECTION:" + reason)


def _audit_guard(event, args):
    if not _GUARD_ACTIVE:
        return
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.fork", "os.posix_spawn"}:
        raise RuntimeError("SAVED_PROJECTION_NETWORK_OR_PROCESS_PROHIBITED")
    if event == "open":
        _, mode, flags = args
        if ((isinstance(mode, str) and any(c in mode for c in "wax+"))
                or isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            raise RuntimeError("SAVED_PROJECTION_WRITE_PROHIBITED")
    if event in {"os.remove", "os.rmdir", "os.mkdir", "os.rename", "os.link", "os.symlink",
                 "os.chmod", "os.chown", "os.utime", "os.truncate"}:
        raise RuntimeError("SAVED_PROJECTION_WRITE_PROHIBITED")


@contextmanager
def _read_only():
    """Defense in depth; the audit command also enforces OS isolation."""
    global _GUARD_ACTIVE, _GUARD_INSTALLED
    if not _GUARD_INSTALLED:
        sys.addaudithook(_audit_guard)
        _GUARD_INSTALLED = True
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    _GUARD_ACTIVE += 1
    try:
        yield
    finally:
        _GUARD_ACTIVE -= 1
        sys.dont_write_bytecode = previous


def _time(value):
    value = datetime.fromisoformat(value) if isinstance(value, str) else value
    require(isinstance(value, datetime) and value.utcoffset() == timedelta(hours=9)
            and value.date().isoformat() == DAY, "ACTUAL_DAY_AND_JST_TIME")
    return value


def _load_runtime(source_root):
    """Import only the already inventory-verified retained runtime."""
    source_root = Path(source_root).resolve(strict=True)
    for name, module in list(sys.modules.items()):
        if name == "g11" or name.startswith("g11.") or name == "p3" or name.startswith("p3."):
            path = getattr(module, "__file__", None)
            require(path is None or Path(path).resolve().is_relative_to(source_root), "FOREIGN_PRIVATE_MODULE")
    previous = list(sys.path)
    sys.path.insert(0, str(source_root))
    try:
        relay = importlib.import_module("g11.relay.v1")
        normalizer = importlib.import_module("g11.relay.nonresearch_feed_v1")
        for module, relative in ((relay, "g11/relay/v1.py"),
                (normalizer, "g11/relay/nonresearch_feed_v1.py"),
                (relay.feedlib, "g11/canonical/public_app_feed.py")):
            require(Path(module.__file__).resolve() == source_root / relative, "PRIVATE_MODULE_ORIGIN")
        return relay, normalizer
    finally:
        sys.path[:] = previous


def _memory_extractor(official):
    """Select the retained extractor's existing in-memory backend explicitly.

    Its constructor discovers executables/libraries through external programs.
    This checker uses the runner image's fixed system library instead. Both
    extract_one and _extract_libarchive, including all archive/member checks,
    remain the original approved methods; no temporary files are created.
    """
    require(SYSTEM_LIBARCHIVE.is_file(), "SYSTEM_LIBARCHIVE_REQUIRED")
    extractor = object.__new__(official.LzhExtractor)
    extractor.executable = None
    extractor.libarchive = str(SYSTEM_LIBARCHIVE)
    return extractor


def _private_function(function, **bindings):
    require(isinstance(function, types.FunctionType), "REVIEWED_SAVED_B_FUNCTION")
    namespace = dict(function.__globals__)
    namespace.update(bindings)
    copy = types.FunctionType(function.__code__, namespace, function.__name__,
                              function.__defaults__, function.__closure__)
    copy.__kwdefaults__ = function.__kwdefaults__
    return copy


def _saved_b_reparse(official, artifact, target_date, keys):
    """Reparse saved B bytes with the failed producer's approved decoder.

    The producer accepted the official fixed-width adjacent 100.00 boat rate.
    Replay that same decoder in private globals, retaining the native receipt,
    member, quarantine and race-set checks. This one incident recorded no
    rejected prior K results; an unexpected result-isolation key is held rather
    than entering an unused prior-K compatibility path. No module is patched.
    """
    require(target_date.isoformat() == DAY, "SAVED_B_REPARSE_DAY")
    payload = artifact.load_verified_snapshot("morning", "official-day-input")["SNAPSHOT"]["PAYLOAD"]
    require("RESULT_QUARANTINE" not in payload, "SAVED_B_PRIOR_RESULT_ISOLATION_UNEXPECTED")
    adapter_path = Path(__file__).with_name("morning_race_isolation_v1.py").resolve(strict=True)
    require(missing.sha(adapter_path.read_bytes()) == PRODUCER_INPUT_ADAPTER_SHA256,
            "PRODUCER_INPUT_ADAPTER_SHA256")
    isolation = importlib.import_module("morning_race_isolation_v1")
    require(Path(isolation.__file__).resolve() == adapter_path, "PRODUCER_INPUT_ADAPTER_ORIGIN")
    parser = _private_function(official.parse_schedule_text,
        _B_ENTRY_RE=isolation.adjacent_full_rate_pattern(official._B_ENTRY_RE))
    binding = isolation.adapted_night_binding(official, official.parse_result_text)
    require(binding is not official._night_sg_race_keys_from_saved_b, "SAVED_B_REPLAY_SOURCE_PIN")
    replay = _private_function(binding, parse_schedule_text=parser)
    return replay(artifact, target_date, keys, _memory_extractor(official))


def _nonformal_abeken_projection(original, store, certificate):
    """Bind the native display reader to its already verified rescue boundary.

    The retained daily loader already returns a rescue certificate for isolated
    stores, but its old verifier requires a same-day formal parent. Supply the
    actual verified typed certificate only to this function's local import;
    keep all snapshot, version, formal-pin and decision checks unchanged.
    """
    require(isinstance(original, types.FunctionType), "REVIEWED_ABEKEN_FUNCTION")
    original_import = original.__builtins__["__import__"]
    bound_certificate = deepcopy(certificate)

    def verify_bound_certificate():
        require(missing.is_missing_parent(bound_certificate)
                and bound_certificate.get("operational_date_jst") == DAY
                and bound_certificate.get("runtime_source_sha") == SOURCE
                and bound_certificate.get("canonical_morning_promoted") is False
                and bound_certificate.get("research_eligible") is False,
                "ABEKEN_TYPED_BOUNDARY_REQUIRED")
        require(certificate == bound_certificate
                and missing.read(store.parent / "boundary.json") == bound_certificate,
                "ABEKEN_BOUNDARY_CHANGED")
        missing.signed(bound_certificate, "authority_sha256")

    def authority_for_store(root, day):
        require(Path(root).resolve() == store and day == DAY, "ABEKEN_BOUNDARY_STORE_DAY")
        verify_bound_certificate()
        return deepcopy(bound_certificate)

    def scoped_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "g11.relay.daily_runtime_authority_v1":
            require(level == 0 and tuple(fromlist) == ("authority_for_store",),
                    "ABEKEN_BOUNDARY_IMPORT_SCOPE")
            return types.SimpleNamespace(authority_for_store=authority_for_store)
        return original_import(name, globals, locals, fromlist, level)

    builtins_copy = dict(original.__builtins__)
    builtins_copy["__import__"] = scoped_import
    reader = _private_function(original, __builtins__=builtins_copy)

    def project(root, stage, day, keys):
        require(Path(root).resolve() == store.parent and stage == "MORNING" and day == DAY,
                "ABEKEN_BOUNDARY_PROJECTION_SCOPE")
        require(missing.sha(inspect.getsource(original).encode()) == ABEKEN_PROJECTION_SOURCE_SHA256,
                "ABEKEN_PROJECTION_SOURCE_PIN")
        verify_bound_certificate()
        return reader(root, stage, day, keys)

    return project


def _render_nonformal(relay, store, certificate, publication):
    """Run unchanged renderer code with a private nonformal display facade.

    There is no monkeypatch of a module, source edit, or caught WILD exception.
    Formal WILD, TRUE-AI and combined authority display are not established by
    this typed rescue. Their callbacks are selected before rendering and may
    only receive this verified isolated store. The ordinary renderer and its
    historical OOS guards remain callable, unchanged, outside this invocation.
    """
    require(missing.is_missing_parent(certificate)
            and certificate.get("operational_date_jst") == DAY
            and certificate.get("runtime_source_sha") == SOURCE, "TYPED_DISPLAY_ONLY")
    store = Path(store).resolve(strict=True)
    require(store.name == "store" and store.parent.name == "rescue", "ISOLATED_DISPLAY_STORE")

    def wild_unavailable(root, day, true_ai):
        require(Path(root).resolve() == store and day == DAY and true_ai is None, "WILD_DISPLAY_SCOPE")
        return None, {}

    def true_ai_unavailable(path):
        require(Path(path).resolve() == store / "g11/true-ai-status.json", "TRUE_AI_DISPLAY_SCOPE")
        return None

    def canonical_unavailable(root, _readback):
        require(Path(root).resolve() == store, "CANONICAL_DISPLAY_SCOPE")
        return {"capability": None, "payload": None}

    def saved_b_identity(artifact, target_date, keys):
        require(Path(artifact.root).resolve() == store and target_date.isoformat() == DAY,
                "SAVED_B_REPARSE_SCOPE")
        official = importlib.import_module("g11.canonical.official_pipeline")
        return _saved_b_reparse(official, artifact, target_date, keys)

    original = relay.build_feed
    require(isinstance(original, types.FunctionType), "REVIEWED_RENDERER_FUNCTION")
    globals_copy = dict(original.__globals__)
    facade = types.SimpleNamespace(**vars(relay.feedlib))
    facade._wild_pack_public_projection = wild_unavailable
    facade._true_ai_public_status = true_ai_unavailable
    facade._abeken_public_projection = _nonformal_abeken_projection(
        relay.feedlib._abeken_public_projection, store, certificate)
    globals_copy.update(feedlib=facade, _canonical_authorities=canonical_unavailable,
                        _night_sg_race_keys=saved_b_identity)
    renderer = types.FunctionType(original.__code__, globals_copy, original.__name__,
                                  original.__defaults__, original.__closure__)
    renderer.__kwdefaults__ = original.__kwdefaults__
    return renderer(store, run_id=FAILED_RUN, github_sha=SOURCE,
                    current_p3_publication=publication, relay_phase="morning")


def _clear_unavailable(row):
    """Retain schedule/accounting identity; expose no unadmitted prediction."""
    keep = {"key", "date_jst", "venue", "venue_code", "race", "deadline_jst",
            "formal_status", "exclusion_reason", "research_eligible", "research_finance",
            "actual_purchase", "result_meta"}
    for key in set(row) - keep:
        del row[key]
    for key in ("top_boat", "second_boat", "axis", "quality", "turbulence",
                "production_points", "prediction", "caution", "odds_merit", "best_ev_bet",
                "best_ev", "value_bets", "odds_captured_at_jst", "predeadline",
                "predeadline_exclusion_reason", "result_trifecta", "payout", "practical_hit",
                "validation_hit", "miss_classification", "research_decision"):
        row[key] = None
    row["practical_bets"] = []
    row["validation_bets"] = []


def project_saved(state, source_root, checkpoint_evidence, now=None, *, publication_margin_seconds=300):
    """Return ``{feed, receipt}``; never persist or publish either value.

    ``now`` is an in-process test seam, never a CLI/environment override. The
    production checker omits it and selection uses the current real JST clock.
    The delivery-only 900-second reserve leaves time for full checkpoint save
    and readback. The default audit reserve and original boundary stay at 300.
    Authentication/mtime evidence must be the workflow's immutable extraction
    receipt for the exact failed run, not locally invented snapshot timestamps.
    """
    require(not os.environ.get("G11_RELAY_NOW_JST"), "CLOCK_OVERRIDE_PROHIBITED")
    require(type(publication_margin_seconds) is int and publication_margin_seconds in (300, 900),
            "REVIEWED_PUBLICATION_MARGIN")
    moment = _time(now or missing.clock()).replace(microsecond=0)
    state, source_root = Path(state).resolve(strict=True), Path(source_root).resolve(strict=True)
    with _read_only():
        from audit_saved_missing_morning_v1 import verified_saved
        verified = verified_saved(state, source_root, checkpoint_evidence, now=moment)
        certificate = verified["certificate"]
        require(certificate.get("operational_date_jst") == DAY
                and certificate.get("runtime_source_sha") == SOURCE
                and missing.is_missing_parent(certificate), "VERIFIED_TYPED_BOUNDARY_REQUIRED")
        for name in ("feed.json", "generation-evidence.json", "delivery.json"):
            require(not (state / "rescue" / name).exists(), "ALREADY_PUBLISHED_OR_GENERATED:" + name)
        before = missing.inventory(state)
        relay, normalizer = _load_runtime(source_root)
        store = state / "rescue/store"
        morning = relay._morning_projection(store)
        require(morning.get("OPERATIONAL_DATE_JST") == DAY, "SAVED_WORKBOOK_DAY")
        publication = relay.current_growth_p3.load_locked_publication(store, morning, moment)
        require(publication.get("STATUS") == "PASS" and publication.get("READ_ONLY") is True
                and not publication.get("LIVE_BY_RACE"), "SAVED_MORNING_READ_ONLY_PUBLICATION")
        feed = _render_nonformal(relay, store, certificate, publication)
        require(feed.get("schema") == "G11_PUBLIC_APP_FEED_V2" and feed.get("status") == "PASS"
                and feed.get("stage") == "MORNING" and feed.get("operational_date_jst") == DAY,
                "SAVED_FEED_IDENTITY")
        require(feed.get("source", {}).get("github_sha") == SOURCE
                and feed.get("source", {}).get("projection_sha256") == verified["workbook_sha256"],
                "SAVED_WORKBOOK_SOURCE_BINDING")
        # Imports, complete snapshot verification and native projection can take
        # time. Admit newly visible rows against the clock after that work.
        moment = _time(now or missing.clock()).replace(microsecond=0)
        rows = feed.get("races")
        require(isinstance(rows, list) and 0 < len(rows) <= 240
                and len({row.get("key") for row in rows}) == len(rows), "RACE_SET")
        abeken = deepcopy(feed.get("abeken"))
        abeken_rows = {row["key"]: deepcopy(row.get("abeken_shadow")) for row in rows}
        normalizer.normalize_nonresearch_feed(feed)
        # These optional displays have no formal authority in this boundary.
        # In particular, discard the ordinary renderer's fallback 4020 counter.
        for key in ("true_ai", "wild_pack", "canonical_authorities", "three_engine_comparison",
                    "original_display_research", "conditional_finish_research", "logic_candidate_research",
                    "p3_morning_target_reconciliation"):
            feed.pop(key, None)
        for key in ("true_ai_status", "wild_pack", "canonical_authorities", "three_engine_comparison",
                    "original_display_shadow", "conditional_finish_shadow", "logic_candidate_shadow"):
            feed["capabilities"].pop(key, None)
        admitted, past = {}, 0
        for row in rows:
            key, deadline = row["key"], _time(row["deadline_jst"])
            require(key.startswith(DAY.replace("-", "") + "-")
                    and row.get("result_trifecta") is None and row.get("payout") is None
                    and not row.get("predeadline"), "MORNING_ONLY_ROW")
            require(row.get("result_meta", {}).get("result_status") not in
                    {"ESTABLISHED", "TRIFECTA_NOT_ESTABLISHED"}, "RESULTS_PROHIBITED")
            past += deadline <= moment
            proof, av = verified["rows"].get(key), abeken_rows[key]
            if proof is not None:
                v53 = (av or {}).get("v53") or {}
                vm = v53.get("morning") or {}
                require(proof["deadline_jst"] == row["deadline_jst"]
                        and row.get("p3_logic_id") == "CURRENT_GROWTH_P3"
                        and row.get("p3_snapshot_sha256") == proof["p3_snapshot_sha256"]
                        and vm.get("snapshot_sha256") == proof["v4_snapshot_sha256"]
                        and vm.get("locked_at_jst") == proof["v4_locked_at_jst"]
                        and v53.get("formal_use") is False and v53.get("legacy_45_fallback") is False
                        and v53.get("runtime_version") == certificate["abeken_v53"]["version"]
                        and v53.get("runtime_logic_version") == certificate["abeken_v53"]["logic_version"],
                        "NATIVE_SAVED_PREDICTION_BINDING")
                require(_time(certificate["created_at_jst"]) <= _time(proof["p3_locked_at_jst"]) < deadline
                        and _time(certificate["created_at_jst"]) <= _time(proof["v4_locked_at_jst"]) < deadline,
                        "ORIGINAL_LOCK_TIMES")
            if proof is None or moment + timedelta(seconds=publication_margin_seconds) >= deadline:
                _clear_unavailable(row)
                continue
            row["abeken_shadow"] = av
            row["same_day_rescue_lock"] = {key: proof[key] for key in
                ("p3_snapshot_sha256", "p3_locked_at_jst", "v4_snapshot_sha256",
                 "v4_locked_at_jst", "official_input_sha256")}
            admitted[key] = row["same_day_rescue_lock"]
            for field in ("wild_pack", "true_ai", "original_display_shadow", "conditional_finish_shadow",
                          "logic_candidate_shadow", "three_engine_classification", "three_engine_score"):
                row.pop(field, None)
        require(bool(admitted), "NO_SAVED_RACE_WITH_CURRENT_PUBLICATION_MARGIN")
        require(isinstance(abeken, dict), "VERIFIED_ABEKEN_SUMMARY_REQUIRED")
        abeken["predictions_emitted"] = sum(isinstance((row.get("abeken_shadow") or {}).get(stage), dict)
            for row in rows for stage in ("morning", "live"))
        abeken["formal_samples"] = len(admitted)
        feed["abeken"] = abeken
        feed["capabilities"]["abeken_status"] = "G11_ABEKEN_DAILY_STATUS_V1"
        feed["SNAPSHOT_CLASS"] = "SAME_DAY_RESCUE_BOUNDARY"
        feed["same_day_rescue"] = {key: value for key, value in certificate.items()
            if key not in {"source_files", "model_files", "preserved_canonical_lock_files"}}
        feed["same_day_rescue"].update(schema="G11_SAME_DAY_RESCUE_BOUNDARY_V1", policy=missing.SCHEMA,
            rescued_race_count=len(admitted), excluded_past_deadline_race_count=past,
            unavailable_race_count=len(rows) - len(admitted) - past, cutoff_at_jst=moment.isoformat(),
            morning_authority="NOT_ESTABLISHED", wild4_shadow="NOT_ESTABLISHED",
            official_input_sha256=verified["official_input_sha256"])
        feed.pop("daily_runtime", None)
        feed["generated_at_jst"] = moment.isoformat()
        require(missing.inventory(state) == before, "SAVED_STATE_CHANGED")
        missing.verify_boundary(state / "rescue", DAY, source_root=source_root)
        receipt = {"schema": RECEIPT_SCHEMA, "operational_date_jst": DAY, "runtime_source_sha": SOURCE,
            "source_run_id": FAILED_RUN, "boundary_sha256": certificate["authority_sha256"],
            "checkpoint_evidence_sha256": missing.sha(missing.canonical(checkpoint_evidence)),
            "snapshot_inventory_sha256": verified["snapshot_inventory_sha256"],
            "feed_sha256": missing.sha(missing.canonical(feed) + b"\n"),
            "original_lock_evidence_sha256": missing.sha(missing.canonical(admitted)),
            "projected_at_jst": moment.isoformat(), "publication_safety_margin_seconds": publication_margin_seconds,
            "rescued_races": len(admitted), "excluded_past_deadline_races": past,
            "unavailable_races": len(rows) - len(admitted) - past,
            "generation_evidence_created": False, "prediction_recalculation": 0,
            "acquisition_executed": False, "normal_locks_written": 0, "research_writes": 0,
            "state_unchanged": True, "canonical_morning_promoted": False, "site_write": False,
            "wild_display": "NOT_ESTABLISHED", "true_ai_display": "NOT_ESTABLISHED"}
        receipt["receipt_sha256"] = missing.sha(missing.canonical(receipt))
        return {"feed": feed, "receipt": receipt}
