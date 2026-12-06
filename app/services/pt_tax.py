"""
Portuguese income tax calculator: gross annual income → what you keep after IRS and Social Security.

Pure functions, no database. The rules for each tax year live in ``YEARS``; to support a new year
(or a mid-year rate change), add one entry there — nothing else needs to change.

What it covers
--------------
* Category A (employee, "trabalho dependente") and Category B in the simplified regime
  ("recibos verdes", coefficient 0.75 for services).
* Social Security: 11% for employees; 21.4% on 70% of income for self-employed (optionally exempt,
  e.g. in the first 12 months of activity).
* IRS with the art. 68 CIRS brackets, the specific deduction (art. 25), deductions from the tax
  (deduções à coleta) and the solidarity surcharge (art. 68-A).
* IRS Jovem (art. 12-B, 2025 regime): 100% / 75% / 50% / 25% of income exempt in years 1 / 2-4 /
  5-7 / 8-10, capped at 55 × IAS, up to age 35. The exempt income still counts when picking the
  rate applied to the rest ("englobamento para determinação da taxa").
* Mínimo de existência (art. 70), simplified: for low incomes, IRS can't leave you with less
  than the reference value.
* Any extra taxes (a % of gross and/or a fixed monthly amount) on top.

It computes the **final annual tax** (what the IRS settlement ends up being), not the monthly
withholding (retenção na fonte), which only approximates it. Single taxpayer, no dependants.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --------------------------------------------------------------------------------------------
# Rules per tax year
# --------------------------------------------------------------------------------------------

YEARS: dict[int, dict] = {
    2025: {
        "label": "2025 (Lei 55-A/2025)",
        "ias": 522.50,
        "min_wage": 870.0,
        # (upper limit of the bracket, rate); the last limit is None = no upper limit.
        "brackets": [
            (8059, 0.125), (12160, 0.16), (17233, 0.215), (22306, 0.244), (28400, 0.314),
            (41629, 0.349), (44987, 0.431), (83696, 0.446), (None, 0.48),
        ],
    },
    2026: {
        "label": "2026 (OE 2026, Lei 73-A/2025)",
        "ias": 537.13,
        "min_wage": 920.0,
        "brackets": [
            (8342, 0.125), (12587, 0.157), (17838, 0.212), (23089, 0.241), (29397, 0.311),
            (43090, 0.349), (46566, 0.431), (86634, 0.446), (None, 0.48),
        ],
    },
}
DEFAULT_YEAR = 2026

SOLIDARITY = [(80000, 250000, 0.025), (250000, None, 0.05)]  # art. 68-A
SS_EMPLOYEE = 0.11
SS_SELF_EMPLOYED = 0.214
SS_SELF_EMPLOYED_BASE = 0.70  # relevant income = 70% of services income
CAT_B_COEFFICIENT = 0.75  # simplified regime, professional services
SPECIFIC_DEDUCTION_IAS = 8.54  # Cat. A: max(8.54 × IAS, Social Security paid)
IRS_JOVEM_CAP_IAS = 55
IRS_JOVEM_MAX_AGE = 35
DEFAULT_COLLECTION_DEDUCTIONS = 250.0  # despesas gerais familiares — almost everyone reaches it


def irs_jovem_pct(year_of_benefit: int) -> float:
    """Exempt share for the n-th year of IRS Jovem (0 = not using it)."""
    n = int(year_of_benefit or 0)
    if n <= 0 or n > 10:
        return 0.0
    if n == 1:
        return 1.0
    if n <= 4:
        return 0.75
    if n <= 7:
        return 0.50
    return 0.25


# --------------------------------------------------------------------------------------------
# Calculation
# --------------------------------------------------------------------------------------------


@dataclass
class Profile:
    gross_annual: float
    year: int = DEFAULT_YEAR
    category: str = "A"  # "A" employee, "B" self-employed (simplified regime)
    age: int | None = None
    irs_jovem_year: int = 0  # 0 = not using IRS Jovem; 1..10 = year of the benefit
    collection_deductions: float = DEFAULT_COLLECTION_DEDUCTIONS  # deduções à coleta (€ off the tax)
    ss_exempt: bool = False  # Cat. B: Social Security exemption (first 12 months)
    payments_per_year: int = 14  # salary paid in 14 (with holiday/Christmas) or 12 instalments
    extra_taxes: list[dict] = field(default_factory=list)  # [{name, rate_pct, fixed_monthly}]


def _r(x: float) -> float:
    return round(float(x) + 0.0, 2)


def progressive_tax(income: float, brackets: list[tuple]) -> float:
    """Tax on ``income`` slicing it through the brackets."""
    tax, lower = 0.0, 0.0
    for upper, rate in brackets:
        if income <= lower:
            break
        top = income if upper is None else min(income, upper)
        tax += (top - lower) * rate
        if upper is None:
            break
        lower = upper
    return tax


def marginal_rate(income: float, brackets: list[tuple]) -> float:
    for upper, rate in brackets:
        if upper is None or income <= upper:
            return rate
    return brackets[-1][1]


def solidarity_surcharge(income: float) -> float:
    total = 0.0
    for lo, hi, rate in SOLIDARITY:
        if income > lo:
            total += ((income if hi is None else min(income, hi)) - lo) * rate
    return total


def _num(v, label: str, *, minimum: float = 0.0) -> float:
    try:
        n = float(str(v).strip().replace(" ", "").replace(",", ".")) if v not in (None, "") else 0.0
    except ValueError as exc:
        raise ValueError(f"{label} must be a number.") from exc
    if n != n or n in (float("inf"), float("-inf")):
        raise ValueError(f"{label} must be a number.")
    if n < minimum:
        raise ValueError(f"{label} can't be negative.")
    return n


def profile_from_dict(d: dict) -> Profile:
    """Build a Profile from user input (JSON body / form), validating every field."""
    year = int(_num(d.get("year") or DEFAULT_YEAR, "Tax year"))
    if year not in YEARS:
        raise ValueError(f"Tax year {year} isn't supported (available: {', '.join(map(str, sorted(YEARS)))}).")
    category = str(d.get("category") or "A").upper()
    if category not in ("A", "B"):
        raise ValueError("Category must be A (employee) or B (self-employed).")
    age = d.get("age")
    age = int(_num(age, "Age")) if age not in (None, "") else None
    jy = int(_num(d.get("irs_jovem_year") or 0, "IRS Jovem year"))
    if jy > 10:
        raise ValueError("IRS Jovem lasts 10 years at most.")
    ppy = int(_num(d.get("payments_per_year") or 14, "Payments per year"))
    if ppy not in (12, 14):
        raise ValueError("Payments per year must be 12 or 14.")
    cd = d.get("collection_deductions")
    extras = []
    for e in d.get("extra_taxes") or []:
        extras.append({
            "name": str(e.get("name") or "Extra tax")[:120],
            "rate_pct": _num(e.get("rate_pct"), "Extra tax rate"),
            "fixed_monthly": _num(e.get("fixed_monthly"), "Extra tax fixed amount"),
        })
    return Profile(
        gross_annual=_num(d.get("gross_annual"), "Gross annual income"),
        year=year,
        category=category,
        age=age,
        irs_jovem_year=jy,
        collection_deductions=DEFAULT_COLLECTION_DEDUCTIONS if cd in (None, "") else _num(cd, "Deductions"),
        ss_exempt=bool(d.get("ss_exempt")),
        payments_per_year=ppy,
        extra_taxes=extras,
    )


def calculate(p: Profile) -> dict:
    """Return the full breakdown: every intermediate step plus the net result."""
    if p.year not in YEARS:
        raise ValueError(f"Tax year {p.year} isn't supported.")
    rules = YEARS[p.year]
    ias = rules["ias"]
    brackets = rules["brackets"]
    gross = max(0.0, float(p.gross_annual))
    notes: list[str] = []

    # --- Social Security -------------------------------------------------------------------
    if p.category == "A":
        ss_base, ss_rate = gross, SS_EMPLOYEE
    else:
        ss_base, ss_rate = gross * SS_SELF_EMPLOYED_BASE, (0.0 if p.ss_exempt else SS_SELF_EMPLOYED)
        if p.ss_exempt:
            notes.append("Social Security: exempt (first 12 months as self-employed).")
    ss = ss_base * ss_rate

    # --- IRS Jovem -------------------------------------------------------------------------
    jovem_pct = irs_jovem_pct(p.irs_jovem_year)
    if jovem_pct and p.age is not None and p.age > IRS_JOVEM_MAX_AGE:
        notes.append(f"IRS Jovem ignored: it's only for people up to {IRS_JOVEM_MAX_AGE}.")
        jovem_pct = 0.0
    jovem_cap = IRS_JOVEM_CAP_IAS * ias
    exempt = min(gross * jovem_pct, jovem_cap) if jovem_pct else 0.0
    if jovem_pct and gross * jovem_pct > jovem_cap:
        notes.append(f"IRS Jovem exemption capped at 55 × IAS = {jovem_cap:,.2f} €.")
    taxable_gross = gross - exempt

    # --- Taxable income (rendimento coletável) ---------------------------------------------
    if p.category == "A":
        specific_deduction = max(SPECIFIC_DEDUCTION_IAS * ias, ss)
        # The deduction can't go beyond the income it is taken from.
        applied_deduction = min(specific_deduction, taxable_gross)
        collectable = taxable_gross - applied_deduction
        exempt_collectable = exempt  # exempt income, as counted for the rate
    else:
        specific_deduction = 0.0
        applied_deduction = taxable_gross * (1 - CAT_B_COEFFICIENT)
        collectable = taxable_gross * CAT_B_COEFFICIENT
        exempt_collectable = exempt * CAT_B_COEFFICIENT

    # --- IRS -------------------------------------------------------------------------------
    rate_base = collectable + exempt_collectable  # exempt income counts for choosing the rate
    avg_rate = progressive_tax(rate_base, brackets) / rate_base if rate_base > 0 else 0.0
    irs_gross = collectable * avg_rate  # imposto (coleta) on the non-exempt part only
    irs_after_deductions = max(0.0, irs_gross - p.collection_deductions)

    # Mínimo de existência (simplified): IRS can't leave you below the reference value.
    reference = max(14 * rules["min_wage"], 1.5 * 14 * ias)
    minimum_applies = gross <= 2.2 * 14 * ias
    irs = irs_after_deductions
    if minimum_applies and gross - irs < reference:
        irs = max(0.0, gross - reference)
        if irs < irs_after_deductions:
            notes.append(f"Mínimo de existência: IRS reduced so you keep at least {reference:,.2f} €.")

    surcharge = solidarity_surcharge(collectable)

    # --- Extra taxes -----------------------------------------------------------------------
    extras = []
    for e in p.extra_taxes:
        amt = gross * float(e.get("rate_pct") or 0) / 100 + float(e.get("fixed_monthly") or 0) * 12
        extras.append({"name": e.get("name") or "Extra tax", "amount": _r(amt)})
    extras_total = sum(e["amount"] for e in extras)

    total = ss + irs + surcharge + extras_total
    net = gross - total
    ppy = p.payments_per_year

    lines = [
        {"key": "ss", "name": "Social Security", "amount": _r(ss),
         "detail": f"{ss_rate * 100:g}% of {_r(ss_base):,.2f} €"},
        {"key": "irs", "name": "IRS", "amount": _r(irs),
         "detail": f"{avg_rate * 100:.2f}% average rate on {_r(collectable):,.2f} € taxable"},
    ]
    if surcharge:
        lines.append({"key": "solidarity", "name": "Solidarity surcharge", "amount": _r(surcharge),
                      "detail": "2.5% over 80 000 €, 5% over 250 000 €"})
    for e in extras:
        lines.append({"key": "extra", "name": e["name"], "amount": e["amount"], "detail": "extra tax"})

    return {
        "year": p.year,
        "year_label": rules["label"],
        "category": p.category,
        "gross_annual": _r(gross),
        "lines": lines,
        "total_tax": _r(total),
        "net_annual": _r(net),
        "net_monthly": _r(net / ppy),
        "net_monthly_12": _r(net / 12),
        "gross_monthly": _r(gross / ppy),
        "payments_per_year": ppy,
        "effective_rate_pct": round(total / gross * 100, 2) if gross else 0.0,
        "marginal_irs_rate_pct": round(marginal_rate(rate_base, brackets) * 100, 2) if collectable > 0 else 0.0,
        "steps": {
            "social_security": _r(ss),
            "irs_jovem_pct": jovem_pct * 100,
            "irs_jovem_cap": _r(jovem_cap),
            "irs_jovem_exempt": _r(exempt),
            "taxable_gross": _r(taxable_gross),
            "specific_deduction": _r(applied_deduction),
            "collectable": _r(collectable),
            "rate_base": _r(rate_base),
            "average_rate_pct": round(avg_rate * 100, 4),
            "irs_before_deductions": _r(irs_gross),
            "collection_deductions": _r(min(p.collection_deductions, irs_gross)),
            "irs": _r(irs),
            "solidarity": _r(surcharge),
            "minimum_reference": _r(reference),
        },
        "notes": notes,
    }


def options() -> dict:
    """Static choices for the UI."""
    return {
        "years": [{"year": y, "label": YEARS[y]["label"]} for y in sorted(YEARS, reverse=True)],
        "default_year": DEFAULT_YEAR,
        "irs_jovem_max_age": IRS_JOVEM_MAX_AGE,
        "default_collection_deductions": DEFAULT_COLLECTION_DEDUCTIONS,
    }
