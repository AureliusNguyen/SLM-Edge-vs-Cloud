import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import rq2_measure as measure


class BlockMeasurementTest(unittest.TestCase):
    def test_blocks_wait_only_after_requests_and_subtract_idle(self):
        clock = 0.0
        events = []

        def sleep(seconds):
            nonlocal clock
            clock += seconds

        def call(args, task, prompt):
            events.append(("call", prompt, clock))
            sleep(1)
            if prompt == "bad":
                raise OSError("test failure")
            return "yes", 0.2, {}

        power = measure.PowerLog([object()], 0.2)
        # Each block has 28 J through the last response and 64 J with cooldown.
        # Samples straddle the final responses at t=2 and t=7.
        power.samples = [(0, 0), (1.5, 21), (2.5, 35), (5, 64),
                         (6.5, 85), (7.5, 99), (10, 128)]

        wait = power.wait_past

        def wait_past(end, timeout):
            events.append(("wait", end))
            wait(end, timeout)
        items = [("yesno", "question", "good", True), ("yesno", "question", "bad", True)]
        metadata = dict(run="llama", tier="local", profile="gpu", network="wifi", power_source="fake")
        with TemporaryDirectory() as temp:
            args = SimpleNamespace(csv=Path(temp) / "requests.csv", block_csv=Path(temp) / "blocks.csv",
                                   blocks=2, passes_per_block=1, cooldown=3)
            with patch.object(measure, "checked_idle", return_value=10) as idle, \
                    patch.object(measure, "call", side_effect=call), \
                    patch.object(power, "wait_past", side_effect=wait_past), \
                    patch.object(measure.time, "time", side_effect=lambda: clock), \
                    patch.object(measure.time, "sleep", side_effect=sleep):
                measure.run_blocks(args, items, power, metadata)
            self.assertEqual(idle.call_count, 2)
            with args.block_csv.open() as f:
                blocks = list(csv.DictReader(f))
            with args.csv.open() as f:
                requests = list(csv.DictReader(f))

        self.assertEqual(events, [
            ("call", "good", 0), ("call", "bad", 1), ("wait", 5),
            ("call", "good", 5), ("call", "bad", 6), ("wait", 10),
        ])
        for block in blocks:
            self.assertEqual((block["attempted"], block["completed"], block["failed"]), ("2", "1", "1"))
            self.assertEqual(float(block["busy_extra_j_per_completed"]), 8)
            self.assertEqual(float(block["with_cooldown_extra_j_per_completed"]), 14)
        self.assertEqual(len(requests), 4)
        self.assertTrue(all(not row["energy_j"] and not row["extra_energy_j"] for row in requests))
        self.assertEqual([row["verdict"] for row in requests].count("ERROR"), 2)

    def test_wait_past_times_out_if_sampler_stalls(self):
        power = measure.PowerLog([object()], 0.2)
        with self.assertRaisesRegex(RuntimeError, "waiting for a power sample"):
            power.wait_past(1, timeout=0)


if __name__ == "__main__":
    unittest.main()
