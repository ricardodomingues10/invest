"""Junta todos os documentos num só livro de movimentos, sem contar nada duas vezes.

Ordem de confiança em cada dia: CSV do histórico, extrato de atividade, extrato anual. Se um
extrato só trouxer totais anuais, entra apenas a diferença face ao que já se sabe.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from . import db
from .util import CENT, ZERO, eur, pt_date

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
    """Dias cobertos por tipo de movimento. O extrato de atividade traz tudo o que houve no período."""
    def __init__(self, docs: list[dict], activity: bool = True):
        self.by = defaultdict(list)
        self.all = []
        for d in docs:
            kinds = d["kinds"]
            if d["type"] == "pdf":
                if not activity or d["stale"] or d["payload"]["kind"] != "activity" or not d["start"]:
                    continue
                kinds = list(GROUPS)
            r = (date.fromisoformat(d["start"]), date.fromisoformat(d["end"]))
            self.all.append(r)
            for g in {GROUPS[k] for k in kinds if k in GROUPS}:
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


def fresh_pdfs(docs) -> list[dict]:
    return sorted((d for d in docs if d["type"] == "pdf" and not d["stale"]), key=lambda d: (d["start"] or "", d["end"] or ""))


def aliases(docs, txns) -> dict[str, str]:
    """ISIN antigo -> ISIN atual. As empresas mudam de ISIN (fusões, redomiciliação) e os extratos
    refletem o da data em que são gerados. Junta por nome igual, ou por ticker igual no mesmo país.
    """
    seen, key = [], lambda n: re.sub(r"[^a-z0-9]", "", n.lower())
    for t in txns:
        seen.append((t["ts"][:10], t["isin"], t["ticker"], t["name"]))
    for d in fresh_pdfs(docs):
        p = d["payload"]
        for x in p["dividends"] + p["positions"] + p["closed"]:
            seen.append((d["imported_at"] if p["kind"] == "activity" else x.get("date") or d["end"] or "", x["isin"], x["ticker"], x.get("name", "")))
    parent: dict[str, str] = {}

    def root(i):
        while parent.setdefault(i, i) != i:
            i = parent[i]
        return i
    rank, by = {}, {}
    for when, isin, ticker, name in seen:
        if not isin:
            continue
        rank[isin] = max(rank.get(isin, ""), when)
        cut = "…" in name or "..." in name
        for k in ([("n", key(name))] if name and not cut else []) + ([("t", ticker, isin[:2])] if ticker else []):
            a, b = root(by.setdefault(k, isin)), root(isin)
            if a != b:
                parent[b] = a
    groups = defaultdict(list)
    for i in rank:
        groups[root(i)].append(i)
    return {i: max(g, key=lambda x: (rank[x], x)) for g in groups.values() for i in g if len(g) > 1}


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
                wht=wht, fees=ZERO, fee_detail={}, notes=note, ext_id="", approx=approx, country="")


def _iso(alias, x) -> str:
    return alias.get(x["isin"], x["isin"])


NO_ISIN = "SEM-"
SECURITY = ("buy", "sell", "dividend", "split_open", "split_close")


def identify(rows, pdfs, alias) -> None:
    """Dá um título às linhas que vêm sem ISIN, como os ajustes a dividendos.

    Procura pelo ticker, depois pelo mesmo pagamento num extrato. O que sobra fica em «Título por identificar»:
    continua a contar para os totais e pode ser corrigido na ficha.
    """
    lost = [t for t in rows if t["kind"] in SECURITY and not t["isin"]]
    if not lost:
        return
    by_ticker, paid = defaultdict(set), defaultdict(set)
    seen = {(t["ts"][:10], t["isin"]) for t in rows if t["kind"] == "dividend" and t["isin"]}
    for x in rows + [x for d in pdfs for k in ("dividends", "positions", "closed") for x in d["payload"][k]]:
        if x["isin"] and x.get("ticker"):
            by_ticker[x["ticker"]].add(_iso(alias, x))
    for d in pdfs:
        for x in d["payload"]["dividends"]:
            if x["isin"] and x["date"] and (x["date"][:10], _iso(alias, x)) not in seen:
                paid[x["date"][:10]].add((_iso(alias, x), Decimal(x["net"])))
    for t in lost:
        found = by_ticker.get(t["ticker"], set()) if t["ticker"] else \
            {i for i, net in paid[t["ts"][:10]] if abs(net - t["total"]) <= CENT} if t["kind"] == "dividend" else set()
        if len(found) == 1:
            t["isin"] = next(iter(found))
        else:
            t["isin"] = NO_ISIN + (t["ticker"] or "ISIN")
            t["ticker"], t["name"] = t["ticker"] or "?", t["name"] or "Título por identificar"


def pair(csv_rows, pdf_rows, days: int = 1) -> tuple[list, list, list]:
    """Emparelha movimentos iguais de duas fontes: mesmo tipo, título e quantidade, em datas próximas.

    A hora difere alguns segundos entre o CSV e o extrato, por isso não serve de chave.
    """
    pool = defaultdict(list)
    for r in pdf_rows:
        pool[(r["kind"], r["isin"], Decimal(r["qty"]).normalize())].append(r)
    both, alone = [], []
    when = lambda r: datetime.fromisoformat(r["ts"])
    for t in sorted(csv_rows, key=lambda t: t["ts"]):
        near = [r for r in pool[(t["kind"], t["isin"], t["qty"].normalize())] if abs(when(r) - when(t)) <= timedelta(days=days)]
        if near:
            r = min(near, key=lambda r: (abs(Decimal(r["total"]) - t["total"]) > CENT, abs(when(r) - when(t))))
            pool[(t["kind"], t["isin"], t["qty"].normalize())].remove(r)
            both.append((t, r))
        else:
            alone.append(t)
    return both, alone, [r for v in pool.values() for r in v]


def cross_check(raw, pdfs, alias, csv_cov, act_cov, official) -> dict | None:
    """Confronta o CSV com o extrato de atividade nos dias que ambos cobrem, e completa os dividendos do CSV."""
    day = lambda t: date.fromisoformat(t["ts"][:10])
    csv_rows = [t for t in raw if t["source"] == "csv"]
    paid = [t for t in csv_rows if t["kind"] == "dividend"]
    # o imposto retido vem arredondado no CSV; o extrato tem o valor exato e o país
    for kind in ("activity", "annual"):
        rows = [dict(kind="dividend", isin=_iso(alias, r), qty=r["qty"], ts=r["date"], total=r["net"], wht=r["wht"], country=r["country"])
                for d in pdfs if d["payload"]["kind"] == kind for r in d["payload"]["dividends"] if r["date"]]
        both, paid, _ = pair(paid, rows)
        for t, r in both:
            if abs(Decimal(r["total"]) - t["total"]) <= 2 * CENT:
                t["total"], t["wht"] = Decimal(r["total"]), Decimal(r["wht"])
            t["country"] = official.get((r["ts"][:4], t["isin"]), r["country"])
    out = dict(orders=0, dividends=0, only_csv=[], only_pdf=[], differ=[])
    for group, kinds in (("orders", ("buy", "sell")), ("dividends", ("dividend",))):
        a = [t for t in csv_rows if t["kind"] in kinds and act_cov.has(group, day(t))]
        if group == "orders":
            b = [t for t in raw if t["source"] == "pdf" and t["kind"] in kinds and csv_cov.has(group, day(t))]
        else:
            seen: dict = defaultdict(list)
            for d in pdfs:
                if d["payload"]["kind"] == "activity":
                    here = defaultdict(list)
                    for r in d["payload"]["dividends"]:
                        x = dict(kind="dividend", isin=_iso(alias, r), qty=r["qty"], ts=r["date"], total=r["net"], ticker=r["ticker"])
                        if csv_cov.has(group, day(x)):
                            here[(x["isin"], x["ts"], x["qty"], x["total"])].append(x)
                    for k, v in here.items():
                        seen[k] = max(seen[k], v, key=len)
            b = [x for v in seen.values() for x in v]
        both, only_a, only_b = pair(a, b)
        out[group] = len(both)
        row = lambda t: dict(ts=t["ts"], ticker=t["ticker"], kind=t["kind"], qty=float(t["qty"]), total=float(t["total"]))
        out["only_csv"] += [row(t) for t in only_a if t["total"] or t["qty"]]
        out["only_pdf"] += [row(t) for t in only_b]
        out["differ"] += [row(t) | dict(other=float(r["total"])) for t, r in both if abs(abs(Decimal(r["total"])) - abs(t["total"])) > 2 * CENT]
    return out if out["orders"] or out["dividends"] or out["only_csv"] or out["only_pdf"] else None


def build(con, today: date):
    """Devolve (movimentos, documentos, cobertura, câmbios, avisos, evidência, ISIN antigos, confronto CSV/extrato)."""
    docs, fx, warnings = db.documents(con), Fx(con), []
    old_pdf = [d["filename"] for d in docs if d["stale"]]
    if old_pdf:
        warnings.append("Estes extratos foram lidos por uma versão antiga e não estão a contar: "
                        + ", ".join(old_pdf) + ". Larga-os outra vez em Documentos.")
    stale_ids = {d["id"] for d in docs if d["stale"]}
    raw = [t for t in db.load_txns(con) if t["doc_id"] not in stale_ids]
    pdfs, alias = fresh_pdfs(docs), aliases(docs, raw)
    csv_cov, cov = Coverage(docs, activity=False), Coverage(docs)
    act_cov = Coverage([d for d in docs if d["type"] == "pdf"])
    # o país da mesma empresa varia entre extratos; para o IRS vale o do extrato anual desse ano
    official = {(r["date"][:4], _iso(alias, r)): r["country"] for d in pdfs if d["payload"]["kind"] == "annual"
                for r in d["payload"]["dividends"] if r["date"] and r["country"]}
    for t in raw:
        t["approx"], t["isin"], t["country"] = False, _iso(alias, t), ""
    identify(raw, pdfs, alias)
    cross = cross_check(raw, pdfs, alias, csv_cov, act_cov, official)
    csv_ids = {t["ext_id"] for t in raw if t["source"] == "csv" and t["ext_id"]}
    out, unconverted = [], defaultdict(int)
    for t in raw:
        day = date.fromisoformat(t["ts"][:10])
        if t["source"] == "pdf" and t["notes"] != "Conta CFD" and ((t["ext_id"] and t["ext_id"] in csv_ids) or csv_cov.has(GROUPS.get(t["kind"], "cash"), day)):
            continue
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

    # nomes e tickers: cada documento só traz um dos dois
    names, tickers = {}, {}
    for d in pdfs:
        for x in d["payload"]["dividends"] + d["payload"]["positions"] + d["payload"]["closed"]:
            if x.get("name"):
                names[_iso(alias, x)] = x["name"]
            if x.get("ticker"):
                tickers.setdefault(_iso(alias, x), x["ticker"])
    for t in out:
        if t["isin"]:
            tickers[t["isin"]] = t["ticker"] or tickers.get(t["isin"], "")
            if t["source"] == "csv" and t["name"]:
                names[t["isin"]] = t["name"]
    for t in out:
        if t["isin"]:
            t["name"], t["ticker"] = names.get(t["isin"], t["name"]), tickers.get(t["isin"]) or t["ticker"]

    # dividendos: CSV, depois extrato de atividade, depois extrato anual
    undated, summaries, best = defaultdict(dict), {}, {}
    for d in pdfs:
        p = d["payload"]
        annual = bool(d["year"] and d["start"] and (date.fromisoformat(d["end"]) - date.fromisoformat(d["start"])).days > 300)
        if annual and p["kind"] == "annual":
            summaries[d["year"]] = p
        count: dict = defaultdict(list)
        for r in p["dividends"]:
            isin, net, wht = _iso(alias, r), Decimal(r["net"]), Decimal(r["wht"])
            if r["date"]:
                day = date.fromisoformat(r["date"][:10])
                if csv_cov.has("dividends", day) or (p["kind"] == "annual" and cov.has("dividends", day)):
                    continue
                count[(isin, r["date"][:10], str(net.quantize(CENT)), str(Decimal(r["qty"]).normalize()))].append(r)
            elif d["year"]:
                e = undated[d["year"]].setdefault(isin, [ZERO, ZERO])
                if annual:
                    e[0] += net
                    e[1] += wht
        for k, rows in count.items():             # o mesmo pagamento em dois extratos conta uma vez
            if len(rows) > len(best.get(k, [])):
                best[k] = rows
    for (isin, *_), rows in best.items():
        for r in rows:
            t = _pseudo("dividend", r["date"], isin, names.get(isin, ""), tickers.get(isin, ""), Decimal(r["net"]), Decimal(r["wht"]), Decimal(r["qty"]))
            t["country"] = official.get((r["date"][:4], isin), r["country"])
            out.append(t)
    have = defaultdict(lambda: [ZERO, ZERO])
    for t in out:
        if t["kind"] == "dividend" and not t["country"]:
            t["country"] = official.get((t["ts"][:4], t["isin"]), "")
        if t["kind"] in ("dividend", "interest", "lending"):
            h = have[(int(t["ts"][:4]), t["kind"], t["isin"] if t["kind"] == "dividend" else "")]
            h[0] += t["total"]
            h[1] += t["wht"]
    for year, rows in undated.items():
        if cov.full_year("dividends", year, today):
            continue
        for isin, (net, wht) in rows.items():
            h = have[(year, "dividend", isin)]
            dn, dw = net - h[0], max(wht - h[1], ZERO)
            if dn > CENT:
                out.append(_pseudo("dividend", f"{year}-12-31 00:00:00", isin, names.get(isin, ""), tickers.get(isin, ""), dn, dw,
                                   note="Total anual do extrato PDF, sem data de pagamento", approx=True))
    for year, p in summaries.items():
        for kind in ("interest", "lending"):
            v = Decimal(p["summary"].get(kind) or 0) + Decimal(p["cfd"]["summary"].get(kind) or 0)
            if not v or cov.full_year(kind, year, today):
                continue
            diff = v - have[(year, kind, "")][0]
            if diff > CENT:
                out.append(_pseudo(kind, f"{year}-12-31 00:00:00", "", "", "", diff, ZERO, note="Total anual do extrato PDF", approx=True))
    identify(out, pdfs, alias)
    lost = [t for t in out if t["isin"].startswith(NO_ISIN)]
    if lost:
        warnings.append("Movimentos sem título identificado: " + "; ".join(
            f"{pt_date(t['ts'])} {t['action']} {t['ticker'].strip('?')} {eur(t['total'])}".replace("  ", " ") for t in lost[:8])
            + (f" e mais {len(lost) - 8}" if len(lost) > 8 else "") + ". Contam para os totais, mas o IRS precisa do país: abre «?» ou o título em Dividendos e define-o na ficha.")
    order = {"split_close": 0, "split_open": 1, "buy": 2}
    out.sort(key=lambda t: (t["ts"], order.get(t["kind"], 3), t["uid"]))

    # quantidades que a Trading 212 afirma que tinhas, para detetar desdobramentos que os PDF não listam
    evidence, paid = defaultdict(list), defaultdict(list)
    for t in out:
        if t["kind"] == "dividend" and t["qty"]:
            paid[(t["isin"], t["ts"][:10])].append(t["qty"])
    for (isin, day), q in paid.items():
        evidence[isin].append((day, "dividend", set(q) | {sum(q)}))
    traded = {t["isin"] for t in out if t["kind"] in ("buy", "sell")}
    for d in pdfs:
        if d["payload"]["positions"] and d["end"] and cov.has("orders", date.fromisoformat(d["end"])):
            q = defaultdict(Decimal)
            for x in d["payload"]["positions"]:
                q[_iso(alias, x)] += Decimal(x["qty"])
            for isin in traded:
                evidence[isin].append((d["end"], "snapshot", {q.get(isin, ZERO)}))
    fixes = [t for t in out if t["kind"] == "adjust" and t["total"]]
    if fixes:
        warnings.append(f"A Trading 212 fez {len(fixes)} acertos de resultado, no total de {eur(sum(t['total'] for t in fixes))}. "
                        "Não entram nas mais-valias do IRS: confirma a que venda pertencem.")
    for v in evidence.values():
        v.sort(key=lambda e: (e[0], e[1]))
    if cross and cross["only_pdf"]:
        warnings.append(f"{len(cross['only_pdf'])} movimentos do extrato de atividade não estão no CSV do mesmo período. Vê quais em Documentos.")
    return out, docs, cov, fx, warnings, evidence, alias, cross
