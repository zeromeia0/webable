"""
Regression harness for refactors: seed a throwaway workspace, GET every page/API and save the
responses, plus the route table. Run it before and after a refactor and diff the two folders.

    python scripts/dev/snapshot_pages.py OUT_DIR
    diff -r BEFORE AFTER
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

os.environ["WEBABLE_DATA_DIR"] = tempfile.mkdtemp(prefix="webable-snap-")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import DatabaseInstance  # noqa: E402
from app.services import instance_service as isvc  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)

c = TestClient(app, base_url="http://testserver")
assert c.post("/register", data={"username": "snap", "password": "snapshot-pass"}, follow_redirects=False).status_code == 302
c.post("/instances/create", data={"name": "Main", "currency": "EUR"}, follow_redirects=False)
db = SessionLocal()
inst = db.query(DatabaseInstance).first()
fin = inst.finance_db_path
isvc.add_income(fin, "Salary", 2000)
isvc.add_expense(fin, "Rent", 900, category="Housing")
isvc.add_expense(fin, "Insurance", 1200, recurrence="yearly", start_date="2026-03-15", category="Insurance")
isvc.add_expense(fin, "Groceries", 60, recurrence="weekly", start_date="2026-01-05", category="Food")
isvc.add_oneoff(fin, "2026-12-02", "Dinner", 45, category="Food")
isvc.add_oneoff(fin, "2026-11-20", "Bonus", 300, txn_type="income")
isvc.add_savings_deposit(fin, "2026-11-01", 200, "Nov")
iid = inst.id

def flat_routes(routes):
    """Included routers show up as wrapper objects in newer FastAPI; expand them in match order."""
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from flat_routes(inner.routes)
        else:
            yield r


ALL = list(flat_routes(app.routes))
routes = []
for r in ALL:
    methods = sorted(getattr(r, "methods", []) or [])
    routes.append(f"{','.join(methods)} {getattr(r, 'path', '')} -> {getattr(getattr(r, 'endpoint', None), '__name__', '')}")
(out / "_routes.txt").write_text("\n".join(routes) + "\n")

SKIP = {"/api/market/history", "/api/ai/ollama/signin-link", "/api/currency/rates", "/api/market", "/api/update/status"}
gets = []
for r in ALL:
    p = getattr(r, "path", "")
    if "GET" not in (getattr(r, "methods", None) or set()) or p.startswith("/static") or p in SKIP:
        continue
    p = p.replace("{instance_id}", str(iid)).replace("{workspace_id}", str(iid))
    p = p.replace("{year}", "2026").replace("{month}", "11")
    if "{" in p:
        continue
    gets.append(p)

VOLATILE = [
    (re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z?"), "<ts>"),
    (re.compile(r"[0-9a-f]{32}"), "<hex>"),
    (re.compile(r"\b\d+[smhd] ago\b"), "<ago>"),
    (re.compile(r"webable-snap-[A-Za-z0-9_]+"), "<tmp>"),
    (re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}"), "<minute>"),
    (re.compile(r'<script id="mwInitial" type="application/json">.*?</script>', re.S), "<market data>"),
]

for p in sorted(set(gets)):
    r = c.get(p, headers={"accept": "text/html,application/json"}, follow_redirects=False)
    ctype = r.headers.get("content-type", "")
    name = re.sub(r"[^A-Za-z0-9]+", "_", p).strip("_") or "root"
    if "html" in ctype or "json" in ctype or "text" in ctype:
        body = r.text
        for rx, sub in VOLATILE:
            body = rx.sub(sub, body)
    else:
        body = f"<binary {len(r.content) > 0}>"
    (out / f"{name}.txt").write_text(f"{r.status_code} {ctype}\n{body}")
print(f"saved {len(gets)} responses to {out}")
