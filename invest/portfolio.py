"""Análise da carteira: posições, evolução, dividendos, alocação, custos, decisões e sinais."""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from . import db, ledger, lots as L, tax
from .util import ZERO, add_years, eur, pt_date

ETF_RE = re.compile(r"\b(ETF|UCITS|iShares|Vanguard|Xtrackers|Amundi|SPDR|Invesco|WisdomTree|VanEck|Lyxor|HSBC MSCI|"
                    r"L&G|Global X|First Trust|JPM .*(Income|Equity)|Franklin FTSE)\b", re.I)


def instruments(con, txns) -> dict:
    saved = {r["isin"]: dict(r) for r in con.execute("SELECT * FROM instruments")}
    out = {}
    for t in txns:
        if not t["isin"]:
            continue
        i = out.setdefault(t["isin"], dict(isin=t["isin"], ticker="", name="", ccy=""))
        for k in ("ticker", "name"):
            i[k] = t[k] or i[k]
        if t["price_ccy"] and t["source"] == "csv" and t["price"]:
            i["ccy"] = t["price_ccy"]
    for isin, i in out.items():
        s = saved.get(isin, {})
        i.update(type=s.get("type") or ("ETF" if ETF_RE.search(i["name"]) else "Ação"), sector=s.get("sector") or "",
                 source_country=s.get("source_country") or isin[:2], yahoo=s.get("yahoo") or "",
                 yahoo_ok=bool(s.get("yahoo_ok")), target=s.get("target"), ticker=i["ticker"] or isin)
    return out


class Pricer:
    """Preço em EUR por dia. Sem cotações, usa o preço da última transação e di-lo."""
    def __init__(self, con, info, txns, book, fx):
        self.fx, self.book, self.series, self.tx = fx, book, {}, defaultdict(lambda: ([], []))
        hist = defaultdict(lambda: ([], []))
        for r in con.execute("SELECT symbol, date, close FROM prices ORDER BY symbol, date"):
            hist[r["symbol"]][0].append(r["date"])
            hist[r["symbol"]][1].append(r["close"])
        self.ccy = {r["symbol"]: r["currency"] for r in con.execute("SELECT * FROM symbols")}
        self.hist = hist
        for isin, i in info.items():
            sym = i["yahoo"]
            if sym and i["yahoo_ok"] and sym in hist and fx.eur(self.ccy.get(sym) or "", hist[sym][0][-1]) is not None:
                self.series[isin] = (sym, *hist[sym])
        for t in txns:
            if t["kind"] in ("buy", "sell") and t["qty"]:
                d = t["ts"][:10]
                net = abs(t["total"]) + (t["fees"] if t["kind"] == "sell" else -t["fees"])
                self.tx[t["isin"]][0].append(d)
                self.tx[t["isin"]][1].append(float(net / t["qty"]))

    def symbol(self, sym: str, day: str) -> float | None:
        if sym not in self.hist or day < self.hist[sym][0][0]:
            return None
        d, c = self.hist[sym]
        rate = self.fx.eur(self.ccy.get(sym) or "", day)
        return None if rate is None else c[bisect_right(d, day) - 1] * rate

    def at(self, isin: str, day: str) -> tuple[float, str, bool]:
        """(preço EUR por ação detida nesse dia, data do preço, é cotação de mercado?)"""
        if isin in self.series and day >= self.series[isin][1][0]:
            sym, d, c = self.series[isin]
            i = bisect_right(d, day) - 1
            # as séries vêm ajustadas a desdobramentos futuros: repõe o preço da época
            f = float(self.book.split_factor(isin, date.fromisoformat(day)))
            return c[i] * self.fx.eur(self.ccy.get(sym) or "", d[i]) * f, d[i], True
        d, p = self.tx[isin]
        i = bisect_right(d, day) - 1
        if i < 0:
            return 0.0, "", False
        ratio = 1.0
        for sd, r in self.book.splits.get(isin, []):
            if d[i] < sd.isoformat() <= day:
                ratio *= float(r)
        return p[i] / ratio, d[i], False


def xirr(flows: list[tuple[date, float]]) -> float | None:
    flows = [f for f in flows if abs(f[1]) > 1e-9]
    if not flows or min(f[1] for f in flows) >= 0 or max(f[1] for f in flows) <= 0:
        return None
    t0 = min(f[0] for f in flows)
    if (max(f[0] for f in flows) - t0).days < 90:      # anualizar menos de 3 meses engana
        return None
    npv = lambda r: sum(v / (1 + r) ** ((d - t0).days / 365.25) for d, v in flows)
    lo, hi = -0.9999, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, min(d.day, 28))


def load(con, today: date) -> dict:
    txns, docs, cov, fx, warnings = ledger.build(con, today)
    book = L.process(txns)
    info = instruments(con, txns)
    return dict(txns=txns, docs=docs, cov=cov, fx=fx, warnings=warnings + book.warnings, book=book, info=info,
                settings=db.settings(con), pricer=Pricer(con, info, txns, book, fx))


def state(con, today: date | None = None) -> dict:
    today = today or date.today()
    c = load(con, today)
    txns, book, info, px, s = c["txns"], c["book"], c["info"], c["pricer"], c["settings"]
    iso = today.isoformat()
    year_ago = (today - timedelta(days=365)).isoformat()
    by = defaultdict(list)
    for t in txns:
        if t["isin"]:
            by[t["isin"]].append(t)
    realised, disp = defaultdict(float), defaultdict(list)
    for d in book.disposals:
        disp[d.isin].append(d)
        if not d.missing or d.cost:
            realised[d.isin] += float(d.gain)

    # ---- posições
    positions = []
    for isin, i in info.items():
        ls = list(book.lots[isin])
        qty = float(sum((l.qty for l in ls), ZERO))
        cost = float(sum((l.cost + l.fee for l in ls), ZERO))
        price, pday, live = px.at(isin, iso)
        value = qty * price
        divs = [t for t in by[isin] if t["kind"] == "dividend"]
        net = sum(float(t["total"]) for t in divs)
        net12 = sum(float(t["total"]) for t in divs if t["ts"][:10] > year_ago)
        flows, bought = [], 0.0
        for t in by[isin]:
            v, d = abs(float(t["total"])), date.fromisoformat(t["ts"][:10])
            if t["kind"] == "buy":
                flows.append((d, -v))
                bought += v
            elif t["kind"] in ("sell", "dividend"):
                flows.append((d, v))
        if qty:
            flows.append((today, value))
        total = value - cost + realised[isin] + net
        positions.append(i | dict(
            qty=qty, cost=cost, avg=cost / qty if qty else 0, price=price, price_date=pday, live=live, value=value,
            unreal=value - cost, unreal_pct=(value / cost - 1) if cost else None, realised=realised[isin],
            dividends=net, div12=net12, yoc=net12 / cost if cost else None, dy=net12 / value if value else None,
            total=total, total_pct=total / bought if bought else None, xirr=xirr(flows) if live or not qty else None,
            bought=bought, first=by[isin][0]["ts"][:10], open=qty > 1e-6,
            lots=[dict(day=l.day.isoformat(), qty=float(l.qty), cost=float(l.cost + l.fee), value=float(l.qty) * price,
                       excl=float(tax.exclusion(l.day, today)), next=_next_step(l.day, today)) for l in ls]))
    tv = sum(p["value"] for p in positions)
    for p in positions:
        p["weight"] = p["value"] / tv if tv else 0
    positions.sort(key=lambda p: -p["value"])
    opened = [p for p in positions if p["open"]]

    timeline, twr = _timeline(txns, book, px, today)
    bench = _benchmark(txns, px, s["benchmark"], timeline, today)
    divs = _dividends(txns, info, book, today)
    costs = _costs(txns)
    decisions = _decisions(book, info, px, iso)
    kinds = defaultdict(float)
    for t in txns:
        kinds[t["kind"]] += float(t["total"])
    cost = sum(p["cost"] for p in opened)
    flows = [(date.fromisoformat(t["ts"][:10]), float(t["total"]) * (-1 if t["kind"] == "buy" else 1))
             for t in txns if t["kind"] in ("buy", "sell", "dividend")] + [(today, tv)]
    live_share = sum(p["value"] for p in opened if p["live"]) / tv if tv else 0
    stale = [p["price_date"] for p in opened if p["live"]]
    div_net = sum(float(t["total"]) for t in txns if t["kind"] == "dividend")
    first = txns[0]["ts"][:10] if txns else None
    summary = dict(
        value=tv, cost=cost, unreal=tv - cost, realised=sum(realised.values()), dividends=div_net,
        div12=sum(p["div12"] for p in positions), interest=kinds["interest"] + kinds["lending"],
        deposits=kinds["deposit"], withdrawals=kinds["withdrawal"], fees=costs["total"],
        gain=tv - cost + sum(realised.values()) + div_net + kinds["interest"] + kinds["lending"],
        xirr=xirr(flows) if live_share > .9 else None, twr=twr if live_share > .9 else None,
        live_share=live_share, price_date=min(stale) if stale else None, first=first, positions=len(opened),
        years=sorted({int(t["ts"][:4]) for t in txns}, reverse=True))
    weights = [p["weight"] for p in opened]
    hhi = sum(w * w for w in weights)
    alloc = dict(effective=1 / hhi if hhi else 0, top5=sum(sorted(weights, reverse=True)[:5]),
                 type=_group(opened, "type"), country=_group(opened, "source_country", lambda k: tax.country(k)[1]),
                 ccy=_group(opened, "ccy"), sector=_group(opened, "sector", lambda k: k or "Por classificar"))
    st = dict(today=iso, summary=summary, positions=positions, timeline=timeline, benchmark=bench, dividends=divs,
              allocation=alloc, costs=costs, decisions=decisions, warnings=c["warnings"], settings=s,
              yearly=_yearly(txns, book), documents=_documents(c, today), gaps=_gaps(c["cov"], today))
    st["signals"] = _signals(st, book, info, today)
    return st


def _next_step(day: date, today: date) -> dict | None:
    for n, e in ((2, .10), (5, .20), (8, .30)):
        target = add_years(day, n) + timedelta(days=1 if n == 2 else 0)
        if target > today:
            return dict(date=target.isoformat(), days=(target - today).days, excl=e, years=n)
    return None


def _group(pos, key, label=lambda k: k or "?"):
    g = defaultdict(float)
    for p in pos:
        g[label(p[key])] += p["value"]
    return [dict(name=k, value=v) for k, v in sorted(g.items(), key=lambda x: -x[1])]


def _timeline(txns, book, px, today):
    if not txns:
        return [], None
    by_day = defaultdict(list)
    for t in txns:
        by_day[t["ts"][:10]].append(t)
    d, out = date.fromisoformat(txns[0]["ts"][:10]), []
    held, invested, divs, cost, realised = defaultdict(float), 0.0, 0.0, 0.0, 0.0
    gains = defaultdict(lambda: [0.0, 0.0])
    for x in book.disposals:
        gains[x.sold.isoformat()][0] += float(x.gain) if not x.missing or x.cost else 0
        gains[x.sold.isoformat()][1] += float(x.cost) + float(x.fees)
    splits = defaultdict(list)
    for isin, ss in book.splits.items():
        for sd, r in ss:
            splits[sd.isoformat()].append((isin, float(r)))
    index, prev = 1.0, 0.0
    while d <= today:
        k = d.isoformat()
        buy = sell = div = 0.0
        for isin, r in splits.get(k, []):
            held[isin] *= r
        for t in by_day.get(k, []):
            v = abs(float(t["total"]))
            if t["kind"] == "buy":
                held[t["isin"]] += float(t["qty"])
                buy += v
            elif t["kind"] == "sell":
                held[t["isin"]] = max(held[t["isin"]] - float(t["qty"]), 0)
                sell += v
            elif t["kind"] == "dividend":
                div += float(t["total"])
        value = sum(q * px.at(i, k)[0] for i, q in held.items() if q > 1e-7)
        g, c = gains.get(k, (0.0, 0.0))
        # custo das posições abertas = compras - custo do que foi vendido
        cost += buy - c + (sum(float(t["fees"]) for t in by_day.get(k, []) if t["kind"] == "sell"))
        realised += g
        divs += div
        invested += buy - sell
        base = prev + buy
        if base > 1:
            index *= (value + sell + div) / base
        prev = value
        out.append(dict(d=k, value=round(value, 2), cost=round(cost, 2), div=round(divs, 2), realised=round(realised, 2),
                        net=round(invested, 2), idx=round(index, 5)))
        d += timedelta(days=1)
    years = (today - date.fromisoformat(out[0]["d"])).days / 365.25
    return out, dict(total=index - 1, annual=index ** (1 / years) - 1 if years >= 1 else None)


def _benchmark(txns, px, symbol, timeline, today):
    """«E se cada compra tivesse ido para o índice, no mesmo dia e com o mesmo valor?»"""
    flows = [t for t in txns if t["kind"] in ("buy", "sell")]
    if not flows or px.symbol(symbol, flows[0]["ts"][:10]) is None:
        return None
    by = defaultdict(float)
    for t in flows:
        by[t["ts"][:10]] += abs(float(t["total"])) * (1 if t["kind"] == "buy" else -1)
    units, cash, out = 0.0, 0.0, []
    for p in timeline:
        price = px.symbol(symbol, p["d"])
        f = by.get(p["d"], 0.0)
        if f:
            units = max(units + f / price, 0)
            cash += f
        out.append(round(units * price - cash, 2))
    return dict(symbol=symbol, gain=out)


def _dividends(txns, info, book, today):
    rows = [t for t in txns if t["kind"] == "dividend"]
    entries = [dict(d=t["ts"][:10], isin=t["isin"], ticker=info[t["isin"]]["ticker"], net=round(float(t["total"]), 4),
                    wht=round(float(t["wht"]), 4), qty=float(t["qty"]), approx=t["approx"],
                    manuf="manufactured" in t["action"].lower()) for t in rows]
    # quantidade detida em cada data de pagamento, para obter o dividendo por ação
    events = defaultdict(list)
    for t in txns:
        if t["kind"] in ("buy", "sell"):
            events[t["isin"]].append((t["ts"][:10], float(t["qty"]) * (1 if t["kind"] == "buy" else -1)))

    def held(isin, day):
        q = 0.0
        ev = sorted(events[isin] + [(sd.isoformat(), None, float(r)) for sd, r in book.splits.get(isin, [])], key=lambda e: e[0])
        for e in ev:
            if e[0] > day:
                break
            q = q * e[2] if len(e) == 3 else q + e[1]
        return max(q, 0)

    pays = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0]))
    for t in rows:
        if t["approx"]:
            continue
        p = pays[t["isin"]][t["ts"][:10]]
        p[0] += float(t["total"])
        p[1] += float(t["qty"])
        p[2] = max(p[2], float(t["qty"]))
    projection, growth = [], []
    for isin, days in pays.items():
        now = float(book.qty(isin))
        dps = {}
        for day, (net, q, largest) in sorted(days.items()):
            # várias linhas no mesmo dia: ou é um pagamento repartido (ações emprestadas),
            # e as quantidades somam-se, ou são dois dividendos sobre as mesmas ações
            h = held(isin, day)
            base = q if q <= h * 1.02 else max(largest, h)
            if base:
                dps[day] = net / base / float(book.split_factor(isin, date.fromisoformat(day)))
        if now > 1e-6:
            for day, v in dps.items():
                dt = date.fromisoformat(day)
                if (today - dt).days <= 365:
                    projection.append(dict(d=add_months(dt, 12).isoformat(), isin=isin, ticker=info[isin]["ticker"],
                                           net=round(v * now, 4)))
        cut = [(today - timedelta(days=365 * k)).isoformat() for k in (0, 1, 2)]
        cur = [v for d, v in dps.items() if cut[1] < d <= cut[0]]
        old = [v for d, v in dps.items() if cut[2] < d <= cut[1]]
        if cur and len(cur) == len(old) and now > 1e-6:
            growth.append(dict(ticker=info[isin]["ticker"], isin=isin, now=sum(cur), before=sum(old), pct=sum(cur) / sum(old) - 1))
    by_c = defaultdict(lambda: [0.0, 0.0])
    for t in rows:
        e = by_c[info[t["isin"]]["source_country"]]
        e[0] += float(t["total"] + t["wht"])
        e[1] += float(t["wht"])
    wht = [dict(iso=k, country=tax.country(k)[1], gross=g, wht=w, rate=w / g if g else 0, treaty=float(tax.treaty(k)),
                excess=max(w - g * float(tax.treaty(k)), 0)) for k, (g, w) in sorted(by_c.items(), key=lambda x: -x[1][0])]
    projection.sort(key=lambda p: p["d"])
    growth.sort(key=lambda g: -g["pct"])
    return dict(entries=entries, projection=projection, growth=growth, countries=wht)


def _costs(txns):
    kinds, years, volume = defaultdict(float), defaultdict(float), 0.0
    for t in txns:
        if t["kind"] in ("buy", "sell"):
            volume += abs(float(t["total"]))
            for k, v in (t["fee_detail"] or {"Comissões": t["fees"]}).items():
                if float(v):
                    kinds[k] += float(v)
                    years[t["ts"][:4]] += float(v)
        elif t["kind"] == "fee":
            kinds[t["action"]] += abs(float(t["total"]))
            years[t["ts"][:4]] += abs(float(t["total"]))
    total = sum(kinds.values())
    pt = {"Currency conversion fee": "Conversão cambial", "Stamp duty reserve tax": "Imposto do selo britânico",
          "Stamp duty": "Imposto do selo", "French transaction tax": "Imposto francês sobre transações",
          "Italian transaction tax": "Imposto italiano sobre transações"}
    return dict(total=total, volume=volume, share=total / volume if volume else 0, years=dict(sorted(years.items())),
                kinds=[dict(name=pt.get(k, k), value=v) for k, v in sorted(kinds.items(), key=lambda x: -x[1])])


def _decisions(book, info, px, iso):
    sales = defaultdict(lambda: dict(qty=0.0, proceeds=0.0, gain=0.0, now=0.0, days=0.0))
    for d in book.disposals:
        if d.missing:
            continue
        e = sales[(d.isin, d.sold.isoformat())]
        q = float(d.qty)
        e["qty"] += q
        e["proceeds"] += float(d.proceeds)
        e["gain"] += float(d.gain)
        e["days"] += (d.sold - d.bought).days * float(d.proceeds)
        price, _, live = px.at(d.isin, iso)
        e["live"] = live
        e["now"] += q * float(book.split_factor(d.isin, d.sold)) * price
    rows = [dict(isin=i, ticker=info[i]["ticker"], name=info[i]["name"], sold=day, qty=e["qty"], proceeds=e["proceeds"],
                 gain=e["gain"], days=round(e["days"] / e["proceeds"]) if e["proceeds"] else 0,
                 since=e["now"] - e["proceeds"] if e["live"] else None)
            for (i, day), e in sales.items()]
    rows.sort(key=lambda r: r["sold"], reverse=True)
    wins = [r for r in rows if r["gain"] > 0]
    loss = [r for r in rows if r["gain"] < 0]
    known = [r["since"] for r in rows if r["since"] is not None]
    return dict(rows=rows, n=len(rows), win_rate=len(wins) / len(rows) if rows else None,
                avg_win=sum(r["gain"] for r in wins) / len(wins) if wins else None,
                avg_loss=sum(r["gain"] for r in loss) / len(loss) if loss else None, since=sum(known) if known else None)


def _yearly(txns, book):
    y = defaultdict(lambda: defaultdict(float))
    for t in txns:
        k, v = t["ts"][:4], float(t["total"])
        if t["kind"] == "dividend":
            y[k]["dividends"] += v
            y[k]["wht"] += float(t["wht"])
        elif t["kind"] in ("buy", "sell"):
            y[k][t["kind"]] += abs(v)
        elif t["kind"] in ("deposit", "withdrawal"):
            y[k][t["kind"]] += v
        elif t["kind"] in ("interest", "lending"):
            y[k]["interest"] += v
    for d in book.disposals:
        if not d.missing:
            y[str(d.sold.year)]["realised"] += float(d.gain)
    cols = ("buy", "sell", "deposit", "withdrawal", "dividends", "wht", "interest", "realised")
    return [dict(year=int(k)) | {c: y[k][c] for c in cols} for k in sorted(y, reverse=True)]


def _gaps(cov, today):
    out = [dict(start=(a[1] + timedelta(days=1)).isoformat(), end=(b[0] - timedelta(days=1)).isoformat())
           for a, b in zip(cov.all, cov.all[1:])]
    if cov.all and (today - cov.all[-1][1]).days > 7:
        out.append(dict(start=(cov.all[-1][1] + timedelta(days=1)).isoformat(), end=today.isoformat()))
    return out


def _documents(c, today):
    """Lista de documentos; nos PDF anuais compara os totais com os do livro de movimentos."""
    out = []
    for d in c["docs"]:
        o = {k: d[k] for k in ("id", "filename", "type", "start", "end", "year", "kinds", "warnings", "imported_at", "exact_range")}
        if d["type"] == "pdf":
            p = d["payload"]
            o.update(found=dict(dividends=len(p["dividends"]), orders=len(p["orders"]), positions=len(p["positions"]),
                                summary=len(p["summary"])), broker=p["broker_country_name"], positions=p["positions"])
            if d["start"] and d["end"]:
                rows = [t for t in c["txns"] if d["start"] <= t["ts"][:10] <= d["end"]]
                tot = lambda kind, f: float(sum((f(t) for t in rows if t["kind"] == kind and not t["approx"]), ZERO))
                gross, net = tot("dividend", lambda t: t["total"] + t["wht"]), tot("dividend", lambda t: t["total"])
                calc = dict(dividends_gross=gross, dividends_net=net, wht=tot("dividend", lambda t: t["wht"]),
                            interest=tot("interest", lambda t: t["total"]), lending=tot("lending", lambda t: t["total"]),
                            deposits=tot("deposit", lambda t: t["total"]), withdrawals=tot("withdrawal", lambda t: t["total"]))
                pdfv = {k: float(v) for k, v in p["summary"].items()}
                if p["dividends"]:
                    pdfv.setdefault("dividends_gross", sum(float(x["gross"]) for x in p["dividends"]))
                    pdfv.setdefault("dividends_net", sum(float(x["net"]) for x in p["dividends"]))
                    pdfv.setdefault("wht", sum(float(x["wht"]) for x in p["dividends"]))
                elif "dividends" in pdfv:            # o PDF não diz se é bruto ou líquido
                    v = pdfv["dividends"]
                    pdfv.setdefault("dividends_net" if abs(v - net) <= abs(v - gross) else "dividends_gross", v)
                o["check"] = [dict(key=k, pdf=pdfv[k], calc=v, ok=abs(abs(pdfv[k]) - abs(v)) <= max(.05, abs(v) * .002))
                              for k, v in calc.items() if k in pdfv]
        out.append(o)
    return out


def _signals(st, book, info, today):
    """Factos a olhar, por ordem de urgência. Não são recomendações."""
    sig, s = [], st["settings"]
    add = lambda level, title, text, **k: sig.append(dict(level=level, title=title, text=text, **k))
    for w in st["warnings"]:
        add("critical", "Dados em falta", w)
    for g in st["gaps"]:
        add("warning", "Período sem CSV", f"De {pt_date(g['start'])} a {pt_date(g['end'])} não há movimentos importados.")
    if st["summary"]["positions"] and st["summary"]["live_share"] < .999:
        miss = [p["ticker"] for p in st["positions"] if p["open"] and not p["live"]]
        add("warning", "Títulos sem cotação", f"{', '.join(miss[:8])}{' e outros' if len(miss) > 8 else ''}: "
            "valorizados ao preço da última transação.")
    limit = float(s["concentration_limit"]) / 100
    for p in st["positions"]:
        if p["open"] and p["type"] != "ETF" and p["weight"] > limit:
            add("serious", f"{p['ticker']} pesa " + f"{p['weight']:.1%}".replace(".", ","),
                f"Acima do teu limite de {limit:.0%} por empresa.", isin=p["isin"])
    steps = defaultdict(lambda: [0.0, None])
    for p in st["positions"]:
        for l in p["lots"]:
            n, gain = l["next"], l["value"] - l["cost"]
            if n and n["days"] <= 120 and gain > 0:
                e = steps[(p["isin"], p["ticker"], n["years"])]
                e[0] += gain * .28 * (n["excl"] - l["excl"])
                e[1] = min(e[1] or n["date"], n["date"])
    for (isin, ticker, y), (save, day) in sorted(steps.items(), key=lambda x: -x[1][0])[:5]:
        if save >= 1:
            add("good", f"{ticker}: lotes a chegar aos {y} anos",
                f"A partir de {pt_date(day)}, vender esses lotes com ganho pagaria menos {eur(save)} de imposto.",
                isin=isin)
    ytd = sum(float(d.gain) * (1 - float(tax.exclusion(d.bought, d.sold))) for d in book.disposals
              if d.sold.year == today.year and not d.missing)
    losers = [p for p in st["positions"] if p["open"] and p["live"] and p["unreal"] < -1]
    if ytd > 0 and losers and today.month >= 10:
        names = ", ".join(p["ticker"] for p in sorted(losers, key=lambda p: p["unreal"])[:4])
        add("info", "Mais-valias realizadas este ano",
            f"Tens {eur(ytd)} de saldo tributável e posições em perda ({names}). "
            "O simulador de venda mostra o efeito de cada uma no imposto.")
    for w in st["dividends"]["countries"]:
        if w["excess"] >= 1:
            add("info", f"Retenção acima do tratado: {w['country']}",
                f"Pagaste {eur(w['excess'])} que não dão crédito em Portugal. Só se recuperam junto do fisco desse país.")
    for g in st["dividends"]["growth"]:
        if g["pct"] < -.15:
            add("warning", f"{g['ticker']}: dividendo por ação desceu {-g['pct']:.0%}",
                "Comparação em euros dos últimos 12 meses com os 12 anteriores; inclui o efeito cambial.", isin=g["isin"])
    rank = dict(critical=0, serious=1, warning=2, good=3, info=4)
    return sorted(sig, key=lambda x: rank[x["level"]])
