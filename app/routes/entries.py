"""Routes — Income, expenses, one-offs, savings deposits, budgets, projections and transaction exports."""

import csv
import io
import json

from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import CategoryBudget
from app.services import dashboard_metrics, export_naming, instance_service, numeric_input, tax_service
from app.web.common import (
    _entry_redirect,
    _err_code,
    _finish_edit,
    _resolve_move_target,
    download_response,
    require_instance,
    require_user,
    run_job,
    ws_currency,
)

router = APIRouter()


@router.post("/instances/{instance_id}/income")
def add_income(
    instance_id: int,
    request: Request,
    nome: str = Form(...),
    valor: str = Form(...),
    recurrence: str = Form("monthly"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    tax_ids: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    try:
        amount = numeric_input.parse_positive_decimal(valor)
        instance_service.validate_date_window(start_date, end_date)
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))

    def _add():
        res = instance_service.add_income(
            inst.finance_db_path, nome.strip(), amount, recurrence=recurrence, start_date=start_date, end_date=end_date
        )
        res["tax_ids"] = tax_service.set_income_taxes(inst.finance_db_path, "recurring", res["id"], tax_ids)
        return res

    run_job(db, user, inst, "add_income", _add)
    return _entry_redirect(instance_id)


@router.post("/instances/{instance_id}/expense")
def add_expense(
    instance_id: int,
    request: Request,
    nome: str = Form(...),
    valor: str = Form(...),
    recurrence: str = Form("monthly"),
    category: str = Form("Other"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    expense_type: str = Form(""),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    try:
        amount = numeric_input.parse_positive_decimal(valor)
        instance_service.validate_date_window(start_date, end_date)
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))
    run_job(
        db,
        user,
        inst,
        "add_expense",
        lambda: instance_service.add_expense(
            inst.finance_db_path, nome.strip(), amount, recurrence=recurrence, category=category,
            start_date=start_date, end_date=end_date, expense_type=expense_type,
        ),
    )
    return _entry_redirect(instance_id)


@router.post("/instances/{instance_id}/savings-deposit")
def add_savings_deposit(
    instance_id: int,
    request: Request,
    data: str = Form(...),
    valor: str = Form(...),
    nome: str = Form(""),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    try:
        amount = numeric_input.parse_positive_decimal(valor)
        day = instance_service.parse_iso_date(data, required=True)
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))
    run_job(
        db,
        user,
        inst,
        "add_savings",
        lambda: instance_service.add_savings_deposit(inst.finance_db_path, day, amount, nome=nome),
    )
    return _entry_redirect(instance_id)


@router.post("/instances/{instance_id}/quick-oneoff")
def quick_oneoff(
    instance_id: int,
    request: Request,
    amount: str = Form(...),
    description: str = Form(...),
    txn_type: str = Form(...),
    txn_date: str = Form(""),
    category: str | None = Form(None),
    next_url: str = Form("/dashboard"),
    db: Session = Depends(get_db),
):
    """Quick-add one-time transaction from the global + button."""
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    try:
        parsed_amount = numeric_input.parse_positive_decimal(amount)
    except ValueError:
        parsed_amount = None
    errs = dashboard_metrics.validate_quick_oneoff(parsed_amount, description, txn_type)
    safe_next = next_url if next_url.startswith("/") and not next_url.startswith("//") else "/dashboard"
    try:
        date_s = instance_service.parse_iso_date(txn_date) or datetime.utcnow().strftime("%Y-%m-%d")
    except ValueError:
        errs = errs or ["date"]
        date_s = ""
    if errs:
        sep = "&" if "?" in safe_next else "?"
        return RedirectResponse(f"{safe_next}{sep}quick_err=1", status_code=302)
    tt = "income" if str(txn_type).lower() == "income" else "expense"
    cat = category
    if tt == "expense" and (cat or "").strip() not in instance_service.ONEOFF_CATEGORIES:
        cat = "Other"

    def _add():
        return instance_service.add_oneoff(
            inst.finance_db_path,
            date_s,
            description.strip(),
            parsed_amount,
            txn_type=tt,
            category=cat,
        )

    run_job(db, user, inst, "add_oneoff", _add)
    return RedirectResponse(safe_next, status_code=302)


@router.post("/instances/{instance_id}/oneoff")
def add_oneoff(
    instance_id: int,
    request: Request,
    data: str = Form(...),
    nome: str = Form(...),
    valor: str = Form(...),
    txn_type: str = Form("expense"),
    category: str | None = Form(None),
    expense_type: str = Form(""),
    tax_ids: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    try:
        parsed_valor = numeric_input.parse_positive_decimal(valor)
        day = instance_service.parse_iso_date(data, required=True)
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))
    tt = "income" if str(txn_type).lower() == "income" else "expense"
    if tt == "expense" and (category or "").strip() not in instance_service.ONEOFF_CATEGORIES:
        return RedirectResponse(f"/instances/{instance_id}?msg=oneoff_category_required", status_code=302)

    def _add():
        res = instance_service.add_oneoff(
            inst.finance_db_path, day, nome.strip(), parsed_valor, txn_type=tt, category=category, expense_type=expense_type
        )
        if tt == "income":
            res["tax_ids"] = tax_service.set_income_taxes(inst.finance_db_path, "oneoff", res["id"], tax_ids)
        return res

    run_job(db, user, inst, "add_oneoff", _add)
    return _entry_redirect(instance_id)


@router.post("/instances/{instance_id}/income/{item_id}/edit")
def edit_income(
    instance_id: int,
    item_id: int,
    request: Request,
    nome: str = Form(...),
    valor: str = Form(...),
    recurrence: str = Form("monthly"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    ended: str = Form(""),
    target_workspace_id: str = Form(""),
    tax_ids: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    target = _resolve_move_target(db, user, inst, target_workspace_id)
    try:
        amount = numeric_input.parse_positive_decimal(valor)
        result = instance_service.update_income(
            inst.finance_db_path, item_id, nome=nome, valor=amount, recurrence=recurrence,
            start_date=start_date, end_date=end_date, ended=bool(ended),
        )
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))
    if result is not None:
        result["tax_ids"] = tax_service.set_income_taxes(inst.finance_db_path, "recurring", item_id, tax_ids)
    return _finish_edit(db, user, inst, "income", item_id, result, target)


@router.post("/instances/{instance_id}/expense/{item_id}/edit")
def edit_expense(
    instance_id: int,
    item_id: int,
    request: Request,
    nome: str = Form(...),
    valor: str = Form(...),
    recurrence: str = Form("monthly"),
    category: str = Form("Other"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    expense_type: str = Form(""),
    ended: str = Form(""),
    target_workspace_id: str = Form(""),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    target = _resolve_move_target(db, user, inst, target_workspace_id)
    try:
        amount = numeric_input.parse_positive_decimal(valor)
        result = instance_service.update_expense(
            inst.finance_db_path, item_id, nome=nome, valor=amount, recurrence=recurrence, category=category,
            start_date=start_date, end_date=end_date, expense_type=expense_type, ended=bool(ended),
        )
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))
    return _finish_edit(db, user, inst, "expense", item_id, result, target)


@router.post("/instances/{instance_id}/oneoff/{item_id}/edit")
def edit_oneoff(
    instance_id: int,
    item_id: int,
    request: Request,
    data: str = Form(...),
    nome: str = Form(...),
    valor: str = Form(...),
    txn_type: str = Form("expense"),
    category: str | None = Form(None),
    expense_type: str = Form(""),
    target_workspace_id: str = Form(""),
    tax_ids: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    target = _resolve_move_target(db, user, inst, target_workspace_id)
    try:
        amount = numeric_input.parse_positive_decimal(valor)
        result = instance_service.update_oneoff(
            inst.finance_db_path, item_id, data=data, nome=nome, valor=amount, txn_type=txn_type,
            category=category, expense_type=expense_type,
        )
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))
    if result is not None:
        is_income = str(txn_type).lower() == "income"
        result["tax_ids"] = tax_service.set_income_taxes(inst.finance_db_path, "oneoff", item_id, tax_ids if is_income else [])
    return _finish_edit(db, user, inst, "oneoff", item_id, result, target)


@router.post("/instances/{instance_id}/income/{item_id}/delete")
def delete_income(instance_id: int, item_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete")
    deleted = instance_service.delete_income(inst.finance_db_path, item_id)
    if not deleted:
        return RedirectResponse(f"/instances/{instance_id}?msg=income_not_found", status_code=302)
    tax_service.clear_income_taxes(inst.finance_db_path, "recurring", item_id)
    run_job(db, user, inst, "delete_income", lambda: {"deleted": {"name": deleted[0], "amount": deleted[1]}})
    return RedirectResponse(f"/instances/{instance_id}?msg=income_deleted", status_code=302)


@router.post("/instances/{instance_id}/expense/{item_id}/delete")
def delete_expense(instance_id: int, item_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete")
    deleted = instance_service.delete_expense(inst.finance_db_path, item_id)
    if not deleted:
        return RedirectResponse(f"/instances/{instance_id}?msg=expense_not_found", status_code=302)
    run_job(db, user, inst, "delete_expense", lambda: {"deleted": {"name": deleted[0], "amount": deleted[1]}})
    return RedirectResponse(f"/instances/{instance_id}?msg=expense_deleted", status_code=302)


@router.post("/instances/{instance_id}/oneoff/{item_id}/delete")
def delete_oneoff(instance_id: int, item_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete")
    run_job(db, user, inst, "delete_oneoff", lambda: {"deleted": instance_service.delete_oneoff(inst.finance_db_path, item_id)})
    tax_service.clear_income_taxes(inst.finance_db_path, "oneoff", item_id)
    return RedirectResponse(f"/instances/{instance_id}?msg=transaction_deleted", status_code=302)


@router.post("/instances/{instance_id}/absence")
def add_absence(instance_id: int, request: Request, data: str = Form(...), modulo: str = Form(...), horas: float = Form(...), observacao: str = Form(""), db: Session = Depends(get_db)):
    user = require_user(request, db)
    if not user.enable_iefp_mode:
        raise HTTPException(status_code=403)
    inst = require_instance(db, user, instance_id, action="create")
    run_job(db, user, inst, "add_absence", lambda: instance_service.add_absence(inst.logic_db_path, data, modulo, horas, observacao))
    return RedirectResponse(f"/instances/{instance_id}", status_code=302)


@router.post("/instances/{instance_id}/calculate-month")
def calculate_month(instance_id: int, request: Request, month: str = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    run_job(db, user, inst, "calculate_month", lambda: instance_service.month_summary(inst.finance_db_path, inst.logic_db_path, month, include_iefp=bool(user.enable_iefp_mode)))
    return RedirectResponse(f"/instances/{instance_id}#projection-results", status_code=302)


@router.post("/instances/{instance_id}/calculate-range")
def calculate_range(instance_id: int, request: Request, start_month: str = Form(...), months: int = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    run_job(db, user, inst, "calculate_range", lambda: instance_service.long_range(inst.finance_db_path, inst.logic_db_path, start_month, months, include_iefp=bool(user.enable_iefp_mode)))
    return RedirectResponse(f"/instances/{instance_id}#projection-results", status_code=302)


@router.get("/instances/{instance_id}/export/transactions.csv")
def export_transactions_csv(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    items = instance_service.list_finance_items(inst.finance_db_path)
    buf = io.StringIO()
    w = csv.writer(buf)
    cur = ws_currency(inst)
    w.writerow(["type", "id", "date", "name", "amount", "category", "txn_type", "currency"])
    for i in items["incomes"]:
        w.writerow(["recurring_income", i["id"], "", i["name"], i["amount"], "", "income", cur])
    for i in items["expenses"]:
        w.writerow(["recurring_expense", i["id"], "", i["name"], i["amount"], "", "expense", cur])
    for t in items["oneoffs"]:
        w.writerow(["oneoff", t["id"], t["date"], t["name"], t["amount"], t["category"], t["txn_type"], cur])
    data = buf.getvalue().encode("utf-8")
    dates = sorted(str(t["date"])[:10] for t in items["oneoffs"] if t.get("date"))
    period = {"start": dates[0], "end": dates[-1]} if dates else {}
    fname = export_naming.workspace_filename(inst, "Transactions", "csv", **period)
    return download_response(data, "text/csv", fname)


@router.get("/instances/{instance_id}/export/transactions.json")
def export_transactions_json(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    items = instance_service.list_finance_items(inst.finance_db_path)
    payload = {
        "exported_at": datetime.utcnow().isoformat() + "Z",
        "workspace": inst.name,
        "workspace_id": inst.id,
        "currency": ws_currency(inst),
        "data": items,
    }
    fname = export_naming.workspace_filename(inst, "Transactions", "json")
    return download_response(json.dumps(payload, indent=2, default=str).encode("utf-8"), "application/json", fname)


@router.get("/instances/{instance_id}/transactions/search")
def transactions_search(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    q: str | None = None,
    category: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    amt_min: float | None = None,
    amt_max: float | None = None,
    txn_type: str | None = None,
    sort: str = "newest",
    limit: int = 50,
    offset: int = 0,
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    return JSONResponse(
        instance_service.search_oneoffs(
            inst.finance_db_path,
            q=q,
            category=category,
            date_from=date_from,
            date_to=date_to,
            amt_min=amt_min,
            amt_max=amt_max,
            txn_type=txn_type,
            sort=sort,
            limit=limit,
            offset=offset,
        )
    )


@router.post("/instances/{instance_id}/budgets")
def budget_upsert(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    category: str = Form(...),
    monthly_limit_eur: str = Form(...),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="write")
    cat = (category or "").strip()
    if cat not in instance_service.ONEOFF_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")
    try:
        lim = max(0.0, numeric_input.parse_decimal(monthly_limit_eur, allow_negative=False, min_value=0))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid monthly limit") from None
    row = db.query(CategoryBudget).filter(CategoryBudget.instance_id == inst.id, CategoryBudget.category == cat).first()
    if row:
        row.monthly_limit_eur = lim
    else:
        db.add(CategoryBudget(instance_id=inst.id, category=cat, monthly_limit_eur=lim))
    db.commit()
    return RedirectResponse(f"/instances/{instance_id}", status_code=302)


@router.post("/instances/{instance_id}/budgets/{budget_id}/delete")
def budget_delete(instance_id: int, budget_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="write")
    row = db.query(CategoryBudget).filter(CategoryBudget.id == budget_id, CategoryBudget.instance_id == inst.id).first()
    if row:
        db.delete(row)
        db.commit()
    return RedirectResponse(f"/instances/{instance_id}", status_code=302)


@router.post("/instances/{instance_id}/savings/{item_id}/delete")
def delete_savings_deposit(instance_id: int, item_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete")
    result = instance_service.delete_savings_deposit(inst.finance_db_path, item_id, deleted_by=user.id)
    if not result:
        return RedirectResponse(f"/instances/{instance_id}?msg=savings_not_found#workspace-data", status_code=302)
    run_job(db, user, inst, "delete_savings", lambda: {"deleted": result})
    return RedirectResponse(f"/instances/{instance_id}?msg=savings_deleted#workspace-data", status_code=302)


@router.post("/instances/{instance_id}/savings/{item_id}/edit")
def edit_savings_deposit(
    instance_id: int,
    item_id: int,
    request: Request,
    data: str = Form(...),
    valor: str = Form(...),
    nome: str = Form(""),
    target_workspace_id: str = Form(""),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    target = _resolve_move_target(db, user, inst, target_workspace_id)
    try:
        amount = numeric_input.parse_positive_decimal(valor)
        day = instance_service.parse_iso_date(data, required=True)
    except ValueError as exc:
        return _entry_redirect(instance_id, err=_err_code(exc))
    result = instance_service.update_savings_deposit(
        inst.finance_db_path, item_id, data=day, valor=amount, nome=(nome or "").strip() or "Savings deposit"
    )
    return _finish_edit(db, user, inst, "savings", item_id, result, target)
