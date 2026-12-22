"""Junta CSV e PDF num só livro de movimentos, sem contar nada duas vezes.

Regra: o CSV manda. O PDF só completa dias que nenhum CSV cobre; quando o PDF só traz
totais anuais por título, entra apenas a diferença face ao que o CSV já tem.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from . import db
from .util import CENT, ZERO

GROUPS = {"buy": "orders", "sell": "orders", "dividend": "dividends", "interest": "interest", "lending": "lending",
          "deposit": "cash", "withdrawal": "cash"}


def merge(ranges: list[tuple[date, date]]) -> list[tuple[date, date]]:
    out: list[tuple[date, date]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


class Coverage:
    def __init__(self, docs: list[dict]):
        self.by = defaultdict(list)
        self.all = []
        for d in docs:
            if d["type"] != "csv":
                continue
            r = (date.fromisoformat(d["start"]), date.fromisoformat(d["end"]))
            self.all.append(r)
            for g in {GROUPS[k] for k in d["kinds"] if k in GROUPS}:
                self.by[g].append(r)
        self.by = {g: merge(r) for g, r in self.by.items()}
        self.all = merge(self.all)

    def has(self, group: str, d: date) -> bool:
        return any(a <= d <= b for a, b in self.by.get(group, []))

    def full_year(self, group: str, year: int, today: date) -> bool:
        # de propósito, o primeiro movimento conhecido não conta como abertura da conta:
        # pode só querer dizer que falta importar o que veio antes
        lo, hi = date(year, 1, 1), min(date(year, 12, 31), today)
        return any(a <= lo and hi <= b + timedelta(days=1) for a, b in self.by.get(group, []))

    def full_all(self, year: int, today: date) -> bool:
        lo, hi = date(year, 1, 1), min(date(year, 12, 31), today)
        return any(a <= lo and hi <= b + timedelta(days=1) for a, b in self.all)


class Fx:
    """Câmbios BCE: unidades de moeda por 1 EUR."""
    def __init__(self, con):
        self.t = defaultdict(lambda: ([], []))
        for r in con.execute("SELECT ccy, date, rate FROM fx ORDER BY ccy, date"):
            self.t[r["ccy"]][0].append(r["date"])
            self.t[r["ccy"]][1].append(r["rate"])

    def eur(self, ccy: str, day: str) -> float | None:
        """Valor em EUR de 1 unidade de `ccy`."""
        if ccy in ("EUR", ""):
            return 1.0
        scale = 1.0
        if ccy in ("GBX", "GBp"):
            ccy, scale = "GBP", 0.01
        elif ccy == "ZAc":
            ccy, scale = "ZAR", 0.01
        elif ccy == "ILA":
            ccy, scale = "ILS", 0.01
        if ccy not in self.t:
            return None
        days, rates = self.t[ccy]
        i = bisect_right(days, day) - 1
        return scale / rates[max(i, 0)]


def _pseudo(kind, day, isin, name, ticker, net, wht, qty=ZERO, note="", approx=False):
    return dict(uid=f"pdf-{kind}-{day}-{isin}-{net}", source="pdf", kind=kind, action="Extrato PDF", ts=day, isin=isin,
                ticker=ticker, name=name, qty=qty, price=ZERO, price_ccy="EUR", total=net, total_ccy="EUR", result=None,
                wht=wht, fees=ZERO, fee_detail={}, notes=note, ext_id="", approx=approx)


def build(con, today: date) -> tuple[list[dict], list[dict], Coverage, Fx, list[str]]:
    docs, fx, warnings = db.documents(con), Fx(con), []
    cov = Coverage(docs)
    raw = db.load_txns(con)
    csv_ids = {t["ext_id"] for t in raw if t["source"] == "csv" and t["ext_id"]}
    out, unconverted = [], defaultdict(int)
    for t in raw:
        day = date.fromisoformat(t["ts"][:10])
        if t["source"] == "pdf" and (t["ext_id"] in csv_ids or cov.has("orders", day)):
            continue
        t["approx"] = False
        if t["total_ccy"] != "EUR":
            rate = fx.eur(t["total_ccy"], t["ts"][:10])
            if rate is None:
                unconverted[t["total_ccy"]] += 1
                continue
            k = Decimal(repr(rate))
            for f in ("total", "wht", "fees", "result"):
                if t[f] is not None:
                    t[f] *= k
        out.append(t)
    for ccy, n in unconverted.items():
        warnings.append(f"{n} movimentos liquidados em {ccy} ficaram de fora: atualiza os câmbios em Documentos.")

    names = {t["isin"]: (t["name"], t["ticker"]) for t in out if t["isin"]}
    # dividendos e juros vindos de PDF
    seen, undated = set(), defaultdict(dict)
    summaries: dict[int, dict] = {}
    pdfs = sorted((d for d in docs if d["type"] == "pdf"), key=lambda d: (d["start"] or "", d["end"] or ""))
    for d in pdfs:
        p = d["payload"]
        annual = bool(d["year"] and d["start"] and (date.fromisoformat(d["end"]) - date.fromisoformat(d["start"])).days > 300)
        if annual:
            summaries[d["year"]] = p["summary"]
        for r in p["dividends"]:
            net, wht = Decimal(r["net"]), Decimal(r["wht"])
            name, ticker = names.get(r["isin"], (r["name"], r["ticker"]))
            if r["date"]:
                key = (r["isin"], r["date"][:10], str(net.quantize(CENT)), r["qty"])
                if key in seen or cov.has("dividends", date.fromisoformat(r["date"][:10])):
                    continue
                seen.add(key)
                out.append(_pseudo("dividend", r["date"], r["isin"], name, ticker, net, wht, Decimal(r["qty"])))
            elif d["year"]:
                e = undated[d["year"]].setdefault(r["isin"], [name, ticker, ZERO, ZERO])
                if annual and not e[2]:
                    e[2], e[3] = net, wht
                elif annual:
                    e[2] += net
                    e[3] += wht
    have = defaultdict(lambda: [ZERO, ZERO])
    for t in out:
        if t["kind"] in ("dividend", "interest", "lending"):
            h = have[(int(t["ts"][:4]), t["kind"], t["isin"] if t["kind"] == "dividend" else "")]
            h[0] += t["total"]
            h[1] += t["wht"]
    for year, rows in undated.items():
        if cov.full_year("dividends", year, today):
            continue
        for isin, (name, ticker, net, wht) in rows.items():
            h = have[(year, "dividend", isin)]
            dn, dw = net - h[0], max(wht - h[1], ZERO)
            if dn > CENT:
                out.append(_pseudo("dividend", f"{year}-12-31 00:00:00", isin, name, ticker, dn, dw,
                                   note="Total anual do extrato PDF, sem data de pagamento", approx=True))
    for year, s in summaries.items():
        for kind in ("interest", "lending"):
            v = s.get(kind)
            if v is None or cov.full_year(kind, year, today):
                continue
            diff = Decimal(v) - have[(year, kind, "")][0]
            if diff > CENT:
                out.append(_pseudo(kind, f"{year}-12-31 00:00:00", "", "", "", diff, ZERO,
                                   note="Total anual do extrato PDF", approx=True))
    order = {"split_close": 0, "split_open": 1, "buy": 2}
    out.sort(key=lambda t: (t["ts"], order.get(t["kind"], 3), t["uid"]))
    return out, docs, cov, fx, warnings
