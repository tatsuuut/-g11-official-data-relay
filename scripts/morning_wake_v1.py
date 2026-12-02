"""Wake the existing MORNING runner from a dated default-branch marker."""
from datetime import datetime
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from daily_runtime_delivery_v1 import ORIGIN
from predeadline_dispatch_v1 import NoRedirect
from predeadline_watchdog_v1 import JST, REPOSITORY, _get, _post, morning_watchdog_decision


RUNTIME = f"https://api.github.com/repos/{REPOSITORY}/actions/workflows/g11-free-runner.yml"
MARKER = Path("ops/morning-wake.txt")


def missing_feed(day):
    # Any successful response, including malformed or partial data, blocks dispatch.
    if os.environ.get("G11_APP_ORIGIN", "").rstrip("/") != ORIGIN:
        raise RuntimeError("MORNING_SITE_ORIGIN_MISMATCH")
    url = f"{ORIGIN}/api/g11-feed?date={day}"
    request = Request(url, headers={
        "Accept": "application/json", "Accept-Encoding": "identity",
        "User-Agent": "G11-Relay/1.0 (+https://github.com/tatsuuut/-g11-official-data-relay)",
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=15):
            return False
    except HTTPError as error:
        try:
            if error.code == 404 and error.geturl() == url:
                return True
            raise RuntimeError("MORNING_SITE_READBACK_HTTP_" + str(error.code)) from None
        finally:
            error.close()


def wake(marker, message, token, *, clock=lambda: datetime.now(JST),
         absent=missing_feed, get=_get, post=_post):
    now = clock()
    day = now.date().isoformat()
    subject = message.partition("\n")[0]
    if marker != (day + "\n").encode() or subject != "[g11-morning-wake] " + day:
        return "MARKER_DAY_OR_SUBJECT_MISMATCH"
    # Reuse the same morning window and retry limit as the native watchdog.
    def decision(runs):
        observed = clock()
        if observed.date().isoformat() != day:
            return "MARKER_EXPIRED"
        return morning_watchdog_decision({}, runs, observed)

    status = decision([])
    if status != "DISPATCH_MORNING":
        return status
    # Check immediately before POST as well. Never retry an ambiguous POST.
    for _ in range(2):
        if not absent(day):
            return "EXISTING_DAY_FEED"
        runs = get(RUNTIME + "/runs?branch=main&per_page=100", token)["workflow_runs"]
        if not isinstance(runs, list):
            raise ValueError("MORNING_WAKE_RUN_LIST")
        status = decision(runs)
        if status != "DISPATCH_MORNING":
            return status
    post(RUNTIME + "/dispatches", token,
         {"ref": "main", "inputs": {"phase": "morning", "operational_date": day}})
    return "DISPATCH_ACCEPTED"


if __name__ == "__main__":
    result = wake(MARKER.read_bytes(), os.environ["COMMIT_MESSAGE"], os.environ["GH_TOKEN"])
    print("G11_INDEPENDENT_MORNING_WAKE=" + result)
