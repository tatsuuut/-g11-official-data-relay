"""Read-only preflight for explicitly excluded days, before private restore.

The dated opening time is checked locally. An excluded day requires confirmation
from the existing Site day-validity contract.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import os
import re

from daily_runtime_delivery_v1 import ORIGIN
from morning_start_v1 import before_morning_start
from predeadline_watchdog_v1 import JST, confirmed_excluded_day

EXPLICIT_PHASES = {"predeadline", "night", "auto", "same-day-rescue"}


def evaluate(environment=None, *, now=None, check=None):
    environment = os.environ if environment is None else environment
    now = now or datetime.now(JST)
    result = {"skip": False, "reason": "OUTSIDE_EXCLUSION_PREFLIGHT"}
    if now.tzinfo is None or now.utcoffset() is None:
        return {**result, "reason": "CLOCK_UNVERIFIED"}
    now = now.astimezone(JST)
    event = environment.get("EVENT_NAME", "")
    phase = environment.get("REQUESTED_PHASE", "")
    message = environment.get("COMMIT_MESSAGE", "")
    if before_morning_start(now):
        scheduled = event == "schedule" and now.hour >= 2
        explicit = event == "workflow_dispatch" and (
            phase == "morning" or (phase == "auto" and now.hour >= 2))
        marker = event == "push" and "[morning-current]" in message
        if scheduled or explicit or marker:
            return {"skip": True, "reason": "BEFORE_MORNING_START"}
    if "[daily-runtime-freeze]" in message or event == "push":
        return {**result, "reason": "VALIDATION_PUSH_UNCHANGED"}
    if event == "schedule":
        # 02:00-02:14 is also before this day's canonical MORNING attempt.
        if 2 <= now.hour < 8:
            return {**result, "reason": "MORNING_WINDOW_UNCHANGED"}
        requested_day = ""
    elif event == "workflow_dispatch" and phase in EXPLICIT_PHASES:
        requested_day = environment.get("REQUESTED_DATE", "")
    else:
        return result

    operational_day = (now.date() - timedelta(days=1) if now.hour < 2 else now.date()).isoformat()
    day = requested_day or operational_day
    if not isinstance(day, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) is None:
        return {**result, "reason": "DAY_UNVERIFIED"}
    try:
        if date.fromisoformat(day).isoformat() != day:
            return {**result, "reason": "DAY_UNVERIFIED"}
    except ValueError:
        return {**result, "reason": "DAY_UNVERIFIED"}
    # Explicit historical NIGHT is independent of today's MORNING. Never use
    # an exclusion preflight to suppress today's canonical morning attempt.
    if day == now.date().isoformat() and 2 <= now.hour < 8:
        return {**result, "operational_date_jst": day, "reason": "MORNING_WINDOW_UNCHANGED"}
    result["operational_date_jst"] = day
    try:
        excluded = (check or confirmed_excluded_day)(ORIGIN, day)
    except Exception:
        # A lookup failure is not an exclusion assertion. The existing runtime
        # remains responsible for rejecting missing authority or other faults.
        return {**result, "reason": "DAY_VALIDITY_UNVERIFIED"}
    if excluded is True:
        return {**result, "skip": True, "reason": "CONFIRMED_NO_CANONICAL_MORNING"}
    return {**result, "reason": "NO_CONFIRMED_EXCLUSION"}


def main():
    value = evaluate()
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write("skip=" + str(value["skip"]).lower() + "\n")
    print(json.dumps(value, sort_keys=True))


if __name__ == "__main__":
    main()
