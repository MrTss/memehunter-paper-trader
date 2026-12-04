import contextlib
import io
from pathlib import Path
import tempfile
import unittest

from replay import replay


DEMO = Path(__file__).parent / "examples" / "snapshots.csv"


class ReplayTests(unittest.TestCase):
    def run_replay(self, path):
        with contextlib.redirect_stdout(io.StringIO()):
            return replay(path)

    def test_demo_buys_then_stops_out(self):
        state, trades = self.run_replay(DEMO)
        self.assertEqual([trade[0] for trade in trades], ["BUY", "SELL"])
        self.assertEqual(trades[1][1], "30% stop loss")
        self.assertLess(trades[1][2], 0)
        self.assertAlmostEqual(state["cash"], 1000 + trades[1][2])
        self.assertEqual(state["positions"], {})

    def test_replays_independently(self):
        self.assertEqual(self.run_replay(DEMO), self.run_replay(DEMO))

    def test_missing_columns_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.csv"
            path.write_text("ts,pool\n1,a\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing"):
                self.run_replay(path)


if __name__ == "__main__":
    unittest.main()
