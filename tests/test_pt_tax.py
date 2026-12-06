"""Portugal salary calculator: IRS brackets, IRS Jovem, Social Security, extras."""

from __future__ import annotations

import unittest

from app.services import pt_tax
from app.services.pt_tax import Profile, calculate, profile_from_dict


def line(result, key):
    return next(l["amount"] for l in result["lines"] if l["key"] == key)


class TestPtTax(unittest.TestCase):
    def test_brackets_2026(self):
        b = pt_tax.YEARS[2026]["brackets"]
        # 8342 × 12.5% + 4245 × 15.7% + 2825.91 × 21.2%
        self.assertAlmostEqual(pt_tax.progressive_tax(15412.91, b), 2308.31, places=2)
        self.assertAlmostEqual(pt_tax.progressive_tax(8342, b), 1042.75, places=2)
        self.assertEqual(pt_tax.progressive_tax(0, b), 0)

    def test_employee_no_irs_jovem(self):
        r = calculate(Profile(gross_annual=20000, irs_jovem_year=0))
        self.assertEqual(line(r, "ss"), 2200.0)
        # 20000 − 4587.09 specific deduction = 15412.91 → 2308.31 − 250 deductions
        self.assertEqual(r["steps"]["collectable"], 15412.91)
        self.assertEqual(line(r, "irs"), 2058.31)
        self.assertEqual(r["net_annual"], 15741.69)
        self.assertEqual(r["net_monthly"], round(15741.69 / 14, 2))

    def test_irs_jovem_first_year_pays_only_social_security(self):
        r = calculate(Profile(gross_annual=20000, age=22, irs_jovem_year=1))
        self.assertEqual(line(r, "irs"), 0)
        self.assertEqual(r["net_annual"], 17800.0)
        self.assertEqual(r["effective_rate_pct"], 11.0)

    def test_irs_jovem_cap_55_ias(self):
        r = calculate(Profile(gross_annual=40000, age=22, irs_jovem_year=1))
        self.assertEqual(r["steps"]["irs_jovem_exempt"], 29542.15)
        self.assertEqual(r["steps"]["taxable_gross"], 10457.85)
        self.assertGreater(line(r, "irs"), 0)
        # Exempt income still counts for the rate → more than taxing 5870.76 on its own.
        alone = pt_tax.progressive_tax(r["steps"]["collectable"], pt_tax.YEARS[2026]["brackets"]) - 250
        self.assertGreater(line(r, "irs"), alone)

    def test_irs_jovem_later_years(self):
        self.assertEqual(pt_tax.irs_jovem_pct(1), 1.0)
        self.assertEqual(pt_tax.irs_jovem_pct(4), 0.75)
        self.assertEqual(pt_tax.irs_jovem_pct(7), 0.5)
        self.assertEqual(pt_tax.irs_jovem_pct(10), 0.25)
        self.assertEqual(pt_tax.irs_jovem_pct(11), 0.0)
        y2 = calculate(Profile(gross_annual=30000, irs_jovem_year=2))
        none = calculate(Profile(gross_annual=30000, irs_jovem_year=0))
        self.assertLess(line(y2, "irs"), line(none, "irs"))

    def test_irs_jovem_ignored_over_35(self):
        r = calculate(Profile(gross_annual=20000, age=40, irs_jovem_year=1))
        self.assertGreater(line(r, "irs"), 0)
        self.assertTrue(r["notes"])

    def test_minimum_wage_pays_no_irs(self):
        r = calculate(Profile(gross_annual=920 * 14, irs_jovem_year=0))
        self.assertEqual(line(r, "irs"), 0)

    def test_solidarity_surcharge(self):
        r = calculate(Profile(gross_annual=120000, irs_jovem_year=0))
        collectable = r["steps"]["collectable"]
        self.assertAlmostEqual(r["steps"]["solidarity"], (collectable - 80000) * 0.025, places=2)

    def test_self_employed(self):
        r = calculate(Profile(gross_annual=20000, category="B", irs_jovem_year=0))
        self.assertEqual(line(r, "ss"), round(20000 * 0.7 * 0.214, 2))
        self.assertEqual(r["steps"]["collectable"], 15000.0)
        exempt = calculate(Profile(gross_annual=20000, category="B", irs_jovem_year=0, ss_exempt=True))
        self.assertEqual(line(exempt, "ss"), 0)

    def test_extra_taxes(self):
        r = calculate(Profile(gross_annual=20000, irs_jovem_year=1, extra_taxes=[{"name": "Union", "rate_pct": 1, "fixed_monthly": 10}]))
        self.assertEqual(line(r, "extra"), 320.0)
        self.assertEqual(r["net_annual"], 17800.0 - 320.0)

    def test_profile_validation(self):
        p = profile_from_dict({"gross_annual": "20 000,50", "irs_jovem_year": "1", "age": "22"})
        self.assertEqual(p.gross_annual, 20000.5)
        self.assertEqual(p.collection_deductions, 250.0)
        for bad in ({"gross_annual": "abc"}, {"gross_annual": -1}, {"gross_annual": 1, "year": 1999},
                    {"gross_annual": 1, "category": "C"}, {"gross_annual": 1, "irs_jovem_year": 11}):
            with self.assertRaises(ValueError):
                profile_from_dict(bad)


if __name__ == "__main__":
    unittest.main()
