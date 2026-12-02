import io,json,os
from contextlib import redirect_stdout
from datetime import datetime
from unittest.mock import MagicMock,patch
import unittest
import predeadline_watchdog_v1 as watchdog
from daily_runtime_delivery_v1 import ORIGIN
DAY='2026-12-02'
class ExcludedDayTests(unittest.TestCase):
 def probe(self,**changes):
  value=dict(schema='G11_DAY_VALIDITY_V1',date=DAY,status='NO_CANONICAL_MORNING',normal_operation_eligible=False,canonical_records_mutated=False,display_only=True)
  value.update(changes)
  response=MagicMock();response.status=200;response.geturl.return_value=ORIGIN+'/api/g11-day-validity?date='+DAY
  response.read.return_value=json.dumps(value).encode()
  opener=MagicMock();opener.open.return_value.__enter__.return_value=response
  with patch('urllib.request.build_opener',return_value=opener):
   result=watchdog.confirmed_excluded_day(ORIGIN,DAY)
  self.assertIn('G11-Relay/1.0',opener.open.call_args.args[0].get_header('User-agent'))
  return result
 def test_only_exact_explicit_exclusion_can_stop_attempts(self):
  self.assertTrue(self.probe())
  for changes in [dict(status='UNVERIFIED'),dict(date='2026-12-01'),dict(normal_operation_eligible=True),dict(canonical_records_mutated=True),dict(schema='UNKNOWN')]:
   self.assertFalse(self.probe(**changes))
 def test_black_day_cannot_dispatch_rescue_or_generate(self):
  out=io.StringIO()
  with patch.dict(os.environ,GH_TOKEN='test',GITHUB_REPOSITORY=watchdog.REPOSITORY,G11_APP_ORIGIN=ORIGIN),patch.object(watchdog,'recover_runner_event',return_value=False),patch.object(watchdog,'day_feed',return_value={}),patch.object(watchdog,'confirmed_excluded_day',return_value=True),patch.object(watchdog,'_get',side_effect=AssertionError('unexpected run lookup')),patch.object(watchdog,'_post',side_effect=AssertionError('rescue prohibited')),redirect_stdout(out):
   watchdog.main(datetime.fromisoformat('2026-12-02T17:00:00+09:00'))
  self.assertIn('EXCLUDED_DAY_NO_AUTHORITY_NO_REGENERATION',out.getvalue())
 def test_foreign_origin_rejected_before_request(self):
  with patch('urllib.request.build_opener',side_effect=AssertionError('no request')):
   with self.assertRaisesRegex(ValueError,'DAY_VALIDITY_ORIGIN'):
    watchdog.confirmed_excluded_day('https://example.invalid',DAY)
if __name__=='__main__':unittest.main()
