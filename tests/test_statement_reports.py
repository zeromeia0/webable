import io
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


class TestStatementReports(unittest.TestCase):
    def test_registry_has_credito_agricola_default(self):
        self.assertEqual(sr.DEFAULT_BANK, "CA")
        for spelling in ("CA", "ca", "Crédito Agrícola", "credito agricola", "CA - Crédito Agrícola"):
            self.assertEqual(sr.get_bank(spelling).code, "CA", spelling)
        self.assertIsNone(sr.get_bank("nope"))
        self.assertIsNone(sr.get_bank("Santander"))  # known bank, no report yet

    def test_detect_bank_from_text(self):
        self.assertEqual(sr.detect_bank("CAIXA DE CRÉDITO AGRÍCOLA MÚTUO").code, "CA")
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
