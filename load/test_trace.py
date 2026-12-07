# Check that the "poisson" arrivals are a Poisson process: exponential gaps, Poisson counts.
#
#   python3 load/test_trace.py
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trace


class PoissonArrivalsTest(unittest.TestCase):
    def test_gaps_are_exponential_and_counts_are_poisson(self):
        rate, n = 2.0, 20000
        trace.REQUESTS = n
        times = trace.arrival_times("poisson", rate, seed=7)
        gaps = [b - a for a, b in zip([0.0] + times, times)]
        mean_gap = sum(gaps) / n
        sd_gap = (sum((g - mean_gap) ** 2 for g in gaps) / n) ** 0.5
        self.assertAlmostEqual(mean_gap, 1 / rate, delta=0.02)
        self.assertAlmostEqual(sd_gap, mean_gap, delta=0.02)

        counts = [0] * int(times[-1])
        for t in times:
            if t < len(counts):
                counts[int(t)] += 1
        mean = sum(counts) / len(counts)
        variance = sum((c - mean) ** 2 for c in counts) / len(counts)
        self.assertAlmostEqual(mean, rate, delta=0.05)
        self.assertAlmostEqual(variance / mean, 1.0, delta=0.05)


if __name__ == "__main__":
    unittest.main()
