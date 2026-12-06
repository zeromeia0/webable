"""Revolut statements: month numbers, report PDF, and the net worth that follows the latest statement."""

import io
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import BankStatement, DatabaseInstance, User
from app.services import bank_balance_link, instance_service, net_worth_service
from app.services import statement_reports as sr


def _revolut_pdf(month: int = 10, opening_savings: str = "100,00", closing_savings: str = "131,01",
                 extra_payment: bool = False) -> bytes:
    """A tiny PDF laid out like a Revolut "Extrato de EUR": money goes card -> current account ->
    savings, and back through the current account to pay."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    names = {10: "outubro", 11: "novembro"}
    mname = names[month]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Courier", 6)
    y = 820

    def row(*cols):
        nonlocal y
        for x, t in cols:
            c.drawString(x, y, t)
        y -= 9

    row((420, "Extrato de EUR"))
    row((420, "Gerado a 04/12/2026"))
    row((380, "Revolut Bank UAB Sucursal em Portugal"))
    y -= 9
    row((20, "ANA TESTE EXEMPLO"), (330, "IBAN PT50356000019001234567890"))
    row((20, "Lisboa"), (330, "BIC REVOPTP2"))
    y -= 9
    row((20, "Resumo do saldo"))
    row((20, "Conta (Conta Corrente)"), (200, "0,00€"), (300, "70,00€" if not extra_payment else "75,00€"),
        (400, "70,00€" if not extra_payment else "75,00€"), (500, "0,00€"))
    row((20, "Poupança de Acesso Imediato"), (200, f"{opening_savings}€"), (300, "20,00€"), (400, "51,01€"),
        (500, f"{closing_savings}€"))
    row((20, "Total"), (200, f"{opening_savings}€"), (300, "90,00€"), (400, "121,01€"), (500, f"{closing_savings}€"))
    y -= 9
    row((20, f"Operações da conta de 1 de {mname} de 2026 a 30 de {mname} de 2026"))
    txs = [  # date, description, detail, out, in, balance
        ("02", "Carregamento com cartão *1234", "De: *1234", "", "50,00€", "50,00€"),
        ("02", "Para Poupança de Acesso Imediato", "", "50,00€", "", "0,00€"),
        ("05", "De Poupança de Acesso Imediato", "", "", "20,00€", "20,00€"),
        ("05", "Payment", "Para: +351900000000", "18,00€", "", "2,00€"),
        ("06", "Transferência imediata SEPA+ para IBKR", "Referência: X1", "2,00€", "", "0,00€"),
    ]
    if extra_payment:
        txs += [("07", "Carregamento com cartão *1234", "De: *1234", "", "5,00€", "5,00€"),
                ("07", "Payment", "Para: +351900000001", "5,00€", "", "0,00€")]
    for d, desc, det, out, inn, bal in txs:
        row((20, f"{d}/{month:02d}/2026"), (75, f"{d}/{month:02d}/2026"), (130, desc), (300, out), (400, inn), (500, bal))
        if det:
            row((130, det))
    y -= 9
    row((20, f"Operações de Poupança de Acesso Imediato de 1 de {mname} de 2026 a 30 de {mname} de 2026"))
    b = float(opening_savings.replace(",", "."))
    for d, desc, out, inn in [("02", "Para Poupança de Acesso Imediato", "", "50,00"),
                              ("05", "De Poupança de Acesso Imediato", "20,00", ""),
                              ("30", "Pagamento de juros para subconta", "", "1,01")]:
        b = round(b + (float(inn.replace(",", ".")) if inn else -float(out.replace(",", "."))), 2)
        row((20, f"{d}/{month:02d}/2026"), (75, f"{d}/{month:02d}/2026"), (130, desc),
            (300, f"{out}€" if out else ""), (400, f"{inn}€" if inn else ""), (500, f"{b:.2f}".replace(".", ",") + "€"))
    c.save()
    return buf.getvalue()


class TestRevolutStatement(unittest.TestCase):
    def test_registered_and_detected(self):
        self.assertEqual(sr.get_bank("Revolut").code, "REV")
        self.assertEqual(sr.detect_bank("… Revolut Bank UAB Sucursal em Portugal …").code, "REV")

    def test_month_numbers_skip_moves_between_own_pockets(self):
        from app.services.statement_reports import revolut

        d = revolut.summarize(_revolut_pdf())
        self.assertEqual(d["month"], "2026-10")
        self.assertEqual(d["warnings"], [])
        self.assertEqual(d["opening"], 100.0)
        self.assertEqual(d["put_in"], 50.0)          # only the card top-up
        self.assertEqual(d["taken_out"], 20.0)       # payment 18 + IBKR 2
        self.assertEqual(d["by_kind"]["invest"], 2.0)
        self.assertEqual(d["interest"], 1.01)
        self.assertEqual(d["closing"], 131.01)       # 100 + 50 − 20 + 1,01
        self.assertEqual(d["internal_count"], 4)

    def test_generates_pdf(self):
        rep = sr.generate_report("REV", _revolut_pdf())
        self.assertEqual(rep.filename, "Relatorio_Revolut_Outubro_2026.pdf")
        self.assertTrue(rep.pdf.startswith(b"%PDF"))
        self.assertEqual(rep.warnings, [])

    def test_rejects_other_banks(self):
        from tests.test_statement_reports import _synthetic_ca_statement

        with self.assertRaises(sr.StatementParseError):
            sr.generate_report("REV", _synthetic_ca_statement())


class TestNetWorthFollowsRevolut(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        engine = create_engine(f"sqlite:///{self.root}/app.db")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        user = User(username="u", password_hash="x")
        self.db.add(user)
        self.db.commit()
        self.fin = os.path.join(self.root, "ws_financas.db")
        instance_service.init_finance_db(self.fin)
        self.inst = DatabaseInstance(owner_id=user.id, name="w", finance_db_path=self.fin, logic_db_path="l")
        self.db.add(self.inst)
        self.db.commit()
        self.user = user

    def _add(self, month: str, pdf: bytes, sha: str) -> BankStatement:
        rel = f"statements/{self.inst.id}/{sha}.pdf"
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_bytes(pdf)
        row = BankStatement(instance_id=self.inst.id, owner_id=self.user.id, original_filename=f"{sha}.pdf",
                            stored_filename=f"{sha}.pdf", statement_month=month, bank_name="Revolut",
                            file_size=len(pdf), sha256=sha, storage_rel_path=rel)
        self.db.add(row)
        self.db.commit()
        return row

    def test_link_sets_emergency_fund_to_latest_closing_and_follows_new_statements(self):
        net_worth_service.set_balances(self.fin, emergency_fund=2000)
        self._add("2026-10", _revolut_pdf(10), "oct")
        lk = bank_balance_link.link(self.db, self.root, self.inst, "REV")
        self.assertEqual(lk["statement_month"], "2026-10")
        s = net_worth_service.summary(self.fin, with_history=True)
        self.assertEqual(s["totals"]["emergency_fund"], 131.01)
        self.assertEqual(s["totals"]["net_worth"], 131.01)
        self.assertIn({"day": "2026-10-30", "assets": 131.01, "liabilities": 0.0, "net_worth": 131.01}, s["history"])

        # next month's statement arrives -> balance follows without touching anything
        self._add("2026-11", _revolut_pdf(11, "131,01", "162,02"), "nov")
        bank_balance_link.sync(self.db, self.root, self.inst)
        s = net_worth_service.summary(self.fin)
        self.assertEqual(s["totals"]["net_worth"], 162.02)
        self.assertEqual(s["links"]["emergency_fund"]["as_of"], "2026-11-30")

        ov = bank_balance_link.overview(self.db, self.root, self.inst.id)
        self.assertEqual([m["month"] for m in ov["months"]], ["2026-10", "2026-11"])
        self.assertEqual(ov["totals"]["put_in"], 100.0)
        self.assertEqual(ov["totals"]["closing"], 162.02)

    def test_unlinked_workspace_is_left_alone(self):
        net_worth_service.set_balances(self.fin, emergency_fund=2000)
        self._add("2026-10", _revolut_pdf(10), "oct")
        self.assertIsNone(bank_balance_link.sync(self.db, self.root, self.inst))
        self.assertEqual(net_worth_service.get_balances(self.fin)["emergency_fund"], 2000)

    def test_unlink_keeps_last_value(self):
        self._add("2026-10", _revolut_pdf(10), "oct")
        bank_balance_link.link(self.db, self.root, self.inst, "REV")
        bank_balance_link.link(self.db, self.root, self.inst, None)
        self.assertEqual(net_worth_service.get_links(self.fin), {})
        self.assertEqual(net_worth_service.get_balances(self.fin)["emergency_fund"], 131.01)

    def test_only_revolut_can_be_linked(self):
        with self.assertRaises(ValueError):
            bank_balance_link.link(self.db, self.root, self.inst, "CA")


if __name__ == "__main__":
    unittest.main()
