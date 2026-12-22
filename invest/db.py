"""SQLite local: um ficheiro em data/, fora do Git."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from .parsers.t212_pdf import VERSION as PDF_VERSION

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, sha256 TEXT UNIQUE, filename TEXT, type TEXT, start TEXT, "end" TEXT, year INTEGER,
  exact_range INTEGER, kinds TEXT, payload TEXT, warnings TEXT, imported_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS txns(
  uid TEXT, doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE, source TEXT, kind TEXT, action TEXT, ts TEXT,
  isin TEXT, ticker TEXT, name TEXT, qty TEXT, price TEXT, price_ccy TEXT, total TEXT, total_ccy TEXT, result TEXT,
  wht TEXT, fees TEXT, fee_detail TEXT, notes TEXT, ext_id TEXT, PRIMARY KEY(uid, doc_id));
CREATE TABLE IF NOT EXISTS instruments(
  isin TEXT PRIMARY KEY, yahoo TEXT, yahoo_ok INTEGER DEFAULT 0, type TEXT, sector TEXT, source_country TEXT, target REAL);
CREATE TABLE IF NOT EXISTS prices(symbol TEXT, date TEXT, close REAL, PRIMARY KEY(symbol, date));
CREATE TABLE IF NOT EXISTS symbols(symbol TEXT PRIMARY KEY, currency TEXT, updated_at TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS fx(ccy TEXT, date TEXT, rate REAL, PRIMARY KEY(ccy, date));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""
DECIMALS = ("qty", "price", "total", "result", "wht", "fees")


def data_dir() -> Path:
    d = Path(os.environ.get("INVEST_DATA", ROOT / "data"))
    d.mkdir(parents=True, exist_ok=True)
    try:
        d.chmod(0o700)
    except OSError:
        pass
    return d


@contextmanager
def connect():
    path = data_dir() / "invest.db"
    new = not path.exists()
    con = sqlite3.connect(path)
    if new:
        path.chmod(0o600)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    if "parser" not in {r["name"] for r in con.execute("PRAGMA table_info(documents)")}:
        con.execute("ALTER TABLE documents ADD COLUMN parser INTEGER DEFAULT 1")
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False, default=lambda v: str(v) if isinstance(v, Decimal) else v.isoformat())


def insert_txns(con, doc_id: int, source: str, txns: list[dict]) -> int:
    before = con.execute("SELECT COUNT(DISTINCT uid) FROM txns").fetchone()[0]
    con.executemany(
        "INSERT OR IGNORE INTO txns VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(t["uid"], doc_id, source, t["kind"], t["action"], t["ts"], t["isin"], t["ticker"], t["name"], str(t["qty"]),
          str(t["price"]), t["price_ccy"], str(t["total"]), t["total_ccy"], None if t["result"] is None else str(t["result"]),
          str(t["wht"]), str(t["fees"]), dumps(t["fee_detail"]), t["notes"], t["ext_id"]) for t in txns])
    return con.execute("SELECT COUNT(DISTINCT uid) FROM txns").fetchone()[0] - before


def load_txns(con) -> list[dict]:
    """Um movimento por uid, mesmo que apareça em vários documentos."""
    out = []
    for r in con.execute("SELECT * FROM txns GROUP BY uid ORDER BY ts, CASE kind WHEN 'split_close' THEN 0 "
                         "WHEN 'split_open' THEN 1 WHEN 'buy' THEN 2 ELSE 3 END, uid"):
        d = dict(r)
        for k in DECIMALS:
            d[k] = Decimal(d[k]) if d[k] is not None else None
        d["fee_detail"] = json.loads(d["fee_detail"] or "{}")
        out.append(d)
    return out


def documents(con) -> list[dict]:
    out = []
    for r in con.execute("SELECT * FROM documents ORDER BY start, id"):
        d = dict(r)
        for k in ("kinds", "payload", "warnings"):
            d[k] = json.loads(d[k] or "null")
        d["stale"] = d["type"] == "pdf" and d["parser"] < PDF_VERSION
        out.append(d)
    return out


DEFAULTS = dict(
    broker_country="196", broker_country_after="276", broker_change_date="",
    etf_sale_code="G20", etf_income_code="E11", lending_code="E21", benchmark="VWCE.DE",
    taxable_income="", cfd_overnight="nao", dividend_goal="100", concentration_limit="10",
)


def settings(con) -> dict:
    return DEFAULTS | {r["key"]: r["value"] for r in con.execute("SELECT * FROM settings")}
