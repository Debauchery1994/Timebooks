"""1.9: the quarterly estimated tax helper (esttax.py)."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from timecard import dashboard, esttax, money
from timecard.models import AccountEntry, Sale
from test_dashboard import _book

D = Decimal


def _entry(eid: str, d: date, amount: str, memo: str = "", kind: str = money.ESTIMATED_TAX) -> AccountEntry:
    return AccountEntry(eid, d, "A1", kind, D(amount), memo)


class RulesTests(unittest.TestCase):
    def test_se_tax(self):
        self.assertEqual(esttax.se_tax(D("50000"), 2026), D("7064.78"))     # 50,000 x .9235 x .153
        # over the 2026 wage base: 12.4% stops at 184,500, 2.9% doesn't
        self.assertEqual(esttax.se_tax(D("300000"), 2026), D("30912.45"))
        self.assertEqual(esttax.se_tax(D("433"), 2026), D("0"))             # under $400 of SE earnings
        self.assertEqual(esttax.se_tax(D("434"), 2026), D("61.32"))
        self.assertEqual(esttax.se_tax(D("-100"), 2026), D("0"))

    def test_wage_base(self):
        self.assertEqual(esttax.wage_base(2025), (D("176100"), True))
        base, known = esttax.wage_base(2031)
        self.assertEqual((base, known), (esttax.SS_WAGE_BASE[max(esttax.SS_WAGE_BASE)], False))

    def test_income_tax_after_half_se(self):
        self.assertEqual(esttax.income_tax(D("50000"), D("7064.78"), 12.0), D("5576.11"))   # (50,000 - 3,532.39) x 12%
        self.assertEqual(esttax.income_tax(D("100"), D("0"), -5), D("0"))

    def test_due_dates(self):
        self.assertEqual([esttax.due_date(2026, q) for q in (1, 2, 3, 4)],
                         [date(2026, 4, 15), date(2026, 6, 15), date(2026, 9, 15), date(2027, 1, 15)])
        self.assertEqual(esttax.due_date(2025, 2), date(2025, 6, 16))   # June 15, 2025 was a Sunday
        self.assertEqual(esttax.due_date(2028, 1), date(2028, 4, 18))   # Sat 15, then Emancipation Day Mon 17
        self.assertEqual(esttax.due_date(2028, 4), date(2029, 1, 16))   # Jan 15, 2029 is MLK Day
        self.assertEqual(esttax.due_date(2027, 4), date(2028, 1, 18))   # Sat 15, Sun 16, MLK Day Mon 17

    def test_payment_quarter(self):
        self.assertEqual(esttax.payment_quarter(_entry("M1", date(2026, 4, 10), "1", "2026 Q1"), 2026), (2026, 1))
        self.assertEqual(esttax.payment_quarter(_entry("M1", date(2026, 4, 10), "1", "for Q3 2026"), 2026),
                         (2026, 3))
        self.assertEqual(esttax.payment_quarter(_entry("M1", date(2026, 1, 12), "1"), 2026), (2025, 4))
        self.assertEqual(esttax.payment_quarter(_entry("M1", date(2026, 4, 15), "1"), 2026), (2026, 1))
        self.assertEqual(esttax.payment_quarter(_entry("M1", date(2026, 4, 16), "1"), 2026), (2026, 2))
        self.assertEqual(esttax.payment_quarter(_entry("M1", date(2026, 9, 16), "1"), 2026), (2026, 4))
        self.assertEqual(esttax.payment_quarter(_entry("M1", date(2026, 12, 30), "1"), 2026), (2026, 4))


class EstimateTests(unittest.TestCase):
    def setUp(self):
        self.b = _book()
        self.b.company.est_tax_rate = 10.0
        self.b.sales.append(Sale("S9", date(2026, 2, 1), "I9", "Big", D("36500.00")))

    def test_year_over(self):
        e = esttax.estimate(self.b, as_of=date(2027, 2, 1))
        profit = dashboard.money_between(self.b, date(2026, 1, 1), date(2026, 12, 31)).profit
        self.assertFalse(e.projected)
        self.assertEqual((e.profit_so_far, e.profit_year), (profit, profit))
        self.assertEqual(e.se_tax, esttax.se_tax(profit, 2026))
        self.assertEqual(e.income_tax, esttax.income_tax(profit, e.se_tax, 10.0))
        self.assertIsNone(e.safe_harbor)
        self.assertEqual(e.required_year, (e.total_tax * D("0.9")).quantize(D("0.01")))
        self.assertEqual([q.required for q in e.quarters][-1], e.required_year)
        self.assertEqual(e.quarters[0].required, (e.required_year / 4).quantize(D("0.01")))
        self.assertTrue(all(q.profit is not None for q in e.quarters))

    def test_projection_mid_year(self):
        e = esttax.estimate(self.b, as_of=date(2026, 3, 1))   # 60 days in
        self.assertTrue(e.projected)
        so_far = dashboard.money_between(self.b, date(2026, 1, 1), date(2026, 3, 1)).profit
        self.assertEqual(e.profit_so_far, so_far)
        self.assertEqual(e.profit_year, (so_far * 365 / 60).quantize(D("0.01")))
        self.assertIsNone(e.quarters[0].profit)               # Q1 isn't over
        self.assertEqual(e.next_quarter.n, 1)

    def test_last_year_rule_when_smaller(self):
        self.b.company.est_tax_last_year = 4000
        e = esttax.estimate(self.b, as_of=date(2027, 2, 1))
        self.assertEqual(e.safe_harbor, D("4000.00"))
        self.assertEqual(e.required_year, min(e.current_year_rule, D("4000.00")))
        self.b.company.est_tax_110 = True
        self.assertEqual(esttax.estimate(self.b, as_of=date(2027, 2, 1)).safe_harbor, D("4400.00"))

    def test_payments(self):
        self.b.company.est_tax_last_year = 4000          # 1,000 a quarter
        self.b.account_entries += [
            _entry("M1", date(2026, 1, 14), "800"),                       # last year's Q4
            _entry("M2", date(2026, 4, 14), "1000", "2026 Q1"),
            _entry("M3", date(2026, 6, 10), "600"),                       # by date: Q2
            _entry("M4", date(2026, 6, 10), "50", kind="Owner draw"),     # not a tax payment
        ]
        e = esttax.estimate(self.b, as_of=date(2026, 7, 1))
        self.assertEqual([(m.entry_id, q) for m, q in e.payments], [("M2", 1), ("M3", 2)])
        self.assertEqual([(m.entry_id, y, q) for m, y, q in e.other_payments], [("M1", 2025, 4)])
        self.assertEqual(e.paid, D("1600"))
        q1, q2, q3, _q4 = e.quarters
        self.assertEqual((q1.required, q1.paid, q1.to_pay), (D("1000.00"), D("1000"), D("0")))
        self.assertEqual((q2.required, q2.paid, q2.to_pay), (D("2000.00"), D("1600"), D("400.00")))
        self.assertEqual(q3.paid, D("1600"))
        self.assertEqual(e.next_quarter.n, 3)

    def test_loss_means_no_tax(self):
        self.b.sales = []
        e = esttax.estimate(self.b, as_of=date(2027, 2, 1))
        self.assertLess(e.profit_year, 0)
        self.assertEqual((e.total_tax, e.required_year), (D("0"), D("0")))

    def test_before_the_year(self):
        e = esttax.estimate(self.b, as_of=date(2025, 12, 1))
        self.assertEqual((e.profit_so_far, e.profit_year, e.total_tax), (D("0"), D("0"), D("0")))

    def test_payments_stay_out_of_profit(self):
        before = dashboard.money_between(self.b, date(2026, 1, 1), date(2026, 12, 31)).profit
        self.b.account_entries.append(_entry("M2", date(2026, 4, 14), "1000", "2026 Q1"))
        self.assertEqual(dashboard.money_between(self.b, date(2026, 1, 1), date(2026, 12, 31)).profit, before)
        self.assertEqual(money.KINDS[money.ESTIMATED_TAX], -1)

    def test_pdf(self):
        self.b.account_entries += [_entry("M1", date(2026, 1, 14), "800", "A&B <note>"),
                                   _entry("M2", date(2026, 4, 14), "1000", "2026 Q1")]
        with tempfile.TemporaryDirectory() as tmp:
            for i, as_of in enumerate((date(2025, 12, 1), date(2026, 5, 1), date(2027, 2, 1))):
                out = esttax.render(self.b, Path(tmp) / f"e{i}.pdf", as_of)
                self.assertGreater(out.stat().st_size, 1000)


class StorageTests(unittest.TestCase):
    def test_settings_and_payments_round_trip(self):
        from timecard.storage import TimecardBook
        b = _book()
        b.company.est_tax_rate, b.company.est_tax_last_year, b.company.est_tax_110 = 22.0, 5100.5, True
        b.account_entries.append(_entry("M1", date(2026, 4, 14), "1000", "2026 Q1"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.xlsx"
            b.save(path)
            b2 = TimecardBook.load(path)
        co = b2.company
        self.assertEqual((co.est_tax_rate, co.est_tax_last_year, co.est_tax_110), (22.0, 5100.5, True))
        self.assertEqual([(m.kind, m.amount, m.memo) for m in b2.account_entries],
                         [(money.ESTIMATED_TAX, D("1000"), "2026 Q1")])


if __name__ == "__main__":
    unittest.main()
