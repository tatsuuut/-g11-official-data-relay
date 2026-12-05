"""Refuse current-day cache promotion without its retained daily authority.

This is a read-only persistence gate, not a successful-operation certificate.
A failed job may retain valid authority and LOCKs. Such state remains eligible;
missing, foreign-day, or inconsistent authority must stay outside restore lanes.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path

from daily_runtime_bootstrap_v1 import retained_module


def require(condition, code):
    if not condition:
        raise RuntimeError("CHECKPOINT_AUTHORITY_" + code)


def eligible(state, day, *, load_retained=None, verify_rescue=None):
    state = Path(state)
    require(date.fromisoformat(day).isoformat() == day, "DAY_FORMAT")
    require(state.is_dir() and not state.is_symlink(), "STATE_ROOT")
    rescue = state / "rescue/boundary.json"
    if rescue.is_file():
        from missing_morning_rescue_v1 import is_missing_parent, verify_boundary
        candidate = json.loads(rescue.read_bytes())
        if is_missing_parent(candidate):
            # Only this explicitly typed nonformal boundary may be retained
            # without today's canonical authority. The helper verifies both
            # model inventories and the complete immutable previous NIGHT.
            cert = verify_boundary(state / "rescue", day, allow_night_rollover=True)
            require(cert == candidate, "RESCUE_BOUNDARY_CHANGED")
            return {"status": "NONFORMAL_RESCUE_BOUNDARY_VERIFIED", "ready": True,
                    "operational_date_jst": day,
                    "authority_sha256": cert["authority_sha256"],
                    "bootstrap_mode": cert["bootstrap_mode"],
                    "morning_complete": False, "canonical_morning_promoted": False,
                    "operation_success_proven": False, "state_mutated": False}
    implementation = (load_retained or retained_module)(state, day)
    owner = implementation.load(state, day)
    require(owner.get("operational_date_jst") == day and owner.get("immutable") is True,
            "DAY_BINDING")

    metadata_path = state / "relay-state.json"
    metadata = implementation.json_file(metadata_path) if metadata_path.exists() else {}
    require(not metadata or metadata.get("OPERATIONAL_DATE_JST") == day, "STATE_DAY")
    complete = metadata.get("MORNING_COMPLETE") is True
    rescue = state / "rescue/boundary.json"
    if rescue.exists():
        if verify_rescue is None:
            from daily_predeadline_authority_recovery_v1 import certificate
            verify_rescue = certificate
        verify_rescue(state, day, allow_night_rollover=True)
    else:
        for phase in ("MORNING", "PREDEADLINE"):
            records = implementation.bindings(state, day, phase)
            if records:
                implementation.verify_locks(state, day, phase, exact=True)
            else:
                # A freshly frozen, failed MORNING may be retained for rescue.
                # Existing unbound predictions cannot be labelled a safe base.
                require(not implementation.lock_inventory(state / "store", day, phase),
                        "UNBOUND_" + phase)
                # A completed MORNING precedes the first LIVE capture; an
                # empty PREDEADLINE phase does not yet need a binding.
                require(phase != "MORNING" or not complete,
                        "MISSING_" + phase + "_BINDING")

    return {"status": "CURRENT_DAY_AUTHORITY_VERIFIED", "ready": True,
            "operational_date_jst": day, "authority_sha256": owner["authority_sha256"],
            "morning_complete": complete, "operation_success_proven": False,
            "state_mutated": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--day", required=True)
    args = parser.parse_args()
    value = eligible(args.state_root, args.day)
    # Do not set a caller step's `ready` output: only successful encryption
    # and its existing downstream readback may open those persistence gates.
    print(json.dumps(value, sort_keys=True))


if __name__ == "__main__":
    main()
