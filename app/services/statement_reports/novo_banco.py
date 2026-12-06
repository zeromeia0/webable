"""
Novo Banco — gera o "Relatório de Gastos" (PDF) a partir de um Extrato Integrado do
novobanco (PDF).

Só a leitura do PDF é própria deste banco. Cada movimento é reescrito no vocabulário do
Crédito Agrícola ("COMPRA PINGO DOCE", "TRF ...", "LEVANTAMENTO", "COMISSÃO ...") e daí
para a frente usa-se a classificação, os nomes das categorias, os gráficos e o PDF de
credito_agricola.py — por isso as regras de categorias (CATEGORY_RULES) são as mesmas.

    ./create_relatorio Extrato.pdf --bank NB
"""
from __future__ import annotations

import re
from datetime import date

from . import GeneratedReport, StatementParseError
from . import credito_agricola as ca
from .credito_agricola import MONEY, Profile, Statement, Tx, parse_money, pdf_text

# =============================================================================
# CONFIGURAÇÃO
# =============================================================================

# Titular da conta, como aparece nas transferências para/de outras contas suas.
OWNER_MATCH = "LUARHA ALBUQUERQUE"
OWNER_FULL_NAME = "Luarha Albuquerque Borges Brito"

PROFILE = Profile(
    owner_match=(OWNER_MATCH,),
    owner_full_name=OWNER_FULL_NAME,
    family_match=None,
    family_full_name="—",
    family_short="família",
    # saídas para contas próprias: Revolut (carregamento com o cartão) e transferências para si
    invest_match=("VISA REVOLUT", "PARA " + OWNER_MATCH),
    salary_sources=(
        ("METROPOLITANO DE LISBOA", "Metro de Lisboa", "Salário — Metropolitano de Lisboa"),
        ("CENTRO FORMACAO PROFISSIONAL", "CFP", "Centro de Formação Profissional"),
    ),
    extra_rules=(
        ("Seguros", ["GAMALIFE", "FIDELIDADE", "TRANQUILIDADE", "ALLIANZ", "GENERALI"]),
        ("Impostos e Segurança Social", ["SEGURANCA SOCIAL", "SEGURANÇA SOCIAL", "AUTORIDADE TRIBUTARIA"]),
        ("Tecnologia / Subscrições", ["UBER ONE"]),
        ("Supermercado", ["PD "]),  # Pingo Doce abreviado
    ),
    invest_category="Contas próprias / Revolut",
    invest_short="Contas próprias",
    invest_card="Contas próprias (líquido)",
    invest_table="Transferências para contas próprias (líquido)",
    invest_phrase="transferências para as tuas outras contas (Revolut, etc.)",
    back_label=f"Recebido de {OWNER_FULL_NAME}",
    red_note=("Valores a vermelho são transferências vindas das tuas outras contas; foram "
              "descontadas do total enviado para elas."),
    back_note="foram descontadas do que enviaste para as tuas outras contas.",
)

# =============================================================================
# LEITURA DO PDF
# =============================================================================

D = r"\d{2}\.\d{2}\.\d{2}"
TX_RE = re.compile(rf"^(\s*)({D})\s+({D})\s+(.+?)\s+({MONEY})\s+({MONEY})\s*$")
OPENING_RE = re.compile(rf"^\s*{D}\s+SALDO ANTERIOR\s+({MONEY})\s*$")
CLOSING_RE = re.compile(rf"^\s*{D}\s+SALDO CONTABIL[ÍI]STICO\s+({MONEY})\s*$")
TOTAL_RE = re.compile(rf"^\s*TOTAL\s+({MONEY})\s+({MONEY})\s*$")
# linhas de cabeçalho/rodapé de página que interrompem a continuação de um descritivo
PAGE_BREAK_RE = re.compile(r"EXTINT\d+|P[áa]gina \d+\|\d+|^\s*CONTA .* n[ºo°]|^\s*Data\b|^\s*Valor\s*$")


def _d(s: str) -> date:
    d, m, y = s.split(".")
    y = int(y)
    return date(y + 2000 if y < 100 else y, int(m), int(d))


def _money_or_zero(m) -> float:
    return parse_money(m.group(1)) if m else 0.0


def _tidy(s: str) -> str:
    s = re.sub(r"\b((?:[A-Za-zÀ-ÿ] ){2,}[A-Za-zÀ-ÿ])\b", lambda m: m.group(1).replace(" ", ""), s)  # "L I S B O A"
    return re.sub(r"\s+", " ", s).strip()


CARD = r"Cart[ãa]o\s*\*+\s*\d+\*"


def normalize(first: str, rest: list[str]) -> str:
    """Descritivo do novobanco -> descritivo ao estilo do Crédito Agrícola (MAIÚSCULAS)."""
    first = re.sub(r"(?:\s+[A-Za-z]){2,}\s*$", "", first)  # cidade soletrada no fim: "Continente  L I S"
    first = _tidy(first).rstrip("-").strip()
    full = _tidy(" ".join([first, *rest]))
    # compras com cartão: "Compra Mb Cartão ****227* Metro Lisboa" (+ localidade na linha seguinte)
    m = re.match(rf"^Compra(?: Mb| Mbway)? {CARD}\s*(.*)$", first, re.I)
    if m:
        return "COMPRA " + _tidy(re.sub(r"\s*\d{4}-\d{3}.*$", "", m.group(1))).upper()
    # compras online: "Apple.Com/Bill 1,99 Eur Cartão ****227*"
    m = re.match(rf"^(.*?)\s+({MONEY})\s+([A-Za-z]{{3}})\s+{CARD}\s*$", first)
    if m:
        name, cur = m.group(1).upper(), m.group(3).upper()
        return f"COMPRA {name}" + ("" if cur == "EUR" else f" {cur} {m.group(2)}")
    # carregamento da Revolut com o cartão: "Transação Visa Ordem Cliente Cartão ****227*" + "Revolut 5216"
    m = re.match(rf"^Transa[çc][ãa]o Visa .*?{CARD}\s*(.*)$", full, re.I)
    if m:
        return ("TRF VISA " + m.group(1)).upper().strip()
    if re.match(r"^Levantamento", first, re.I):
        return "LEVANT MB"  # o classificador mostra "LEVANTAMENTO MB"
    # transferências
    m = re.match(r"^Trf .*?\b(De|Para|P/)\s+(.*)$", full, re.I)
    if m:
        who = m.group(2)
        if m.group(1).upper() == "DE":
            return "TRF DE " + who.upper()
        return ("TRF PARA " if m.group(1).upper() == "PARA" else "TRF ") + who.upper()
    m = re.match(r"^Pag Serv App \d+\s+(\d+)", first, re.I)
    if m:
        return f"PAG SERV ENTIDADE {m.group(1)}"
    m = re.match(r"^Cobran[çc]a Sdd\s+(.*)$", first, re.I)
    if m:
        return "DD " + _tidy(m.group(1)).upper()
    if re.match(r"^Manuten[çc][ãa]o Conta", first, re.I):
        return "COMISSÃO DE MANUTENÇÃO DE CONTA"
    if re.match(r"^Imposto", first, re.I):
        return "IMPOSTO DO SELO S/ " + ("MANUTENÇÃO DE CONTA" if "MANUTEN" in full.upper() else "COMISSÕES")
    if re.match(r"^Comiss", first, re.I):
        return "COMISSÃO " + first[len("Comiss"):].upper().lstrip("ÃAOÕES ").strip()
    return full.upper()


def parse_statement(source: str | bytes) -> Statement:
    text = pdf_text(source)
    if not text.strip():
        raise StatementParseError("Não consegui tirar texto deste PDF. Instala o pdftotext (pacote "
                                  "poppler-utils / poppler): o pypdf não lê as letras dos extratos do Novo Banco.")
    if not re.search(r"novo\s*banco|BESCPTPL", text, re.I):
        raise StatementParseError("Isto não parece um extrato do Novo Banco.")
    st = Statement(bank="Novo Banco", account_type="Conta à Ordem", doc_name="Extrato Integrado",
                   number_label="Extrato", product="")
    m = re.search(r"Extrato Integrado n[ºo°]\s*(\d+/\d+)", text)
    st.number = m.group(1) if m else ""
    m = re.search(r"CONTA (.+?)-DO n[ºo°]\s*([\d ]+?)\s+de\s+(\d{2}\.\d{2}\.\d{4})\s+a\s+(\d{2}\.\d{2}\.\d{4})", text)
    if not m:
        raise StatementParseError("Não encontrei 'CONTA ... nº ... de ... a ...' — "
                                  "isto é um Extrato Integrado do Novo Banco?")
    st.product = m.group(1).strip().title().replace("Nb ", "NB ")
    st.account = m.group(2).replace(" ", "")
    st.period_start, st.period_end = _d(m.group(3)), _d(m.group(4))
    m = re.search(r"Data Extrato Atual\s+(\d{2})\.(\d{2})\.(\d{4})", text)
    st.issued = "-".join(m.groups()) if m else st.period_end.strftime("%d-%m-%Y")

    # só a secção de movimentos da conta à ordem (a primeira); acaba no saldo contabilístico
    start = text.find("MOVIMENTOS DE CONTA")
    lines = text[start if start >= 0 else 0:].splitlines()
    opening = None
    rows: list[tuple[str, str, str, float, float, list[str]]] = []  # dmov, ?, desc, amt, bal, cont.
    col = None  # coluna onde começa o descritivo
    totals = None
    for line in lines:
        if opening is None:
            mo = OPENING_RE.match(line)
            if mo:
                opening = parse_money(mo.group(1))
            continue
        if CLOSING_RE.match(line):
            st.closing = parse_money(CLOSING_RE.match(line).group(1))
            break
        mt = TOTAL_RE.match(line)
        if mt:
            totals = (parse_money(mt.group(1)), parse_money(mt.group(2)))
            col = None
            continue
        mm = TX_RE.match(line)
        if mm:
            _, dmov, _dval, desc, amt, bal = mm.groups()
            rows.append((dmov, line.strip(), desc, parse_money(amt), parse_money(bal), []))
            col = mm.start(4)
            continue
        if PAGE_BREAK_RE.search(line):
            col = None
            continue
        s = line.strip()
        if not s or col is None or not line.startswith(" "):
            continue  # vazias e textos da margem ("Processado por Computador", "DN - ...")
        indent = len(line) - len(line.lstrip())
        if abs(indent - col) <= 6 and rows:
            rows[-1][5].append(s)
    if opening is None:
        raise StatementParseError("Não encontrei o saldo inicial ('SALDO ANTERIOR').")
    st.opening = opening

    prev = opening
    for dmov, raw_line, desc, amount, balance, cont in rows:
        if abs(round(prev - amount, 2) - balance) < 0.005:
            is_debit = True
        elif abs(round(prev + amount, 2) - balance) < 0.005:
            is_debit = False
        else:
            st.warnings.append(f"Saldo não bate na linha: {raw_line}")
            is_debit = balance < prev
        st.txs.append(Tx(_d(dmov), normalize(desc, cont), amount, is_debit, balance))
        prev = balance
    if not st.txs:
        raise StatementParseError("Nenhum movimento encontrado no extrato.")
    if not st.closing:
        st.closing = st.txs[-1].balance
    elif abs(st.closing - st.txs[-1].balance) > 0.005:
        st.warnings.append(f"Saldo final {st.closing:.2f} ≠ saldo do último movimento {st.txs[-1].balance:.2f}")
    if totals:
        deb = round(sum(t.amount for t in st.txs if t.is_debit), 2)
        cred = round(sum(t.amount for t in st.txs if not t.is_debit), 2)
        if abs(deb - totals[0]) > 0.005 or abs(cred - totals[1]) > 0.005:
            st.warnings.append(f"Totais não batem: lidos {deb:.2f} / {cred:.2f}, "
                               f"extrato diz {totals[0]:.2f} / {totals[1]:.2f} — falta algum movimento?")
    return st


# =============================================================================
# ENTRADA (ver statement_reports/__init__.py)
# =============================================================================

def generate(source: str | bytes) -> GeneratedReport:
    return ca.generate_from(parse_statement(source), PROFILE)


def listing(source: str | bytes) -> list[str]:
    return ca.listing_from(parse_statement(source), PROFILE)
