"""Admission and readback only. Neither inference nor data acquisition lives here."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from daily_runtime_delivery_v1 import ORIGIN
from morning_start_v1 import MORNING_START, RESCUE_START
from predeadline_dispatch_v1 import Client, NoRedirect, REPOSITORY, JST, ACTIVE

NORMAL = 'g11-free-runner.yml'
RESCUE = 'g11-morning-rescue.yml'
MARKERS = {'normal': 'ops/morning-start.txt', 'rescue': 'ops/morning-wake.txt'}


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def now_jst():
    return datetime.now(JST)


def window(now, day, lane, *, begin=True):
    require(lane in MARKERS and now.utcoffset() == timedelta(hours=9), 'MORNING_CLOCK')
    opening = RESCUE_START if lane == 'rescue' else MORNING_START
    return (now.date().isoformat() == day and now.time() >= opening and
            now.hour * 60 + now.minute < (455 if lane == 'rescue' and begin else 480))


def read_site(origin, name, day):
    require(origin == ORIGIN and re.fullmatch(r'\d{4}-\d\d-\d\d', day), 'MORNING_DESTINATION')
    url = origin + '/api/g11-' + name + '?date=' + day
    req = Request(url, headers={'Accept': 'application/json', 'Accept-Encoding': 'identity',
        'Cache-Control': 'no-cache', 'User-Agent': 'G11-Relay/1.0 (+https://github.com/' + REPOSITORY + ')'})
    try:
        with build_opener(NoRedirect()).open(req, timeout=15) as res:
            require(res.status == 200 and res.geturl() == url, 'MORNING_SITE_STATUS')
            raw = res.read(3_000_001)
            require(len(raw) < 3_000_001, 'MORNING_FEED_SIZE')
            if name == 'feed':
                require(res.headers.get('x-g11-feed-sha256') == sha256(raw).hexdigest(),
                        'MORNING_GET_DIGEST')
            value = json.loads(raw)
            require(isinstance(value, dict), 'MORNING_SITE_FORMAT')
            return value
    except HTTPError as e:
        with e:
            if (name == 'feed' and e.code == 404 and e.geturl() == url and
                    json.loads(e.read(4097)) == {'status': 'WAITING_FOR_FIRST_VERIFIED_FEED'}):
                return None
            raise RuntimeError('MORNING_SITE_HTTP_' + str(e.code)) from None


def excluded(origin, day):
    value = read_site(origin, 'day-validity', day)
    require(value.get('schema') == 'G11_DAY_VALIDITY_V1' and value.get('date') == day
            and value.get('display_only') is True and value.get('canonical_records_mutated') is False,
            'MORNING_DAY_UNVERIFIED')
    # UNVERIFIED is normal before the first publication. An incident record is not.
    if (value.get('status') == 'NO_CANONICAL_MORNING' or value.get('normal_operation_eligible') is False
            or day in os.environ.get('G11_EXCLUDED_DATES', '').replace(',', ' ').split()):
        return True
    require(value.get('status') == 'UNVERIFIED' and value.get('normal_operation_eligible') is None
            and value.get('evidence') == [], 'MORNING_DAY_CONFLICT')
    return False


def verified(feed, day, run=None):
    rows, counts = feed.get('races'), feed.get('counts') or {}
    a, src = feed.get('daily_runtime') or {}, feed.get('source') or {}
    p3 = (feed.get('canonical_authorities') or {}).get('growth_p3') or {}
    require(feed.get('operational_date_jst') == day and feed.get('status') == 'PASS'
            and feed.get('stage') in ('MORNING', 'PREDEADLINE', 'NIGHT')
            and not feed.get('SNAPSHOT_CLASS') and a.get('immutable') is True
            and a.get('operational_date_jst') == day and a.get('phase') == feed['stage']
            and a.get('schema') == 'G11_DAILY_RUNTIME_AUTHORITY_V1'
            and re.fullmatch('[a-f0-9]{64}', str(a.get('authority_sha256')))
            and re.fullmatch('[a-f0-9]{40}', str(src.get('github_sha')))
            and a.get('runtime_source_sha') == src['github_sha']
            and type(src.get('run_id')) is int and src['run_id'] > 0
            and p3.get('status') == 'LOCKED' and p3.get('app_readback_status') == 'PASS'
            and (run is None or (feed['stage'] == 'MORNING' and src['run_id'] == int(run))),
            'MORNING_FEED_IDENTITY_UNVERIFIED')
    require(isinstance(rows, list) and len(rows) > 0 and counts.get('races') == len(rows)
            and len({r['key'] for r in rows}) == len(rows)
            and all(r['key'].startswith(day.replace('-', '') + '-') for r in rows)
            and sum(r.get('formal_status') == 'FORMAL' for r in rows) == counts.get('formal')
            and any(r.get('formal_status') == 'FORMAL'
                    and re.fullmatch('[a-f0-9]{64}', str(r.get('p3_snapshot_sha256')))
                    and any(isinstance(r.get(k), list) and r[k] for k in ('p3_production_bets','practical_bets'))
                    for r in rows), 'MORNING_PREDICTIONS_UNVERIFIED')
    return src['run_id']


def status(origin, day):
    feed = read_site(origin, 'feed', day)
    if feed is not None:
        run = verified(feed, day)
        print('G11_EXISTING_MORNING', day, run, len(feed['races']), flush=True)
        return 'MORNING_ALREADY_PUBLISHED'
    if excluded(origin, day):
        return 'EXCLUDED_DAY'
    return 'ABSENT'


def runs(client, day, target):
    since = datetime.combine(datetime.fromisoformat(day).date(), MORNING_START, JST).astimezone(timezone.utc)
    stamp = since.strftime('%Y-%m-%dT%H:%M:%SZ')
    result = []
    for workflow in (NORMAL, RESCUE):
        base = '/actions/workflows/' + workflow
        # Never treat an incomplete listing or unknown workflow state as idle.
        meta = client.request('GET', base)
        require(meta.get('path') == '.github/workflows/' + workflow, 'MORNING_WORKFLOW_ID')
        if meta.get('state') != 'active' and (workflow == target or
                (workflow == NORMAL and meta.get('state') == 'disabled_manually')):
            return None
        data = client.request('GET', base + '/runs?branch=main&per_page=100')
        rows = data.get('workflow_runs')
        require(isinstance(rows, list) and type(data.get('total_count')) is int and
                len(rows) == min(100, data['total_count']) and
                (len(rows) < 100 or rows[-1]['created_at'] < stamp), 'MORNING_RUNS_INCOMPLETE')
        for r in rows:
            require(r.get('head_branch') == 'main' and r.get('workflow_id') == meta['id']
                    and r.get('status') in (*ACTIVE, 'completed'), 'MORNING_RUN_UNVERIFIED')
            if r['status'] in ACTIVE:
                return None
            if r.get('event') == 'workflow_dispatch' and r['created_at'] >= stamp:
                title = 'LIVE-morning-' + ('rescue-' if workflow == RESCUE else '') + day
                if r.get('display_title') == title:
                    result.append((workflow, r))
    return result


def request_morning(now, token, origin, lane, *, clock=now_jst):
    day = now.date().isoformat()
    if not window(now, day, lane) or (now.hour, now.minute) >= (7, 35):
        return 'OUTSIDE_MORNING_WINDOW'
    require(os.environ.get('GITHUB_REPOSITORY') == REPOSITORY and
            os.environ.get('GITHUB_REF') == 'refs/heads/main' and
            os.environ.get('G11_MORNING_ENABLED') == 'true', 'MORNING_DISABLED_OR_WRONG_REF')
    client = Client(token)
    target = NORMAL if lane == 'normal' else RESCUE
    for _ in range(2):
        state = status(origin, day)
        if state != 'ABSENT':
            return state
        history = runs(client, day, target)
        if history is None:
            return 'ACTIVE_RUNTIME_OR_PAUSED'
        if any(k == target and r['conclusion'] == 'success' for k,r in history):
            raise RuntimeError('MORNING_SUCCESS_WITHOUT_READBACK')
        if sum(workflow == target for workflow, _ in history) >= (1 if lane == 'normal' else 3):
            return 'MORNING_RETRY_LIMIT'
        current = clock()
        if not window(current, day, lane) or (current.hour, current.minute) >= (7, 35):
            return 'OUTSIDE_MORNING_WINDOW'
        for workflow, row in history:
            if workflow == target and (current -
                    datetime.fromisoformat(row['updated_at'].replace('Z','+00:00')) < timedelta(minutes=5)):
                return 'MORNING_REQUEST_HELD'
    # Inspect, wake and allocation retries share a single concurrency group.
    # One POST only. A lost response is indeterminate, never replay inline.
    client.request('POST', '/actions/workflows/' + target + '/dispatches', {
        'ref':'main', 'inputs':{'phase':'morning', 'operational_date':day}})
    print('G11_MORNING_REQUEST_ACCEPTED', lane, day, flush=True)
    return 'DISPATCH_MORNING'


def marker(lane, message, now):
    day = now.date().isoformat()
    name = Path(MARKERS[lane])
    tag = 'start' if lane == 'normal' else 'wake'
    require(os.environ.get('GITHUB_RUN_ATTEMPT') == '1' and window(now, day, lane)
            and message.strip() == '[g11-morning-' + tag + '] ' + day
            and not name.is_symlink() and name.read_bytes() == (day + '\n').encode(),
            'MORNING_MARKER_NOT_CURRENT')


def worker(day, lane, *, begin=True):
    require(os.environ.get('GITHUB_REPOSITORY') == REPOSITORY and
            os.environ.get('GITHUB_REF') == 'refs/heads/main', 'MORNING_WRONG_REF')
    origin = os.environ['G11_APP_ORIGIN'].rstrip('/')
    require(window(now_jst(), day, lane, begin=begin), 'MORNING_WORKER_WINDOW')
    result = status(origin, day)
    require(window(now_jst(), day, lane, begin=begin), 'MORNING_WORKER_WINDOW')
    require(result != 'EXCLUDED_DAY', 'MORNING_EXCLUDED')
    return result


def resume_or_admit(argv):
    """Called inside the serialized worker. A sealed day can only be reprojected."""
    import tempfile
    from daily_runtime_bootstrap_v1 import retained_module
    def arg(key):
        return argv[argv.index('--' + key) + 1]
    day = arg('operational-date')
    state, output = Path(arg('state-root')), Path(arg('feed-output'))
    lane = 'rescue' if os.environ.get('G11_RESCUE_WORKER') == 'true' else 'normal'
    require(not output.exists(), 'MORNING_UNEXPECTED_EXISTING_OUTPUT')
    result = worker(day, lane)
    meta_file = state / 'relay-state.json'
    meta = json.loads(meta_file.read_bytes()) if meta_file.exists() else {}
    require(meta.get('OPERATIONAL_DATE_JST', day) == day, 'MORNING_STATE_WRONG_DAY')
    implementation = retained_module(state, day)
    authority = implementation.load(state, day)
    require(authority['runtime_source_sha'] == os.environ.get('G11_PRIVATE_SOURCE_SHA'),
            'MORNING_SOURCE_MISMATCH')
    sealed = bool(implementation.bindings(state, day, 'MORNING'))
    complete = meta.get('MORNING_COMPLETE') is True
    store = state / 'store' / 'snapshots'
    if not sealed and not complete:
        require(result == 'ABSENT' and not (state / 'rescue/boundary.json').exists()
                and not implementation.bindings(state, day, 'PREDEADLINE')
                and not any(implementation.lock_inventory(state/'store', day, k)
                            for k in ('MORNING', 'PREDEADLINE'))
                and not any((store/'night').glob('*.json')),
                'MORNING_PARTIAL_OR_CONFLICTING_LOCK')
        require(window(now_jst(), day, lane), 'MORNING_WINDOW_BEFORE_GENERATION')
        print('G11_MORNING_ADMITTED=' + lane, file=sys.stderr)
        return False
    require(sealed and complete, 'MORNING_PARTIAL_OR_CONFLICTING_LOCK')
    for phase in ('MORNING', 'PREDEADLINE'):
        implementation.verify_locks(state, day, phase, exact=True)
    if result == 'MORNING_ALREADY_PUBLISHED':
        prior = read_site(ORIGIN, 'feed', day)
        verified(prior, day)
        require(prior['daily_runtime']['authority_sha256'] == authority['authority_sha256'],
                'MORNING_PUBLISHED_AUTHORITY_CONFLICT')
        code = 'MORNING_ALREADY_PUBLISHED'
    else:
        from saved_morning_transport_v1 import project
        with tempfile.TemporaryDirectory() as work:
            project(state, day, Path(work)/'source', output, int(arg('public-run-id')))
        code = 'MORNING_SAVED_TRANSPORT_ONLY'
    print(json.dumps({'STATUS':code,'OPERATIONAL_DATE_JST':day,'PHASE':'MORNING',
                      'STATE_CHANGED':False,'FEED_EMITTED':output.is_file(),
                      'PREDICTION_RECALCULATION':0}))
    return True


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode in MARKERS:
        now = now_jst()
        marker(mode, os.environ['COMMIT_MESSAGE'], now)
        print('G11_EXTERNAL_CLOCK=' + request_morning(now, os.environ['GH_TOKEN'],
              os.environ['G11_APP_ORIGIN'].rstrip('/'), mode))
    elif mode == 'admit':
        day = os.environ['OPERATIONAL_DATE']
        require(os.environ['GITHUB_RUN_ATTEMPT'] == '1', 'RESCUE_FRESH_RUN_REQUIRED')
        result = worker(day, 'rescue')
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            print('run=' + str(result == 'ABSENT').lower(), file=out)
        print('G11_RESCUE_ADMISSION=' + result)
    elif mode == 'deliver':
        require(worker(sys.argv[2], 'rescue', begin=False) == 'ABSENT', 'MORNING_ALREADY_PUBLISHED')
    elif mode == 'readback':
        day, run = sys.argv[2:]
        feed = read_site(os.environ['G11_APP_ORIGIN'].rstrip('/'), 'feed', day)
        verified(feed, day, run)
        print('G11_RESCUE_VERIFIED', day, run, len(feed['races']), feed['generated_at_jst'])
    else:
        raise SystemExit('MORNING_MODE')
