from __future__ import annotations

import hashlib

from . import db
from .parsers import t212_csv, t212_pdf

MAX_BYTES = 30 * 1024 * 1024


def import_file(con, filename: str, data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("Ficheiro demasiado grande (máximo 30 MB).")
    sha = hashlib.sha256(data).hexdigest()
    if con.execute("SELECT 1 FROM documents WHERE sha256=?", (sha,)).fetchone():
        return dict(filename=filename, status="repetido", new=0, warnings=[])
    if data[:5] == b"%PDF-":
        kind, p = "pdf", t212_pdf.parse(data, filename)
        txns = p.pop("orders")
        p["orders"] = [o["uid"] for o in txns]
        payload, kinds, exact = p, [], False
    else:
        kind, p = "csv", t212_csv.parse(data, filename)
        txns, payload, kinds, exact = p["txns"], None, p["kinds"], p["exact_range"]
    cur = con.execute('INSERT INTO documents(sha256, filename, type, start, "end", year, exact_range, kinds, payload, warnings) '
                      "VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (sha, filename, kind, p["start"], p["end"], p.get("year"), exact, db.dumps(kinds), db.dumps(payload),
                       db.dumps(p["warnings"])))
    new = db.insert_txns(con, cur.lastrowid, kind, txns)
    return dict(filename=filename, status="importado", type=kind, new=new, total=len(txns), start=p["start"], end=p["end"],
                dividends=len(p.get("dividends", [])), warnings=p["warnings"])
