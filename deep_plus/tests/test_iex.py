"""Regression tests for framing, order accounting, and fail-closed output."""
import csv
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from make_sample import capture, packet, sample_messages, order, system, BASE_NS

class ParserTests(unittest.TestCase):
    def run_capture(self, data, expected=0):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / "test.pcap"
            source.write_bytes(data)
            output = folder / "parsed"
            result = subprocess.run([str(ROOT / "build/iex_parser"), str(source), str(output)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, expected, result.stderr)
            if expected:
                self.assertFalse(output.exists())
                return result.stderr
            with (output / "SPY_orders.csv").open() as stream:
                events = list(csv.DictReader(stream))
            with (output / "SPY_bbo.csv").open() as stream:
                quotes = list(csv.DictReader(stream))
            summary = json.loads((output / "summary.json").read_text())
            return events, quotes, summary

    def test_book_lifecycle_and_execution_price(self):
        events, quotes, summary = self.run_capture(capture([packet(sample_messages(), 1)]))
        self.assertEqual([e["event"] for e in events],
                         ["add", "add", "modify", "execute", "delete", "clear"])
        self.assertEqual(events[2]["size"], "200")
        self.assertEqual(events[2]["new_size"], "150")
        self.assertEqual(events[3]["new_size"], "100")
        self.assertEqual(events[3]["price"], "5000200")
        self.assertEqual(events[3]["execution_price"], "5000150")
        self.assertEqual(quotes[3]["ask_px"], "5000200")
        self.assertEqual(quotes[-1]["ask_px"], "")
        self.assertEqual(summary["order_events"], 6)
        self.assertTrue(summary["end_seen"])

    def test_both_pcap_endiannesses_resolutions_vlan_and_gzip(self):
        for endian in ("<", ">"):
            for nanos in (False, True):
                data = capture([packet(sample_messages(), 1, vlan=True)], endian, nanos)
                events, _, _ = self.run_capture(data)
                self.assertEqual(len(events), 6)
                self.run_capture(gzip.compress(data))

    def test_duplicate_and_partially_overlapping_packet(self):
        messages = sample_messages()
        packets = [packet(messages[:3], 1), packet(messages[:3], 1),
                   packet(messages[2:], 3)]
        events, _, summary = self.run_capture(capture(packets))
        self.assertEqual(len(events), 6)
        self.assertEqual(summary["duplicate_messages"], 4)

    def test_gap_fails_without_committed_output(self):
        messages = sample_messages()
        error = self.run_capture(capture([packet(messages[:3], 1),
                                          packet(messages[3:], 5)]), expected=1)
        self.assertIn("gap", error)

    def test_unknown_order_overexecution_and_missing_start(self):
        bad_cases = [
            [system("O"), order("R", 999)],
            [system("O"), order("a", 101, 10, 5000000, ord("8")),
             order("L", 101, 11, 5000000)],
            [order("a", 101, 10, 5000000, ord("8"))],
        ]
        for messages in bad_cases:
            self.run_capture(capture([packet(messages, 1)]), expected=1)

    def test_short_message_truncated_capture_and_wrong_feed(self):
        self.run_capture(capture([packet([b"a"], 1)]), expected=1)
        self.run_capture(capture([packet(sample_messages(), 1)])[:-1], expected=1)
        frame = bytearray(packet(sample_messages(), 1))
        frame[44:46] = b"\x04\x80"  # DEEP protocol, not DEEP+.
        self.run_capture(capture([frame]), expected=1)

    def test_parquet_preserves_nanoseconds_and_null_prices(self):
        try:
            import pyarrow.parquet as pq
        except ImportError:
            self.skipTest("Install requirements.txt for the Parquet integration check")
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / "test.pcap"
            source.write_bytes(capture([packet(sample_messages(), 1)]))
            subprocess.run([str(ROOT / "build/iex_parser"), str(source), str(folder / "csv")],
                           check=True, capture_output=True)
            subprocess.run([sys.executable, str(ROOT / "scripts/to_parquet.py"),
                            str(folder / "csv"), str(folder / "parquet")],
                           check=True, capture_output=True)
            rows = pq.read_table(folder / "parquet/SPY_orders.parquet").to_pylist()
            self.assertEqual(rows[0]["ts_exch_ns"], BASE_NS + 100)
            self.assertIsNone(rows[-1]["order_id"])
            quotes = pq.read_table(folder / "parquet/SPY_bbo.parquet").to_pylist()
            self.assertIsNone(quotes[-1]["bid_px"])
            sys.path.insert(0, str(ROOT.parent))
            from src.research.schema import load_table,validate_bbo
            from src.research.backtest import _Book
            b=load_table(folder/"parquet/SPY_bbo.parquet","bbo")
            report=validate_bbo(b)
            self.assertTrue(report.ok,str(report))
            self.assertEqual(_Book.from_bbo(b).at(BASE_NS+400)[2],5000200)

if __name__ == "__main__":
    unittest.main()
