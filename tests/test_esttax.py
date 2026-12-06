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

    def test_rate_schedules(self):
        self.assertEqual(esttax.bracket_tax(D("12400"), 2026, esttax.SINGLE), D("1240.00"))
        self.assertEqual(esttax.bracket_tax(D("50400"), 2026, esttax.SINGLE), D("5800.00"))   # 1,240 + 12% of 38,000
        self.assertEqual(esttax.bracket_tax(D("24800"), 2026, esttax.JOINT), D("2480.00"))
        self.assertEqual(esttax.bracket_tax(D("17700"), 2026, esttax.HEAD), D("1770.00"))
        self.assertEqual(esttax.bracket_tax(D("0"), 2026, esttax.SINGLE), D("0"))
        # separately: 37% starts at 384,350, not 640,600
        sep = esttax.bracket_tax(D("400000"), 2026, esttax.SEPARATE)
        single = esttax.bracket_tax(D("400000"), 2026, esttax.SINGLE)
        self.assertEqual(sep - single, ((D("400000") - D("384350")) * D("0.02")).quantize(D("0.01")))
        self.assertEqual(esttax.bracket_tax(D("11925"), 2025, esttax.SINGLE), D("1192.50"))
        self.assertEqual(esttax.bracket_tax(D("100"), 2026, "Bogus"), D("10.00"))      # unknown status = single
        for year in esttax.BRACKETS:   # every table rises and has six stops
            for status, tops in esttax.BRACKETS[year].items():
                self.assertEqual(len(tops), 6, (year, status))
                self.assertEqual(list(tops), sorted(tops), (year, status))

    def test_qbi_phase_out(self):
        # below the threshold: 20%, but never more than 20% of taxable income
        self.assertEqual(esttax.qbi_deduction(D("50000"), D("100000"), 2026, esttax.SINGLE), D("10000.00"))
        self.assertEqual(esttax.qbi_deduction(D("50000"), D("30000"), 2026, esttax.SINGLE), D("6000.00"))
        # halfway through the 2026 single range (201,750 + 37,500): half of 20%
        self.assertEqual(esttax.qbi_deduction(D("200000"), D("239250"), 2026, esttax.SINGLE), D("20000.00"))
        # past the range: only the 2026 $400 minimum; none in 2025; none under $1,000 of income
        self.assertEqual(esttax.qbi_deduction(D("300000"), D("300000"), 2026, esttax.SINGLE), D("400"))
        self.assertEqual(esttax.qbi_deduction(D("300000"), D("300000"), 2025, esttax.SINGLE), D("0"))
        self.assertEqual(esttax.qbi_deduction(D("900"), D("300000"), 2026, esttax.SINGLE), D("0"))
        # joint: threshold 403,500, range 150,000; 46,500 over = 31% phased out of 40,000
        self.assertEqual(esttax.qbi_deduction(D("200000"), D("450000"), 2026, esttax.JOINT), D("27600.00"))
        self.assertEqual(esttax.qbi_deduction(D("1000"), D("0"), 2026, esttax.SINGLE), D("0"))

    def test_additional_medicare(self):
        self.assertEqual(esttax.additional_medicare(D("200000"), esttax.SINGLE), D("0"))   # 184,700 of earnings
        self.assertEqual(esttax.additional_medicare(D("400000"), esttax.SINGLE), D("1524.60"))
        self.assertEqual(esttax.additional_medicare(D("400000"), esttax.JOINT), D("1074.60"))
        self.assertEqual(esttax.additional_medicare(D("400000"), esttax.SEPARATE), D("2199.60"))

    def test_worked_examples(self):
        # 2026, single, 60,000 profit: SE 8,477.73; AGI 55,761.13; QBI capped at 20% of 39,661.13
        h = esttax.household_tax(2026, esttax.SINGLE, D("60000"))
        self.assertEqual((h.se_tax, h.agi, h.qbi_deduction, h.taxable, h.bracket_tax, h.total),
                         (D("8477.73"), D("55761.13"), D("7932.23"), D("31728.90"), D("3559.47"), D("12037.20")))
        self.assertEqual(h.marginal_rate, D("0.12"))
        # 2026, joint, 250,000 profit + 80,000 other income; SE over the wage base
        h = esttax.household_tax(2026, esttax.JOINT, D("250000"), other_income=D("80000"), withholding=D("9000"))
        self.assertEqual((h.se_tax, h.additional_medicare, h.agi, h.qbi_deduction, h.taxable, h.bracket_tax),
                         (D("29573.38"), D("0"), D("315213.31"), D("47042.66"), D("235970.65"), D("41828.96")))
        self.assertEqual(h.total, D("71402.34"))
        # 2026, single, 300,000: partly phased-out QBI, Additional Medicare, 35% bracket
        h = esttax.household_tax(2026, esttax.SINGLE, D("300000"))
        self.assertEqual((h.se_tax, h.additional_medicare, h.qbi_deduction, h.taxable, h.bracket_tax, h.total),
                         (D("30912.45"), D("693.45"), D("6302.63"), D("262141.14"), D("60518.65"), D("92124.55")))
        # 2026, single, 400,000: QBI only the $400 minimum
        h = esttax.household_tax(2026, esttax.SINGLE, D("400000"))
        self.assertEqual((h.qbi_deduction, h.taxable, h.bracket_tax, h.total),
                         (D("400"), D("366704.70"), D("97115.90"), D("132231.10")))
        # 2025, head of household, 50,000
        h = esttax.household_tax(2025, esttax.HEAD, D("50000"))
        self.assertEqual((h.se_tax, h.qbi_deduction, h.taxable, h.bracket_tax, h.total),
                         (D("7064.78"), D("4568.52"), D("18274.09"), D("1852.89"), D("8917.67")))

    def test_deductions_credits_and_losses(self):
        base = esttax.household_tax(2026, esttax.SINGLE, D("60000"))
        small = esttax.household_tax(2026, esttax.SINGLE, D("60000"), deductions=D("10000"))   # less than standard
        self.assertEqual((small.deduction, small.standard), (D("16100"), True))
        big = esttax.household_tax(2026, esttax.SINGLE, D("60000"), deductions=D("20000"))
        self.assertEqual((big.deduction, big.standard), (D("20000"), False))
        self.assertLess(big.bracket_tax, base.bracket_tax)
        credited = esttax.household_tax(2026, esttax.SINGLE, D("60000"), credits=D("5000"))
        self.assertEqual((credited.income_tax, credited.total), (D("0"), credited.se_tax))   # not below zero
        # a business loss lowers the household's income but has no SE tax
        loss = esttax.household_tax(2026, esttax.JOINT, D("-10000"), other_income=D("90000"))
        self.assertEqual((loss.se_tax, loss.qbi_deduction, loss.agi), (D("0"), D("0"), D("80000")))
        self.assertEqual(loss.taxable, D("47800"))

    def test_unknown_year_uses_latest(self):
        h = esttax.household_tax(2031, esttax.SINGLE, D("60000"))
        self.assertEqual((h.tables_year, h.tables_known), (max(esttax.BRACKETS), False))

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
        self.b.sales.append(Sale("S9", date(2026, 2, 1), "I9", "Big", D("36500.00")))

    def test_year_over(self):
        e = esttax.estimate(self.b, as_of=date(2027, 2, 1))
        profit = dashboard.money_between(self.b, date(2026, 1, 1), date(2026, 12, 31)).profit
        self.assertFalse(e.projected)
        self.assertEqual((e.profit_so_far, e.profit_year), (profit, profit))
        self.assertEqual(e.tax.total, esttax.household_tax(2026, esttax.SINGLE, profit).total)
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

    def test_settings_feed_the_household(self):
        co = self.b.company
        co.est_tax_filing_status, co.est_tax_other_income, co.est_tax_withholding = esttax.JOINT, 50000.0, 4000.0
        co.est_tax_deductions, co.est_tax_credits = 0.0, 1000.0
        e = esttax.estimate(self.b, as_of=date(2027, 2, 1))
        h = esttax.household_tax(2026, esttax.JOINT, e.profit_year, D("50000"), credits=D("1000"),
                                 withholding=D("4000"))
        self.assertEqual(e.tax, h)
        self.assertEqual(e.required_year, (e.total_tax * D("0.9")).quantize(D("0.01")) - D("4000"))

    def test_withholding_lowers_payments_and_1000_rule(self):
        co = self.b.company
        e = esttax.estimate(self.b, as_of=date(2027, 2, 1))
        full = e.required_year
        co.est_tax_withholding = 2000.0
        self.assertEqual(esttax.estimate(self.b, as_of=date(2027, 2, 1)).required_year, full - D("2000"))
        co.est_tax_withholding = float(e.total_tax) - 999     # 999 left to pay: none required
        e2 = esttax.estimate(self.b, as_of=date(2027, 2, 1))
        self.assertTrue(e2.under_minimum)
        self.assertEqual((e2.required_year, e2.quarters[3].required), (D("0"), D("0")))
        co.est_tax_withholding = float(e.total_tax) - 1000
        self.assertFalse(esttax.estimate(self.b, as_of=date(2027, 2, 1)).under_minimum)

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
        co = b.company
        co.est_tax_filing_status, co.est_tax_other_income, co.est_tax_withholding = esttax.HEAD, 40000.0, 3100.0
        co.est_tax_deductions, co.est_tax_credits = 30000.0, 2200.0
        co.est_tax_last_year, co.est_tax_110 = 5100.5, True
        b.account_entries.append(_entry("M1", date(2026, 4, 14), "1000", "2026 Q1"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.xlsx"
            b.save(path)
            b2 = TimecardBook.load(path)
        co = b2.company
        self.assertEqual((co.est_tax_filing_status, co.est_tax_other_income, co.est_tax_withholding,
                          co.est_tax_deductions, co.est_tax_credits, co.est_tax_last_year, co.est_tax_110),
                         (esttax.HEAD, 40000.0, 3100.0, 30000.0, 2200.0, 5100.5, True))
        self.assertEqual([(m.kind, m.amount, m.memo) for m in b2.account_entries],
                         [(money.ESTIMATED_TAX, D("1000"), "2026 Q1")])


if __name__ == "__main__":
    unittest.main()
