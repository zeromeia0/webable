"""Known banks: a short code (2–3 letters) + full name, for the bank picker on statements.

The picker matches what the user types against the code, the name and the aliases, ignoring
case and accents ("CA", "credito agricola" and "Crédito Agrícola" all find CA). Anything not
in the list can still be typed in as "Other" and is stored as written.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class KnownBank:
    code: str
    name: str
    country: str
    aliases: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return f"{self.code} - {self.name}"


BANKS: list[KnownBank] = [
    # Portugal
    KnownBank("CA", "Crédito Agrícola", "PT", ("Caixa de Crédito Agrícola", "Credito Agricola Mutuo")),
    KnownBank("CGD", "Caixa Geral de Depósitos", "PT", ("Caixa Geral",)),
    KnownBank("BCP", "Millennium BCP", "PT", ("Millennium", "Banco Comercial Português")),
    KnownBank("SAN", "Santander", "PT", ("Santander Totta", "Banco Santander")),
    KnownBank("NB", "Novo Banco", "PT", ("Novobanco",)),
    KnownBank("BPI", "BPI", "PT", ("Banco BPI", "Banco Português de Investimento")),
    KnownBank("MTP", "Montepio", "PT", ("Banco Montepio", "Caixa Económica Montepio Geral")),
    KnownBank("BKT", "Bankinter", "PT"),
    KnownBank("ACT", "ActivoBank", "PT", ("Activo Bank",)),
    # Online / Europe
    KnownBank("REV", "Revolut", "EU"),
    KnownBank("N26", "N26", "EU"),
    KnownBank("WIS", "Wise", "EU", ("TransferWise",)),
    # Brazil
    KnownBank("NU", "Nubank", "BR", ("Nu Pagamentos",)),
    KnownBank("ITA", "Itaú", "BR", ("Itau Unibanco",)),
    KnownBank("BB", "Banco do Brasil", "BR"),
    KnownBank("CEF", "Caixa Econômica Federal", "BR", ("Caixa Federal",)),
    KnownBank("BRA", "Bradesco", "BR"),
    KnownBank("SCB", "Sicoob", "BR"),
    KnownBank("INT", "Banco Inter", "BR", ("Inter",)),
]


def fold(s: str | None) -> str:
    """Lowercase, no accents, single spaces — for matching."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


def resolve(text: str | None) -> KnownBank | None:
    """The known bank that ``text`` names exactly (code, name, alias or "CODE - Name"), else None."""
    t = fold(text)
    if not t:
        return None
    for b in BANKS:
        keys = {fold(b.code), fold(b.name), fold(b.label), *(fold(a) for a in b.aliases)}
        if t in keys:
            return b
    return None


def normalize_bank_name(text: str | None) -> str | None:
    """What to store: the canonical name for a known bank, otherwise the text as typed (Other)."""
    raw = re.sub(r"\s+", " ", (text or "")).strip()[:120]
    if not raw:
        return None
    b = resolve(raw)
    return b.name if b else raw


def picker_options() -> list[dict]:
    """JSON for the bank picker in the page."""
    return [
        {"code": b.code, "name": b.name, "label": b.label, "country": b.country,
         "search": " ".join(fold(x) for x in (b.code, b.name, *b.aliases))}
        for b in BANKS
    ]
