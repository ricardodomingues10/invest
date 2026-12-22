"""python -m invest [serve|demo|importar FICHEIROS|diagnostico PDF]"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def main():
    p = argparse.ArgumentParser(prog="invest", description="Análise local da carteira Trading 212 e apoio ao IRS.")
    p.add_argument("--port", type=int, default=8212)
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="abre a plataforma com os teus dados (predefinição)")
    sub.add_parser("demo", help="abre a plataforma com uma carteira fictícia")
    sub.add_parser("importar", help="importa CSV/PDF pela linha de comandos").add_argument("files", nargs="+")
    sub.add_parser("diagnostico", help="mostra a estrutura de um PDF sem valores nem nomes").add_argument("pdf")
    a = p.parse_args()

    if a.cmd == "diagnostico":
        from .parsers.t212_pdf import redacted_layout
        print(redacted_layout(Path(a.pdf).read_bytes()))
        return
    from . import db, importer
    if a.cmd == "importar":
        bad = 0
        for f in a.files:
            try:
                with db.connect() as con:
                    r = importer.import_file(con, Path(f).name, Path(f).read_bytes())
                print(f"{r['filename']}: {r['status']}, {r['new']} movimentos novos")
                for w in r["warnings"]:
                    print("  aviso:", w)
            except (ValueError, OSError) as e:
                bad = 1
                print(f"{f}: {e}", file=sys.stderr)
        sys.exit(bad)
    if a.cmd == "demo":
        os.environ["INVEST_DATA"] = str(db.ROOT / "data-demo")
        os.environ["INVEST_DEMO"] = "1"
        from .demo import seed
        seed()
    with db.connect() as con:
        n = importer.reread(con)
    if n:
        print(f"  {n} extrato(s) lidos de novo com o leitor atualizado.")
    import uvicorn
    print(f"\n  Invest em http://localhost:{a.port}  (Ctrl+C para parar)\n")
    uvicorn.run("invest.app:app", host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
