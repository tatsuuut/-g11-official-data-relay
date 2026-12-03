from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from night_archive_continuity_v1 import separate_result_host
from previous_night_dispatch_v1 import reconcile, JST

DAY='2026-11-18'
SID='result-k-20261118'
def archive_url(day):
    return 'https://www1.mbrace.or.jp/od2/K/'+day.strftime('%Y%m/k%y%m%d.lzh')
from datetime import date
URL=archive_url(date.fromisoformat(DAY))
LIVE='www.boatrace.jp'
def ledger(rejections):
    events=[]
    for i,(host,source,outcome) in enumerate(rejections):
        events.extend([{'TYPE':'REQUEST_STARTED','PAYLOAD':{'REQUEST_ID':str(i),'HOST':host,'SOURCE_ID':source}},
                       {'TYPE':'OUTCOME_RECORDED','PAYLOAD':{'REQUEST_ID':str(i),'OUTCOME':outcome}}])
    return SimpleNamespace(_manifest=lambda:{'OPERATIONAL_DATE_JST':DAY},events=lambda:events)

class TestContinuity(unittest.TestCase):
    def test_0230_wake_only_checks_yesterdays_night(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github' / 'workflows'
                    / 'g11-explicit-night-dispatcher.yml').read_text()
        self.assertIn('- cron: "30 17 * * *"', workflow)
        self.assertIn("      - name: Recover incomplete NIGHT after the last-race starter\n"
                      "        if: github.event.schedule != '30 17 * * *'", workflow)
        self.assertIn('OPERATIONAL_DATE="$(date +%F)" python3 scripts/previous_night_dispatch_v1.py',
                      workflow)

        now = datetime(2026, 12, 4, 2, 30, tzinfo=JST)
        day = '2026-12-03'
        site = Mock(return_value={'operational_date_jst': day, 'stage': 'PREDEADLINE',
                                  'status': 'PASS', 'counts': {'races': 1},
                                  'races': [{'key': '20261203-23-01'}]})
        client = Mock()
        client.request.return_value = {'workflow_runs': [], 'total_count': 0}
        self.assertEqual(reconcile(now, '2026-12-04', '10', site, client), 'DISPATCHED_' + day)
        site.assert_called_once_with(day)
        posts = [call for call in client.request.call_args_list if call.args[0] == 'POST']
        self.assertEqual([call.args[2] for call in posts],
                         [{'ref': 'main', 'inputs': {'phase': 'night', 'operational_date': day}}])

        site.reset_mock()
        client.reset_mock()
        for hour in (6, 22):
            self.assertEqual(reconcile(now.replace(hour=hour), '2026-12-04', '10', site, client),
                             'OUTSIDE_MORNING_WINDOW')
        site.assert_not_called()
        client.request.assert_not_called()

    def test_only_unaffected_official_archive_is_admitted(self):
        live=[(LIVE,'beforeinfo-1','HTTP_403')]*2
        self.assertTrue(separate_result_host(ledger(live),SID,URL,archive_url))
        for source,url in [(SID,URL+'?x'),('beforeinfo-1',URL),('result-k-20261117',URL)]:
            self.assertFalse(separate_result_host(ledger(live),source,url,archive_url))
        for events in [live[:1],live+[('www1.mbrace.or.jp',SID,'HTTP_403')],[(LIVE,'odds3t-1','HTTP_429')]*3]:
            self.assertFalse(separate_result_host(ledger(events),SID,URL,archive_url))
        self.assertTrue(separate_result_host(ledger([(LIVE,'beforeinfo-1','HTTP_429')]*3),SID,URL,archive_url))

    def test_previous_day_only_no_competing_run_or_duplicate(self):
        now=datetime(2026,11,19,2,40,tzinfo=JST)
        def run(stage='PREDEADLINE',other=None,prior=None,complete=True,current=now):
            client=Mock()
            def request(method,url,*data):
                if method=='POST': return None
                rows=(other if 'status=' in url else prior) or []
                return {'workflow_runs':rows,'total_count':len(rows)}
            client.request.side_effect=request
            feed = {'operational_date_jst': DAY, 'stage': stage, 'status': 'PASS',
                    'counts': {'races': 1}, 'races': [{'key':'20261118-01-01'}]}
            with patch('previous_night_dispatch_v1.night_feed_ready', return_value={'ready': complete}):
                status = reconcile(current,'2026-11-19','10',lambda d:feed,client)
            return status,client
        status,client=run()
        self.assertEqual(status,'DISPATCHED_'+DAY)
        self.assertEqual(client.request.call_args.args[-1]['inputs'],{'phase':'night','operational_date':DAY})
        self.assertEqual(run('NIGHT')[0],'ALREADY_PUBLISHED')
        self.assertEqual(run('NIGHT',complete=False)[0],'DISPATCHED_'+DAY)
        self.assertEqual(run(other=[{'id':11}])[0],'OTHER_RUN_ACTIVE')
        self.assertEqual(run(prior=[{'display_title':'LIVE-night-'+DAY}])[0],'RECOVERY_ALREADY_REQUESTED')
        completed = {'display_title':'LIVE-night-'+DAY, 'status':'completed', 'updated_at':'2026-11-18T17:20:00Z'}
        self.assertEqual(run(prior=[completed])[0], 'RECOVERY_COOLDOWN')
        self.assertEqual(run(prior=[completed], current=now.replace(hour=4))[0], 'DISPATCHED_'+DAY)
        self.assertEqual(run(prior=[completed, completed], current=now.replace(hour=5))[0], 'MORNING_RECOVERY_LIMIT')
        self.assertEqual(run('NIGHT',prior=[completed],current=now.replace(hour=4))[0], 'ALREADY_PUBLISHED')
