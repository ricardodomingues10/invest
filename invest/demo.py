"""Carteira fictícia, gerada como CSV/PDF da Trading 212, para experimentar e testar."""
from __future__ import annotations

import csv
import io
import math
import random
from datetime import date, datetime, timedelta

from . import db, importer

# ticker, isin, nome, moeda, preço inicial, deriva anual, volatilidade, dividendo anual/ação, meses
ASSETS = [
    ("VWCE", "IE00BK5BQT80", "Vanguard FTSE All-World UCITS ETF (Acc)", "EUR", 98, .13, .14, 0, ()),
    ("VUSA", "IE00B3XXRP09", "Vanguard S&P 500 UCITS ETF (Dist)", "GBX", 6100, .14, .15, 76, (3, 6, 9, 12)),
    ("AAPL", "US0378331005", "Apple Inc", "USD", 130, .20, .26, .98, (2, 5, 8, 11)),
    ("KO", "US1912161007", "Coca-Cola", "USD", 61, .05, .15, 1.9, (4, 7, 10, 12)),
    ("O", "US7561091049", "Realty Income", "USD", 64, -.02, .19, 3.1, tuple(range(1, 13))),
    ("ASML", "NL0010273215", "ASML Holding", "EUR", 560, .12, .32, 6.1, (2, 5, 8, 11)),
    ("NVDA", "US67066G1040", "NVIDIA", "USD", 190, .72, .45, .04, (3, 6, 9, 12)),
    ("SAN", "FR0000120578", "Sanofi", "EUR", 90, .01, .19, 3.8, (6,)),
]
HEADER = ["Action", "Time (UTC)", "ISIN", "Ticker", "Name", "Notes", "ID", "No. of shares", "Price / share", "Currency (Price / share)",
          "Exchange rate", "Result", "Currency (Result)", "Total", "Currency (Total)", "Withholding tax", "Currency (Withholding tax)",
          "Currency conversion fee", "Currency (Currency conversion fee)"]
SPLIT_DAY, SPLIT = date(2024, 6, 10), 10


def market(end: date, seed=212):
    rnd, series, fx = random.Random(seed), {}, {}
    days = [date(2022, 12, 30) + timedelta(days=i) for i in range((end - date(2022, 12, 30)).days + 1)]
    common = {d: rnd.gauss(0, 1) for d in days}
    for t, _, _, _, p, mu, vol, _, _ in ASSETS:
        s = {}
        for d in days:
            if d.weekday() < 5:
                p *= math.exp((mu - vol ** 2 / 2) / 252 + vol / math.sqrt(252) * (.6 * common[d] + .8 * rnd.gauss(0, 1)))
                s[d] = p
        series[t] = s
    for c, r in (("USD", 1.07), ("GBP", .88)):
        s = {}
        for d in days:
            r *= math.exp(rnd.gauss(0, .0035))
            r += (dict(USD=1.12, GBP=.86)[c] - r) * .01
            s[d] = r
        fx[c] = s
    return series, fx


def rows(end: date):
    """(linhas CSV, séries, câmbios). Os preços das séries já estão ajustados ao desdobramento."""
    series, fx = market(end)
    rnd, out, held, cost, n = random.Random(7), [], {}, {}, 0
    info = {a[0]: a for a in ASSETS}

    def rate(ccy, d):                                   # unidades por EUR, como a Trading 212 mostra
        return 1.0 if ccy == "EUR" else fx["GBP"][d] * 100 if ccy == "GBX" else fx[ccy][d]

    def add(action, ts, t=None, qty=None, price=None, total=0.0, result=None, wht=None, fee=None, fxr=None, notes="", oid=""):
        a = info.get(t)
        ccy = a[3] if a else ""
        out.append([action, ts.strftime("%Y-%m-%d %H:%M:%S"), a[1] if a else "", t or "", a[2] if a else "", notes, oid,
                    f"{qty:.10f}" if qty else "", f"{price:.10f}" if price else "", ccy, f"{fxr:.8f}" if fxr else "",
                    f"{result:.2f}" if result is not None else "", "EUR" if result is not None else "", f"{total:.2f}", "EUR",
                    f"{wht:.2f}" if wht is not None else "", ("GBP" if ccy == "GBX" else ccy) if wht is not None else "",
                    f"{fee:.2f}" if fee else "", "EUR" if fee else ""])

    def trade(d, t, eur=None, frac=None):
        nonlocal n
        while d not in series[t]:
            d += timedelta(days=1)
        if d > end:
            return
        n += 1
        adj = SPLIT if t == "NVDA" and d < SPLIT_DAY else 1
        price, ccy = series[t][d] * adj, info[t][3]
        r = rate(ccy, d)
        ts = datetime(d.year, d.month, d.day, rnd.randint(9, 19), rnd.randint(0, 59), rnd.randint(0, 59))
        if eur:
            fee = 0 if ccy == "EUR" else round(eur * .0015, 2)
            q = (eur - fee) * r / price
            held[t], cost[t] = held.get(t, 0) + q, cost.get(t, 0) + eur
            add("Market buy", ts, t, q, price, eur, fee=fee, fxr=r, oid=f"EOF{10000 + n}")
        else:
            q = held[t] * frac
            gross = q * price / r
            fee = 0 if ccy == "EUR" else round(gross * .0015, 2)
            c = cost[t] * frac
            held[t] -= q
            cost[t] -= c
            add("Limit sell", ts, t, q, price, gross - fee, result=gross - fee - c, fee=fee, fxr=r, oid=f"EOF{10000 + n}")

    d, plan = date(2023, 1, 4), []
    while d <= end:
        plan.append((d, "deposit", None, 400))
        plan.append((d + timedelta(days=1), "buy", "VWCE", 150))
        k = (d.year - 2023) * 12 + d.month - 1
        plan.append((d + timedelta(days=2), "buy", ASSETS[1 + k % 7][0], 120))
        plan.append((d + timedelta(days=9), "buy", ASSETS[1 + (k * 3 + 2) % 7][0], 100))
        d = date(d.year + d.month // 12, d.month % 12 + 1, 4)
    plan += [(date(2024, 3, 14), "sell", "SAN", .5), (date(2024, 9, 18), "sell", "NVDA", .3), (date(2025, 10, 9), "sell", "KO", .4),
             (date(2025, 11, 20), "sell", "NVDA", .25), (date(2026, 5, 12), "sell", "AAPL", .35), (date(2026, 9, 3), "sell", "SAN", 1)]
    for y in range(2023, end.year + 1):
        for a in ASSETS:
            for m in a[8]:
                plan.append((date(y, m, 15), "div", a[0], a[7] / len(a[8]) * 1.05 ** (y - 2023)))
        for m in range(1, 13):
            plan.append((date(y, m, 28), "interest", None, .35 + .02 * m))
    plan.append((SPLIT_DAY, "split", "NVDA", SPLIT))
    for d, kind, t, x in sorted(plan, key=lambda p: (p[0], p[1])):
        if d > end:
            continue
        noon = datetime(d.year, d.month, d.day, 8, 30, 0)
        if kind == "deposit":
            add("Deposit", noon, total=x, notes="Bank Transfer", oid=f"D{d:%Y%m%d}")
        elif kind == "interest":
            add("Interest on cash", noon, total=x, notes="Interest on cash", oid=f"I{d:%Y%m%d}")
        elif kind == "buy":
            trade(d, t, eur=x)
        elif kind == "sell" and held.get(t):
            trade(d, t, frac=x)
        elif kind == "split" and held.get(t):
            adj = series[t][d]
            add("Stock split close", noon, t, held[t], adj * x, 0)
            held[t] *= x
            add("Stock split open", noon, t, held[t], adj, 0)
        elif kind == "div" and held.get(t, 0) > 1e-6:
            ccy, w = info[t][3], {"US": .15, "NL": .15, "FR": .25}.get(info[t][1][:2], 0)
            r = rate(ccy, d)
            gross = held[t] * x
            net = gross * (1 - w)
            fxr = 1 / r
            wht = gross * w / (100 if ccy == "GBX" else 1)
            split = t == "O" and d.month in (5, 11)        # parte paga como ação emprestada
            for share, label in (((.7, "Dividend (Dividend)"), (.3, "Dividend (Dividend manufactured payment)")) if split
                                 else ((1, "Dividend (Dividend)"),)):
                add(label, noon, t, held[t] * share, x * (1 - w), net * share * fxr, wht=wht * share, fxr=fxr)
    out.sort(key=lambda r: r[1])
    return out, series, fx


def csv_bytes(data) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(data)
    return buf.getvalue().encode()


def seed(end: date | None = None):
    end = end or date.today()
    data, series, fx = rows(end)
    path = db.data_dir() / "invest.db"
    if path.exists():
        path.unlink()
    with db.connect() as con:
        for y in range(2023, end.year + 1):
            part = [r for r in data if r[1][:4] == str(y)]
            last = min(date(y, 12, 31), end)
            importer.import_file(con, f"from_{y}-01-01_to_{last}_demo.csv", csv_bytes(part))
        for c, s in fx.items():
            con.executemany("INSERT INTO fx VALUES(?,?,?)", [(c, d.isoformat(), r) for d, r in s.items()])
        sectors = dict(AAPL="Tecnologia", NVDA="Tecnologia", ASML="Tecnologia", KO="Consumo", O="Imobiliário", SAN="Saúde",
                       VWCE="Diversificado", VUSA="Diversificado")
        targets = dict(VWCE=40, VUSA=15, AAPL=8, KO=8, O=8, ASML=8, NVDA=8, SAN=5)
        for t, isin, _, ccy, *_ in ASSETS:
            sym = "VWCE.DE" if t == "VWCE" else t
            con.execute("INSERT INTO symbols VALUES(?,?,?,NULL)", (sym, ccy, end.isoformat()))
            con.execute("INSERT INTO instruments(isin,yahoo,yahoo_ok,sector,target) VALUES(?,?,1,?,?)", (isin, sym, sectors[t], targets[t]))
            con.executemany("INSERT INTO prices VALUES(?,?,?)", [(sym, d.isoformat(), p) for d, p in series[t].items()])
        con.executemany("INSERT INTO settings VALUES(?,?)", [("broker_change_date", "2026-09-01"), ("taxable_income", "24000")])
