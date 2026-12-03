"""Read-only proof for leaving an already delivered earlier race during idle capture."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from daily_runtime_bootstrap_v1 import canonical
from daily_runtime_delivery_v1 import ORIGIN, identity

SHA = re.compile('[0-9a-f]{64}')
MAX_BYTES = 12 * 1024 * 1024


def require(ok):
    if not ok:
        raise ValueError('EARLIER_DELIVERY_UNPROVEN')


def saved_inputs(store, key):
    """Use the canonical store's verified local envelopes and source bytes."""
    def snapshot(name):
        checked = store.load_verified_snapshot('predeadline', name)
        obj = checked['SNAPSHOT']
        require(obj['STAGE'] == 'PREDEADLINE' and obj['NAME'] == name and SHA.fullmatch(checked['SNAPSHOT_SHA256']))
        return checked['SNAPSHOT_SHA256'], obj['PAYLOAD']

    p3_sha, p3 = snapshot('current-growth-p3-live-'+key)
    v53_sha, v53 = snapshot('abeken-v53-shadow-live-'+key)
    before_sha, _ = snapshot('beforeinfo-'+key)
    odds_sha, odds = snapshot('odds3t-'+key)
    baseline_sha, baseline = snapshot('predeadline-prediction-'+key)
    decision = v53['RESULT']['DECISION']
    require(p3['STATUS'] == 'CURRENT_GROWTH_P3_LIVE_FORMAL_OUTPUT' and p3['RACE_ID'] == key
            and p3['SNAPSHOT'] == 'LIVE' and p3['MORNING_LOCK_MUTATED'] is False
            and p3['INPUT_PREDEADLINE_SNAPSHOT_SHA256'] == baseline_sha
            and baseline['BEFOREINFO_SNAPSHOT_SHA256'] == before_sha
            and baseline['ODDS_SNAPSHOT_SHA256'] == odds_sha and len(odds['PARSED']['ODDS_ROWS']) == 120
            and v53['RACE_KEY'] == key and v53['FORMAL_USE'] is True and v53['BEFOREINFO_SNAPSHOT_SHA256'] == before_sha
            and v53['RESULT']['RACE_ID'] == key and v53['RESULT']['SNAPSHOT_TYPE'] == 'PRE_RACE'
            and v53['RESULT']['STATUS'] == 'READY' and v53['RESULT']['LEGACY_45_FALLBACK'] is False)
    return (p3_sha, p3['PRODUCTION_BETS'], p3['PRODUCTION_POINTS'], p3['DATA_CAPTURED_AT'],
            v53_sha, decision['BUY_SET'], decision['BUY_COUNT'], v53['RESULT']['LOCKED_AT'], odds_sha,
            p3['TRIFECTA_CONFIDENCE']['PREDICTION_LOCKED_AT'], v53['RESULT']['RUNTIME_LOGIC_VERSION'])


def fetch_once(day):
    # Fixed self-Site endpoint only. No token, redirect, retry or official input.
    require(re.fullmatch(r'20\d\d-\d\d-\d\d', day))
    url = ORIGIN + '/api/g11-feed?view=wild4-readback&date=' + day
    with tempfile.TemporaryDirectory(prefix='g11-overlap-') as tmp:
        body, hdr = Path(tmp)/'body', Path(tmp)/'headers'
        r = subprocess.run(['curl','--disable','--silent','--fail','--compressed','--proto','=https',
            '--connect-timeout','1','--max-time','2','--max-redirs','0','--max-filesize',str(MAX_BYTES),
            '--user-agent','G11-Relay/1.0','--dump-header',str(hdr),'--output',str(body),
            '--write-out','%{http_code}',url], capture_output=True, timeout=2.5, check=True)
        require(r.stdout == b'200' and body.stat().st_size <= MAX_BYTES)
        headers = {}
        for line in hdr.read_text().splitlines():
            if line.startswith('HTTP/'):
                headers = {}
            elif ':' in line:
                k,v = line.split(':',1)
                if k.lower().startswith('x-g11-'):
                    require(k.lower() not in headers)
                    headers[k.lower()] = v.strip()
        return headers, body.read_bytes()


def delivered(store, day, owner, rows, headers, raw, observed_at):
    body_sha = sha256(raw).hexdigest()
    source = headers['x-g11-source-feed-sha256']
    require(len(raw) <= MAX_BYTES and SHA.fullmatch(source) and SHA.fullmatch(headers['x-g11-wild4-projection-sha256'])
            and headers['x-g11-feed-sha256'] == body_sha
            and headers['x-g11-readback-scope'] == 'WILD4_SAVED_PROJECTION'
            and headers['x-g11-goripan-status'] == 'VERIFIED_CANONICAL_PROJECTION'
            and headers['x-g11-authority-readback-source'] == 'UPSTREAM'
            and headers['x-g11-daily-authority-sha256'] == owner['authority_sha256'])
    # The authenticated relay state must also contain its immutable delivery
    # receipt for the *same* upstream Site generation.
    path = store.root.parent/'daily-runtime'/day/'delivery/PREDEADLINE'/(source+'.json')
    require(path.is_file() and not path.is_symlink() and path.stat().st_size < 65536)
    receipt = json.loads(path.read_bytes())
    supplied = receipt.pop('receipt_sha256')
    require(sha256(canonical(receipt)).hexdigest() == supplied
            and receipt['schema'] == 'G11_DAILY_SITE_DELIVERY_RECEIPT_V1'
            and receipt['operational_date_jst'] == day and receipt['phase'] == 'PREDEADLINE'
            and receipt['http_success'] is True and receipt['site_get_readback'] == 'PASS'
            and receipt['authority_sha256'] == owner['authority_sha256']
            and receipt['runtime_source_sha'] == owner['runtime_source_sha']
            and receipt['site_payload_sha256'] == source == receipt['site_get_sha256'])
    feed = json.loads(raw)
    # Exactly the same phase, model and source checks used by the publisher.
    try:
        identity(feed, owner, 'PREDEADLINE')
    except RuntimeError as exc:
        raise ValueError('EARLIER_DELIVERY_UNPROVEN') from exc
    generated = datetime.fromisoformat(feed['generated_at_jst'])
    require(generated.tzinfo and generated.astimezone(observed_at.tzinfo).date().isoformat() == day
            and generated <= observed_at
            and not feed.get('SNAPSHOT_CLASS') and feed.get('CANONICAL_MORNING_PROMOTED') is not False
            and feed.get('RESEARCH_ELIGIBLE_AS_MORNING') is not False)
    # The dedicated Site readback exposes the model and calibration identity
    # of the accepted projection independently of the normal LIVE publisher.
    generation = feed['goripan']
    observation = generation['observation']
    lifecycle = observation['lifecycle']
    active = lifecycle['active']
    require(generation['status'] == 'VERIFIED_CANONICAL_PROJECTION' and generation['machine_identity'] == 'WILD4'
            and generation['formal_from'] == '2026-10-08' and day >= generation['formal_from']
            and observation['date'] == day == lifecycle['date'] and observation['machine_identity'] == 'WILD4'
            and SHA.fullmatch(active['identity']) and SHA.fullmatch(active['model_sha256'])
            and SHA.fullmatch(active['calibration_sha256']) and observation['model_sha256'] == active['model_sha256'])
    raced = {r['key']:r for r in feed['races'] if r['key'] in rows}
    require(len(raced) == len(rows) == sum(r['key'] in rows for r in feed['races']))
    for key, (end, local) in rows.items():
        r = raced[key]
        p3 = r['predeadline']
        v53 = r['abeken_shadow']['v53']
        live = v53['live']
        wild = r['wild_pack']['wild4']['goripan']
        bets = wild['bets']
        proof_times = [datetime.fromisoformat(s) for s in (
            p3['trifecta_confidence']['prediction_locked_at'], p3['captured_at_jst'],
            live['locked_at_jst'], wild['locked_at'])]
        require(all(stamp.tzinfo and stamp.astimezone(observed_at.tzinfo).date().isoformat() == day
                    and stamp <= observed_at and stamp < end for stamp in proof_times))
        require(re.fullmatch(day.replace('-','')+r'-(?:0[1-9]|1\d|2[0-4])-(?:0[1-9]|1[0-2])', key)
                and r['date_jst'] == day and r['formal_status'] == 'FORMAL' and datetime.fromisoformat(r['deadline_jst']) == end
                and p3['status'] == 'READY' and v53['formal_use'] is True and v53['legacy_45_fallback'] is False
                and (p3['snapshot_sha256'], p3['practical_bets'], p3['production_points'], p3['captured_at_jst'],
                     live['snapshot_sha256'], live['practical_bets'], live['buy_count'], live['locked_at_jst'],
                     wild['odds_snapshot_sha256'], p3['trifecta_confidence']['prediction_locked_at'], v53['runtime_logic_version']) == local
                and p3['trifecta_confidence']['race_id'] == key and v53['runtime_logic_version'] == owner['abeken_v53']['logic_version']
                and wild['race_key'] == key and wild['classification'] == 'FORMAL' and wild['machine_identity'] == 'WILD4'
                and wild['status'] == 'VIRTUAL_PREDEADLINE_LOCK' and SHA.fullmatch(wild['lock_sha256'])
                and SHA.fullmatch(wild['upstream_packet_sha256']) and wild['effective_model_identity'] == active['identity']
                and wild['model_sha256'] == active['model_sha256'] and wild['calibration_sha256'] == active['calibration_sha256']
                and datetime.fromisoformat(wild['deadline_at']) == end and
                datetime.fromisoformat('2026-10-08T00:12:31+09:00') <= proof_times[-1]
                and type(bets) is list and type(wild['bet_count']) is int and len(bets) == wild['bet_count'] == len(set(bets))
                and all(re.fullmatch('[1-6]-[1-6]-[1-6]', b) and len(set(b.split('-'))) == 3 for b in bets)
                and wild['abstain'] is (len(bets) == 0))
