"""The public scheduler's earliest same-day MORNING, in Japan time."""
from datetime import date, datetime, time, timedelta, timezone
import os
import re
import sys

JST = timezone(timedelta(hours=9))
EFFECTIVE_DATE = date(2026, 12, 4)
MORNING_START = time(2, 15)
RESCUE_START = time(2, 17)


def before_morning_start(now):
    local = now.astimezone(JST)
    return local.date() >= EFFECTIVE_DATE and local.time() < MORNING_START


def bounded_phase(phase, day, now):
    """Resolve morning AUTO before the workflow selects the saved checkpoint."""
    local = now.astimezone(JST)
    if day < EFFECTIVE_DATE or day != local.date():
        return phase
    if phase == "morning" and before_morning_start(local):
        raise ValueError("BEFORE_MORNING_START")
    if phase == "auto" and time(2) <= local.time() <= time(7, 9):
        if before_morning_start(local):
            raise ValueError("BEFORE_MORNING_START")
        return "morning"
    return phase


def write_route(day_text, phase, clock):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day_text):
        raise ValueError("G11_RELAY_OPERATIONAL_DATE_FORMAT")
    day = date.fromisoformat(day_text)
    if phase not in {"auto", "morning", "predeadline", "night", "dry-run", "same-day-rescue"}:
        raise ValueError("G11_RELAY_PHASE")
    now = datetime.fromisoformat(clock).replace(tzinfo=JST)
    phase = bounded_phase(phase, day, now)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"operational_date={day}\nphase={phase}", file=output)


if __name__ == "__main__":
    write_route(*sys.argv[1:])
