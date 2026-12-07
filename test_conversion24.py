import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone

from conversion24 import DAY, MINUTE, observe, poll, register


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


class MeasurementTest(unittest.TestCase):
    def test_only_matching_prospective_pair_within_first_day(self):
        switch = 1800000000000
        state = {"startedAt": switch - DAY, "results": {}, "watch": {}}
        info = {"paidSerial": False, "paidConversionOpenAt": stamp(switch)}
        register(state, 1, info, switch + 1)
        self.assertFalse(state["watch"])
        register(state, 1, info, switch - MINUTE)
        free = {"id": 170, "num": 44, "createdAt": stamp(switch - DAY + 20 * MINUTE), "free": True, "viewCount": 2000}
        observe(state, "1", [free], switch - 31 * MINUTE)
        self.assertNotIn("free", state["watch"]["1"])
        observe(state, "1", [free], switch - MINUTE)
        paid = {"id": 180, "num": 45, "createdAt": stamp(switch), "free": False, "viewCount": 300}
        marked = dict(free, free=False, viewCount=1, paidConversionBeforeEntry=True)
        observe(state, "1", [paid, dict(marked, id=10)], switch + DAY)
        observe(state, "1", [paid, marked], switch + DAY + 1)
        self.assertFalse(state["results"])
        observe(state, "1", [paid, marked], switch + DAY - MINUTE)
        self.assertNotIn("1", state["watch"])
        observe(state, "1", [dict(paid, viewCount=9999), marked], switch + DAY)
        record = state["results"]["1"]
        self.assertEqual((record["free"]["count"], record["paid"]["count"]), (2000, 300))
        self.assertEqual(record["paid"]["at"], switch + DAY - MINUTE)

    def test_25_hour_cutoff_sends_no_request_and_preserves_result(self):
        switch = 1800000000000
        state = {"watch": {"1": {"switchAt": switch, "free": {"n": 44}}}, "results": {"1": {"version": 1}}}
        session = Mock()
        with patch("conversion24.time.time_ns", return_value=(switch + 25 * 60 * MINUTE) * 1_000_000):
            poll(session, state, "https://example.invalid")
        session.get.assert_not_called()
        self.assertEqual(state["watch"], {})
        self.assertEqual(state["results"]["1"], {"version": 1})
