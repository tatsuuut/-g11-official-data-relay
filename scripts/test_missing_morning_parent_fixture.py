"""Synthetic completed NIGHT for tests of the real retained authority verifier.

Private implementation bytes are supplied externally and never embedded in this
public repository. All models, receipts, responses, LOCKs and feeds below are
explicit test fixtures; no official request or prediction is performed.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tarfile
import tempfile
import types

PARENT_DAY = "2026-12-04"
DAY = "2026-12-05"
SOURCE = "d82ac5fc8aa785fdc68465f8264948113dc52c5a"
AUTHORITY_PATH = "g11/relay/daily_runtime_authority_v1.py"
RESCUE_PATH = "g11/relay/delayed_morning_recovery_v1.py"
OFFICIAL_PATH = "g11/canonical/official_pipeline.py"
AUTHORITY_SHA256 = "d3721fa371d28fc502912f2281e2faefd25d6562c6828727e23541c8eb12fcbe"
OFFICIAL_SHA256 = "6b3ca9ca513c38a419b21be08b8ec29fc7c741f467e85bc777460e3b90d48874"
BASE_KEY = "g11-state-v4-published-2026-12-04-47370807237"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def signed(value, field):
    value = dict(value)
    value.pop(field, None)
    value[field] = digest(canonical(value))
    return value


def put(root, name, data):
    target = Path(root) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data if isinstance(data, bytes) else canonical(data) + b"\n")
    return target


def load_store_initializer(path: Path):
    """Execute the exact approved store/ledger initializers and stdlib helpers.

    Only unrelated acquisition/prediction imports and methods are omitted.
    The selected method bodies, guards, durable writes and constants remain
    unmodified; the complete external source must match its approved hash.
    """
    path = Path(path)
    raw = path.read_bytes()
    if digest(raw) != OFFICIAL_SHA256:
        raise ValueError("TEST_REQUIRES_RETAINED_D82_OFFICIAL_BYTES")
    functions = {"_require", "_json_bytes", "_parse_date", "_parse_jst", "_format_jst",
                 "_safe_directory", "_fsync_directory", "_write_exclusive",
                 "legacy_daily_request_cap", "daily_request_cap"}
    constants = {"STORE_SCHEMA", "LEDGER_SCHEMA", "HARD_MAX_REQUESTS",
                 "ALLOWED_OFFICIAL_HOSTS", "LIVE_REFUSAL_RECOVERY_FROM",
                 "LIVE_REFUSAL_RECOVERY_POLICY", "VENUES"}
    classes = {"DailyRequestLedger", "OfficialArtifactStore"}
    selected, found = [], set()
    for node in ast.parse(raw, filename=str(path)).body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            selected.append(node)
        elif isinstance(node, ast.Assign):
            names = {target.id for target in node.targets if isinstance(target, ast.Name)}
            if names & constants:
                selected.append(node); found.update(names & constants)
        elif isinstance(node, ast.FunctionDef) and node.name in functions:
            selected.append(node); found.add(node.name)
        elif isinstance(node, ast.ClassDef) and node.name == "PipelineError":
            selected.append(node); found.add(node.name)
        elif isinstance(node, ast.ClassDef) and node.name in classes:
            selected_class = deepcopy(node)
            selected_class.body = [method for method in selected_class.body
                if isinstance(method, ast.FunctionDef) and method.name in {"__init__", "initialize"}]
            if {method.name for method in selected_class.body} != {"__init__", "initialize"}:
                raise ValueError("TEST_INITIALIZER_METHODS_MISSING")
            selected.append(selected_class); found.add(node.name)
    if found != functions | constants | classes | {"PipelineError"}:
        raise ValueError("TEST_INITIALIZER_DEPENDENCIES_MISSING")
    module = types.ModuleType("_g11_fixture_retained_store_initializer")
    module.__file__ = str(path)
    module.__dict__.update(Path=Path, date=date, datetime=datetime, timedelta=timedelta,
                           timezone=timezone, json=json, os=os, re=re)
    code = ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[]))
    exec(compile(code, str(path), "exec"), module.__dict__)
    return module


def build_parent_state(state: Path, authority_module_path: Path, *, rescue_module_path=None,
                       official_module_path=None, extra_source_files=None):
    """Return a complete synthetic prior day accepted by the unmocked verifier."""
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True)
    raw = Path(authority_module_path).read_bytes()
    if digest(raw) != AUTHORITY_SHA256:
        raise ValueError("TEST_REQUIRES_RETAINED_D82_AUTHORITY_BYTES")
    daily = types.ModuleType("_g11_fixture_retained_authority")
    daily.__file__ = str(authority_module_path)
    exec(compile(raw, daily.__file__, "exec"), daily.__dict__)

    source_root = Path(tempfile.mkdtemp(prefix="fixture-source-", dir=state.parent))
    contents = {AUTHORITY_PATH: raw}
    if rescue_module_path is not None:
        contents[RESCUE_PATH] = Path(rescue_module_path).read_bytes()
    if official_module_path is not None:
        official = Path(official_module_path).read_bytes()
        if digest(official) != OFFICIAL_SHA256:
            raise ValueError("TEST_REQUIRES_RETAINED_D82_OFFICIAL_BYTES")
        contents[OFFICIAL_PATH] = official
    for name, data in (extra_source_files or {}).items():
        if (not isinstance(name, str) or Path(name).is_absolute()
                or ".." in Path(name).parts or name in contents or not isinstance(data, bytes)):
            raise ValueError("TEST_EXTRA_SOURCE_FILE_INVALID")
        contents[name] = data
    for name, data in contents.items():
        put(source_root, name, data)
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for name, data in sorted(contents.items()):
            item = tarfile.TarInfo(name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    archive_bytes = stream.getvalue()
    archive_sha = digest(archive_bytes)
    archive_name = "source-" + archive_sha + ".tgz"
    model_name = "g11/true-ai-models/synthetic-test-model.bin"
    model_bytes = b"SYNTHETIC TEST MODEL: NOT AN INFERENCE ARTIFACT\n"
    models = {model_name: digest(model_bytes)}
    owner = signed({
        "schema": "G11_DAILY_RUNTIME_AUTHORITY_V1", "immutable": True,
        "operational_date_jst": PARENT_DAY, "runtime_source_sha": SOURCE,
        "created_at_jst": PARENT_DAY + "T06:20:00+09:00",
        "source_archive": archive_name, "source_archive_sha256": archive_sha,
        "source_files": {name: digest(data) for name, data in contents.items()},
        "model_files": models, "model_set_sha256": digest(canonical(models)),
        "p3": {"source_sha": SOURCE, "version": "synthetic-test"},
        "abeken_v53": {"source_sha": SOURCE, "version": "synthetic-test", "logic_version": "synthetic-test"},
        "wild": {"source_sha": SOURCE, "runtime_version": "synthetic-test"},
        "true_ai": {"source_sha": SOURCE, "runtime_version": "synthetic-test"},
    }, "authority_sha256")
    day_root = "daily-runtime/" + PARENT_DAY
    put(state, day_root + "/" + archive_name, archive_bytes)
    put(state, day_root + "/authority.json", owner)
    put(state, "store/" + model_name, model_bytes)
    put(state, "relay-state.json", {"SCHEMA": "G11_PRIVATE_PUBLIC_RELAY_STATE_V1",
        "OPERATIONAL_DATE_JST": PARENT_DAY, "MORNING_COMPLETE": True, "LAST_PHASE": "NIGHT"})

    lock_paths = {}
    for phase in ("MORNING", "PREDEADLINE"):
        name = "snapshots/" + phase.lower() + "/synthetic-test-lock.json"
        path = put(state, "store/" + name, {"synthetic_test_only": True, "phase": phase})
        binding = signed({"schema": "G11_DAILY_PHASE_AUTHORITY_BINDING_V1",
            "authority_sha256": owner["authority_sha256"], "runtime_source_sha": SOURCE,
            "operational_date_jst": PARENT_DAY, "phase": phase, "executed": True,
            "lock_files": {name: digest(path.read_bytes())}}, "binding_sha256")
        put(state, day_root + "/bindings/" + phase + "/" + binding["binding_sha256"] + ".json", binding)
        lock_paths[phase] = path

    response = b"SYNTHETIC OFFICIAL-RECEIPT FIXTURE; NEVER DOWNLOADED\n"
    url = "https://www1.mbrace.or.jp/od2/K/202612/k261204.lzh"
    official_receipt = {"SOURCE_ID": "result-k-20261204", "HOST": "www1.mbrace.or.jp",
        "STATUS": "HTTP_200_BYTE_EXACT_READBACK", "URL": url, "FINAL_URL": url,
        "SIZE_BYTES": len(response), "SHA256": digest(response),
        "CAPTURED_AT_JST": PARENT_DAY + "T23:00:00+09:00", "synthetic_test_only": True}
    put(state, "store/responses/result-k-20261204/receipt.json", official_receipt)
    put(state, "store/responses/result-k-20261204/response.bin", response)
    put(state, "store/snapshots/night/official-day-results.json", {
        "PAYLOAD": {"STATUS": "NIGHT_RESULTS_COMPLETE", "OPERATIONAL_DATE_JST": PARENT_DAY,
            "EXPECTED_RESULT_COUNT": 1, "PENDING_RESULT_COUNT": 0,
            "RESULTS": [{"synthetic_test_only": True}]}, "SOURCE_RECEIPTS": [official_receipt]})
    put(state, "store/snapshots/night/workbook-ledger-projection.json", {"synthetic_test_only": True})
    feed = {"synthetic_test_only": True, "operational_date_jst": PARENT_DAY,
        "stage": "NIGHT", "status": "PASS", "source": {"github_sha": SOURCE},
        "counts": {"races": 1, "results": 1, "pending": 0, "formal": 0},
        "races": [{"synthetic_test_only": True, "research_eligible": False}],
        "daily_runtime": daily.feed_binding(owner, "NIGHT"),
        "final_accounting": {"status": "FINAL_SCORED_WITH_UNSCORABLE"},
        "research_db": {"available": True, "formal_races": 0, "practical_investment": 0,
                        "practical_return": 0, "practical_profit": 0}}
    feed_path = put(state.parent, source_root.name + "-night-feed.json", feed)
    checkpoint = daily.checkpoint(state, PARENT_DAY, feed_path)
    receipt = signed({"schema": "G11_DAILY_SITE_DELIVERY_RECEIPT_V1",
        "operational_date_jst": PARENT_DAY, "phase": "NIGHT",
        "authority_sha256": owner["authority_sha256"], "runtime_source_sha": SOURCE,
        "canonical_feed_sha256": checkpoint["feed_sha256"],
        "checkpoint_sha256": checkpoint["checkpoint_sha256"],
        "http_success": True, "site_get_readback": "PASS", "atomic_transaction": "PASS",
        "daily_operation_complete": "PASS", "pending": 0, "races": 1, "results": 1,
        "site_payload_sha256": digest(canonical(feed)), "site_get_sha256": digest(canonical(feed)),
        "synthetic_test_only": True}, "receipt_sha256")
    put(state, day_root + "/daily-operation-complete.json", receipt)
    if daily.read_checkpoint(state, PARENT_DAY) != checkpoint:
        raise AssertionError("REAL_AUTHORITY_CHECKPOINT_READBACK")
    return {"state": state, "owner": owner, "checkpoint": checkpoint, "receipt": receipt,
            "source_root": source_root, "daily": daily, "feed": feed, "feed_path": feed_path,
            "lock_paths": lock_paths, "base_key": BASE_KEY, "model_name": model_name}
