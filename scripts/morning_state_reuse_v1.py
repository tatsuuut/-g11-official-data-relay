"""Read-only decision after the normal MORNING guard. Uncertainty keeps both saves."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

from encrypt_runtime_state_v1 import (DELTA_SCHEMA, INDEX_LIMIT, canonical,
                                      snapshot_state, validate_inventory)
from morning_start_v1 import JST, MORNING_START

BET = 'store/g11/wild-pack-oos/morning/bet-status.json'


def validate_status(status):
    """Original WILD bootstrap gates, required on every lane that checks BET."""
    if status["BET_ELIGIBLE_RACES"] < 4020:
        raise SystemExit("WILD_BET_BOOTSTRAP_COUNT_REGRESSION")
    if status["TARGET_RACES"] != 10000:
        raise SystemExit("WILD_BET_BOOTSTRAP_TARGET")
    if status["REMAINING_RACES"] != max(
        0, status["TARGET_RACES"] - status["BET_ELIGIBLE_RACES"]
    ):
        raise SystemExit("WILD_BET_BOOTSTRAP_REMAINING")
    if (
        status["FULLY_OOS_UPSTREAM"] is not True
        or status["PREDICTION_TIME_ODDS"] is not True
        or status["FIRST_CURRENT_READY"] is not False
        or status["PRODUCTION_MONETARY_ACTION"] != "PROHIBITED"
        or status["APP_PRODUCTION_SOURCE_CHANGED"] is not False
        or status["P3_MUTATED"] is not False
    ):
        raise SystemExit("WILD_BET_BOOTSTRAP_SAFETY")


def remember_prior(path, output):
    try:
        if (os.environ.get('GITHUB_EVENT_NAME') == 'schedule' and not path.is_symlink()
                and path.is_file() and 0 < path.stat().st_size <= 1024 * 1024):
            with output.open('xb') as target:
                target.write(path.read_bytes())
    except OSError:
        # Failure to retain the timestamp proof requires a full save if it changes.
        pass


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate field')
    return obj


def read(path, limit=1024 * 1024, expected=None):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError('file')
    data = path.read_bytes()
    if expected and (expected['size'] != len(data) or expected['sha256'] != sha256(data).hexdigest()):
        raise ValueError('inventory mismatch')
    return json.loads(data, object_pairs_hook=unique)


def signed(obj, field):
    body = dict(obj)
    if body.pop(field) != sha256(canonical(body)).hexdigest():
        raise ValueError('checksum')
    return body


def only_check_time_changed(state, output, before, after):
    if before['mode'] != after['mode']:
        return False
    old = signed(read(output/'prior-bet.json', expected=before), 'CONTENT_SHA256')
    new = signed(read(state/BET, expected=after), 'CONTENT_SHA256')
    times = [datetime.fromisoformat(v.pop('UPDATED_AT_UTC')) for v in (old, new)]
    return (all(t.tzinfo == timezone.utc for t in times) and times[0] < times[1]
            and old.get('PREDICTION_STAGE') == 'MORNING'
            and canonical(old) == canonical(new))


def verified(root, day, key, now):
    if (now.date().isoformat() != day or now.tzinfo != JST or now.time() < MORNING_START
            or now.hour >= 8 or not re.fullmatch('g11-state-v4-published-' + re.escape(day)
                                               + r'-[1-9][0-9]*', key)):
        return False
    state, output = root/'.relay-state', root/'.relay-output'
    if any(os.path.lexists(p) for p in (state/'rescue/boundary.json', output/'feed.json')):
        return False
    expected = dict(STATUS='MORNING_ALREADY_PUBLISHED', OPERATIONAL_DATE_JST=day,
                    PHASE='MORNING', STATE_CHANGED=False, FEED_EMITTED=False,
                    PREDICTION_RECALCULATION=0)
    if canonical(read(output/'result.json')) != canonical(expected):
        return False
    meta = read(state/'relay-state.json')
    if meta.get('OPERATIONAL_DATE_JST') != day or meta.get('MORNING_COMPLETE') is not True:
        return False
    daily = state/'daily-runtime'/day
    authority = read(daily/'authority.json')
    signed(authority, 'authority_sha256')
    if (authority['schema'] != 'G11_DAILY_RUNTIME_AUTHORITY_V1'
            or authority['operational_date_jst'] != day or authority['immutable'] is not True
            or not re.fullmatch('[0-9a-f]{40}', authority['runtime_source_sha'])):
        return False
    # The runtime guard separately verifies the exact LOCK inventory for both phases.
    binding_path, = (daily/'bindings/MORNING').iterdir()
    binding = signed(read(binding_path, INDEX_LIMIT), 'binding_sha256')
    if (binding['schema'] != 'G11_DAILY_PHASE_AUTHORITY_BINDING_V1'
            or binding['phase'] != 'MORNING' or binding['executed'] is not True
            or binding['operational_date_jst'] != day or not binding['lock_files']
            or binding_path.name != sha256(canonical(binding)).hexdigest() + '.json'
            or any(binding[k] != authority[k] for k in ('authority_sha256', 'runtime_source_sha'))):
        return False
    receipt_path, = (daily/'delivery/MORNING').iterdir()
    receipt = signed(read(receipt_path), 'receipt_sha256')
    if (receipt['schema'] != 'G11_DAILY_SITE_DELIVERY_RECEIPT_V1' or receipt['phase'] != 'MORNING'
            or receipt['operational_date_jst'] != day or receipt['http_success'] is not True
            or receipt['site_get_readback'] != 'PASS'
            or any(receipt[k] != authority[k] for k in ('authority_sha256', 'runtime_source_sha'))
            or any(not re.fullmatch('[0-9a-f]{64}', receipt[k])
                   for k in ('site_payload_sha256', 'site_get_sha256'))
            or receipt_path.name != receipt['site_payload_sha256'] + '.json'):
        return False
    index = read(output/'base-inventory.json', INDEX_LIMIT)
    if set(index) != {'schema', 'inventory'} or index['schema'] != DELTA_SCHEMA:
        return False
    before = validate_inventory(index['inventory'])
    after = validate_inventory(snapshot_state(state))
    # Keep checking and writing BET normally. Only its verified timestamp may differ.
    old, new = before['files'].pop(BET), after['files'].pop(BET)
    return before == after and (old == new or only_check_time_changed(state, output, old, new))


def decide(root, day, env, now):
    try:
        return (env.get('GITHUB_EVENT_NAME') == 'schedule' and env.get('GITHUB_RUN_ATTEMPT') == '1'
                and env.get('GITHUB_REF') == 'refs/heads/main'
                and verified(root, day, env['BASE_KEY'], now))
    except Exception:
        # The existing encrypted checkpoint path is the safe default.
        return False


if __name__ == '__main__':
    if decide(Path.cwd(), sys.argv[1], os.environ, datetime.now(JST)):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
            print('same=true', file=out)
        print('G11_MORNING_STATE_REUSE=VERIFIED_UNCHANGED')
    else:
        print('G11_MORNING_STATE_REUSE=KEEP_CHECKPOINTS')
