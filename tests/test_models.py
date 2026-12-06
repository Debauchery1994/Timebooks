"""models.next_id: the one ID counter every area uses (CODING_STANDARDS D1, paid off in 1.8)."""
from __future__ import annotations

import unittest

from timecard.models import next_id


class NextIdTests(unittest.TestCase):
    def test_one_more_than_the_highest(self):
        self.assertEqual(next_id("S", ["S00002", "S00009", "S00003"], 5), "S00010")

    def test_first_one(self):
        self.assertEqual(next_id("X", [], 4), "X0001")

    def test_other_prefixes_and_junk_are_ignored(self):
        self.assertEqual(next_id("A", ["A07", "AB9", "B99", "A", "", None, "A1x"], 2), "A08")

    def test_outgrows_its_width(self):
        self.assertEqual(next_id("R", ["R999"], 3), "R1000")

    def test_dict_keys_work(self):
        self.assertEqual(next_id("V", {"V0001": 1, "V0004": 2}, 4), "V0005")


if __name__ == "__main__":
    unittest.main()
