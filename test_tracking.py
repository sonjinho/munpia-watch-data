import unittest
from tracking import INACTIVE, accept_ranking, latest_needed, next_batch, record_detail, seed, stop_paid_details

NOW = 1800000000000


def ranking(ts, free, paid):
    return {"ts": ts, "free": free, "paid": paid}


class TrackingTest(unittest.TestCase):
    def test_history_includes_departed_and_all_paid_positions(self):
        tracker = seed([ranking(1, [1, None], list(range(100, 301))), ranking(2, [2], [100])])
        self.assertIn("300", tracker["active"])
        self.assertIn("1", tracker["active"])
        self.assertEqual(set(tracker["ranked"]), {"2", "100"})
        accept_ranking(tracker, ranking(3, [], [3]))
        self.assertTrue(record_detail(tracker, "1", NOW - INACTIVE + 1, NOW, NOW + 86400000, []))
        self.assertEqual(tracker["active"]["1"]["due"], NOW + 1)
        self.assertFalse(latest_needed(tracker["active"]["1"], NOW))
        self.assertTrue(latest_needed(tracker["active"]["1"], NOW + 1))

    def test_exactly_30_days_pauses_and_only_reentry_reactivates(self):
        tracker = seed([ranking(1, [1], [])])
        self.assertFalse(record_detail(tracker, "1", NOW - INACTIVE, NOW, NOW + 1, []))
        accept_ranking(tracker, ranking(2, [], [1]))
        self.assertNotIn("1", tracker["active"])
        accept_ranking(tracker, ranking(3, [], []))
        accept_ranking(tracker, ranking(4, [], [1]))
        self.assertIn("1", tracker["active"])
        self.assertTrue(record_detail(tracker, "1", NOW, NOW, NOW + 10, ["SF"]))
        accept_ranking(tracker, ranking(5, [], []))
        self.assertEqual(next_batch(tracker["active"], NOW), [])
        self.assertEqual(next_batch(tracker["active"], NOW + 10), ["1"])

    def test_returning_paid_novel_still_ranks_without_detail_requests(self):
        tracker = seed([ranking(1, [1], [])])
        stop_paid_details(tracker, "1")
        accept_ranking(tracker, ranking(2, [], []))
        accept_ranking(tracker, ranking(3, [], [1]))
        self.assertEqual(tracker["ranked"], ["1"])
        self.assertEqual(next_batch(tracker["active"], NOW), [])
