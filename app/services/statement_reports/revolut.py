"""
Revolut — lê o "Extrato de EUR" da Revolut (PDF) e faz as contas do mês:

    quanto colocaste  (carregamentos com cartão + transferências recebidas)
  − quanto tiraste    (pagamentos + transferências para investir, ex.: IBKR)
  + juros líquidos    (poupança)
  = quanto tens lá    (saldo final: conta corrente + poupanças)

Na Revolut o dinheiro para a poupança passa primeiro pela conta corrente: carregas a conta
e logo a seguir passas para a poupança, e para pagar fazes o caminho inverso. Esses
movimentos entre a conta corrente e as poupanças são só dinheiro a mudar de bolso — não
contam nem como colocado nem como tirado.

Usado pelo site (Report num extracto Revolut, resumo Revolut, net worth ligado à Revolut)
e pelo terminal (./create_relatorio Extrato.pdf --bank REV).
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import GeneratedReport, StatementParseError
from . import credito_agricola as ca
from .credito_agricola import C_BLUE, C_BORDER, C_GREEN, C_MUTED, C_RED, C_ROW_BG, C_RULE, C_TEXT, MONTHS_PT, eur, pdf_text

# =============================================================================
# CONFIGURAÇÃO
# =============================================================================

# Saídas para corretoras contam como "investido", não como gasto.
INVEST_MATCH = r"IBKR|INTERACTIVE\s*BROKERS|TRADING\s*212|DEGIRO|TRADE\s*REPUBLIC|\bXTB\b|LIGHTYEAR|FREEDOM24"
CURRENT_ACCOUNT = "Conta Corrente"

KIND_LABELS = {
    "topup": "Carregamentos com cartão",
    "received": "Transferências recebidas",
    "payment": "Pagamentos e transferências enviadas",
    "invest": "Investido (corretoras)",
    "interest": "Juros líquidos",
}

# =============================================================================
# LEITURA DO PDF
# =============================================================================

_SP = r"[   ]"
MONEY = rf"-?\d{{1,3}}(?:{_SP}\d{{3}})*,\d{{2}}"
M = rf"({MONEY})\s*€"
DATE = r"\d{2}/\d{2}/\d{4}"
TX_RE = re.compile(rf"^\s*({DATE})\s+({DATE})\s+(.+?)\s+{M}\s+{M}\s*$")
SUMMARY_RE = re.compile(rf"^(\S.*?)\s{{2,}}{M}\s+{M}\s+{M}\s+{M}\s*$")
SECTION_RE = re.compile(r"^\s*Opera[çc][õo]es (?:da conta|de (.+?)) de \d{1,2} de", re.I)
PERIOD_RE = re.compile(r"de (\d{1,2}) de (\w+) de (\d{4}) a (\d{1,2}) de (\w+) de (\d{4})")
NOISE_RE = re.compile(r"Comunicar perda|©|P[áa]gina \d+ de|Extrato de [A-Z]{3}|Gerado a|Revolut Bank UAB|"
                      r"F[áa]brica 390|^\s*Data\b|Data-Valor|Lan[çc]amento|contabil[íi]stico")


def money(s: str) -> float:
    return float(re.sub(_SP, "", s).replace(",", "."))


def _pt_date(d: str, month: str, y: str) -> date:
    m = [x.lower() for x in MONTHS_PT].index(month.lower()) + 1
    return date(int(y), m, int(d))


def _product_key(name: str) -> str:
    """'Conta (Conta Corrente)' -> 'Conta Corrente'; o resto fica igual."""
    return CURRENT_ACCOUNT if re.search(r"conta corrente", name, re.I) else re.sub(r"\s+", " ", name).strip()


@dataclass
class Product:
    name: str
    opening: float
    out: float
    inp: float
    closing: float


@dataclass
class RevTx:
    date: date
    product: str
    desc: str
    detail: str       # 1.ª linha de baixo ("Para: +351…", "De: *6299")
    amount: float     # sempre positivo
    is_debit: bool
    balance: float
    kind: str = ""    # topup | received | payment | invest | interest | internal

    @property
    def dm(self) -> str:
        return self.date.strftime("%d-%m")

    @property
    def who(self) -> str:
        d = re.sub(r"^(Para|De):\s*", "", self.detail).strip()
        return f"{self.desc} · {d}" if d and d not in self.desc else self.desc


@dataclass
class RevStatement:
    holder: str = ""
    iban: str = ""
    currency: str = "EUR"
    issued: str = ""
    period_start: date | None = None
    period_end: date | None = None
    products: list[Product] = field(default_factory=list)
    txs: list[RevTx] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def opening(self) -> float:
        return round(sum(p.opening for p in self.products), 2)

    @property
    def closing(self) -> float:
        return round(sum(p.closing for p in self.products), 2)


def _classify(tx: RevTx, product_names: set[str]) -> str:
    m = re.match(r"^(De|Para)\s+(.+)$", tx.desc)
    if m and _product_key(m.group(2)) in product_names | {CURRENT_ACCOUNT}:
        return "internal"
    if not tx.is_debit:
        if re.search(r"juros", tx.desc, re.I):
            return "interest"
        if re.search(r"carregamento", tx.desc, re.I):
            return "topup"
        return "received"
    if re.search(INVEST_MATCH, f"{tx.desc} {tx.detail}", re.I):
        return "invest"
    return "payment"


def parse_statement(source: str | bytes) -> RevStatement:
    text = pdf_text(source)
    if not text.strip():
        raise StatementParseError("Não consegui tirar texto deste PDF (instala o pdftotext / poppler).")
    if not re.search(r"Revolut", text) or "Resumo do saldo" not in text:
        raise StatementParseError("Isto não parece um extrato da Revolut (falta o 'Resumo do saldo').")
    st = RevStatement()
    m = re.search(r"Extrato de ([A-Z]{3})", text)
    st.currency = m.group(1) if m else "EUR"
    m = re.search(r"Gerado a (\d{2}/\d{2}/\d{4})", text)
    st.issued = m.group(1).replace("/", "-") if m else ""
    m = re.search(r"IBAN\s+([A-Z]{2}\d[\dA-Z ]{10,32}?)\s*$", text, re.M)
    st.iban = m.group(1).strip() if m else ""
    m = re.search(r"^([A-ZÀ-Ý]{2,}(?: [A-ZÀ-Ý]{2,}){1,5})\s*$", text.split("Resumo do saldo")[0], re.M)
    st.holder = m.group(1).strip() if m else ""
    m = PERIOD_RE.search(text[text.find("Operações"):] if "Operações" in text else text)
    if m:
        st.period_start = _pt_date(*m.group(1, 2, 3))
        st.period_end = _pt_date(*m.group(4, 5, 6))

    # resumo do saldo (só a 1.ª página: entre "Resumo do saldo" e as primeiras operações)
    head = text[text.find("Resumo do saldo"):]
    head = head[:head.find("Operações")] if "Operações" in head else head
    for line in head.splitlines():
        mm = SUMMARY_RE.match(line)
        if mm and not re.match(r"^\s*Total\b", mm.group(1)):
            st.products.append(Product(_product_key(mm.group(1)), *(money(mm.group(i)) for i in range(2, 6))))
    if not st.products:
        raise StatementParseError("Não encontrei as linhas do 'Resumo do saldo'.")
    names = {p.name for p in st.products}
    opening = {p.name: p.opening for p in st.products}

    product = None
    prev: dict[str, float] = dict(opening)
    last: RevTx | None = None
    for line in text.splitlines():
        ms = SECTION_RE.match(line)
        if ms:
            product = _product_key(ms.group(1)) if ms.group(1) else CURRENT_ACCOUNT
            last = None
            continue
        if product is None:
            continue
        mt = TX_RE.match(line)
        if mt:
            d, _dv, desc, amt_s, bal_s = mt.groups()
            amount, balance = money(amt_s), money(bal_s)
            p = prev.get(product, 0.0)
            if abs(round(p - amount, 2) - balance) < 0.005:
                is_debit = True
            elif abs(round(p + amount, 2) - balance) < 0.005:
                is_debit = False
            else:
                st.warnings.append(f"Saldo não bate ({product}): {line.strip()}")
                is_debit = balance < p
            dd, mo, yy = d.split("/")
            last = RevTx(date(int(yy), int(mo), int(dd)), product, re.sub(r"\s+", " ", desc).strip(), "",
                         amount, is_debit, balance)
            st.txs.append(last)
            prev[product] = balance
            continue
        s = line.strip()
        if not s or NOISE_RE.search(line):
            last = None
            continue
        if last is not None and not last.detail and line.startswith(" "):
            last.detail = s
    if product is None:
        raise StatementParseError("Não encontrei as operações ('Operações da conta …').")

    for t in st.txs:
        t.kind = _classify(t, names)
    for p in st.products:
        if p.name in prev and abs(prev[p.name] - p.closing) > 0.005 and any(t.product == p.name for t in st.txs):
            st.warnings.append(f"{p.name}: saldo do último movimento {prev[p.name]:.2f} ≠ saldo final {p.closing:.2f}")
    if st.period_start is None and st.txs:
        st.period_start = st.txs[0].date.replace(day=1)
        st.period_end = st.txs[-1].date
    return st


# =============================================================================
# CÁLCULOS
# =============================================================================

@dataclass
class Flows:
    st: RevStatement
    by_kind: dict[str, float]
    internal_count: int
    internal_total: float

    @property
    def put_in(self) -> float:
        return round(self.by_kind["topup"] + self.by_kind["received"], 2)

    @property
    def taken_out(self) -> float:
        return round(self.by_kind["payment"] + self.by_kind["invest"], 2)

    @property
    def interest(self) -> float:
        return self.by_kind["interest"]

    @property
    def expected_closing(self) -> float:
        return round(self.st.opening + self.put_in - self.taken_out + self.interest, 2)

    def as_dict(self) -> dict:
        st = self.st
        return {
            "month": st.period_start.strftime("%Y-%m") if st.period_start else None,
            "period_start": st.period_start.isoformat() if st.period_start else None,
            "period_end": st.period_end.isoformat() if st.period_end else None,
            "opening": st.opening,
            "put_in": self.put_in,
            "taken_out": self.taken_out,
            "interest": round(self.interest, 2),
            "closing": st.closing,
            "by_kind": {k: round(v, 2) for k, v in self.by_kind.items()},
            "products": [{"name": p.name, "opening": p.opening, "closing": p.closing} for p in st.products],
            "internal_count": self.internal_count,
            "warnings": list(st.warnings),
        }


def flows(st: RevStatement) -> Flows:
    by = {k: 0.0 for k in KIND_LABELS}
    internal = [t for t in st.txs if t.kind == "internal"]
    for t in st.txs:
        if t.kind in by:
            by[t.kind] = round(by[t.kind] + t.amount, 2)
    f = Flows(st, by, len(internal), round(sum(t.amount for t in internal if t.is_debit), 2))
    if abs(f.expected_closing - st.closing) > 0.005:
        st.warnings.append(f"As contas não batem: {st.opening:.2f} + {f.put_in:.2f} − {f.taken_out:.2f} + "
                           f"{f.interest:.2f} = {f.expected_closing:.2f}, mas o extrato diz {st.closing:.2f}")
    return f


def summarize(source: str | bytes) -> dict:
    """Números do mês (para o resumo Revolut e o net worth)."""
    return flows(parse_statement(source)).as_dict()


def daily_balance(st: RevStatement) -> list[tuple[date, float]]:
    """Saldo total (todas as contas) ao fim de cada dia do período."""
    if not st.period_start or not st.period_end:
        return []
    cur = {p.name: p.opening for p in st.products}
    by_day: dict[date, list[RevTx]] = {}
    for t in st.txs:
        by_day.setdefault(t.date, []).append(t)
    out, d = [], st.period_start
    while d <= st.period_end:
        for t in by_day.get(d, []):
            cur[t.product] = t.balance
        out.append((d, round(sum(cur.values()), 2)))
        d += timedelta(days=1)
    return out


# =============================================================================
# PDF
# =============================================================================

def chart_balance(st: RevStatement) -> io.BytesIO:
    plt = ca._plt()
    pts = daily_balance(st)
    xs = [p[0].day for p in pts]
    ys = [p[1] for p in pts]
    fig, ax = plt.subplots(figsize=(7.2, 2.4), dpi=200)
    ax.plot(xs, ys, drawstyle="steps-post", color=C_BLUE, linewidth=1.8, zorder=3)
    ax.fill_between(xs, ys, step="post", color=C_BLUE, alpha=0.08, zorder=2)
    ax.yaxis.grid(True, color=C_BORDER, linewidth=0.8, zorder=0)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(C_BORDER)
    ax.tick_params(colors=C_MUTED, labelsize=7.5, length=0)
    ax.set_ylabel("Saldo total (€)", color=C_MUTED, fontsize=7.5)
    ax.set_xlabel("Dia do mês", color=C_MUTED, fontsize=7.5)
    ax.set_xlim(xs[0] - 0.5, xs[-1] + 0.5) if xs else None
    fig.tight_layout()
    return ca._png(fig)


def build_pdf(f: Flows, out) -> None:
    import matplotlib
    import os
    from reportlab.lib import colors
    from reportlab.lib.fonts import addMapping
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    fdir = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    pdfmetrics.registerFont(TTFont("DejaVuSans", os.path.join(fdir, "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", os.path.join(fdir, "DejaVuSans-Bold.ttf")))
    addMapping("DejaVuSans", 0, 0, "DejaVuSans")
    addMapping("DejaVuSans", 1, 0, "DejaVuSans-Bold")
    F, FB = "DejaVuSans", "DejaVuSans-Bold"
    col = colors.HexColor
    st = f.st
    month_t = MONTHS_PT[st.period_start.month - 1].capitalize()
    title = f"Relatório Revolut — {month_t} {st.period_start.year}"
    W = A4[0] - 36 * mm
    sty = {
        "title": ParagraphStyle("t", fontName=FB, fontSize=20, leading=24.4, textColor=col(C_TEXT)),
        "sub": ParagraphStyle("s", fontName=F, fontSize=9.5, leading=13, textColor=col(C_MUTED)),
        "h2": ParagraphStyle("h", fontName=FB, fontSize=13, leading=16, textColor=col(C_TEXT),
                             spaceBefore=16, spaceAfter=6),
        "body": ParagraphStyle("b", fontName=F, fontSize=9.5, leading=14, textColor=col(C_TEXT)),
        "note": ParagraphStyle("n", fontName=F, fontSize=8, leading=11, textColor=col(C_MUTED)),
        "card_l": ParagraphStyle("cl", fontName=F, fontSize=8, leading=10, textColor=col(C_MUTED)),
        "card_v": ParagraphStyle("cv", fontName=FB, fontSize=15, leading=18, textColor=col(C_TEXT)),
        "card_s": ParagraphStyle("cs", fontName=F, fontSize=8, leading=11, textColor=col(C_MUTED)),
    }

    def footer(canv, doc):
        canv.saveState()
        canv.setFont(F, 7.5)
        canv.setFillColor(col(C_MUTED))
        canv.drawString(18 * mm, 28.3, f"Gerado a partir do Extrato de {st.currency} da Revolut de {st.issued}")
        canv.drawRightString(A4[0] - 18 * mm, 28.3, f"Página {doc.page}")
        canv.restoreState()

    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm, title=title, author="", subject="", creator="", invariant=1)
    story: list = [Paragraph(title, sty["title"]), Spacer(1, 2.5)]
    who = " · ".join(x for x in (st.holder.title(), f"IBAN {st.iban}" if st.iban else "", "Revolut") if x)
    story.append(Paragraph(f"{who} ({st.period_start:%d-%m-%Y} a {st.period_end:%d-%m-%Y})", sty["sub"]))
    story.append(Spacer(1, 12))

    # --- cartões
    def card(label, value, sub, color=C_TEXT):
        v = ParagraphStyle("v", parent=sty["card_v"], textColor=col(color))
        return [Paragraph(label, sty["card_l"]), Paragraph(value, v), Spacer(1, 1), Paragraph(sub, sty["card_s"])]

    b = f.by_kind
    cards = [
        card("Colocaste", eur(f.put_in), f"cartão {eur(b['topup'])} · recebido {eur(b['received'])}", C_GREEN),
        card("Tiraste", eur(f.taken_out), f"pagamentos {eur(b['payment'])}"
             + (f" · investido {eur(b['invest'])}" if b["invest"] else ""), C_RED),
        card("Juros", eur(f.interest), "poupança, já sem imposto", C_BLUE),
        card("Tens lá", eur(st.closing), f"no início do mês: {eur(st.opening)}"),
    ]
    t = Table([cards], colWidths=[W / 4] * 4)
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, col(C_BORDER)), ("INNERGRID", (0, 0), (-1, -1), 0.6, col(C_BORDER)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9), ("LEFTPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.append(t)

    # --- conta do mês
    story.append(Paragraph("A conta do mês", sty["h2"]))
    rows = [["Saldo no início do mês", eur(st.opening)],
            ["+ Colocado — " + KIND_LABELS["topup"].lower(), eur(b["topup"])],
            ["+ Colocado — " + KIND_LABELS["received"].lower(), eur(b["received"])],
            ["− Tirado — " + KIND_LABELS["payment"].lower(), eur(b["payment"])],
            ["− Tirado — " + KIND_LABELS["invest"].lower(), eur(b["invest"])],
            ["+ Juros líquidos da poupança", eur(f.interest)],
            ["= Saldo no fim do mês", eur(st.closing)]]
    t = Table(rows, colWidths=[W * 0.75, W * 0.25])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), F, 9), ("FONT", (0, -1), (-1, -1), FB, 9.5),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("LINEABOVE", (0, -1), (-1, -1), 0.8, col(C_RULE)),
        ("TEXTCOLOR", (0, 0), (-1, -1), col(C_TEXT)), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        f"Não contam: {f.internal_count} movimentos entre a conta corrente e as poupanças "
        f"({eur(f.internal_total)}) — é o mesmo dinheiro a mudar de bolso dentro da Revolut.", sty["note"]))
    if st.warnings:
        for w in st.warnings:
            story.append(Paragraph("⚠ " + w, ParagraphStyle("w", parent=sty["note"], textColor=col(C_RED))))

    # --- onde está o dinheiro
    story.append(Paragraph("Onde está o dinheiro", sty["h2"]))
    rows = [["Conta", "Início do mês", "Fim do mês"]] + [[p.name, eur(p.opening), eur(p.closing)] for p in st.products]
    rows.append(["Total", eur(st.opening), eur(st.closing)])
    t = Table(rows, colWidths=[W * 0.5, W * 0.25, W * 0.25])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), F, 9), ("FONT", (0, 0), (-1, 0), FB, 8.5), ("FONT", (0, -1), (-1, -1), FB, 9),
        ("TEXTCOLOR", (0, 0), (-1, 0), col(C_MUTED)), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, col(C_BORDER)), ("LINEABOVE", (0, -1), (-1, -1), 0.8, col(C_RULE)),
    ]))
    story.append(t)

    # --- gráfico
    if st.period_start and st.period_end:
        story.append(KeepTogether([Paragraph("Saldo total ao fim de cada dia", sty["h2"]),
                                   Image(chart_balance(st), width=W, height=W * 2.4 / 7.2)]))

    # --- movimentos que contam
    def mov_table(title_, txs):
        if not txs:
            return
        data = [["Data", "Movimento", "Valor"]] + [[t_.dm, Paragraph(t_.who, sty["body"]), eur(t_.amount)] for t_ in txs]
        data.append(["", "Total", eur(sum(t_.amount for t_ in txs))])
        tb = Table(data, colWidths=[W * 0.12, W * 0.66, W * 0.22], repeatRows=1)
        tb.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, -1), F, 8.3), ("FONT", (0, 0), (-1, 0), FB, 8.3), ("FONT", (0, -1), (-1, -1), FB, 8.5),
            ("TEXTCOLOR", (0, 0), (-1, 0), col(C_MUTED)), ("ALIGN", (2, 0), (2, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 0.6, col(C_BORDER)),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, col(C_ROW_BG)]),
            ("LINEABOVE", (0, -1), (-1, -1), 0.8, col(C_RULE)),
        ]))
        story.append(Paragraph(title_, sty["h2"]))
        story.append(tb)

    mov_table("O que colocaste", [t_ for t_ in st.txs if t_.kind in ("topup", "received")])
    mov_table("O que tiraste", [t_ for t_ in st.txs if t_.kind in ("payment", "invest")])
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


# =============================================================================
# ENTRADA (ver statement_reports/__init__.py)
# =============================================================================

def report_filename(st: RevStatement) -> str:
    return f"Relatorio_Revolut_{MONTHS_PT[st.period_start.month - 1].capitalize()}_{st.period_start.year}.pdf"


def generate(source: str | bytes) -> GeneratedReport:
    st = parse_statement(source)
    f = flows(st)
    buf = io.BytesIO()
    build_pdf(f, buf)
    return GeneratedReport(
        filename=report_filename(st),
        pdf=buf.getvalue(),
        summary=(f"Colocaste {eur(f.put_in)} | Tiraste {eur(f.taken_out)} | Juros {eur(f.interest)} | "
                 f"Saldo {eur(st.opening)} -> {eur(st.closing)}"),
        warnings=list(st.warnings),
    )


def listing(source: str | bytes) -> list[str]:
    st = parse_statement(source)
    f = flows(st)
    out = [f"Revolut {st.period_start} a {st.period_end}  saldo {st.opening:.2f} -> {st.closing:.2f}"]
    for t in st.txs:
        sign = "-" if t.is_debit else "+"
        out.append(f"{t.dm}  {sign}{t.amount:>9.2f}  {t.kind:<9} {t.product[:14]:<14} {t.who}")
    out.append(f"Colocado {f.put_in:.2f} | Tirado {f.taken_out:.2f} | Juros {f.interest:.2f} | "
               f"Saldo final {st.closing:.2f}")
    return out + [f"AVISO: {w}" for w in st.warnings]
