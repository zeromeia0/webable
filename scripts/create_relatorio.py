#!/usr/bin/env python3
"""
create_relatorio — gera o "Relatório de Gastos" (PDF) a partir do extracto de um banco.

Uso:
    ./create_relatorio Extracto_Integrado_Outubro_2026.pdf
    ./create_relatorio Extracto.pdf -o ~/money/Relatorio.pdf
    ./create_relatorio Extracto.pdf --list      # só mostra os movimentos e categorias (debug)
    ./create_relatorio Extracto.pdf --bank CA         # código ou nome do banco

O código do relatório vive em app/services/statement_reports/ (um módulo por banco),
o mesmo que o site usa em Reports → Bank statements.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import statement_reports as sr  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Gera o Relatório de Gastos a partir do extracto de um banco (PDF).")
    ap.add_argument("extracto", help="PDF do extracto")
    ap.add_argument("-b", "--bank", default=sr.DEFAULT_BANK,
                    help="banco do extracto, código ou nome (por omissão: "
                         + ", ".join(f"{b.code} = {b.name}" for b in sr.BANKS) + ")")
    ap.add_argument("-o", "--output", help="PDF de saída (por omissão: Relatorio_Gastos_<Mês>_<Ano>.pdf na pasta atual)")
    ap.add_argument("--list", action="store_true", help="só lista os movimentos e categorias (não gera PDF)")
    a = ap.parse_args()
    if not os.path.isfile(a.extracto):
        sys.exit(f"ERRO: ficheiro não encontrado: {a.extracto}")

    try:
        if a.list:
            print("\n".join(sr.list_transactions(a.bank, a.extracto)))
            return
        rep = sr.generate_report(a.bank, a.extracto)
    except sr.StatementParseError as exc:
        sys.exit(f"ERRO: {exc}")

    for w in rep.warnings:
        print(f"AVISO: {w}", file=sys.stderr)
    out = os.path.expanduser(a.output or rep.filename)
    with open(out, "wb") as f:
        f.write(rep.pdf)
    print(f"Relatório criado: {os.path.abspath(out)}")
    print(f"  {rep.summary}")
    if rep.unknown:
        print("  Por identificar (adiciona a CATEGORY_RULES se quiseres):")
        for line in rep.unknown:
            print(f"    {line}")


if __name__ == "__main__":
    main()
