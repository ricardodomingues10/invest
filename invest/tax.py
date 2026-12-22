"""Apoio ao preenchimento do Anexo J. Não substitui um contabilista certificado."""
from __future__ import annotations

import json
from collections import defaultdict
from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path

from .parsers.t212_rows import NAMES
from .lots import Book, Disposal, sell
from .util import CENT, ZERO, add_years, eur

T = json.loads((Path(__file__).parent / "tax_tables.json").read_text(encoding="utf-8"))
RATE = Decimal(str(T["special_rate"]))
EXCL_FROM = date.fromisoformat(T["exclusion_from"])


def country(iso: str) -> tuple[str, str]:
    c = T["countries"].get(iso)
    return (c[0], c[1]) if c else ("?", iso or "Desconhecido")


def by_code(code: str) -> str:
    return next((n for c, n in T["countries"].values() if c == code), code)


def treaty(iso: str) -> Decimal:
    """Taxa máxima com direito a crédito. Sem convenção, o limite é o próprio imposto português."""
    if iso in T["no_treaty"]:
        return RATE
    return Decimal(str(T["treaty"].get(iso, T["treaty_default"])))


def exclusion(bought: date | None, sold: date) -> Decimal:
    """Art. 43.º, n.º 5: mais de 2 e menos de 5 anos 10%; 5 a menos de 8, 20%; 8 ou mais, 30%."""
    if not bought or sold < EXCL_FROM:
        return ZERO
    if sold >= add_years(bought, 8):
        return Decimal("0.30")
    if sold >= add_years(bought, 5):
        return Decimal("0.20")
    if sold > add_years(bought, 2):
        return Decimal("0.10")
    return ZERO


def r2(d) -> Decimal:
    return Decimal(d).quantize(CENT)


def progressive(income: Decimal, year: int) -> Decimal:
    tables = T["brackets"]
    table = tables.get(str(year)) or tables[max(tables)]
    tax, low = ZERO, ZERO
    for high, rate in table:
        top = income if high is None else min(income, Decimal(high))
        if top > low:
            tax += (top - low) * Decimal(str(rate))
        if high is None or income <= high:
            break
        low = Decimal(high)
    return tax


def broker_country(day: date, s: dict) -> str:
    ch = s.get("broker_change_date")
    return s["broker_country_after"] if ch and day >= date.fromisoformat(ch) else s["broker_country"]


def sale_rows(disposals: list[Disposal], info: dict, s: dict) -> list[dict]:
    g: dict = {}
    for d in disposals:
        key = (d.isin, d.sold, d.bought, d.missing)
        e = g.setdefault(key, dict(qty=ZERO, proceeds=ZERO, cost=ZERO, fees=ZERO))
        for k in e:
            e[k] += getattr(d, k)
    rows = []
    for (isin, sold, bought, missing), e in sorted(g.items(), key=lambda x: (x[0][1], x[0][0], x[0][2] or date.min)):
        i = info[isin]
        proceeds, cost, fees = r2(e["proceeds"]), r2(e["cost"]), r2(e["fees"])
        ex, gain = exclusion(bought, sold), proceeds - cost - fees
        ctry = country(i["source_country"])
        rows.append(dict(isin=isin, ticker=i["ticker"], name=i["name"], country=ctry[0], country_name=ctry[1],
                         iso=i["source_country"], code=s["etf_sale_code"] if i["type"] == "ETF" else "G01",
                         sold=sold.isoformat(), bought=bought.isoformat() if bought else None, qty=e["qty"],
                         proceeds=proceeds, cost=cost, fees=fees, foreign_tax=ZERO, broker=broker_country(sold, s), listed="Sim",
                         gain=gain, exclusion=ex, taxable=gain * (1 - ex), missing=missing,
                         short=bool(bought and (sold - bought).days < 365)))
    return rows


def derivatives(year: int, docs: list[dict], s: dict) -> tuple[dict | None, bool]:
    """Resultado anual dos CFD (quadro 9.2B, G30). O segundo valor diz se há CFD por apurar neste ano."""
    pending = False
    for d in docs:
        if d["type"] != "pdf" or d["stale"]:
            continue
        p = d["payload"]
        result, overnight = (Decimal(p["cfd"]["summary"].get(k) or 0) for k in ("result", "overnight"))
        if p["kind"] == "annual" and d["year"] == year:
            if not (result or overnight):
                return None, False
            net = result + (overnight if s["cfd_overnight"] == "sim" else ZERO)
            b = broker_country(date(year, 12, 31), s)
            return dict(country=b, country_name=by_code(b), code="G30", net=r2(net), result=r2(result), overnight=r2(overnight), foreign_tax=ZERO, broker=b,
                        trades=len(p["cfd"]["closed"])), False
        if p["kind"] == "activity" and result and d["start"][:4] <= str(year) <= d["end"][:4]:
            pending = True
    return None, pending


def report(year: int, txns: list[dict], book: Book, info: dict, s: dict, today: date, complete: dict, docs=()) -> dict:
    rows = sale_rows([d for d in book.disposals if d.sold.year == year], info, s)
    j92 = [r for r in rows if r["iso"] != "PT"]
    annex_g = [r for r in rows if r["iso"] == "PT"]

    inc, pt_div, manufactured, approx = {}, ZERO, ZERO, False
    detail = defaultdict(lambda: [ZERO, ZERO])
    for t in txns:
        if int(t["ts"][:4]) != year or t["kind"] not in ("dividend", "interest", "lending"):
            continue
        day = date.fromisoformat(t["ts"][:10])
        gross, wht = t["total"] + t["wht"], t["wht"]
        approx |= t["approx"]
        if t["kind"] == "dividend":
            i = info[t["isin"]]
            # o país que o extrato indica para este pagamento, salvo se o tiveres corrigido na ficha
            iso = i["source_country"] if i["country_set"] or t["country"] not in T["countries"] else t["country"]
            code, cname = country(iso)
            if iso == "PT":
                pt_div += gross
            if "manufactured" in t["action"].lower():
                manufactured += gross
            kind = s["etf_income_code"] if i["type"] == "ETF" else "E11"
            detail[(iso, i["ticker"], i["name"], kind)][0] += gross
            detail[(iso, i["ticker"], i["name"], kind)][1] += wht
        else:
            code = broker_country(day, s)
            iso, cname, kind = "", by_code(code), "E21" if t["kind"] == "interest" else s["lending_code"]
        e = inc.setdefault((kind, code, cname, iso), [ZERO, ZERO])
        e[0] += gross
        e[1] += wht
    j8a = []
    for (kind, code, cname, iso), (gross, wht) in sorted(inc.items(), key=lambda x: (x[0][0], -x[1][0])):
        gross, wht = r2(gross), r2(wht)
        cap = treaty(iso) if iso else ZERO
        credit = min(wht, r2(gross * cap), r2(gross * RATE))
        j8a.append(dict(code=kind, country=code, country_name=cname, iso=iso, gross=gross, foreign_tax=wht, treaty=cap,
                        credit=max(credit, ZERO), pt=iso == "PT"))

    cfd, cfd_pending = derivatives(year, docs, s)
    shares = sum((r["taxable"] for r in rows), ZERO)
    balance = shares + (cfd["net"] if cfd else ZERO)     # saldo conjunto: art. 72.º, n.º 1, al. c)
    nominal = sum((r["gain"] for r in rows), ZERO)
    short = sum((r["taxable"] for r in rows if r["short"]), ZERO)
    gross = sum((r["gross"] for r in j8a), ZERO)
    credit = sum((r["credit"] for r in j8a), ZERO)
    tax_g = r2(max(balance, ZERO) * RATE)
    tax_e = r2(gross * RATE) - credit
    est = dict(gain_nominal=nominal, gain_taxable=shares, cfd=cfd["net"] if cfd else ZERO, balance=balance,
               tax_gains=tax_g, income_gross=gross, credit=credit, tax_income=tax_e, total=tax_g + tax_e, short_balance=short)

    glob = None
    if s.get("taxable_income"):
        base = Decimal(s["taxable_income"])
        t0 = progressive(base, year)
        g_add = r2(progressive(base + max(balance, ZERO), year) - t0)
        full_e = progressive(base + gross, year) - t0
        avg = progressive(base + gross, year) / (base + gross) if base + gross else ZERO
        e_add = r2(full_e - min(credit, gross * avg))
        both = r2(progressive(base + gross + max(balance, ZERO), year) - t0 - min(credit, gross * avg))
        top = Decimal(T["brackets"].get(str(year), T["brackets"][max(T["brackets"])])[-2][0])
        glob = dict(gains=g_add, income=e_add, both=both, top=top,
                    mandatory=short > 0 and base + short >= top,
                    source=T["brackets_source"].get(str(year), "Sem tabela deste ano: foi usada a mais recente"))

    alerts = []
    for d in docs:
        if d["type"] == "pdf" and not d["stale"] and d["start"] and d["start"][:4] <= str(year) <= d["end"][:4]:
            bad = [NAMES[c["key"]] for c in d["payload"]["self_check"] if not c["ok"] and c["key"] not in ("moved", "fx_fee")]
            if bad:
                alerts.append(("critical", f"Os totais de {d['filename']} não batem certo com as linhas lidas ({', '.join(bad)}). "
                                           "Não entregues o IRS sem resolver isto."))
    if any(r["missing"] for r in rows):
        alerts.append(("critical", "Há vendas sem a compra correspondente. As linhas a vermelho não podem ser entregues assim: falta-lhes "
                                   "a data e o valor de aquisição."))
    for k, label in (("orders", "compras e vendas"), ("dividends", "dividendos"), ("interest", "juros")):
        if not complete[k]:
            alerts.append(("warning", f"Não consegui confirmar que tens todos os movimentos do ano: {label}. Os valores podem estar incompletos."))
    if approx:
        alerts.append(("info", "Parte dos rendimentos veio do extrato PDF, que só tem totais anuais."))
    if manufactured:
        alerts.append(("info", f"{eur(manufactured)} são «manufactured payments» (ações emprestadas). Estão somados aos dividendos do país "
                               "da empresa; o enquadramento não é pacífico, confirma com um contabilista."))
    if annex_g:
        alerts.append(("info", "Vendas de empresas portuguesas aparecem à parte: as fontes dividem-se entre Anexo G e Anexo J."))
    if pt_div:
        alerts.append(("info", "Tens dividendos de empresas portuguesas, com regra própria (retenção em Portugal, Anexo E opcional). "
                               "Não os copies para o 8A sem confirmar."))
    if cfd:
        alerts.append(("info", "O saldo dos CFD foi somado ao das ações, porque o art. 72.º, n.º 1, alínea c) do CIRS tributa o saldo conjunto. "
                               "É um efeito grande no imposto: confirma-o com um contabilista."))
    if cfd_pending:
        alerts.append(("warning", f"O extrato de atividade mostra resultados com CFD. Importa o extrato anual de {year} para os apurar."))
    if balance < 0:
        alerts.append(("warning", f"Saldo negativo de {eur(-balance)}. Para o deduzires às mais-valias dos 5 anos seguintes "
                                  "tens de optar pelo englobamento no ano da perda."))
    if any(r["country"] == "?" for r in j8a + rows):
        alerts.append(("warning", "Há títulos sem código de país. Define o país da fonte na ficha do título."))
    if any("ADR" in (info[r["isin"]]["name"] or "").upper().split() for r in rows):
        alerts.append(("info", "Um ADR tem ISIN americano mas a empresa é de outro país. Confirma o país da fonte na ficha do título."))
    if year == today.year:
        alerts.append(("info", f"O ano de {year} ainda não fechou. Importa o CSV final em janeiro."))
    return dict(year=year, j8a=j8a, j92=j92, cfd=cfd, annex_g=annex_g, estimate=est, englobamento=glob, alerts=alerts,
                deadline=f"{year + 1}-06-30",
                income_detail=[dict(iso=k[0], ticker=k[1], name=k[2], code=k[3], gross=r2(v[0]), wht=r2(v[1]))
                               for k, v in sorted(detail.items(), key=lambda x: -x[1][0])])


def simulate(book: Book, isin: str, qty: Decimal, price: Decimal, day: date, info: dict, s: dict) -> dict:
    lots = deepcopy(book.lots[isin])
    have = sum((l.qty for l in lots), ZERO)
    if qty <= 0 or qty > have:
        raise ValueError(f"Quantidade inválida: tens {have.normalize():f}.")
    rows = sale_rows(sell(lots, isin, day, qty, qty * price, ZERO), info, s)
    taxable = sum((r["taxable"] for r in rows), ZERO)
    done = sale_rows([d for d in book.disposals if d.sold.year == day.year], info, s)
    ytd = sum((r["taxable"] for r in done), ZERO)
    before, after = max(ytd, ZERO) * RATE, max(ytd + taxable, ZERO) * RATE
    return dict(rows=rows, proceeds=r2(qty * price), gain=sum((r["gain"] for r in rows), ZERO), taxable=r2(taxable),
                ytd=r2(ytd), tax_delta=r2(after - before))
