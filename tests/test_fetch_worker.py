"""Hintergrund-Abrufe: hängende Worker dürfen den Pool nicht dauerhaft blockieren."""

import threading
import time
import unittest

import _helpers  # noqa: F401
import fetch_worker as fw


class PoolSelfHealingTest(unittest.TestCase):
    def setUp(self):
        self._saved = (fw.STALE_WORKER_S, fw.STALE_IN_FLIGHT_S)
        fw.STALE_WORKER_S = 0.5
        fw.STALE_IN_FLIGHT_S = 0.5
        fw.start_pool()
        fw.collect_results()
        self.release = threading.Event()

    def tearDown(self):
        self.release.set()
        time.sleep(0.2)
        fw.STALE_WORKER_S, fw.STALE_IN_FLIGHT_S = self._saved
        fw.collect_results()
        fw._retry_after.clear()
        fw._fail_count.clear()

    def _hang(self, screen, parts):
        self.release.wait(20)
        return {"ok": True}

    @staticmethod
    def _ok(screen, parts):
        return {"ok": True, "value": 42}

    def test_hung_workers_are_replaced(self):
        self.assertTrue(fw.submit("t_news", self._hang, None, None))
        self.assertTrue(fw.submit("t_crypto", self._hang, None, None))
        self.assertTrue(fw.submit("bg:t_x", self._hang, None, None))
        self.assertFalse(fw.submit("t_weather", self._ok, None, None), "Pool voll")
        time.sleep(0.8)
        self.assertTrue(fw.submit("t_weather", self._ok, None, None), "nach Ersatz wieder frei")
        for _ in range(20):
            res = fw.collect_results(["t_weather"])
            if res:
                break
            time.sleep(0.05)
        self.assertEqual(res, {"t_weather": {"ok": True, "value": 42}})
        self.assertGreaterEqual(fw.stats()["replaced_hung"], 1)

    def test_late_result_does_not_free_newer_job(self):
        fw._in_flight["t_late"] = 999            # neuerer Abruf läuft
        fw._worker("t_late", self._ok, None, None, token=1)   # alter, ersetzter Worker meldet sich
        self.assertIn("t_late", fw._in_flight)
        fw._in_flight.pop("t_late", None)


if __name__ == "__main__":
    unittest.main()
