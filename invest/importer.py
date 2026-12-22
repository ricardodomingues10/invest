from __future__ import annotations

import hashlib

from . import db
from .parsers import t212_csv, t212_pdf

MAX_BYTES = 30 * 1024 * 1024


def _store(sha: str):
    d = db.data_dir() / "originais"
    d.mkdir(mode=0o700, exist_ok=True)
    return d / f"{sha}.pdf"


def reread(con) -> int:
    """Volta a ler os PDF guardados que foram lidos por uma versão anterior do parser."""
    n = 0
    for r in con.execute("SELECT id, sha256, filename FROM documents WHERE type='pdf' AND parser<?", (t212_pdf.VERSION,)).fetchall():
        path = _store(r["sha256"])
        if path.exists():
            try:
                con.execute("SAVEPOINT r")
                import_file(con, r["filename"], path.read_bytes())
                n += 1
            except Exception:                    # fica assinalado como antigo em Documentos
                con.execute("ROLLBACK TO r")
    return n


def forget(con, doc_id: int) -> None:
    r = con.execute("SELECT sha256 FROM documents WHERE id=?", (doc_id,)).fetchone()
    con.execute("DELETE FROM documents WHERE id=?", (doc_id,))
    if r:
        _store(r["sha256"]).unlink(missing_ok=True)


def import_file(con, filename: str, data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("Ficheiro demasiado grande (máximo 30 MB).")
    sha = hashlib.sha256(data).hexdigest()
    status = "importado"
    old = con.execute("SELECT id, type, parser FROM documents WHERE sha256=?", (sha,)).fetchone()
    if old and old["type"] == "pdf" and old["parser"] < t212_pdf.VERSION:
        con.execute("DELETE FROM documents WHERE id=?", (old["id"],))        # lido por um parser antigo
        status = "relido"
    elif old:
        return dict(filename=filename, status="repetido", new=0, warnings=[])
    if data[:5] == b"%PDF-":
        kind, p = "pdf", t212_pdf.parse(data, filename)
        orders, cash = p.pop("orders"), p.pop("cash") + p["cfd"].pop("cash")
        p["orders"], txns = len(orders), orders + cash
        payload, kinds, exact = p, [], False
    else:
        kind, p = "csv", t212_csv.parse(data, filename)
        txns, payload, kinds, exact = p["txns"], None, p["kinds"], p["exact_range"]
    cur = con.execute('INSERT INTO documents(sha256, filename, type, start, "end", year, exact_range, kinds, payload, warnings, parser) '
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (sha, filename, kind, p["start"], p["end"], p.get("year"), exact, db.dumps(kinds), db.dumps(payload),
                       db.dumps(p["warnings"]), t212_pdf.VERSION))
    if kind == "pdf":
        path = _store(sha)
        path.write_bytes(data)
        path.chmod(0o600)
    new = db.insert_txns(con, cur.lastrowid, kind, txns)
    return dict(filename=filename, status=status, type=kind, new=new, total=len(txns), start=p["start"], end=p["end"],
                dividends=len(p.get("dividends", [])), warnings=p["warnings"])
