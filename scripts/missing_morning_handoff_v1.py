"""Start the first existing LIVE invocation after a verified initial rescue.

This only reads the saved parent/boundary/delivery and the accepted Site feed.
Prediction, deadline and duplicate-dispatch policy stay in the existing lanes.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re

import hot_delta_transport_v1 as hot
import missing_morning_rescue_v1 as missing
import predeadline_dispatch_v1 as dispatcher


def held(reason):
    return {"status": "HELD", "reason": reason}


def saved_object(path):
    if not path.is_file() or path.is_symlink():
        return None
    value = json.loads(path.read_bytes())
    return value if isinstance(value, dict) else None


def same_boundary(feed, cert, day):
    if not isinstance(feed, dict):
        return False
    boundary = feed.get("same_day_rescue")
    counts, rows = feed.get("counts"), feed.get("races")
    if (feed.get("status") != "PASS" or feed.get("stage") != "MORNING"
            or feed.get("operational_date_jst") != day
            or feed.get("SNAPSHOT_CLASS") != "SAME_DAY_RESCUE_BOUNDARY"
            or feed.get("daily_runtime") is not None
            or any(feed.get(name) is not False for name in
                   ("CANONICAL_MORNING_PROMOTED", "RESEARCH_ELIGIBLE_AS_MORNING", "MORNING_HISTORY_BACKFILL"))
            or not isinstance(boundary, dict) or not isinstance(counts, dict)
            or not isinstance(rows, list) or not rows
            or counts.get("races") != len(rows)
            or any(type(counts.get(name)) is not int or counts[name] != 0
                   for name in ("formal", "research_samples"))
            or any(not isinstance(row, dict) or row.get("research_eligible") is not False
                   or row.get("formal_status") != "EXCLUDED" for row in rows)
            or (feed.get("source") or {}).get("github_sha") != cert["runtime_source_sha"]):
        return False
    omitted = {"schema", "source_files", "model_files", "preserved_canonical_lock_files"}
    return (boundary.get("schema") == "G11_SAME_DAY_RESCUE_BOUNDARY_V1"
            and boundary.get("policy") == missing.SCHEMA
            and all(boundary.get(key) == value for key, value in cert.items() if key not in omitted)
            and type(boundary.get("rescued_race_count")) is int
            and boundary["rescued_race_count"] > 0)


def handoff(state, day, origin):
    if (os.environ.get("GITHUB_REPOSITORY") != dispatcher.REPOSITORY
            or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"
            or day != missing.INITIAL_DAY or origin.rstrip("/") != missing.SITE):
        return held("INITIAL_RUN_CONTEXT_REQUIRED")
    if not missing.initial_enabled(day):
        return held("EXPLICIT_INITIAL_ADMISSION_REQUIRED")
    root = Path(state) / "rescue"
    candidate = saved_object(root / "boundary.json")
    if not missing.is_missing_parent(candidate):
        return held("SAVED_TYPED_BOUNDARY_REQUIRED")
    cert = missing.verify_boundary(root, day)
    if cert != candidate:
        return held("BOUNDARY_CHANGED")
    baseline = saved_object(root / "feed.json")
    if not same_boundary(baseline, cert, day):
        return held("SAVED_INITIAL_RESCUE_REQUIRED")
    receipt = saved_object(root / "delivery.json")
    if (not isinstance(receipt, dict) or receipt.get("schema") != "G11_SAME_DAY_RESCUE_DELIVERY_V1"
            or receipt.get("status") != "PASS" or receipt.get("operational_date_jst") != day
            or receipt.get("site_get_readback") != "PASS"
            or receipt.get("authority_sha256") != cert["authority_sha256"]
            or receipt.get("rescued_race_count") != baseline["same_day_rescue"]["rescued_race_count"]
            or re.fullmatch(r"[a-f0-9]{64}", str(receipt.get("site_payload_sha256", ""))) is None):
        return held("SAVED_SUCCESSFUL_INITIAL_DELIVERY_REQUIRED")
    # fetch validates the actual response bytes against the Site hash headers.
    # Errors/unknown responses remain failures; no guessed publication permits a POST.
    current, headers, _raw = hot.fetch(missing.SITE + "/api/g11-feed?date=" + day)
    if (not same_boundary(current, cert, day)
            or current.get("same_day_rescue") != baseline["same_day_rescue"]
            or headers.get("x-g11-source-feed-sha256") != receipt["site_payload_sha256"]):
        return held("CURRENT_INITIAL_PUBLICATION_NOT_VERIFIED")
    return dispatcher.dispatch(dispatcher.Client(os.environ.get("GH_TOKEN", "")), day,
        int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_NUMBER"]), "bootstrap")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--day", required=True)
    parser.add_argument("--origin", required=True)
    args = parser.parse_args()
    result = handoff(args.state_root, args.day, args.origin)
    print("G11_MISSING_MORNING_FIRST_LIVE=" + json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
