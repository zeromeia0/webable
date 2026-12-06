"""
Relatório de Gastos a partir do extracto de um banco.

Cada banco é um módulo neste pacote com duas funções:
    generate(source: str | bytes) -> GeneratedReport   # PDF do relatório
    listing(source: str | bytes) -> list[str]          # movimentos + categorias (debug)

Para acrescentar um banco: cria ``<banco>.py`` com essas duas funções e junta-o a BANKS
(o código tem de existir em app/services/banks.py).
"""
from __future__ import annotations

import importlib
import re
import threading
from dataclasses import dataclass, field

from .. import banks as known_banks


class StatementParseError(ValueError):
    """O PDF não é um extracto que este banco saiba ler."""


@dataclass
class GeneratedReport:
    filename: str
    pdf: bytes
    summary: str = ""
    unknown: list[str] = field(default_factory=list)   # movimentos "por identificar"
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ReportBank:
    code: str        # o mesmo código de app/services/banks.py (ex.: "CA")
    statement: str   # que documento do banco é esperado
    module: str
    detect: str      # regex que identifica o banco no texto do extracto
    report_prefix: str = "Relatorio_Gastos_"  # início do nome do PDF gerado

    @property
    def name(self) -> str:
        b = known_banks.resolve(self.code)
        return b.name if b else self.code


# Bancos com relatório. Os outros (app/services/banks.py) só podem guardar extractos por agora.
BANKS: list[ReportBank] = [
    ReportBank("CA", "Extracto Integrado (PDF)", "credito_agricola", r"CR[ÉE]DITO\s+AGR[ÍI]COLA"),
    ReportBank("NB", "Extrato Integrado (PDF)", "novo_banco", r"O Novo Banco, S\.A\.|novobanco|BESCPTPL"),
    ReportBank("REV", "Extrato de EUR (PDF)", "revolut", r"Revolut Bank UAB|REVOPTP2",
               "Relatorio_Revolut_"),
]
DEFAULT_BANK = BANKS[0].code

# matplotlib (pyplot) não é thread-safe; o site corre os pedidos em threads.
_lock = threading.Lock()


def get_bank(bank: str | None) -> ReportBank | None:
    """Aceita o código ("CA"), o nome ("Crédito Agrícola") ou "CA - Crédito Agrícola"."""
    kb = known_banks.resolve(bank)
    code = kb.code if kb else (bank or "").strip().upper()
    return next((b for b in BANKS if b.code == code), None)


def detect_bank(text: str | None) -> ReportBank | None:
    """Banco com relatório cujo nome aparece no texto do extracto."""
    if not text:
        return None
    return next((b for b in BANKS if re.search(b.detect, text, re.I)), None)


def _module(bank: str):
    rb = get_bank(bank)
    if not rb:
        raise StatementParseError(f"Ainda não há relatório para extractos de {bank!r}. Disponíveis: "
                                  + ", ".join(f"{b.code} ({b.name})" for b in BANKS))
    return importlib.import_module(f"{__name__}.{rb.module}")


def generate_report(bank: str, source: str | bytes) -> GeneratedReport:
    mod = _module(bank)
    with _lock:
        return mod.generate(source)


def list_transactions(bank: str, source: str | bytes) -> list[str]:
    return _module(bank).listing(source)
