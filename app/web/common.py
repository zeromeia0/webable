"""
Shared helpers for the route modules: templates, auth guards, formatting and the data
loaders several pages use. Route handlers live in ``app/routes/``.
"""

import json
import logging
import os
import sys

from datetime import date, datetime
from pathlib import Path

from fastapi import HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import DATA_ROOT, engine
from app.models import CategoryBudget, DatabaseInstance, FinanceAuditLog, JobRun, MotherInsightEvent, User
from app.services import (
    bank_balance_link,
    currency_service,
    dashboard_metrics,
    db_safety,
    document_service,
    expense_panel,
    export_naming,
    instance_service,
    net_worth_service,
    projection_finance,
    spending_report,
    tax_service,
    workspace_service,
)

log = logging.getLogger("webable")
_APP_DIR = Path(__file__).resolve().parent.parent  # app/
_STATIC_DIR = _APP_DIR / "static"
_TEMPLATE_DIR = _APP_DIR / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))
# The "Restart server" button rebuilds the Docker deployment; the frozen Windows desktop app has no Docker.
templates.env.globals["restart_button_available"] = not getattr(sys, "frozen", False)
# Pages use the locally built Tailwind CSS (`make css`) when it exists, else the Tailwind CDN.
# The generate_exe button only appears on the computer that runs the release helper (the one with the VM).
templates.env.globals["release_helper_online"] = lambda: _release_helper_online()
templates.env.globals["tailwind_local"] = lambda: (_STATIC_DIR / "css" / "tailwind.css").is_file()


def _release_helper_online() -> bool:
    from app.services import release_build_service

    return release_build_service.helper_online()


# Uploads are read fully into memory, so cap them (override with WEBABLE_MAX_UPLOAD_MB).
MAX_UPLOAD_BYTES = int(float(os.environ.get("WEBABLE_MAX_UPLOAD_MB", "25")) * 1024 * 1024)


async def read_upload_capped(file: UploadFile, limit: int | None = None) -> bytes:
    """Read an upload, refusing anything larger than ``limit`` bytes without buffering all of it."""
    limit = MAX_UPLOAD_BYTES if limit is None else limit
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=413, detail=f"File is too large (limit {limit // (1024 * 1024)} MB).")
        chunks.append(chunk)
    return b"".join(chunks)
ROOT = DATA_ROOT


def ensure_schema_updates():
    """Backward-compatible alias; prefer db_safety.migrate_app_schema."""
    db_safety.migrate_app_schema(engine)


def slugify(name: str) -> str:
    return "".join(c.lower() if c.isalnum() else "_" for c in name).strip("_") or "db"


def money(value: float, currency: str = "EUR") -> str:
    return f"{currency or 'EUR'} {float(value):,.2f}"


def ws_currency(inst: DatabaseInstance | None) -> str:
    return currency_service.workspace_currency(getattr(inst, "currency", None) if inst else None)


def download_response(content: bytes, media_type: str, filename: str) -> Response:
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": export_naming.content_disposition(filename)},
    )


def humanize_delta(dt: datetime | None) -> str:
    if not dt:
        return "Never"
    delta = datetime.utcnow() - dt
    s = int(delta.total_seconds())
    if s < 60:
        return f"{s}s ago"
    if s < 3600:
        return f"{s // 60}m ago"
    if s < 86400:
        return f"{s // 3600}h ago"
    return f"{s // 86400}d ago"


PASSWORD_PAGE = "/account/password"


def require_user(request: Request, db: Session) -> User:
    user = current_user(request, db)
    if not user:
        raise HTTPException(status_code=401)
    if user.must_change_password:
        # Nothing else is reachable until a publicly known default password is replaced.
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            raise HTTPException(status_code=303, headers={"Location": PASSWORD_PAGE})
        raise HTTPException(status_code=403, detail="Change your password first.")
    return user


def require_admin(request: Request, db: Session) -> User:
    """Server-level actions (restart, update, release builds) are for the owner account only."""
    user = require_user(request, db)
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Only the owner account can do this.")
    return user


def require_instance(db: Session, user: User, instance_id: int, action: str = "read") -> DatabaseInstance:
    inst, _member = workspace_service.require_workspace(db, user, instance_id, action)
    return inst


def load_completed_range_projection(db: Session, user: User, instance_id: int, job_id: int) -> tuple[DatabaseInstance, JobRun, list[dict]]:
    inst = require_instance(db, user, instance_id)
    job = db.query(JobRun).filter(JobRun.id == job_id, JobRun.instance_id == inst.id).first()
    if not job or job.job_type != "calculate_range" or job.status != "done":
        raise HTTPException(status_code=404, detail="Projection job not found or not completed.")
    rows = projection_finance.parse_projection_rows(parse_metrics(job.metrics_json))
    if not rows:
        raise HTTPException(status_code=404, detail="No valid projection series for this job.")
    return inst, job, rows


def load_latest_completed_range_projection(db: Session, user: User, instance_id: int) -> tuple[DatabaseInstance, JobRun, list[dict]]:
    inst = require_instance(db, user, instance_id)
    job = (
        db.query(JobRun)
        .filter(
            JobRun.instance_id == inst.id,
            JobRun.job_type == "calculate_range",
            JobRun.status == "done",
        )
        .order_by(JobRun.started_at.desc())
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="No completed long-range projection found for this workspace.")
    rows = projection_finance.parse_projection_rows(parse_metrics(job.metrics_json))
    if not rows:
        raise HTTPException(status_code=404, detail="No valid projection series for this job.")
    return inst, job, rows


def reports_range_label(preset: str | None, start_d: date | None, end_d: date | None) -> str:
    if start_d and end_d:
        return f"{start_d.isoformat()} — {end_d.isoformat()}"
    if preset and str(preset).strip():
        p = str(preset).replace("_", " ").strip()
        return p[:1].upper() + p[1:] if p else "Preset range"
    return "All time"


def pdf_currency_context(
    display_currency: str | None, base_currency: str = "EUR"
) -> tuple[str, dict[str, float], str | None]:
    """
    EUR workspaces keep the optional display conversion. Other workspaces are always rendered in
    their own currency with an identity rate (amounts are never converted across currencies).
    """
    base = currency_service.workspace_currency(base_currency)
    if base != "EUR":
        return base, {base: 1.0}, currency_service.NO_CONVERSION_MARKER
    currency_service.ensure_fresh_rates(ROOT)
    st = currency_service.rates_public_dict(ROOT)
    cur = currency_service.normalize_currency(display_currency)
    rates = {k: float(v) for k, v in (st.get("rates") or {}).items()}
    return cur, rates, st.get("updated_at")


def build_monthly_output(metrics: dict, show_iefp: bool, currency: str = "EUR") -> dict:
    def money(v):
        return globals()["money"](v, currency)

    savings = float(metrics.get("estimated_savings", 0))
    income_items = metrics.get("income_items") or []
    expense_items = metrics.get("expense_items") or []
    recurring_inc = float(metrics.get("extras", 0))
    recurring_exp = float(metrics.get("expenses", 0))
    oneoff_inc = float(metrics.get("oneoff_income_total", 0))
    oneoff_exp = float(metrics.get("oneoff_expense_total", 0))
    iefp_v = float(metrics.get("iefp", 0))
    total_in = float(metrics.get("total_before_expenses", 0))
    month_key = str(metrics.get("month", ""))

    income_lines = [
        f"{i['name']}: {money(i['amount'])}/month · {i.get('recurrence', 'monthly')}"
        for i in income_items
    ] or ["No recurring income added yet."]
    expense_lines = [
        f"{i['name']}: {money(i['amount'])}/month · {i.get('recurrence', 'monthly')}"
        for i in expense_items
    ] or ["No recurring expenses added yet."]

    if show_iefp and iefp_v > 0:
        income_lines.insert(0, f"Legacy IEFP income (this month): {money(iefp_v)}")

    oneoff_rows = []
    for o in metrics.get("oneoff_transactions") or []:
        amt = abs(float(o.get("amount") or 0))
        is_inc = str(o.get("txn_type", "expense")).lower() == "income"
        signed = amt if is_inc else -amt
        oneoff_rows.append(
            {
                "date": str(o.get("date", "")),
                "description": str(o.get("name", "")),
                "category": str(o.get("category", "")),
                "signed_eur": round(signed, 2),
                "txn_type": "income" if is_inc else "expense",
            }
        )

    month_breakdown = {
        "month": month_key,
        "recurring_income": [
            {"name": i["name"], "amount_eur": round(float(i["amount"]), 2), "recurrence": i.get("recurrence", "monthly")}
            for i in income_items
        ],
        "recurring_expense": [
            {"name": i["name"], "amount_eur": round(float(i["amount"]), 2), "recurrence": i.get("recurrence", "monthly")}
            for i in expense_items
        ],
        "oneoff_rows": oneoff_rows,
    }

    oneoff_net = float(metrics.get("oneoff_net", oneoff_inc - oneoff_exp))
    taxes = metrics.get("taxes") or {}
    tax_total = float(metrics.get("taxes_total", 0) or 0)
    tax_cards = []
    tax_sections = []
    if taxes.get("lines"):
        income_after = float(metrics.get("income_after_tax", total_in - tax_total))
        savings_pre = float(metrics.get("estimated_savings_pre_tax", savings + tax_total))
        tax_cards = [
            {"label": "Income before tax", "value": money(total_in), "value_eur": round(total_in, 2), "tone": "info"},
            {
                "label": f"Taxes ({taxes.get('effective_rate_pct', 0):g}% effective)",
                "value": money(tax_total),
                "value_eur": round(tax_total, 2),
                "tone": "negative",
            },
            {"label": "Income after tax", "value": money(income_after), "value_eur": round(income_after, 2), "tone": "positive"},
            {
                "label": "Net savings before tax",
                "value": money(savings_pre),
                "value_eur": round(savings_pre, 2),
                "tone": "positive" if savings_pre >= 0 else "negative",
            },
        ]
        tax_sections = [
            {
                "title": "Taxes",
                "items": [
                    f"{l['name']} ("
                    + " + ".join(
                        ([f"{l['rate_pct']:g}%"] if l["rate_pct"] else []) + ([f"{money(l['fixed_monthly'])} fixed"] if l["fixed_monthly"] else [])
                    )
                    + f"): {money(l['amount'])} on {', '.join(l.get('incomes') or [])} ({money(l['base'])})"
                    for l in taxes["lines"]
                ]
                + [f"Total: {money(tax_total)} — income {money(total_in)} before tax → {money(income_after)} after tax"],
            }
        ]

    return {
        "cards": [
            {
                "label": "Estimated net savings" + (" (after tax)" if tax_cards else ""),
                "value": money(savings),
                "value_eur": round(savings, 2),
                "tone": "positive" if savings >= 0 else "negative",
            },
            {
                "label": "Total inflows (month)",
                "value": money(total_in),
                "value_eur": round(total_in, 2),
                "tone": "info",
            },
            {
                "label": "Recurring expenses",
                "value": money(recurring_exp),
                "value_eur": round(recurring_exp, 2),
                "tone": "negative",
            },
            {
                "label": "One-time income (month)",
                "value": money(oneoff_inc),
                "value_eur": round(oneoff_inc, 2),
                "tone": "positive",
            },
            {
                "label": "One-time expenses (month)",
                "value": money(oneoff_exp),
                "value_eur": round(oneoff_exp, 2),
                "tone": "negative",
            },
            {
                "label": "One-time net (income − expenses)",
                "value": money(oneoff_net),
                "value_eur": round(oneoff_net, 2),
                "tone": "positive" if oneoff_net >= 0 else "negative",
            },
        ]
        + tax_cards,
        "sections": tax_sections
        + [
            {"title": "Recurring income", "items": income_lines},
            {"title": "Recurring expenses", "items": expense_lines},
            {
                "title": "One-time transactions (" + month_key + ")",
                "items": [
                    f"{r['date']} · {r['description']} · {r['category']} · "
                    + (money(r["signed_eur"]) if r["signed_eur"] >= 0 else "(" + money(abs(r["signed_eur"])) + ")")
                    for r in oneoff_rows
                ]
                or ["No one-time transactions in this month."],
            },
            {
                "title": "Net result",
                "items": [
                    ("Positive month" if savings >= 0 else "Negative month")
                    + f" — net savings {money(savings)}"
                    + (f" after {money(tax_total)} tax" if tax_cards else ""),
                    f"Recurring income: {money(recurring_inc)} · One-time income: {money(oneoff_inc)}",
                    f"Recurring expenses: {money(recurring_exp)} · One-time expenses: {money(oneoff_exp)}",
                ],
            },
        ],
        "bars": [],
        "month_breakdown": month_breakdown,
        "recommendation": "Great month. Keep building savings." if savings >= 0 else "Review recurring and one-time spending to improve your monthly balance.",
    }


def build_projection_output(rows: list[dict], currency: str = "EUR") -> dict:
    def money(v):
        return globals()["money"](v, currency)

    if not rows:
        return {"cards": [], "sections": [], "bars": [], "recommendation": "Run a projection to see long-term trends."}
    savings = [float(r.get("estimated_savings", 0)) for r in rows]
    months = [r.get("month", "-") for r in rows]
    acc = float(rows[-1].get("accumulated", 0))
    best = max(range(len(savings)), key=lambda i: savings[i])
    worst = min(range(len(savings)), key=lambda i: savings[i])
    total_tax = round(sum(float(r.get("taxes_total", 0) or 0) for r in rows), 2)
    gross_in = round(sum(float(r.get("income_pre_tax", r.get("total_before_expenses", 0)) or 0) for r in rows), 2)
    acc_pre = round(acc + total_tax, 2)
    tax_cards = []
    tax_items = []
    if total_tax > 0:
        tax_cards = [
            {"label": "Accumulated savings before tax", "value": money(acc_pre), "value_eur": acc_pre, "tone": "positive" if acc_pre >= 0 else "negative"},
            {"label": "Total taxes over the period", "value": money(total_tax), "value_eur": total_tax, "tone": "negative"},
            {
                "label": "Income before → after tax",
                "value": f"{money(gross_in)} → {money(gross_in - total_tax)}",
                "tone": "info",
            },
        ]
        tax_items = [
            f"Income before tax: {money(gross_in)}",
            f"Taxes: {money(total_tax)} ({(total_tax / gross_in * 100 if gross_in else 0):.1f}% of income)",
            f"Income after tax: {money(gross_in - total_tax)}",
            f"Accumulated savings: {money(acc_pre)} before tax → {money(acc)} after tax",
        ]
    mx = max([abs(v) for v in savings], default=1) or 1
    running = 0.0
    bars = []
    for i in range(len(rows)):
        running += float(savings[i])
        bars.append(
            {
                "label": months[i],
                "value": money(savings[i]),
                "value_eur": round(float(savings[i]), 2),
                "accumulated": money(running),
                "accumulated_eur": round(running, 2),
                "pct": max(8, int((abs(savings[i]) / mx) * 100)),
                "tone": "positive" if savings[i] >= 0 else "negative",
            }
        )

    return {
        "cards": [
            {
                "label": "Projected Accumulated Savings" + (" (after tax)" if tax_cards else ""),
                "value": money(acc),
                "value_eur": round(acc, 2),
                "tone": "positive" if acc >= 0 else "negative",
            },
            {
                "label": "Best Month",
                "value": f"{months[best]} ({money(savings[best])})",
                "value_eur": round(float(savings[best]), 2),
                "value_note": str(months[best]),
                "tone": "positive",
            },
            {
                "label": "Worst Month",
                "value": f"{months[worst]} ({money(savings[worst])})",
                "value_eur": round(float(savings[worst]), 2),
                "value_note": str(months[worst]),
                "tone": "negative",
            },
        ]
        + tax_cards,
        "sections": [
            {"title": "Projection Highlights", "items": [f"Months analyzed: {len(rows)}", f"Positive months: {len([v for v in savings if v >= 0])}", f"Negative months: {len([v for v in savings if v < 0])}"]},
        ]
        + ([{"title": "Taxes", "items": tax_items}] if tax_items else []),
        "bars": bars,
        "recommendation": "Your long-term trend is positive." if acc >= 0 else "Your long-term trend is negative. Lower recurring expenses.",
    }


def parse_metrics(raw: str):
    try:
        return json.loads(raw or "{}")
    except (TypeError, ValueError):
        log.warning("unreadable job metrics JSON; treating as empty")
        return {}


def human_job_view(job: JobRun, show_iefp: bool) -> dict:
    status = "Success" if job.status == "done" else "Needs attention"
    badge_class = "bg-emerald-500/20 text-emerald-300 border-emerald-500/40" if job.status == "done" else "bg-amber-500/20 text-amber-300 border-amber-500/40"
    metrics = parse_metrics(job.metrics_json)
    cur = ws_currency(job.instance)

    def money(v):
        return globals()["money"](v, cur)

    details = {"cards": [], "sections": [], "bars": [], "recommendation": "Everything looks good."}
    projection_series: list[dict] | None = None

    if isinstance(metrics, dict) and "month" in metrics and "estimated_savings" in metrics:
        details = build_monthly_output(metrics, show_iefp, cur)
    elif isinstance(metrics, list):
        rows = [r for r in metrics if isinstance(r, dict)]
        details = build_projection_output(rows, cur)
        if rows and all("month" in r and "accumulated" in r for r in rows):
            projection_series = []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                projection_series.append(
                    {
                        "month": r.get("month"),
                        "accumulated": float(r.get("accumulated", 0) or 0),
                        "estimated_savings": float(r.get("estimated_savings", 0) or 0),
                        "total_before_expenses": float(r.get("total_before_expenses", 0) or 0),
                        "expenses": float(r.get("expenses", 0) or 0),
                    }
                )
    elif isinstance(metrics, dict) and "entry" in metrics:
        amount = float(metrics.get("amount", 0))
        details = {
            "cards": [{"label": "Transaction Amount", "value": money(amount), "tone": "positive" if amount >= 0 else "negative"}],
            "sections": [{"title": "Transaction Details", "items": [f"Name: {metrics.get('entry', '-')}", f"Amount: {money(amount)}", f"Date: {metrics.get('date', 'Today')}"]}],
            "bars": [],
            "recommendation": "Keep your entries categorized for clearer monthly analysis.",
        }

    return {
        "id": job.id,
        "job_type": job.job_type,
        "icon": "✅" if job.status == "done" else "⚠️",
        "badge": status,
        "badge_class": badge_class,
        "title": job.friendly_message,
        "subtitle": f"{job.job_type.replace('_', ' ').title()} - {humanize_delta(job.started_at)}",
        "duration": f"{job.duration_ms} ms" if job.duration_ms else None,
        "technical_logs": job.technical_logs,
        "projection_series": projection_series,
        **details,
    }


def build_mother_output(
    intelligence: dict,
    jobs: list[JobRun],
    metadata: dict,
    instances: list[DatabaseInstance] | None = None,
    month_totals: dict | None = None,
) -> dict:
    """Insights for the workspaces passed in (the dashboard passes only the active one)."""
    cur = ws_currency((instances or [None])[0])

    def money(v):
        return globals()["money"](v, cur)

    savings = []
    for job in jobs:
        m = parse_metrics(job.metrics_json)
        if isinstance(m, dict) and "estimated_savings" in m:
            savings.append(float(m["estimated_savings"]))
    avg = (sum(savings) / len(savings)) if savings else 0.0
    income_entries: list[dict] = []
    expense_entries: list[dict] = []
    for ins in instances or []:
        items = instance_service.list_finance_items(ins.finance_db_path)
        for row in items["incomes"]:
            if row.get("ended"):
                continue
            income_entries.append(
                {
                    "name": str(row["name"]),
                    "amount_eur": round(float(row["amount"]), 2),
                    "workspace": ins.name if len(instances or []) > 1 else None,
                }
            )
        for row in items["expenses"]:
            if row.get("ended"):
                continue
            expense_entries.append(
                {
                    "name": str(row["name"]),
                    "amount_eur": round(float(row["amount"]), 2),
                    "workspace": ins.name if len(instances or []) > 1 else None,
                }
            )
    income_entries.sort(key=lambda x: x["amount_eur"], reverse=True)
    expense_entries.sort(key=lambda x: x["amount_eur"], reverse=True)
    recurring_income_total = round(sum(e["amount_eur"] for e in income_entries), 2)
    recurring_expense_total = round(sum(e["amount_eur"] for e in expense_entries), 2)

    mt = month_totals or {}
    month_income = float(mt.get("income_total") or recurring_income_total)
    month_expenses = float(mt.get("expense_total") or recurring_expense_total)
    fixed_total = float(mt.get("fixed_expenses_total") or recurring_expense_total)
    current_balance = float(mt.get("current_month_balance") or dashboard_metrics.current_month_balance(month_income, month_expenses))

    panel = expense_panel.build_expense_panel_payload(instances or [], month_totals=mt, currency=cur)
    expense_entries_enriched = panel["entries"]
    expenses_summary_line = panel["summary"]
    fixed_summary = dashboard_metrics.fixed_expenses_summary(fixed_total, month_income)
    if fixed_summary.get("pct_of_income"):
        fixed_summary["line"] = f"Fixed expenses: {money(fixed_summary['amount_eur'])} — {fixed_summary['pct_of_income']}% of income"
    else:
        fixed_summary["line"] = f"Fixed expenses: {money(fixed_summary['amount_eur'])} — income unavailable"

    return {
        "headline": "Your financial activity is healthy and consistent." if avg >= 0 else "Your financial balance needs attention.",
        "cards": [
            {
                "label": "Average Monthly Balance",
                "value": money(avg),
                "value_eur": round(avg, 2),
                "tone": "purple",
            },
            {
                "label": "Current Month Balance",
                "value": money(current_balance),
                "value_eur": round(current_balance, 2),
                "tone": "positive" if current_balance >= 0 else "negative",
            },
            {"label": "Income Entries", "value": str(len(income_entries)), "tone": "info"},
            {"label": "Expense Entries", "value": str(len(expense_entries)), "tone": "negative"},
        ],
        "income_entries": income_entries,
        "expense_entries": expense_entries_enriched,
        "income_entries_total_eur": recurring_income_total,
        "expense_entries_total_eur": recurring_expense_total,
        "fixed_expenses_summary": fixed_summary,
        "expenses_summary_line": expenses_summary_line,
        "month_income_total_eur": round(month_income, 2),
        "month_expense_total_eur": round(month_expenses, 2),
        "sections": [
            {"title": "Insights", "items": [f"Execution success rate: {intelligence['success_rate']}%", f"Tracked financial items: {intelligence['total_data_points']}"]},
            {"title": "Recommendations", "items": ["Track expenses every week.", "Run monthly projections often.", "Use AI assistant for planning advice."]},
        ],
    }


def dashboard_intelligence(instances: list[DatabaseInstance], jobs: list[JobRun], metadata: dict) -> dict:
    total_runs = len(jobs)
    successful = len([j for j in jobs if j.status == "done"])
    last_update = jobs[0].started_at if jobs else None
    total_data_points = sum(v.get("incomes", 0) + v.get("expenses", 0) + v.get("oneoffs", 0) for v in metadata.values())
    return {
        "total_instances": len(instances),
        "success_rate": round((successful / total_runs) * 100, 1) if total_runs else 0,
        "last_update": humanize_delta(last_update),
        "total_data_points": total_data_points,
    }


def build_dashboard_chart_data(db: Session, user: User, instances: list[DatabaseInstance], active: DatabaseInstance | None = None) -> dict:
    current_month = datetime.utcnow().strftime("%Y-%m")
    income_total = 0.0
    expense_total = 0.0
    savings_total = 0.0
    available_total = 0.0
    savings_reserved = 0.0
    by_workspace_labels = []
    by_workspace_income = []
    by_workspace_expenses = []
    monthly_labels = []
    monthly_savings = []

    scope = [active] if active else instances
    for ins in scope:
        if not ins:
            continue
        items = instance_service.list_finance_items(ins.finance_db_path)
        income = sum(i["amount"] for i in items["incomes"])
        expenses = sum(i["amount"] for i in items["expenses"])
        month = instance_service.month_summary(
            ins.finance_db_path,
            ins.logic_db_path,
            current_month,
            include_iefp=bool(user.enable_iefp_mode),
        )
        income_total += income
        expense_total += expenses
        savings_total += month.get("estimated_savings", 0)
        available_total += month.get("available_balance", 0)
        savings_reserved += month.get("savings_total", 0)
        by_workspace_labels.append(ins.name)
        by_workspace_income.append(round(income, 2))
        by_workspace_expenses.append(round(expenses, 2))

    chart_instance = active or (instances[0] if instances else None)
    if chart_instance:
        range_6 = instance_service.long_range(
            chart_instance.finance_db_path,
            chart_instance.logic_db_path,
            current_month,
            6,
            include_iefp=bool(user.enable_iefp_mode),
        )
        monthly_labels = [row["month"] for row in range_6]
        monthly_savings = [row.get("available_balance", row["estimated_savings"]) for row in range_6]

    growth = 0.0
    if len(monthly_savings) >= 2 and monthly_savings[0] != 0:
        growth = round(((monthly_savings[-1] - monthly_savings[0]) / abs(monthly_savings[0])) * 100, 1)

    return {
        "income_total": round(income_total, 2),
        "expense_total": round(expense_total, 2),
        "savings_total": round(savings_total, 2),
        "available_balance": round(available_total, 2),
        "savings_reserved_total": round(savings_reserved, 2),
        "current_month_savings": round(available_total, 2),
        "growth_percent": growth,
        "workspace_labels": by_workspace_labels,
        "workspace_income": by_workspace_income,
        "workspace_expenses": by_workspace_expenses,
        "monthly_labels": monthly_labels,
        "monthly_savings": monthly_savings,
    }


def _append_finance_audit(db: Session, user_id: int, instance_id: int, job_type: str, result: object) -> None:
    if not isinstance(result, dict):
        return
    entity, action, eid = "unknown", "unknown", None
    if job_type == "add_oneoff" and result.get("id") is not None:
        entity, action, eid = "oneoff", "created", int(result["id"])
    elif job_type == "delete_oneoff":
        entity, action = "oneoff", "deleted"
    elif job_type == "add_income" and result.get("id") is not None:
        entity, action, eid = "income", "created", int(result["id"])
    elif job_type == "add_expense" and result.get("id") is not None:
        entity, action, eid = "expense", "created", int(result["id"])
    elif job_type == "delete_income":
        entity, action = "income", "deleted"
    elif job_type == "delete_expense":
        entity, action = "expense", "deleted"
    elif job_type in ("update_income", "update_expense", "update_oneoff", "update_savings"):
        entity = job_type.split("_", 1)[1]
        action = "moved" if result.get("moved_from_id") is not None else "updated"
        raw_id = result.get("moved_from_id", result.get("id"))
        eid = int(raw_id) if raw_id is not None else None
    else:
        return
    db.add(
        FinanceAuditLog(
            instance_id=instance_id,
            user_id=user_id,
            entity_type=entity,
            entity_id=eid,
            action=action,
            details=json.dumps(result, default=str)[:4000],
        )
    )


def run_job(db: Session, user: User, inst: DatabaseInstance, job_type: str, callback):
    labels = {
        "create_instance": "Database created successfully",
        "add_income": "Income entry saved",
        "add_expense": "Expense entry saved",
        "add_savings": "Savings deposit recorded",
        "add_oneoff": "One-time transaction saved",
        "add_absence": "Absence registered",
        "calculate_month": "Monthly projection completed",
        "calculate_range": "Long-range projection completed",
        "delete_income": "Income deleted successfully",
        "delete_expense": "Expense deleted successfully",
        "delete_oneoff": "Transaction deleted successfully",
        "delete_savings": "Savings deposit removed",
        "update_savings": "Savings deposit updated",
        "update_income": "Income entry updated",
        "update_expense": "Expense entry updated",
        "update_oneoff": "One-time transaction updated",
        "ai_chat": "AI assistant response ready",
    }
    job = JobRun(instance_id=inst.id, job_type=job_type, status="running", logs="Execution started.", friendly_message="Processing", technical_logs="", metrics_json="{}")
    db.add(job)
    db.commit()
    db.refresh(job)
    started = datetime.utcnow()
    try:
        result = callback()
        job.status = "done"
        job.friendly_message = labels.get(job_type, "Processing completed")
        job.logs = job.friendly_message
        job.technical_logs = json.dumps(result, indent=2, ensure_ascii=False, default=str) if isinstance(result, (dict, list)) else str(result)
        job.metrics_json = json.dumps(result, default=str)
        inst.last_sync_status = job.friendly_message
        inst.health_status = "healthy"
        try:
            _append_finance_audit(db, user.id, inst.id, job_type, result)
        except Exception:
            log.exception("audit log append failed for %s", job_type)
    except Exception as exc:
        job.status = "failed"
        job.friendly_message = "Execution failed"
        job.logs = job.friendly_message
        job.technical_logs = f"{type(exc).__name__}: {exc}"
        inst.last_sync_status = "Execution failed"
        inst.health_status = "warning"
    job.finished_at = datetime.utcnow()
    job.duration_ms = int((job.finished_at - started).total_seconds() * 1000)
    inst.last_activity_at = job.finished_at
    db.add(job)
    db.add(inst)
    db.add(MotherInsightEvent(owner_id=user.id, instance_id=inst.id, event_type=job_type, severity="success" if job.status == "done" else "warning", title=job.friendly_message, details=f"{inst.name}: {job_type}"))
    db.commit()
    return job


def _category_spend_month(finance_db: str, month_prefix: str) -> dict[str, float]:
    """Spending per category in a month: one-off expenses plus recurring expenses due that month."""
    items = instance_service.list_finance_items(finance_db)
    out: dict[str, float] = {}
    mp = month_prefix[:7]
    for e in items["expenses"]:
        amt = instance_service.recurring_amount_in_month(e, mp)
        if amt > 0:
            c = str(e.get("category") or "Other")
            out[c] = out.get(c, 0.0) + amt
    for o in items["oneoffs"]:
        if str(o.get("txn_type", "")).lower() == "income":
            continue
        if not str(o.get("date", "")).startswith(mp):
            continue
        c = str(o.get("category") or "Other")
        out[c] = out.get(c, 0.0) + abs(float(o.get("amount", 0)))
    return out


def _budget_alerts(db: Session, inst: DatabaseInstance, month_prefix: str) -> list[dict]:
    spent = _category_spend_month(inst.finance_db_path, month_prefix)
    rows = db.query(CategoryBudget).filter(CategoryBudget.instance_id == inst.id).all()
    alerts: list[dict] = []
    for b in rows:
        s = spent.get(b.category, 0.0)
        lim = float(b.monthly_limit_eur)
        if lim <= 0:
            continue
        pct = (s / lim * 100.0) if lim else 0.0
        tone = "ok"
        if s > lim + 0.01:
            tone = "over"
        elif pct >= 80.0:
            tone = "warn"
        alerts.append(
            {
                "category": b.category,
                "limit": round(lim, 2),
                "spent": round(s, 2),
                "pct": round(pct, 1),
                "tone": tone,
                "budget_id": b.id,
            }
        )
    return alerts


def resolve_report_date_range(
    preset: str | None,
    start_date: str | None,
    end_date: str | None,
) -> tuple[date | None, date | None]:
    if start_date and end_date:
        try:
            s = datetime.strptime(start_date.strip()[:10], "%Y-%m-%d").date()
            e = datetime.strptime(end_date.strip()[:10], "%Y-%m-%d").date()
            if s > e:
                s, e = e, s
            return s, e
        except ValueError:
            pass
    if preset and str(preset).lower() not in ("", "custom", "none"):
        return spending_report.preset_range(str(preset))
    return None, None


def build_reports_payload(inst: DatabaseInstance) -> dict:
    items = instance_service.list_finance_items(inst.finance_db_path)
    oneoffs = items["oneoffs"]
    recurring_income = sum(float(i["amount"]) for i in items["incomes"])
    recurring_expense = sum(float(i["amount"]) for i in items["expenses"])
    bounds = spending_report.report_date_bounds(oneoffs, items["incomes"] + items["expenses"])
    return {
        "instance_id": inst.id,
        "instance_name": inst.name,
        "recurring_income_monthly": recurring_income,
        "recurring_expense_monthly": recurring_expense,
        "date_bounds": {"min": bounds[0].isoformat() if bounds[0] else None, "max": bounds[1].isoformat() if bounds[1] else None},
    }


def build_workspace_spending_report(inst: DatabaseInstance, start_d: date | None, end_d: date | None) -> dict:
    """Spending report with recurring entries counted per active month (used by the page and the PDF)."""
    items = instance_service.list_finance_items(inst.finance_db_path)
    return spending_report.build_spending_report(
        items["oneoffs"],
        0.0,
        0.0,
        start_d,
        end_d,
        recurring_incomes=items["incomes"],
        recurring_expenses=items["expenses"],
    )


def _calculator_inputs(body: dict) -> dict:
    """Validated long-term projection inputs (shared by the live chart and the PDF export)."""

    def num(key: str, default: float) -> float:
        try:
            v = float(body.get(key, default))
        except (TypeError, ValueError):
            return default
        return v if v == v else default

    raw_n = str(body.get("compounding_per_year", "0") or "0").strip().lower()
    n = 0 if raw_n in ("0", "effective", "") else max(1, min(365, int(float(raw_n))))
    return {
        "initial_balance": max(0.0, num("initial_balance", 0.0)),
        "monthly_contribution": max(0.0, num("monthly_contribution", 0.0)),
        "annual_rate_pct": projection_finance.clamp_annual_rate(num("annual_rate_pct", 0.0)),
        "years": max(1 / 12, min(80.0, num("years", 1.0))),
        "compounding_per_year": n,
        "contribution_timing": projection_finance.normalize_timing(str(body.get("contribution_timing") or "end"), "end"),
    }


def _entry_redirect(instance_id: int, msg: str | None = None, err: str | None = None) -> RedirectResponse:
    qs = []
    if msg:
        qs.append(f"msg={msg}")
    if err:
        qs.append(f"err={err}")
    q = ("?" + "&".join(qs)) if qs else ""
    return RedirectResponse(f"/instances/{instance_id}{q}#workspace-data", status_code=302)


def _err_code(exc: ValueError) -> str:
    text_ = str(exc).lower()
    if "category" in text_:
        return "invalid_category"
    if "end date" in text_:
        return "invalid_date_range"
    if "date" in text_:
        return "invalid_date"
    if "name" in text_:
        return "invalid_name"
    return "invalid_amount"


def _resolve_move_target(db: Session, user: User, inst: DatabaseInstance, target_workspace_id: str | None) -> DatabaseInstance | None:
    """Optional 'associated workspace' change; only to a workspace the user can write to, same currency."""
    raw = (target_workspace_id or "").strip()
    if not raw:
        return None
    try:
        tid = int(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid target workspace.") from None
    if tid == inst.id:
        return None
    target = require_instance(db, user, tid, action="create")
    if ws_currency(target) != ws_currency(inst):
        raise HTTPException(
            status_code=400,
            detail=f"Entries can only move between workspaces with the same currency ({ws_currency(inst)} → {ws_currency(target)}).",
        )
    return target


def _finish_edit(
    db: Session, user: User, inst: DatabaseInstance, kind: str, item_id: int, result: dict | None, target: DatabaseInstance | None
) -> RedirectResponse:
    if result is None:
        return _entry_redirect(inst.id, msg=f"{kind}_not_found")
    run_job(db, user, inst, f"update_{kind}", lambda: result)
    if target is not None:
        moved = instance_service.move_entry(inst.finance_db_path, target.finance_db_path, kind, item_id, deleted_by=user.id)
        if moved and kind in ("income", "oneoff"):
            tax_service.clear_income_taxes(inst.finance_db_path, "recurring" if kind == "income" else "oneoff", item_id)
        if moved:
            run_job(db, user, target, f"update_{kind}", lambda: {**moved, "moved_from_workspace": inst.name})
            return _entry_redirect(inst.id, msg="entry_moved")
    return _entry_redirect(inst.id, msg="entry_updated")


def _user_month_totals(user: User, instances: list[DatabaseInstance], month: str) -> dict:
    rows = [
        instance_service.month_summary(
            ins.finance_db_path,
            ins.logic_db_path,
            month,
            include_iefp=bool(user.enable_iefp_mode),
        )
        for ins in instances
    ]
    return dashboard_metrics.aggregate_current_month_totals(rows) if rows else {}


def _user_instances_and_primary(db: Session, user: User, request: Request | None = None) -> tuple[list[DatabaseInstance], DatabaseInstance | None]:
    return workspace_service.resolve_active_workspace(db, user, request)


def _resolve_workspace(
    db: Session, user: User, instance_id: int | None, request: Request | None = None
) -> tuple[list[DatabaseInstance], DatabaseInstance | None]:
    instances, primary = _user_instances_and_primary(db, user, request)
    if instance_id is not None:
        inst = require_instance(db, user, instance_id)
        return instances, inst
    return instances, primary


def _projection_rows_for_analysis(db: Session, inst: DatabaseInstance) -> list[dict]:
    job = (
        db.query(JobRun)
        .filter(
            JobRun.instance_id == inst.id,
            JobRun.job_type == "calculate_range",
            JobRun.status == "done",
        )
        .order_by(JobRun.started_at.desc())
        .first()
    )
    if not job:
        return []
    return projection_finance.parse_projection_rows(parse_metrics(job.metrics_json))


def _projection_summary_for_analysis(db: Session, inst: DatabaseInstance) -> dict:
    rows = _projection_rows_for_analysis(db, inst)
    if not rows:
        return {"available": False}
    last = rows[-1]
    return {
        "available": True,
        "saved_months": len(rows),
        "final_accumulated_eur": float(last.get("accumulated", 0) or 0),
        "last_month": str(last.get("month", "")),
    }


def _synced_net_worth(db: Session, inst: DatabaseInstance) -> dict:
    """Net worth summary after pulling linked balances (emergency fund ← latest Revolut statement)."""
    bank_balance_link.safe_sync(db, ROOT, inst)
    return net_worth_service.summary(inst.finance_db_path, with_history=True)


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:  # missing or malformed JSON body
        body = None
    if isinstance(body, dict):
        return body
    form = await request.form()
    return dict(form)


# ---------------------------------------------------------------------------
# Taxes
# ---------------------------------------------------------------------------


def _taxes_payload(user: User, inst: DatabaseInstance) -> dict:
    month = datetime.utcnow().strftime("%Y-%m")
    sm = instance_service.month_summary(inst.finance_db_path, inst.logic_db_path, month, include_iefp=bool(user.enable_iefp_mode))
    items = instance_service.list_finance_items(inst.finance_db_path)
    return {
        "rules": tax_service.list_rules(inst.finance_db_path),
        "incomes": [
            {"kind": "recurring", "id": i["id"], "name": i["name"], "amount": i["amount"], "recurrence": i.get("recurrence")}
            for i in items["incomes"]
            if not i.get("ended")
        ],
        "current_month": {
            "month": month,
            "salary": round(float(sm.get("extras", 0) or 0) + float(sm.get("iefp", 0) or 0), 2),
            "oneoff_income": round(float(sm.get("oneoff_income_total", 0) or 0), 2),
            "taxes": sm.get("taxes"),
            "income_pre_tax": sm.get("income_pre_tax"),
            "income_after_tax": sm.get("income_after_tax"),
            "savings_pre_tax": sm.get("estimated_savings_pre_tax"),
            "savings_after_tax": sm.get("estimated_savings"),
        },
        "investment_tax_rate": tax_service.investment_tax_rate(inst.finance_db_path),
    }


# --- User-defined document categories (Reports → Other documents) ---


def _doc_json(d) -> dict:
    return {
        "id": d.id,
        "category_id": d.category_id,
        "doc_month": d.doc_month,
        "source": d.source,
        "filename": d.original_filename,
        "uploaded_at": d.created_at.isoformat() + "Z" if d.created_at else None,
        "file_size": d.file_size,
    }


def _require_doc_category(db: Session, instance_id: int, category_id: int):
    cat = document_service.get_category(db, instance_id, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    return cat


def _require_document(db: Session, instance_id: int, document_id: int):
    row = document_service.get_document(db, instance_id, document_id)
    if not row:
        raise HTTPException(status_code=404)
    return row


def _members_redirect(workspace_id: int, *, msg: str = "", err: str = "") -> RedirectResponse:
    from urllib.parse import urlencode

    q = urlencode({k: v for k, v in (("msg", msg), ("err", err)) if v})
    return RedirectResponse(f"/workspaces/{workspace_id}/members" + (f"?{q}" if q else ""), status_code=302)
