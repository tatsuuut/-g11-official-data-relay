"""Exercise actual typed persistence gates and cache ordering at their failure boundaries."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

import compact_runtime_recovery_v1 as recovery
from critical_saved_publication_v1 import newest_rescue_delta_key
from test_missing_morning_workflow_v1 import ROOT, STEPS, context, evaluate, permitted, render, step


DAY = '2026-12-05'


class RescueCacheSelectionTests(unittest.TestCase):
    def row(self, run, stage='pre', *, ref='refs/heads/main', day=DAY):
        return {'key': f'g11-state-v4-rescue-delta-{day}-{run}-{stage}', 'ref': ref}

    def test_newest_receipt_target_wins_and_a_later_full_closes_it(self):
        rows = [self.row(42, 'post'), self.row(43, 'pre'), self.row(43, 'post')]
        full = f'g11-state-v4-published-{DAY}-41-1-checkpoint'
        self.assertEqual(newest_rescue_delta_key(DAY, list(reversed(rows)), full), rows[-1]['key'])
        self.assertEqual(newest_rescue_delta_key(DAY, rows[:-1], full), rows[-2]['key'])
        self.assertEqual(newest_rescue_delta_key(DAY, rows, f'g11-state-v4-published-{DAY}-44'), '')
        self.assertEqual(newest_rescue_delta_key(DAY, rows, f'g11-state-v4-published-{DAY}-43'), '')
        warm = [self.row(43, 'warm-pre'), self.row(43, 'warm-post')]
        self.assertEqual(newest_rescue_delta_key(DAY, rows + warm, full), warm[-1]['key'])
        self.assertEqual(newest_rescue_delta_key(DAY, rows + warm[:1], full), warm[0]['key'])

    def test_wrong_day_branch_prefix_and_ambiguous_suffix_never_enter_typed_restore(self):
        rows = [self.row(999, ref='refs/pull/286/merge'), self.row(998, day='2026-12-06'),
                self.row(997, stage='post-extra'), {'key': f'g11-state-v4-delta-{DAY}-996', 'ref': 'refs/heads/main'}]
        self.assertEqual(newest_rescue_delta_key(DAY, rows, ''), '')
        self.assertEqual(newest_rescue_delta_key('2026-12-06', [self.row(999)], ''), '')

    def test_typed_restore_is_explicit_and_does_not_borrow_formal_proof(self):
        key = self.row(43, 'post')['key']
        with patch('rescue_compact_checkpoint_v1.inspect_recovery', return_value={'typed': True}) as inspect:
            self.assertEqual(recovery.inspect_recovery(DAY, key, 'true', 'full'), {'typed': True})
            inspect.assert_called_once_with(DAY, key, 'true', 'full')
        with patch('rescue_compact_checkpoint_v1.restore', return_value={'typed': True}) as restore:
            self.assertEqual(recovery.replay(DAY, 'full', key), {'typed': True})
            restore.assert_called_once_with(DAY, 'full', key)


class RescuePersistenceWorkflowTests(unittest.TestCase):
    def run_encryption_branch(self, values, *, eligible=True):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '.relay-state').mkdir()
            (root / '.relay-state/relay-state.json').write_text('{}')
            output, calls = root / 'outputs', root / 'calls'
            spy = ('python3() { printf "%s\\n" "$*" >> "$CALLS"; '
                   'if [[ "$*" == *checkpoint_authority_eligibility_v1.py* ]]; then '
                   f'return {0 if eligible else 1}; fi; return 0; }}\n')
            result = subprocess.run(['bash', '-eu', '-c', spy + render(step('encrypt-state')['run'], values)],
                cwd=root, env={'PATH': os.environ['PATH'], 'GITHUB_OUTPUT': str(output), 'CALLS': str(calls)},
                capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            return output.read_text(), calls.read_text()

    def test_only_successful_verified_current_typed_live_skips_large_encryption(self):
        values = context('predeadline')
        output, calls = self.run_encryption_branch(values)
        self.assertIn('rescue_compact=true', output)
        self.assertNotIn('compact_publication_checkpoint_v1.py full', calls)
        for changes in ({'steps.runtime.outcome': 'failure'},
                        {'steps.authority.outputs.missing_morning_parent': ''},
                        {'steps.due.outputs.phase': 'night'},
                        {'steps.due.outputs.phase': 'same-day-rescue'},
                        {'steps.due.outputs.operational_date': '2026-12-06'}):
            with self.subTest(changes=changes):
                output, calls = self.run_encryption_branch({**values, **changes})
                self.assertNotIn('rescue_compact=true', output)
                self.assertIn('compact_publication_checkpoint_v1.py full', calls)
        output, calls = self.run_encryption_branch(values, eligible=False)
        self.assertIn('ready=false', output)
        self.assertIn('quarantined=true', output)
        self.assertNotIn('rescue_compact=true', output)

    def test_full_salvage_remains_but_successful_compact_has_no_v3_transfer(self):
        values = {**context('predeadline'), 'steps.encrypt-state.outputs.ready': 'true'}
        self.assertTrue(permitted('Save only encrypted runtime state', values))
        self.assertFalse(permitted('Save only encrypted runtime state',
            {**values, 'steps.encrypt-state.outputs.rescue_compact': 'true'}))

    def test_next_capture_requires_real_delivery_readback_and_durable_receipt(self):
        values = {**context('predeadline'), 'steps.encrypt-state.outputs.rescue_compact': 'true',
                  'steps.missing-morning-delivery.outputs.ready': 'true'}
        self.assertTrue(permitted('Rescue', values))
        for key in ('steps.publish.outcome', 'steps.readback.outcome',
                    'steps.missing-morning-delivery.outputs.ready',
                    'steps.publication-state-verified.outputs.ready'):
            for value in ('false', '', 'failure', 'skipped'):
                with self.subTest(key=key, value=value):
                    self.assertFalse(permitted('Rescue', {**values, key: value}, previous_success=False))
        self.assertFalse(permitted('Rescue', values, cancelled=True))

    def test_physical_readback_and_complete_verification_are_mandatory(self):
        action = yaml.load((ROOT / '.github/actions/g11-rescue-checkpoint/action.yml').read_text(),
                           Loader=yaml.BaseLoader)
        rows = action['runs']['steps']
        capture, save, remove, readback, verify, require, full = rows
        self.assertIn(' capture ', ' ' + capture['run'].replace('\n', ' ') + ' ')
        self.assertIn('.unlink()', remove['run'])
        self.assertEqual(readback['with']['key'], save['with']['key'])
        self.assertEqual(readback['with']['path'], save['with']['path'])
        self.assertEqual(readback['with']['fail-on-cache-miss'], 'true')
        self.assertNotIn('restore-keys', readback['with'])
        self.assertIn('--readback-hit', verify['run'])
        for row in rows:
            self.assertNotEqual(row.get('continue-on-error'), 'true')
        self.assertEqual(full['if'], "inputs.rescue-day == ''")
        self.assertEqual(require['run'], 'exit 1')
        # Only remote verification may emit readiness; capture does not grant it.
        self.assertNotIn('capture.outputs', action['outputs']['ready']['value'])


if __name__ == '__main__':
    unittest.main()
