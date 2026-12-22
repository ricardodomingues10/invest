"""Cotações (Yahoo Finance via yfinance) e câmbios de referência do BCE.

Único módulo que fala com a Internet, e só quando carregas em «Atualizar cotações».
Sai daqui a lista de símbolos/ISIN; nunca quantidades nem valores.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, datetime, timedelta

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
SUFFIX = {"DE": ".DE", "NL": ".AS", "FR": ".PA", "ES": ".MC", "IT": ".MI", "PT": ".LS", "BE": ".BR", "AT": ".VI", "FI": ".HE",
          "IE": ".DE", "LU": ".DE"}


def parse_ecb(data: bytes) -> list[tuple[str, str, float]]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        text = z.read(z.namelist()[0]).decode()
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        for ccy, v in r.items():
            ccy = (ccy or "").strip()
            if len(ccy) == 3 and v and v.strip() not in ("N/A", ""):
                rows.append((ccy, r["Date"], float(v)))
    return rows


def candidates(isin: str, ticker: str, ccy: str) -> list[str]:
    base = re.sub(r"\s+", "", ticker).replace("/", "-")
    dash = base.replace(".", "-")
    if ccy == "USD" and isin[:2] not in ("IE", "LU"):
        return [dash]
    if ccy in ("GBX", "GBP", "GBp") or (ccy == "USD"):
        return [dash + ".L"]
    if ccy == "EUR":
        first = SUFFIX.get(isin[:2], ".DE")
        return [dash + x for x in dict.fromkeys([first, ".DE", ".AS", ".PA", ".MI"])]
    return [dash + {"CHF": ".SW", "CAD": ".TO", "SEK": ".ST", "DKK": ".CO", "NOK": ".OL", "PLN": ".WA"}.get(ccy, "")]


def same_ccy(a: str, b: str) -> bool:
    f = lambda c: "GBP" if c in ("GBX", "GBp", "GBP") else c
    return f(a) == f(b)


def plausible(close: float, close_ccy: str, ref: float, ref_ccy: str) -> bool:
    """Compara com um preço que pagaste, na mesma data, para apanhar símbolos trocados."""
    pence = lambda v, c: v / 100 if c in ("GBX", "GBp") else v
    a, b = pence(close, close_ccy), pence(ref, ref_ccy)
    return bool(a and b) and 0.75 < a / b < 1.33


def _history(sym: str, start: str):
    import yfinance as yf
    h = yf.Ticker(sym).history(start=start, auto_adjust=False, actions=False)
    if h is None or h.empty:
        return None, []
    ccy = (yf.Ticker(sym).fast_info.get("currency") or "").strip()
    return ccy, [(i.strftime("%Y-%m-%d"), float(c)) for i, c in h["Close"].items() if c == c]


def refresh(con, state_ctx: dict, history=_history, fetch_ecb=None) -> dict:
    """Devolve o que correu bem e mal, título a título."""
    import httpx
    ok, failed = [], []
    try:
        data = fetch_ecb() if fetch_ecb else httpx.get(ECB, timeout=30, follow_redirects=True).raise_for_status().content
        con.executemany("INSERT OR REPLACE INTO fx VALUES(?,?,?)", ((c, d, r) for c, d, r in parse_ecb(data) if d >= "2015-01-01"))
        con.commit()
    except Exception as e:  # rede ou formato: as cotações em EUR continuam a servir
        failed.append(dict(ticker="Câmbios BCE", error=type(e).__name__))
    txns, book = state_ctx["txns"], state_ctx["book"]

    def store(sym, ccy, rows):
        con.executemany("INSERT OR REPLACE INTO prices VALUES(?,?,?)", ((sym, d, c) for d, c in rows))
        con.execute("INSERT OR REPLACE INTO symbols VALUES(?,?,?,NULL)", (sym, ccy, datetime.now().isoformat(timespec="seconds")))
        con.commit()

    def pull(sym, first):
        return history(sym, (date.fromisoformat(first) - timedelta(days=7)).isoformat())

    for isin, i in state_ctx["info"].items():
        trades = [t for t in txns if t["isin"] == isin and t["kind"] in ("buy", "sell") and t["price"]]
        if not trades:
            continue
        ref, done, err = trades[-1], False, "sem cotações"
        f = float(book.split_factor(isin, date.fromisoformat(ref["ts"][:10])))
        for sym in ([i["yahoo"]] if i["yahoo"] else candidates(isin, i["ticker"], i["ccy"])):
            try:
                ccy, rows = pull(sym, trades[0]["ts"][:10])
            except Exception as e:
                err = type(e).__name__
                continue
            if not rows:
                continue
            near = [c for d, c in rows if d <= ref["ts"][:10]][-1:] or [rows[0][1]]
            if not i["yahoo_ok"] and not (same_ccy(ccy, i["ccy"]) and plausible(near[0] * f, ccy, float(ref["price"]), i["ccy"])):
                err = f"{sym} não bate certo com o preço que pagaste"
                continue
            store(sym, ccy, rows)
            con.execute("INSERT INTO instruments(isin, yahoo, yahoo_ok) VALUES(?,?,1) ON CONFLICT(isin) DO UPDATE SET yahoo=?, yahoo_ok=1",
                        (isin, sym, sym))
            con.commit()
            done = True
            ok.append(dict(ticker=i["ticker"], symbol=sym))
            break
        if not done:
            failed.append(dict(ticker=i["ticker"], isin=isin, error=err))
    first = min((t["ts"][:10] for t in txns if t["kind"] == "buy"), default=None)
    bench = state_ctx["settings"]["benchmark"]
    if first and bench:
        try:
            ccy, rows = pull(bench, first)
            if rows:
                store(bench, ccy, rows)
        except Exception as e:
            failed.append(dict(ticker=bench, error=type(e).__name__))
    return dict(ok=ok, failed=failed)
