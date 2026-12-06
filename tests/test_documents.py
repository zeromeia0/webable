import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import BankStatement, DatabaseInstance, Document, User
from app.services import bank_statement_service, document_service


def _pdf(tag: str) -> bytes:
    return b"%PDF-1.4\n" + tag.encode() + b"\n%%EOF"


class _DbCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        engine = create_engine(f"sqlite:///{self.root}/app.db")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.user = User(username="u", password_hash="x")
        self.db.add(self.user)
        self.db.commit()
        self.inst = DatabaseInstance(owner_id=self.user.id, name="w", finance_db_path="f", logic_db_path="l")
        self.db.add(self.inst)
        self.db.commit()


class TestDisplayFilename(unittest.TestCase):
    clean = staticmethod(bank_statement_service.sanitize_display_filename)

    def test_keeps_spaces_and_accents_adds_pdf(self):
        self.assertEqual(self.clean("  Extrato Setembro  "), "Extrato Setembro.pdf")
        self.assertEqual(self.clean("Declaração IRS.PDF"), "Declaração IRS.pdf")

    def test_strips_path_and_reserved_chars(self):
        self.assertEqual(self.clean("../a/b"), "_a_b.pdf")
        self.assertEqual(self.clean('x:y*"z'), "x_y__z.pdf")

    def test_empty(self):
        self.assertIsNone(self.clean("   "))
        self.assertIsNone(self.clean(".pdf"))


class TestRenameStatement(_DbCase):
    def _stmt(self, name):
        row = BankStatement(
            instance_id=self.inst.id, owner_id=self.user.id, original_filename=name, stored_filename="s.pdf",
            statement_month="2026-09", file_size=1, sha256=name, storage_rel_path="statements/x/s.pdf",
        )
        self.db.add(row)
        self.db.commit()
        return row

    def test_rename_changes_only_name(self):
        row = self._stmt("a.pdf")
        self.assertIsNone(bank_statement_service.rename_statement(self.db, row, "Setembro 2026"))
        self.assertEqual(row.original_filename, "Setembro 2026.pdf")
        self.assertEqual(row.stored_filename, "s.pdf")
        self.assertEqual(row.storage_rel_path, "statements/x/s.pdf")

    def test_rename_rejects_clash_and_empty(self):
        self._stmt("a.pdf")
        row = self._stmt("b.pdf")
        self.assertIn("already", bank_statement_service.rename_statement(self.db, row, "a"))
        self.assertIsNotNone(bank_statement_service.rename_statement(self.db, row, "  "))
        self.assertEqual(row.original_filename, "b.pdf")


class TestDocuments(_DbCase):
    def test_category_create_rules(self):
        cat, err = document_service.create_category(self.db, self.inst.id, "  Tax   documents ")
        self.assertIsNone(err)
        self.assertEqual(cat.name, "Tax documents")
        self.assertIsNotNone(document_service.create_category(self.db, self.inst.id, "tax DOCUMENTS")[1])
        self.assertIsNotNone(document_service.create_category(self.db, self.inst.id, "")[1])
        self.assertIsNotNone(document_service.create_category(self.db, self.inst.id, "Bank statements")[1])

    def test_upload_duplicates_rename_and_delete(self):
        cat, _ = document_service.create_category(self.db, self.inst.id, "Reports")
        save = lambda content, name, month="": document_service.save_document(  # noqa: E731
            self.db, self.root, self.inst, cat, self.user.id,
            content=content, original_filename=name, doc_month=month, source=None,
        )
        row, err = save(_pdf("one"), "r1.pdf", "2026-03")
        self.assertIsNone(err)
        self.assertEqual(row.doc_month, "2026-03")
        stored = self.root / row.storage_rel_path
        self.assertTrue(stored.is_file())
        self.assertIn("same content", save(_pdf("one"), "other.pdf")[1])
        self.assertIn("same name", save(_pdf("two"), "r1.pdf")[1])
        self.assertIn("YYYY-MM", save(_pdf("three"), "r3.pdf", "march")[1])
        self.assertIsNotNone(save(b"not a pdf", "x.pdf")[1])

        before = stored.read_bytes()
        self.assertIsNone(document_service.rename_document(self.db, row, "Annual report"))
        self.assertEqual(row.original_filename, "Annual report.pdf")
        self.assertEqual(stored.read_bytes(), before)

        document_service.delete_category(self.db, self.root, cat)
        self.assertFalse(stored.exists())
        self.assertEqual(self.db.query(Document).count(), 0)


class TestBuildZip(unittest.TestCase):
    def test_zip_has_every_file_with_unique_names(self):
        import io
        import zipfile

        root = Path(tempfile.mkdtemp())
        (root / "s").mkdir()
        for n in ("a", "b", "c"):
            (root / "s" / f"{n}.pdf").write_bytes(_pdf(n))
        data = document_service.build_zip(root, [
            ("Extrato.pdf", "s/a.pdf"), ("extrato.pdf", "s/b.pdf"), ("../evil.pdf", "s/c.pdf"),
            ("missing.pdf", "s/nope.pdf"),
        ])
        zf = zipfile.ZipFile(io.BytesIO(data))
        self.assertEqual(zf.namelist(), ["Extrato.pdf", "extrato (2).pdf", "evil.pdf"])
        self.assertEqual(zf.read("evil.pdf"), _pdf("c"))

    def test_zip_name(self):
        self.assertEqual(document_service.zip_name("Relatórios: 2026/10"), "Relatórios_ 2026_10")
        self.assertEqual(document_service.zip_name("  "), "documents")


if __name__ == "__main__":
    unittest.main()


class TestGeneratedSpendingReport(_DbCase):
    def _save(self, tag: str):
        return document_service.save_generated_report(
            self.db, self.root, self.inst, self.user.id,
            content=_pdf(tag), filename="Relatorio_Gastos_Julho_2026.pdf", doc_month="2026-07", source="Webable · CA",
        )

    def test_creates_default_category_and_dedupes_same_content(self):
        doc, created, err = self._save("a")
        self.assertIsNone(err)
        self.assertTrue(created)
        self.assertEqual(doc.category.name, document_service.SPENDING_REPORT_CATEGORY)
        self.assertEqual(doc.original_filename, "Relatorio_Gastos_Julho_2026.pdf")
        self.assertEqual(doc.doc_month, "2026-07")
        again, created2, _ = self._save("a")
        self.assertFalse(created2)
        self.assertEqual(again.id, doc.id)

    def test_changed_report_gets_version_suffix(self):
        self._save("a")
        doc, created, _ = self._save("b")
        self.assertTrue(created)
        self.assertEqual(doc.original_filename, "Relatorio_Gastos_Julho_2026_v2.pdf")

    def test_uses_category_already_holding_reports(self):
        cat, _ = document_service.create_category(self.db, self.inst.id, "Claude Report")
        document_service.save_document(self.db, self.root, self.inst, cat, self.user.id, content=_pdf("old"),
                                       original_filename="Relatorio_Gastos_Agosto_2026.pdf", doc_month="2026-08",
                                       source="Claude")
        doc, _, _ = self._save("new")
        self.assertEqual(doc.category_id, cat.id)


class TestDocumentOrder(_DbCase):
    def test_documents_listed_newest_month_first_undated_last(self):
        cat, _ = document_service.create_category(self.db, self.inst.id, "Reports")
        for i, month in enumerate(["2026-07", None, "2026-10", "2026-08"]):
            document_service.save_document(self.db, self.root, self.inst, cat, self.user.id, content=_pdf(str(i)),
                                           original_filename=f"f{i}.pdf", doc_month=month, source=None)
        months = [d.doc_month for d in document_service.list_documents(self.db, cat.id)]
        self.assertEqual(months, ["2026-10", "2026-08", "2026-07", None])


class TestReportCategoryChoice(_DbCase):
    def test_report_goes_to_chosen_category(self):
        cat, _ = document_service.create_category(self.db, self.inst.id, "Emergency Fund Revolut")
        doc, created, err = document_service.save_generated_report(
            self.db, self.root, self.inst, self.user.id, content=_pdf("r"),
            filename="Relatorio_Revolut_Outubro_2026.pdf", doc_month="2026-10", source="Webable · REV", category=cat,
        )
        self.assertIsNone(err)
        self.assertTrue(created)
        self.assertEqual(doc.category_id, cat.id)

    def test_suggestion_prefers_same_reports_then_bank_name(self):
        other, _ = document_service.create_category(self.db, self.inst.id, "Other")
        rev, _ = document_service.create_category(self.db, self.inst.id, "Emergency Fund Revolut")
        self.assertEqual(document_service.suggested_report_category(
            self.db, self.inst.id, "Relatorio_Revolut_", "Revolut").id, rev.id)
        document_service.save_document(self.db, self.root, self.inst, other, self.user.id, content=_pdf("x"),
                                       original_filename="Relatorio_Revolut_Julho_2026.pdf", doc_month=None, source=None)
        self.assertEqual(document_service.suggested_report_category(
            self.db, self.inst.id, "Relatorio_Revolut_", "Revolut").id, other.id)
        self.assertIsNone(document_service.suggested_report_category(self.db, self.inst.id, "Relatorio_Gastos_", "Novo Banco"))


class TestMoveDocument(_DbCase):
    def test_move_and_clash(self):
        a, _ = document_service.create_category(self.db, self.inst.id, "A")
        b, _ = document_service.create_category(self.db, self.inst.id, "B")
        doc, _ = document_service.save_document(self.db, self.root, self.inst, a, self.user.id, content=_pdf("1"),
                                                original_filename="x.pdf", doc_month=None, source=None)
        self.assertIsNone(document_service.move_document(self.db, doc, b))
        self.assertEqual(doc.category_id, b.id)
        other, _ = document_service.save_document(self.db, self.root, self.inst, a, self.user.id, content=_pdf("2"),
                                                  original_filename="x.pdf", doc_month=None, source=None)
        self.assertIn("already has a file called", document_service.move_document(self.db, other, b))
        self.assertEqual(other.category_id, a.id)


class TestCategoryOrder(_DbCase):
    def test_new_categories_go_last_and_order_is_saved(self):
        a, _ = document_service.create_category(self.db, self.inst.id, "A")
        b, _ = document_service.create_category(self.db, self.inst.id, "B")
        c, _ = document_service.create_category(self.db, self.inst.id, "C")
        names = lambda: [x.name for x in document_service.list_categories(self.db, self.inst.id)]  # noqa: E731
        self.assertEqual(names(), ["A", "B", "C"])
        self.assertIsNone(document_service.reorder_categories(self.db, self.inst.id, [c.id, a.id, b.id]))
        self.assertEqual(names(), ["C", "A", "B"])
        self.assertEqual(document_service.reorder_categories(self.db, self.inst.id, [999]), "Unknown category.")
        d, _ = document_service.create_category(self.db, self.inst.id, "D")
        self.assertEqual(names(), ["C", "A", "B", "D"])

    def test_collapse(self):
        a, _ = document_service.create_category(self.db, self.inst.id, "A")
        self.assertFalse(a.collapsed)
        document_service.set_collapsed(self.db, a, True)
        self.assertTrue(document_service.get_category(self.db, self.inst.id, a.id).collapsed)
