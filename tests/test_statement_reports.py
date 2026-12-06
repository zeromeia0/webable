import dataclasses
import io
from datetime import date
import unittest

from app.services import statement_reports as sr


def _synthetic_ca_statement() -> bytes:
    """A tiny PDF laid out like a Crédito Agrícola Extracto Integrado."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lines = [
        "CREDITO AGRICOLA",
        "Conta D.O.: 40123456789",
        "DEPOSITOS A ORDEM CONTA SUPERJOVEM",
        "EXTRACTO No 007/2026 - Periodo de 01-07-2026 a 31-07-2026",
        "DATA EMISSAO: 01-08-2026",
        "Saldo Contabilistico em 30-06-2026        100,00",
        "01-07-26  01-07-26  ORDENADOS -IEFP                   500,00     600,00",
        "02-07-26  02-07-26  COMPRA PINGO DOCE LX 4446629/63    20,50     579,50",
        "03-07-26  03-07-26  COMPRA BOLT 4446629/63              7,30     572,20",
        "04-07-26  04-07-26  TRF AFT VISA REVOLUT 123          200,00     372,20",
        "05-07-26  05-07-26  COMPRA LOJA MISTERIO 4446629/63    12,00     360,20",
    ]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Courier", 8)
    y = 800
    for line in lines:
        c.drawString(30, y, line)
        y -= 14
    c.save()
    return buf.getvalue()


def _synthetic_nb_statement() -> bytes:
    """A tiny PDF laid out like a Novo Banco Extrato Integrado (descriptions wrap onto a 2nd line)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    D = 150  # x where the description column starts
    rows = [  # (date, value date, description, wrapped line, amount, balance)
        ("06.10.26", "05.10.26", "Compra Mb Cartão ****111* Pingo Doce Lx", "Lisboa", "20,50", "79,50"),
        ("07.10.26", "07.10.26", "Trf Cred Sepa+ De Empresa Exemplo Lda", "", "900,00", "979,50"),
        ("08.10.26", "08.10.26", "Uber       Eats             12,00 Eur Cartão ****111*", "", "12,00", "967,50"),
        ("09.10.26", "09.10.26", "Trf Imediata Sepa+ App 123 Para Ana Teste", "Silva Exe", "50,00", "917,50"),
        ("10.10.26", "10.10.26", "Trf Imediata Sepa+ De Ana Teste Silva Exemplo", "", "80,00", "997,50"),
        ("11.10.26", "11.10.26", "Levantamento Mb Cartão **** 111*", "", "40,00", "957,50"),
        ("12.10.26", "10.10.26", "Compra Mb Cartão ****111* Loja Misterio", "Porto", "7,00", "950,50"),
    ]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Courier", 7)
    y = 800

    def put(x, text):
        c.drawString(x, y, text)

    for x, t in [(30, "EXTRATO INTEGRADO"), (30, "Extrato Integrado nº 10/2026"),
                 (30, "Data Extrato Atual 05.11.2026"), (30, "MOVIMENTOS DE CONTA"),
                 (30, "CONTA NB TESTE-DO nº 0001 2345 6789 de 05.10.2026 a 05.11.2026")]:
        put(x, t)
        y -= 12
    put(30, "05.10.26")
    put(D, "SALDO ANTERIOR")
    put(520, "100,00")
    y -= 12
    for d, v, desc, more, amt, bal in rows:
        put(30, d)
        put(80, v)
        put(D, desc)
        put(440, amt)
        put(520, bal)
        y -= 10
        if more:
            put(D, more)
            y -= 10
        y -= 4
    put(380, "TOTAL")
    put(440, "129,50")
    put(480, "980,00")
    y -= 12
    put(30, "05.11.26")
    put(D, "SALDO CONTABILÍSTICO")
    put(520, "950,50")
    y -= 20
    put(30, "O Novo Banco, S.A. - Swift Address - BESCPTPL")
    c.save()
    return buf.getvalue()


class TestStatementReports(unittest.TestCase):
    def test_registry_has_credito_agricola_default(self):
        self.assertEqual(sr.DEFAULT_BANK, "CA")
        for spelling in ("CA", "ca", "Crédito Agrícola", "credito agricola", "CA - Crédito Agrícola"):
            self.assertEqual(sr.get_bank(spelling).code, "CA", spelling)
        self.assertIsNone(sr.get_bank("nope"))
        self.assertEqual(sr.get_bank("novo banco").code, "NB")
        self.assertIsNone(sr.get_bank("Santander"))  # known bank, no report yet

    def test_detect_bank_from_text(self):
        self.assertEqual(sr.detect_bank("CAIXA DE CRÉDITO AGRÍCOLA MÚTUO").code, "CA")
        self.assertEqual(sr.detect_bank("O Novo Banco, S.A. é uma entidade").code, "NB")
        self.assertIsNone(sr.detect_bank("Banco Santander Totta"))
        self.assertIsNone(sr.detect_bank(None))

    def test_unknown_bank_is_rejected(self):
        with self.assertRaises(sr.StatementParseError):
            sr.generate_report("nope", b"%PDF")

    def test_non_statement_pdf_is_rejected(self):
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(50, 750, "Just a random PDF")
        c.save()
        with self.assertRaises(sr.StatementParseError):
            sr.generate_report("CA", buf.getvalue())

    def test_listing_classifies_movements(self):
        lines = sr.list_transactions("CA", _synthetic_ca_statement())
        text = "\n".join(lines)
        self.assertIn("Supermercado", text)
        self.assertIn("Transportes", text)
        self.assertIn("Investimentos (Revolut)", text)
        self.assertIn("Outros (por identificar)", text)

    def test_generates_pdf(self):
        rep = sr.generate_report("CA", _synthetic_ca_statement())
        self.assertEqual(rep.filename, "Relatorio_Gastos_Julho_2026.pdf")
        self.assertTrue(rep.pdf.startswith(b"%PDF"))
        self.assertEqual(rep.warnings, [])
        self.assertEqual(len(rep.unknown), 1)

    def test_novo_banco_listing(self):
        from app.services.statement_reports import novo_banco

        old = novo_banco.PROFILE
        novo_banco.PROFILE = dataclasses.replace(
            old, owner_match=("ANA TESTE",), invest_match=("VISA REVOLUT", "PARA ANA TESTE"))
        try:
            text = "\n".join(sr.list_transactions("NB", _synthetic_nb_statement()))
        finally:
            novo_banco.PROFILE = old
        self.assertNotIn("AVISO", text)
        self.assertIn("Supermercado                 COMPRA PINGO DOCE\n", text)
        self.assertIn("Restauração                  COMPRA UBER EATS", text)
        self.assertIn("Levantamentos (numerário)    LEVANTAMENTO MB", text)
        self.assertIn("Contas próprias / Revolut    TRF PARA ANA TESTE SILVA EXE", text)
        self.assertIn("Outros (por identificar)     COMPRA LOJA MISTERIO", text)

    def test_inflows_list_each_person(self):
        from app.services.statement_reports import credito_agricola as ca

        st = ca.Statement(opening=0)
        for raw, amt in [("TRF DE MARIA LUCIA OLIVEIRA", 50), ("IPS/R123-VITOR MANUEL", 3),
                         ("TRF DE MARIA SOUSA", 7), ("TRF DE MARIA LUCIA OLIVEIRA", 10)]:
            st.txs.append(ca.Tx(date(2026, 10, 1), raw, amt, False, 0))
        r = ca.build_report(st)
        self.assertEqual(dict(r.inflows), {"Entrada de Maria Oliveira": 60, "Entrada de Maria Sousa": 7,
                                           "Entrada de Vitor": 3})

    def test_novo_banco_generates_pdf(self):
        rep = sr.generate_report("NB", _synthetic_nb_statement())
        self.assertEqual(rep.filename, "Relatorio_Gastos_Outubro_2026.pdf")
        self.assertTrue(rep.pdf.startswith(b"%PDF"))
        self.assertEqual(rep.warnings, [])

    def test_novo_banco_rejects_ca_statement(self):
        with self.assertRaises(sr.StatementParseError):
            sr.generate_report("NB", _synthetic_ca_statement())


class TestKnownBanks(unittest.TestCase):
    def test_codes_are_unique_and_short(self):
        from app.services import banks

        codes = [b.code for b in banks.BANKS]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertTrue(all(2 <= len(c) <= 3 for c in codes))

    def test_normalize_bank_name(self):
        from app.services import banks

        self.assertEqual(banks.normalize_bank_name("ca"), "Crédito Agrícola")
        self.assertEqual(banks.normalize_bank_name("caixa geral de depositos"), "Caixa Geral de Depósitos")
        self.assertEqual(banks.normalize_bank_name("CGD - Caixa Geral de Depósitos"), "Caixa Geral de Depósitos")
        self.assertEqual(banks.normalize_bank_name("  Banco Qualquer  "), "Banco Qualquer")  # Other
        self.assertIsNone(banks.normalize_bank_name("   "))


if __name__ == "__main__":
    unittest.main()
