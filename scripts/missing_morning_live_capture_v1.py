"""Use the approved T-10 source capture inside the verified Dec5 rescue.

Enter this scope before official_input_compatibility and keep it open through
prediction and projection. The saved T-7 plan, real clock, source request ledger,
parsers, model pins and immutable deadline checks retain their authority. This
does not create a formal daily authority or schedule an additional capture.
"""
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import inspect
import os
from pathlib import Path

import missing_morning_rescue_v1 as missing

# Exact approved d82 collector; keep the full literal independent of an alias.
COLLECTOR_SHA256 = "30327ede38a6cab3fcd7e031e82045c7f7b7a70f86687412c6a9b7087e5ad05b"
OFFICIAL_PATH = "g11/canonical/official_pipeline.py"


def require(condition, code):
    if not condition:
        raise RuntimeError("MISSING_MORNING_LIVE_CAPTURE:" + code)


@contextmanager
def capture_scope(official, state, day, *, source_root):
    """Yield one bounded capture; keep all three receipt gates in its scope.

The caller owns the first-public-readback proof and total-eight-slot accounting
before opting into the existing one-pass warm remainder. No warm permission or
budget is generated here. A leaked callable cannot run after this scope closes.
"""
    from predeadline_capture_window_v1 import verified_odds_window
    from predeadline_content_retry_v1 import collect_with_retry, _native_snapshot_write
    from predeadline_refusal_evidence_v1 import observe_responses
    from live_refusal_recovery_v1 import durable_refusal_admission

    state, source_root = Path(state).resolve(), Path(source_root).resolve()
    require(day == missing.INITIAL_DAY, "INCIDENT_DAY")
    cert = missing.verify_boundary(state / "rescue", day, source_root=source_root)
    require(missing.is_missing_parent(cert)
            and cert.get("runtime_source_sha") == missing.INITIAL_APPROVED_SOURCE_SHA,
            "TYPED_APPROVED_BOUNDARY")
    runner_class = official.CanonicalRunner
    original = runner_class.run_due_predeadline
    native = inspect.unwrap(original)
    require(original is native or (
        getattr(original, "_g11_daily_authority_boundary", False) is True
        and getattr(original, "__wrapped__", None) is native), "COLLECTOR_BOUNDARY")
    require(Path(inspect.getsourcefile(native)).resolve() == source_root / OFFICIAL_PATH
            and hashlib.sha256(inspect.getsource(native).encode()).hexdigest() == COLLECTOR_SHA256,
            "COLLECTOR_SOURCE")
    require(not getattr(runner_class, "_g11_ten_minute_odds_window", False),
            "ENTER_BEFORE_INPUT_COMPATIBILITY")
    native_commit = official.OfficialArtifactStore.commit_snapshot
    _native_snapshot_write(native_commit)  # Preserve the existing exact writer guard.
    active, used = True, False

    class SourceStore:
        # _TimelySourceStore must see the native method, not the prediction
        # receipt-writing subclass. Every response/ledger read still delegates
        # to that same isolated store; only source snapshots use this facade.
        commit_snapshot = native_commit

        def __init__(self, store):
            self.store = store

        def __getattr__(self, name):
            return getattr(self.store, name)

    def capture(runner, *, max_requests=8, early_wait_seconds=0):
        nonlocal used
        require(active and not used, "ONE_CAPTURE_PER_SCOPE")
        require(isinstance(runner, runner_class)
                and Path(runner.store.root) == state / "rescue/store", "ISOLATED_RUNNER")
        require(type(max_requests) is int and 1 <= max_requests <= 8
                and early_wait_seconds == 0, "BOUNDED_NOWAIT")
        warm = os.environ.get("G11_WARM_CAPTURE_REMAINING")
        if warm:
            run_id = os.environ.get("GITHUB_RUN_ID")
            require(1 <= max_requests <= 7 and warm == str(max_requests) and run_id
                    and os.environ.get("G11_WARM_FIRST_PUBLIC_READBACK") == run_id,
                    "WARM_REMAINDER_BINDING")
        else:
            require(max_requests == 8, "INITIAL_EIGHT_SLOTS")
        missing.current_day(day)
        now = runner.client.clock()
        require(now.utcoffset() == timedelta(hours=9) and now.date().isoformat() == day
                and now.hour >= 8, "ACTUAL_DAY_CLOCK")
        require(getattr(runner_class, "_g11_ten_minute_odds_window", False) is True,
                "RECEIPT_WINDOW_INACTIVE")
        used = True
        original_store = runner.store
        runner.store = SourceStore(original_store)
        try:
            with durable_refusal_admission(runner), observe_responses(runner.client):
                return collect_with_retry(native, runner, max_requests=max_requests,
                                          early_wait_seconds=0, early_capture=True)
        finally:
            runner.store = original_store

    try:
        with verified_odds_window(official) as compatible:
            require(compatible is True, "RECEIPT_WINDOW_SOURCE")
            yield capture
    finally:
        active = False
