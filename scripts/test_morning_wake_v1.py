from datetime import datetime
import io
import os
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import morning_wake_v1 as wake


DAY = "2026-12-03"
MARKER = (DAY + "\n").encode()
SUBJECT = "[g11-morning-wake] " + DAY
NOW = datetime.fromisoformat(DAY + "T02:23:00+09:00")


class DatedMorningWakeTest(unittest.TestCase):
    def setUp(self):
        self.absent = Mock(return_value=True)
        self.get = Mock(return_value={"workflow_runs": []})
        self.post = Mock()

    def run_marker(self, marker=MARKER, message=SUBJECT, clock=lambda: NOW):
        return wake.wake(marker, message, "test", clock=clock, absent=self.absent,
                         get=self.get, post=self.post)

    def test_exact_missing_day_dispatches_current_normal_morning_once(self):
        self.assertEqual(self.run_marker(), "DISPATCH_ACCEPTED")
        self.assertEqual(self.absent.call_count, 2)
        self.assertEqual(self.get.call_count, 2)
        self.post.assert_called_once_with(wake.RUNTIME + "/dispatches", "test",
            {"ref": "main", "inputs": {"phase": "morning", "operational_date": DAY}})

    def test_rejects_wrong_or_stale_marker_before_contact(self):
        for marker, message in ((b"unarmed\n", SUBJECT), (b"2026-12-02\n", SUBJECT),
                                (MARKER, "[g11-morning-wake] 2026-12-02"),
                                (MARKER, "setup\n" + SUBJECT), (MARKER, SUBJECT + " extra")):
            self.assertEqual(self.run_marker(marker, message), "MARKER_DAY_OR_SUBJECT_MISMATCH")
        self.absent.assert_not_called()
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_outside_window_before_contact_or_during_final_run_lookup(self):
        for clock in ("02:14:59", "07:35:00", "17:41:00"):
            now = datetime.fromisoformat(DAY + "T" + clock + "+09:00")
            self.assertEqual(self.run_marker(clock=lambda: now), "OUTSIDE_MORNING_WINDOW")
        self.absent.assert_not_called()
        closed = datetime.fromisoformat(DAY + "T07:35:00+09:00")
        self.assertEqual(self.run_marker(clock=Mock(side_effect=[NOW, NOW, NOW, closed])),
                         "OUTSIDE_MORNING_WINDOW")
        self.post.assert_not_called()

    def test_record_arriving_during_inspection_blocks_dispatch(self):
        self.absent.side_effect = [True, False]
        self.assertEqual(self.run_marker(), "EXISTING_DAY_FEED")
        self.post.assert_not_called()

    def test_december_marker_waits_for_0620_before_any_read(self):
        day = "2026-12-04"
        marker = (day + "\n").encode()
        message = "[g11-morning-wake] " + day
        before = datetime.fromisoformat(day + "T06:19:59+09:00")
        opened = datetime.fromisoformat(day + "T06:20:00+09:00")
        self.assertEqual(self.run_marker(marker, message, lambda: before), "OUTSIDE_MORNING_WINDOW")
        self.absent.assert_not_called()
        self.get.assert_not_called()
        self.assertEqual(self.run_marker(marker, message, lambda: opened), "DISPATCH_ACCEPTED")
        self.post.assert_called_once()

    def test_active_runtime_appearing_and_native_retry_limit(self):
        self.get.side_effect = [{"workflow_runs": []}, {"workflow_runs": [{"status": "queued"}]}]
        self.assertEqual(self.run_marker(), "ACTIVE_RUNTIME")
        self.get.side_effect = None
        self.get.return_value = {"workflow_runs": [
            {"event": "workflow_dispatch", "created_at": "2026-12-02T17:16:00Z"}] * 3}
        self.assertEqual(self.run_marker(), "MORNING_RETRY_LIMIT")
        self.post.assert_not_called()

    def test_ambiguous_post_is_not_retried(self):
        self.post.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.run_marker()
        self.post.assert_called_once()

    @patch.dict(os.environ, G11_APP_ORIGIN=wake.ORIGIN)
    @patch.object(wake, "build_opener")
    def test_only_exact_site_404_is_missing(self, opener):
        url = f"{wake.ORIGIN}/api/g11-feed?date={DAY}"
        opener.return_value.open.side_effect = HTTPError(url, 404, "", {}, io.BytesIO())
        self.assertTrue(wake.missing_feed(DAY))
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, url)
        self.assertTrue(request.get_header("User-agent").startswith("G11-Relay/"))
        for target, status in ((url, 403), (url, 301), (url + "&wrong=1", 404)):
            opener.return_value.open.side_effect = HTTPError(target, status, "", {}, io.BytesIO())
            with self.assertRaisesRegex(RuntimeError, "MORNING_SITE_READBACK_HTTP_"):
                wake.missing_feed(DAY)

    @patch.dict(os.environ, G11_APP_ORIGIN="https://example.invalid")
    @patch.object(wake, "build_opener")
    def test_foreign_origin_stops_before_request(self, opener):
        with self.assertRaisesRegex(RuntimeError, "MORNING_SITE_ORIGIN_MISMATCH"):
            wake.missing_feed(DAY)
        opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
