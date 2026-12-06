"""Recurring entries must hit each month for what they actually cost (yearly != every month)."""

import os
import tempfile

from app.services import instance_service as isvc
from app.services.instance_service import recurring_amount_in_month as amt


def _item(amount, rec, start=None, end=None, next_due=None, **kw):
    return {"amount": amount, "recurrence": rec, "start_date": start, "end_date": end, "next_due": next_due, **kw}


def test_monthly_is_face_value():
    assert amt(_item(50, "monthly"), "2026-03") == 50


def test_yearly_only_in_its_month():
    ins = _item(1200, "yearly", start="2025-06-10")
    assert amt(ins, "2026-06") == 1200
    assert amt(ins, "2026-07") == 0
    assert sum(amt(ins, f"2026-{m:02d}") for m in range(1, 13)) == 1200


def test_yearly_next_due_wins_over_start():
    assert amt(_item(600, "yearly", start="2024-01-01", next_due="2026-09-01"), "2026-09") == 600
    assert amt(_item(600, "yearly", start="2024-01-01", next_due="2026-09-01"), "2026-01") == 0


def test_yearly_without_anchor_is_smoothed():
    assert amt(_item(1200, "yearly"), "2026-02") == 100


def test_weekly_counts_occurrences():
    # 2026-12-01 is a Tuesday; December 2026 has 5 Tuesdays, February 2026 has 4.
    w = _item(50, "weekly", start="2026-01-06")  # a Tuesday
    assert amt(w, "2026-12") == 250
    assert amt(w, "2026-02") == 200


def test_weekly_respects_start_day():
    w = _item(10, "weekly", start="2026-12-20")  # Sunday; Sundays left in Dec: 20, 27
    assert amt(w, "2026-12") == 20


def test_weekly_without_anchor_averages():
    assert round(amt(_item(12, "weekly"), "2026-05"), 6) == round(12 * 52 / 12, 6)


def test_daily_counts_days_in_window():
    assert amt(_item(2, "daily"), "2026-02") == 56
    assert amt(_item(2, "daily", start="2026-02-20"), "2026-02") == 18


def test_ended_or_out_of_window_is_zero():
    assert amt(_item(50, "monthly", ended=True), "2026-01") == 0
    assert amt(_item(50, "monthly", end="2025-12-31"), "2026-01") == 0


def test_month_summary_uses_cash_flow_amounts():
    d = tempfile.mkdtemp()
    fin, logic = os.path.join(d, "f.db"), os.path.join(d, "l.db")
    isvc.init_finance_db(fin)
    isvc.init_logic_db(logic)
    isvc.add_income(fin, "Salary", 2000)
    isvc.add_expense(fin, "Insurance", 1200, recurrence="yearly", start_date="2026-03-15")
    march = isvc.month_summary(fin, logic, "2026-03")
    april = isvc.month_summary(fin, logic, "2026-04")
    assert march["expenses"] == 1200
    assert april["expenses"] == 0
    assert april["extras"] == 2000


def test_category_budget_spend_includes_recurring():
    from app.web.common import _category_spend_month

    d = tempfile.mkdtemp()
    fin = os.path.join(d, "f.db")
    isvc.init_finance_db(fin)
    isvc.add_expense(fin, "Rent", 900, category="Housing")
    spent = _category_spend_month(fin, "2026-05")
    assert spent.get("Housing") == 900
