import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))
from quote_lags import analyze

class LagTests(unittest.TestCase):
    def test_lag_and_window(self):
        nasdaq = [{"ts": 0, "bid": 10000, "ask": 10200},
                  {"ts": 100, "bid": 10000, "ask": 10300}]
        iex = [{"ts": 0, "bid": 10000, "ask": 10200},
               {"ts": 400, "bid": 10000, "ask": 10300}]
        self.assertEqual(list(analyze(nasdaq, iex, 1000, 100))[0]["lag_ns"], 300)
        self.assertEqual(list(analyze(nasdaq, iex, 200, 100))[0]["outcome"],
                         "no_response_in_window")

    def test_short_capture_is_censored(self):
        nasdaq = [{"ts": 0, "bid": 10000, "ask": 10200},
                  {"ts": 100, "bid": 10000, "ask": 10300}]
        iex = [{"ts": 0, "bid": 10000, "ask": 10200},
               {"ts": 200, "bid": 10000, "ask": 10200}]
        self.assertEqual(list(analyze(nasdaq, iex, 1000, 100))[0]["outcome"],
                         "right_censored")

    def test_simultaneous_cross_venue_events_are_ambiguous(self):
        nasdaq = [{"ts": 0, "bid": 10000, "ask": 10200},
                  {"ts": 100, "bid": 10000, "ask": 10300}]
        iex = [{"ts": 0, "bid": 10000, "ask": 10200},
               {"ts": 100, "bid": 10000, "ask": 10300}]
        self.assertEqual(list(analyze(nasdaq, iex, 1000, 100)), [])

if __name__ == "__main__":
    unittest.main()
