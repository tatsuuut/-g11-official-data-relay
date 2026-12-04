"""User-authorized independent transport after a proved national HTTP403 STOP.

The actual national ledger, provider holds, native windows/parsers and saved
morning/models/LOCKs remain authoritative and unchanged.
"""
from __future__ import annotations
import ast
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import wraps
from hashlib import sha256
import importlib
import inspect
import json
import re
import subprocess
import textwrap
import types
from urllib.parse import urlsplit
from predeadline_input_health_v1 import recorded_incident

SCHEMA = 'G11_USER_AUTHORIZED_INDEPENDENT_FALLBACK_V1'
EXHIBITION_FIRST_FROM = '2026-12-04'
MARKET_PRIORITY_SHA = '9dd49e783fa29f8a3049a5ffff67e281705d8d873eaee8b59b2d7a81314364cc'
NATIONAL = 'www.boatrace.jp'
BOATCAST = 'race.boatcast.jp'
HOSTS = frozenset({'boatraceopenapi.github.io', BOATCAST, 'www.omurakyotei.jp'})
# Reviewed candidate 614905a4001d6f4392ece21f49a30b3b4991581c function bytes.
FUNCTIONS = {
 'live_source_failover_v1': ('capture', '56de8c9acaae9402084b34420ec2a228c000e04663adac3a12ce78a932f291b4', 1),
 'published_preview_v1': ('capture_missing', '614f1c2151a286555a54b3bbaab8b176b61e216ee39838718ec347b1671aa886', 1),
 'venue_market_v1': ('capture_due', '7b0118c440f5fd25a3835d43a9e2c73f37e41dc150c670f6895d6113bbcd1234', 2),
 'boatcast_preview_v1': ('due_observation', '4d2c8b18fc7fe2f105caf0f8cea2645c922b7057a20b92c72c23907f789e5941', 4),
}


def require(ok, reason):
    if not ok:
        raise ValueError('INDEPENDENT_FALLBACK:' + reason)


def stop_scope(store, day, now):
    """Read-only recognition; an old incident does not open an old target race."""
    require(now.utcoffset() == timedelta(hours=9) and now.date().isoformat() == day
            and now.date() >= date(2026, 11, 27), 'DAY')
    state = store.ledger.state()
    require(state.get('REQUEST_POLICY') == 'G11_LIVE_REFUSAL_RECOVERY_V1'
            and state.get('STOPPED') is True and state.get('ACTIVE_REQUEST') is None, 'NATIVE_STOP')
    at, request, outcome = recorded_incident(store.ledger, day, now, state['STOPPED_AT_JST'])
    source = request['SOURCE_ID']
    key = source.removeprefix('beforeinfo-')
    require(source.startswith('beforeinfo-') and key[:8] == day.replace('-', '')
            and request['HOST'] == NATIONAL and outcome.get('OUTCOME') == 'HTTP_403'
            and outcome.get('HTTP_STATUS') == 403, 'NATIONAL_BEFOREINFO_403')
    morning = store.load_verified_snapshot('morning', 'official-day-input')['SNAPSHOT']['PAYLOAD']
    require(morning['OPERATIONAL_DATE_JST'] == day, 'MORNING_DAY')
    tasks = [t for t in morning['PREDEADLINE_PLAN'] if t['SOURCE_ID'] == source]
    require(len(tasks) == 1, 'STOP_PLAN_SOURCE')
    task = tasks[0]
    parsed = urlsplit(task['URL'])
    require(task['KIND'] == 'BEFOREINFO' and task['RACE_KEY'] == key
            and parsed.scheme == 'https' and parsed.netloc == NATIONAL
            and parsed.path == '/owpc/pc/race/beforeinfo'
            and request['URL_SHA256'] == sha256(task['URL'].encode()).hexdigest()
            and at < datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST']), 'STOP_PLAN_URL')
    recovery = state['REFUSAL_RECOVERY']
    require(type(recovery['ATTEMPT_COUNT']) is int and recovery['ATTEMPT_COUNT'] == 1
            and recovery['STATUS'] == 'EXHAUSTED', 'RECOVERY_NOT_EXHAUSTED')
    events = store.ledger.events()
    completed = [e for e in events if e['TYPE'] == 'OUTCOME_RECORDED'
                 and e['PAYLOAD'].get('REQUEST_ID') == recovery['REQUEST_ID']]
    started = [e for e in events if e['TYPE'] == 'REQUEST_STARTED'
               and e['PAYLOAD'].get('REQUEST_ID') == recovery['REQUEST_ID']]
    require(len(completed) == len(started) == 1
            and completed[0]['PAYLOAD'].get('OUTCOME') == 'HTTP_200'
            and completed[0]['PAYLOAD'].get('HTTP_STATUS') == 200
            and started[0]['PAYLOAD'].get('HOST') == NATIONAL
            and datetime.fromisoformat(completed[0]['AT_JST']) <= at, 'RECOVERY_NOT_SUCCESSFUL')
    return {'schema': SCHEMA, 'day': day, 'native_stopped': True,
            'stop_at_jst': state['STOPPED_AT_JST'], 'stop_source_id': source,
            'stop_request_id': request['REQUEST_ID'], 'stop_url_sha256': request['URL_SHA256'],
            'recovery_request_id': recovery['REQUEST_ID'], 'independent_hosts': sorted(HOSTS),
            'market_attempt_limit': 1}


class _Scoped(ast.NodeTransformer):
    def __init__(self):
        self.count = 0

    def visit_Subscript(self, node):
        if isinstance(node.slice, ast.Constant) and node.slice.value == 'STOPPED':
            self.count += 1
            return ast.Call(ast.Name('_independent_blocked', ast.Load()), [], [])
        return self.generic_visit(node)

    def visit_ImportFrom(self, node):
        if node.level == 1 and any(a.name == 'boatcast_preview_v1' for a in node.names):
            require(len(node.names) == 1 and node.names[0].asname == 'boatcast', 'BOATCAST_IMPORT')
            return ast.Assign([ast.Name('boatcast', ast.Store())], ast.Name('_independent_boatcast', ast.Load()))
        return node


def _clone(module, additions, *, original=None, exhibition_first=False):
    from exhibition_input_compatibility_v1 import _keep_wrappers
    short = module.__name__.rsplit('.', 1)[-1]
    name, digest, expected = FUNCTIONS[short]
    if original is None:
        original = getattr(module, name)
    source = textwrap.dedent(inspect.getsource(inspect.unwrap(original)))
    tree = ast.parse(source)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef))
    require(sha256((ast.get_source_segment(source, node) + '\n').encode()).hexdigest() == digest,
            'REVIEWED_SOURCE:' + short)
    transform = _Scoped()
    transform.visit(tree)
    require(transform.count == expected, 'STOP_SITE_COUNT:' + short)
    if short == 'live_source_failover_v1':
        matches = [n for n in ast.walk(tree) if isinstance(n, ast.If)
                   and isinstance(n.test, ast.Name) and n.test.id == 'paused']
        require(len(matches) == 1, 'NATIONAL_PAUSE_SITE')
        matches[0].body = ast.parse("reasons.add('NATIONAL_HOST_STOPPED')").body
        matches[0].test = ast.Constant(True)
        if not exhibition_first:
            first = next(i for i,n in enumerate(node.body) if isinstance(n,ast.If)
                         and any(isinstance(a,ast.Attribute) and a.attr == 'capture_missing' for a in ast.walk(n)))
            second = next(i for i,n in enumerate(node.body) if isinstance(n,ast.If)
                          and any(isinstance(a,ast.Attribute) and a.attr == 'capture_due' for a in ast.walk(n)))
            node.body[first], node.body[second] = node.body[second], node.body[first]
    ast.fix_missing_locations(tree)
    namespace = {**inspect.unwrap(original).__globals__, **additions}
    exec(compile(tree, inspect.unwrap(original).__code__.co_filename, 'exec'), namespace)
    return _keep_wrappers(original, namespace[name])


def _module(module, **changes):
    return types.SimpleNamespace(**{**module.__dict__, **changes})


@contextmanager
def exhibition_priority(day, packet):
    """Change the reviewed scheduling hint only during shared fallback capture."""
    if day < EXHIBITION_FIRST_FROM:
        yield False
        return
    original = getattr(packet, '_market_slot_available', None)
    try:
        signature = sha256(textwrap.dedent(inspect.getsource(original)).encode()).hexdigest()
    except (OSError, TypeError):
        signature = None
    if signature != MARKET_PRIORITY_SHA:
        print('G11_EXHIBITION_PRIORITY=UNRECOGNIZED_MARKET_SLOT_POLICY', flush=True)
        yield False
        return
    # Native capture still enforces the deadline, host/race leases, packet
    # checks, recorded publisher holds and immutable response readback.
    packet._market_slot_available = lambda store, key, clock: True
    try:
        yield True
    finally:
        packet._market_slot_available = original


def _wait_for_packet(runner, result, modules, proof):
    """Re-evaluate once after a successful same-race market's existing hold."""
    report = result['LIVE_SOURCE_FAILOVER']
    eligible = set(report['ELIGIBLE_BEFOREINFO'])
    store, clock = runner.store, runner.client.clock
    for key,item in result.get('STADIUM_MARKETS', {}).items():
        if key not in eligible or item.get('source') != BOATCAST or 'status' in item:
            continue
        target = store.root / 'snapshots/predeadline' / ('published-exhibition-' + key + '.json')
        if target.exists() or result.get('INDEPENDENT_PREVIEWS', {}).get(key, {}).get('sha256'):
            continue
        morning = store.load_verified_snapshot('morning','official-day-input')['SNAPSHOT']['PAYLOAD']
        task = next(t for t in morning['PREDEADLINE_PLAN'] if t['KIND']=='BEFOREINFO' and t['RACE_KEY']==key)
        cutoff = datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST'])
        checked = modules['venue_market_v1'].recheck(store,key,cutoff,modules['published_preview_v1'].race_roster(morning,key))
        hostpath = store.root / 'g11/published-preview-state' / BOATCAST / 'host.json'
        host = json.loads(hostpath.read_bytes())
        until = datetime.fromisoformat(host['next'])
        if not (host.get('status') == 200 and host.get('race') == key
                and host.get('source') in {r['SOURCE_ID'] for r in checked['SNAPSHOT']['SOURCE_RECEIPTS']}
                and until.utcoffset() == timedelta(hours=9)
                and timedelta(0) < until-clock() <= timedelta(seconds=90)
                and cutoff-until >= timedelta(seconds=180)):
            report['PACKET_WAIT'] = 'NO_SAFE_EXISTING_HOLD_WINDOW'
            continue
        waited = 0.0
        while clock() < until:
            require(stop_scope(store,proof['day'],clock()) == proof, 'STOP_SCOPE_CHANGED')
            require(json.loads(hostpath.read_bytes()) == host, 'PROVIDER_HOLD_CHANGED')
            seconds = min(60.0,(until-clock()).total_seconds())
            before = clock()
            runner.sleeper(seconds)
            require(clock() > before, 'WAIT_CLOCK_DID_NOT_ADVANCE')
            waited += seconds
            require(waited <= 90, 'WAIT_BUDGET')
        require(stop_scope(store,proof['day'],clock()) == proof, 'STOP_SCOPE_CHANGED')
        retry = modules['scoped_preview'].capture_missing(runner,race_keys={key},allow_missing=True)
        result.setdefault('INDEPENDENT_PREVIEWS',{}).update(retry)
        report['PACKET_WAIT'] = {'race_key':key,'seconds':waited,'status':'ONE_REEVALUATION_AFTER_EXISTING_HOLD'}
        break


def idle_fallback_boundary(runner, day, acquisition, now):
    """Return the first native alternate slot, only while no live race needs delivery."""
    store = runner.store
    ledger = store.ledger.state()
    if (now.utcoffset() != timedelta(hours=9) or now.date().isoformat() != day
            or ledger.get('STOPPED') is not False or ledger.get('ACTIVE_REQUEST') is not None
            or acquisition.get('ACQUIRED') != []):
        return None
    release = ledger['PAUSE_UNTIL'].get(NATIONAL)
    if not release or release <= now or ledger.get('REQUEST_POLICY') != 'G11_LIVE_REFUSAL_RECOVERY_V1':
        return None
    # Use only a same-day, recorded BEFOREINFO rejection; do not transfer this
    # scheduling choice to an unproven, global or unrelated source hold.
    at, request, outcome = recorded_incident(store.ledger, day, now, ledger['PAUSE_STARTED_AT_JST'][NATIONAL])
    if (request['HOST'] != NATIONAL or outcome.get('HTTP_STATUS') != 403
            or outcome.get('OUTCOME') != 'HTTP_403'
            or not request['SOURCE_ID'].startswith('beforeinfo-' + day.replace('-', '') + '-')):
        return None
    verified = store.load_verified_snapshot('morning', 'official-day-input')
    morning = verified['SNAPSHOT']['PAYLOAD']
    require(morning['OPERATIONAL_DATE_JST'] == day, 'IDLE_MORNING_DAY')
    _, eligible, _ = runner._formal_prediction_scope(verified, failure_prefix='LIVE_FAILOVER_SCOPE')
    authority = (store.root.parent/'daily-runtime'/day/'authority.json').read_bytes()
    owner = json.loads(authority)
    require(owner['immutable'] is True and owner['operational_date_jst'] == day
            and re.fullmatch('[0-9a-f]{64}', owner['authority_sha256'])
            and re.fullmatch('[0-9a-f]{64}', verified['SNAPSHOT_SHA256']), 'IDLE_AUTHORITY')
    future, earlier = [], {}
    for task in morning['PREDEADLINE_PLAN']:
        key, kind = task['RACE_KEY'], task['KIND']
        if key not in eligible or kind not in ('BEFOREINFO','ODDS3T'):
            continue
        due = datetime.fromisoformat(task['DUE_AT_JST'])
        cutoff = datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST'])
        require(due.utcoffset() == cutoff.utcoffset() == timedelta(hours=9)
                and due.date() == cutoff.date() == now.date() and cutoff-due == timedelta(minutes=7)
                and task['SOURCE_ID'] == kind.lower()+'-'+key, 'IDLE_PLAN_BINDING')
        if cutoff <= now:
            continue
        if due <= now:
            if key in earlier and earlier[key] != cutoff:
                return None
            earlier[key] = cutoff
            continue
        if cutoff - now <= timedelta(minutes=10):
            pre = store.root/'snapshots/predeadline'
            alternate = ('venue-market-' if kind == 'ODDS3T' else 'published-exhibition-') + key
            if any((pre/(name+'.json')).exists() for name in (task['SOURCE_ID'], alternate)):
                return None  # even a partial early input can be publishable
        if due-now <= timedelta(seconds=60) and due < release:
            future.append(due)
    if not future:
        return None
    due = min(future)
    if len(earlier) > 4 or any(cutoff <= due + timedelta(seconds=10) for cutoff in earlier.values()):
        return None
    completed = {}
    if earlier:
        from completed_overlap_readback_v1 import saved_inputs
        if not any((store.root.parent/'daily-runtime'/day/'delivery/PREDEADLINE').glob('*.json')):
            return None
        completed = {key:(cutoff, saved_inputs(store, key)) for key,cutoff in earlier.items()}
    return (due, release, at, verified['SNAPSHOT_SHA256'], sha256(authority).hexdigest(), completed)


def wait_for_idle_fallback(runner, day, acquisition, original, result):
    report = result.get('LIVE_SOURCE_FAILOVER', {})
    if (report.get('STATUS') != 'NO_FAILED_OPEN_INPUTS' or report.get('FAILED_INPUTS') != []
            or report.get('ELIGIBLE_ODDS3T') != [] or report.get('ELIGIBLE_BEFOREINFO') != []
            or report.get('MARKET_ATTEMPT_LIMIT') != 1 or report.get('SKIPPED') != []
            or result.get('STADIUM_MARKETS') or result.get('INDEPENDENT_PREVIEWS')):
        return result
    try:
        now = runner.client.clock()
        target = idle_fallback_boundary(runner, day, acquisition, now)
        if target is None:
            return result
        native = textwrap.dedent(inspect.getsource(inspect.unwrap(original)))
        require(sha256(native.encode()).hexdigest() == FUNCTIONS['live_source_failover_v1'][1],
                'IDLE_SELECTOR_SOURCE')
        due, release, *_ = target
        overlaps = target[-1]
        if overlaps:
            from completed_overlap_readback_v1 import delivered, fetch_once
            if due-runner.client.clock() <= timedelta(seconds=3):
                return result
            owner_raw = (runner.store.root.parent/'daily-runtime'/day/'authority.json').read_bytes()
            owner = json.loads(owner_raw)
            from daily_runtime_bootstrap_v1 import canonical
            unsigned = dict(owner)
            certificate_sha = unsigned.pop('authority_sha256')
            require(sha256(owner_raw).hexdigest() == target[-2]
                    and owner['schema'] == 'G11_DAILY_RUNTIME_AUTHORITY_V1'
                    and sha256(canonical(unsigned)).hexdigest() == certificate_sha, 'IDLE_AUTHORITY_CHANGED')
            headers, raw = fetch_once(day)
            delivered(runner.store, day, owner, overlaps, headers, raw, runner.client.clock())
            print('G11_IDLE_FALLBACK_ALREADY_DELIVERED=' + str(len(overlaps)), flush=True)
        delay = (due - runner.client.clock()).total_seconds()
        if delay > 60:
            return result
        if delay > 0:
            print('G11_IDLE_FALLBACK_WAIT=' + str(round(delay, 3)), flush=True)
            runner.sleeper(delay)
        wake = runner.client.clock()
        # Re-read ledger, morning, scope, authority, current plan and its open
        # races against the original decision time. Native selection below
        # then applies the real wake clock, provider holds and cutoff again.
        if (not due <= wake < min(release, due + timedelta(seconds=10))
                or idle_fallback_boundary(runner, day, acquisition, now) != target
                or runner.client.clock() >= min(release, due + timedelta(seconds=10))):
            return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return result
    # The first selector reported zero candidates and used zero slots. This
    # invokes the existing shared fallback only, never the national collector.
    return original(runner, acquisition)


def market_hold_observation(store, host, now):
    """Classify a saved host hold without acquiring a lease or fetching data."""
    state = json.loads((store.root/'g11/published-preview-state'/host/'host.json').read_bytes())
    require(state['host'] == host, 'HOLD_HOST')
    started, until = (datetime.fromisoformat(state[k]) for k in ('started', 'next'))
    require(all(t.utcoffset() == timedelta(hours=9) for t in (now, started, until))
            and started <= now < until, 'HOLD_WINDOW')
    row = {'reason': 'UNKNOWN_HOLD', 'host_hold_until_jst': until.isoformat()}
    status = state.get('status')
    if status in (403, 429):
        finished = datetime.fromisoformat(state['finished'])
        if finished.utcoffset() == timedelta(hours=9) and started <= finished <= now:
            row['reason'] = 'RECORDED_HTTP_' + str(status)
    elif status == 200 and timedelta(seconds=89) <= until - started <= timedelta(seconds=90):
        # BOATCAST packet writes 'next' and 'started' using two successive clock reads.
        sid = state.get('source')
        pattern = (r'(?:odds3t-boatcast|boatcast-preview-(?:tkz|stt|sui|str3))'
                   if host == BOATCAST else r'odds3t-omura')
        match = re.fullmatch(pattern + r'-(\d{8}-\d{2}-\d{2})-([a-f0-9]{64})', str(sid))
        if match and match[1] == state['race']:
            # response_receipt verifies the raw file's length and complete SHA.
            rc = store.response_receipt(sid)
            finished = datetime.fromisoformat(state['finished'])
            if (rc and rc.get('STATUS') == 'HTTP_200_BYTE_EXACT_READBACK'
                    and rc.get('HOST') == host and rc.get('SOURCE_ID') == sid
                    and rc.get('SHA256') == match[2]
                    and datetime.fromisoformat(rc['CAPTURED_AT_JST']) == finished
                    and started <= finished <= now):
                row['reason'] = 'VERIFIED_200_SPACING'
    return row


def initial_packet_hold(store):
    path = store.root / 'g11/published-preview-state' / BOATCAST / 'host.json'
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def wait_for_pacing(runner, day, key, kind, initial_hold=None, stopped=None):
    """Wait once for an existing 90s host interval within the native race window."""
    store, clock = runner.store, runner.client.clock
    now = clock()
    ledger = store.ledger.state()
    national_release = ledger.get('PAUSE_UNTIL', {}).get(NATIONAL)

    def allowed(state, at):
        if stopped is not None:
            return not stopped()
        return (state.get('STOPPED') is False and state.get('ACTIVE_REQUEST') is None
                and national_release is not None and at < national_release
                and state.get('PAUSE_UNTIL', {}).get(NATIONAL) == national_release)

    if (not allowed(ledger, now)
            or now.utcoffset() != timedelta(hours=9) or now.date().isoformat() != day):
        return
    morning = store.load_verified_snapshot('morning','official-day-input')
    plan = morning['SNAPSHOT']['PAYLOAD']
    if plan['OPERATIONAL_DATE_JST'] != day:
        return
    tasks = [t for t in plan['PREDEADLINE_PLAN'] if t['RACE_KEY'] == key and t['KIND'] == kind]
    if len(tasks) != 1 or tasks[0]['SOURCE_ID'] != kind.lower() + '-' + key:
        return
    cutoff = datetime.fromisoformat(tasks[0]['MUST_FINISH_BEFORE_JST'])
    statepath = store.root/'g11/published-preview-state'/BOATCAST/'host.json'
    raw = statepath.read_bytes()
    if kind == 'BEFOREINFO' and raw != initial_hold:
        return
    state = json.loads(raw)
    release = datetime.fromisoformat(state['next'])
    started = datetime.fromisoformat(state['started'])
    # Use the native prediction-input cutoff, including on wake after scheduler delay.
    last_start = cutoff - timedelta(seconds=10)
    # A bare lease with an unknown transport outcome is still authoritative
    # until 'next'. Only its ordinary 90-second pacing interval is eligible.
    if (state.get('host') != BOATCAST or state.get('status') not in (None, 200)
            or started > now or not timedelta(seconds=89) <= release-started <= timedelta(seconds=90)
            or release <= now or not allowed(ledger, release) or release >= last_start):
        return
    _, eligible, _ = runner._formal_prediction_scope(morning, failure_prefix='LIVE_FAILOVER_SCOPE')
    if key not in eligible:
        return
    if any(t['RACE_KEY'] != key and t['RACE_KEY'] in eligible
           and t['KIND'] in ('BEFOREINFO','ODDS3T')
           and now < datetime.fromisoformat(t['MUST_FINISH_BEFORE_JST']) <= cutoff
           for t in plan['PREDEADLINE_PLAN']):
        return
    if day >= EXHIBITION_FIRST_FROM:
        for task in plan['PREDEADLINE_PLAN']:
            if task['RACE_KEY'] not in eligible or task['KIND'] != 'BEFOREINFO':
                continue
            due = datetime.fromisoformat(task['DUE_AT_JST'])
            if now < due <= release:
                return
    delay = (release-clock()).total_seconds()
    if delay > 0:
        runner.sleeper(delay)
    wake = clock()
    current = store.ledger.state()
    if (not allowed(current, wake) or wake < release or wake >= last_start
            or statepath.read_bytes() != raw):
        return
    if store.load_verified_snapshot('morning', 'official-day-input') != morning:
        return
    return morning, cutoff


def retry_held_market(runner, day, acquisition, result, markets):
    """Spend the unused native market slot once the existing shared hold expires."""
    rows = result.get('STADIUM_MARKETS') or {}
    report = result.get('LIVE_SOURCE_FAILOVER') or {}
    if (acquisition.get('ACQUIRED') != [] or len(rows) != 1
            or report.get('MARKET_ATTEMPT_LIMIT') != 1
            or report.get('STATUS') != 'ALTERNATE_INPUTS_CHECKED'):
        return
    key, row = next(iter(rows.items()))
    # No approved second odds source exists for non-Omura races today. Keep
    # Omura's multiple-provider rotation and concurrent race selection intact.
    if (not isinstance(row, dict) or row.get('status') != 'ALL_ALTERNATE_PROVIDERS_PAUSED'
            or row.get('sources') != [BOATCAST] or report.get('ELIGIBLE_ODDS3T') != [key]
            or any(k != key for k in report.get('ELIGIBLE_BEFOREINFO', []))):
        return
    if day >= EXHIBITION_FIRST_FROM and report.get('ELIGIBLE_BEFOREINFO'):
        return
    previews = result.get('INDEPENDENT_PREVIEWS') or {}
    if any(not isinstance(v, dict) or v.get('status') != 'INPUT_UNAVAILABLE' for v in previews.values()):
        return
    if wait_for_pacing(runner, day, key, 'ODDS3T') is None:
        return
    # The native collector reacquires both leases and repeats withdrawal,
    # cutoff, existing-save and provider checks before its sole HTTP attempt.
    retry = markets.capture_due(runner, max_requests=1, race_keys={key}, allow_missing=True)
    if key in retry:
        rows[key] = retry[key]
    print('G11_HELD_MARKET_RECHECK=' + key, flush=True)


def recheck_exhibition(runner, day, acquisition, result, packet, preview, initial_hold, stopped=None):
    """Resume only the held BOATCAST packet, without requesting the daily board again."""
    report = result.get('LIVE_SOURCE_FAILOVER') or {}
    keys = report.get('ELIGIBLE_BEFOREINFO') or []
    if (not initial_hold or acquisition.get('ACQUIRED') != [] or len(keys) != 1
            or report.get('STATUS') != 'ALTERNATE_INPUTS_CHECKED'):
        return
    key = keys[0]
    for row in (result.get('STADIUM_MARKETS') or {}).values():
        if not isinstance(row, dict) or row.get('status') != 'ALL_ALTERNATE_PROVIDERS_PAUSED':
            return
    for row in (result.get('INDEPENDENT_PREVIEWS') or {}).values():
        if (not isinstance(row, dict) or row.get('status') != 'INPUT_UNAVAILABLE'
                or str(row.get('reason','')).startswith('BOATCAST_PREVIEW_')):
            return
    target = wait_for_pacing(runner, day, key, 'BEFOREINFO', initial_hold, stopped)
    if target is None:
        return
    verified, cutoff = target
    store = runner.store
    morning = verified['SNAPSHOT']['PAYLOAD']
    _, eligible, _ = runner._formal_prediction_scope(verified, failure_prefix='PUBLISHED_PREVIEW_SCOPE')
    availability = importlib.import_module('g11.canonical.predeadline_availability_v1')
    if key not in eligible or availability.load_verified(store, key) is not None:
        return
    directory = store.root/'snapshots/predeadline'
    if any((directory/(name+key+'.json')).exists() for name in ('beforeinfo-', 'published-exhibition-')):
        return
    verified = packet.due_observation(store, key, cutoff, preview.race_roster(morning, key), runner.client.clock)
    if verified:
        payload = verified['SNAPSHOT']['PAYLOAD']
        result.setdefault('INDEPENDENT_PREVIEWS', {})[key] = {
            'source': payload['PUBLISHER'], 'captured_at': payload['CAPTURED_AT_JST'],
            'sha256': verified['SNAPSHOT_SHA256']}
    print('G11_HELD_EXHIBITION_RECHECK=' + key, flush=True)


def report_market_holds(runner, day, result):
    markets = result.get('STADIUM_MARKETS') or {}
    labels = {BOATCAST: 'BOATCAST', 'www.omurakyotei.jp': 'OMURA_OFFICIAL'}
    observed = {}
    for key, item in markets.items():
        if (not isinstance(item, dict) or item.get('status') != 'ALL_ALTERNATE_PROVIDERS_PAUSED'
                or re.fullmatch(day.replace('-', '') + r'-(?:0[1-9]|1\d|2[0-4])-(?:0[1-9]|1[0-2])', key) is None):
            continue
        for host in labels:
            if host not in (item.get('sources') or []):
                continue
            if host not in observed:
                try:
                    observed[host] = market_hold_observation(runner.store, host, runner.client.clock())
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    observed[host] = {'reason': 'UNCONFIRMED_HOLD'}
            print('G11_ALTERNATE_MARKET_HOLD=' + json.dumps(
                {'race_key': key, 'provider': labels[host], **observed[host]}, sort_keys=True), flush=True)


@contextmanager
def context(day):
    if date.fromisoformat(day) < date(2026, 11, 27):
        yield
        return
    try:
        modules = {name:importlib.import_module('g11.canonical.'+name) for name in FUNCTIONS}
    except ImportError:
        print(SCHEMA + ' DISABLED_REVIEWED_INPUT_MODULE_UNAVAILABLE')
        yield
        return
    live = modules['live_source_failover_v1']
    try:
        original = live.capture
    except AttributeError:
        print(SCHEMA + ' DISABLED_REVIEWED_CAPTURE_UNAVAILABLE')
        yield
        return

    @wraps(original)
    def capture(runner, acquisition, exhibition_first):
        initial_hold = initial_packet_hold(runner.store) if exhibition_first else None
        def check_exhibition(result, packet, preview, stopped=None):
            if initial_hold:
                try:
                    recheck_exhibition(runner, day, acquisition, result, packet, preview, initial_hold, stopped)
                except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    print('G11_HELD_EXHIBITION_RECHECK_DEFERRED=' + type(exc).__name__, flush=True)
            return result

        try:
            proof = stop_scope(runner.store, day, runner.client.clock())
        except (OSError, ValueError, KeyError, TypeError):
            result = original(runner, acquisition)
            return check_exhibition(result, modules['boatcast_preview_v1'], modules['published_preview_v1'])
        changes = []
        def blocked():
            try:
                return stop_scope(runner.store,day,runner.client.clock()) != proof
            except (OSError,ValueError,KeyError,TypeError):
                return True
        try:
            require(set(modules['venue_market_v1'].PROVIDERS) == {BOATCAST,'www.omurakyotei.jp'}, 'PROVIDER_ALLOWLIST')
            readers = [(modules['published_preview_v1'],'_read'),(modules['boatcast_preview_v1'],'_read'),
                       (importlib.import_module('g11.canonical.boatcast_market_v1'),'read'),
                       (importlib.import_module('g11.canonical.omura_market_v1'),'read')]
            readers = [(owner,name,getattr(owner,name)) for owner,name in readers]
            for short,(name,_,_) in FUNCTIONS.items():
                require(callable(getattr(modules[short],name)), 'FUNCTION_UNAVAILABLE:' + short)
        except (ImportError,AttributeError,OSError,ValueError,TypeError,KeyError):
            print(SCHEMA + ' DISABLED_REVIEWED_TRANSPORT_UNAVAILABLE')
            return original(runner,acquisition)
        try:
            for owner,name,before in readers:
                def guarded(url,*args,_read=before,**kwargs):
                    parsed = urlsplit(url)
                    require(not blocked() and parsed.scheme=='https' and parsed.netloc in HOSTS, 'INDEPENDENT_READ_SCOPE')
                    return _read(url,*args,**kwargs)
                changes.append((owner,name,before))
                setattr(owner,name,guarded)
            try:
                additions = {'_independent_blocked':blocked}
                boatcast = _module(modules['boatcast_preview_v1'],due_observation=_clone(modules['boatcast_preview_v1'],additions))
                preview = _module(modules['published_preview_v1'],capture_missing=_clone(modules['published_preview_v1'],
                           {**additions,'_independent_boatcast':boatcast}))
                markets = _module(modules['venue_market_v1'],capture_due=_clone(modules['venue_market_v1'],additions))
                scoped = _clone(live,{**additions,'preview':preview,'markets':markets},original=original,
                                exhibition_first=exhibition_first)
            except (AttributeError, OSError, ValueError, TypeError, KeyError, StopIteration) as exc:
                print(SCHEMA + ' DISABLED_REVIEWED_SOURCE ' + type(exc).__name__)
                return original(runner, acquisition)
            result = scoped(runner,acquisition)
            check_exhibition(result, boatcast, preview, blocked)
            result['LIVE_SOURCE_FAILOVER']['INDEPENDENT_SCOPE'] = proof
            try:
                _wait_for_packet(runner,result,{**modules,'scoped_preview':preview},proof)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                result['LIVE_SOURCE_FAILOVER']['PACKET_WAIT'] = {'status':'DEFERRED','reason':str(exc)[:160]}
            print(SCHEMA+' '+json.dumps(result['LIVE_SOURCE_FAILOVER'],sort_keys=True))
            return result
        finally:
            for owner,name,before in reversed(changes):
                setattr(owner,name,before)
    @wraps(original)
    def capture_with_evidence(runner, acquisition):
        capture_started = runner.client.clock()
        with exhibition_priority(day, modules['boatcast_preview_v1']) as exhibition_first:
            @wraps(original)
            def select(runner, acquisition):
                return capture(runner, acquisition, exhibition_first)
            result = select(runner, acquisition)
            result = wait_for_idle_fallback(runner, day, acquisition, select, result)
        try:
            from predeadline_capture_diagnostics_v1 import report_preview_priority
            report_preview_priority(runner.store.root, day,
                                    result.get('LIVE_SOURCE_FAILOVER', {}).get('ELIGIBLE_BEFOREINFO'),
                                    capture_started, runner.client.clock())
        except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        try:
            report_market_holds(runner, day, result)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # Evidence is optional. Preserve the native result and its hold.
            pass
        try:
            retry_held_market(runner, day, acquisition, result, modules['venue_market_v1'])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            print('G11_HELD_MARKET_RECHECK_DEFERRED=' + type(exc).__name__, flush=True)
        return result

    live.capture = capture_with_evidence
    try:
        yield
    finally:
        live.capture = original
