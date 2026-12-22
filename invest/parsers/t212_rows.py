"""Gramática das linhas dos extratos da Trading 212 (anual e de atividade).

O texto destes PDF sai linha a linha, com um «-» onde não há valor. Ancorar cada linha no ISIN e
na data é mais seguro do que adivinhar colunas: há cabeçalhos repetidos («TAXA FX» é a taxa e a
comissão) e mal traduzidos («VOLTAR» é o resultado, de «return»).

Cada extrato traz totais. `self_check` soma as linhas lidas e compara: se não bater, a leitura falhou.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

from ..util import ZERO, parse_dt, valid_isin

SYM = {"€": "EUR", "$": "USD", "£": "GBP", "p": "GBX", "C$": "CAD"}
NUM = r"[-\u2212]?\d[\d.,]*"
VAL = rf"(?:[-\u2212]?(?:C\$|[€$£p]|[A-Z]{{3}}) ?{NUM}|{NUM}|-)"        # «-€ 0,74», «€-0.74», «p 8.684,6», «-»
CUR = r"[-\u2212]?(?:C\$|[€$£p]|[A-Z]{3}) ?[-\u2212]?\d[\d.,]*"
ISIN = r"([A-Z]{2}[A-Z0-9]{9}\d)"
DMY = r"(\d\d\.\d\d\.\d{4} \d\d:\d\d)"
TS = r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)"
SIDE = r"(Comprar|Vender|Compra|Venda|Buy|Sell|Kaufen|Verkaufen|Kauf|Verkauf)"
TYPE = r"(Ação|Acção|Stock|Equity|Aktie|ETF|ETC|ETN)"
PCT = r"(\d+(?:[.,]\d+)?%|-)"
V = f"({VAL})"

ORDER = re.compile(rf"^{TS} (.+?) {ISIN} (\S+) {SIDE} {V} {V} {V} \D+? {V} {V} {V} {V} {V}$")
CLOSED = re.compile(rf"^{DMY} (.+?) {ISIN} {TYPE} (?:[A-Z]{{3}} )?{V} {V} {V} {V} (?:[A-Z]{{3}} )?{V} {V}$")
POSITION = re.compile(rf"^(.+?) {ISIN} {TYPE} (?:[A-Z]{{3}} )?{V} {V} {V} {V}$")
DIV_ANNUAL = re.compile(rf"^(.+?) {ISIN} (?:([A-Z]{{3}}) )?([A-Z]{{2}}) {V} {DMY} {V} {V} {V} {V} {PCT} {V} {V}$")
DIV_ACTIVITY = re.compile(rf"^(\S+) {ISIN} (\D+?) {V} {DMY} {V} {V} {PCT} {V} {V} {V}$")
OPEN_ACTIVITY = re.compile(rf"^(\S+) {ISIN} {V} {V} {V} {V} {V} {V} {V} {V}$")
COUNTRY = re.compile(rf"^(\D+?) {V} {PCT} {V} {V}$")
CASH = re.compile(rf"^{TS} (.+?) ({CUR})$")
CFD_CLOSED = re.compile(rf"^{DMY} (\S+) {V} {SIDE} {V} {V} {V}$")
PAIR = re.compile(rf"([^\d€$£]+?):? ({CUR})(?= |$)")

BUY = re.compile(r"^(comp|buy|kauf)", re.I)


class Reader:
    def __init__(self, text: str):
        # a vírgula é decimal se os montantes em euros acabarem em «,dd»
        comma = len(re.findall(r"€ ?-?[\d.]*,\d{1,2}(?!\d)", text))
        self.comma = comma > len(re.findall(r"€ ?-?[\d,]*\.\d{1,2}(?!\d)", text))

    def num(self, s: str) -> Decimal:
        s = (s or "").replace("\u2212", "-").strip()
        neg = "-" in s
        d = re.sub(r"[^\d.,]", "", s)
        if not d:
            return ZERO
        d = d.replace(".", "").replace(",", ".") if self.comma else d.replace(",", "")
        try:
            return -Decimal(d) if neg else Decimal(d)
        except InvalidOperation:
            return ZERO

    @staticmethod
    def ccy(s: str) -> str:
        m = re.match(r"[-\u2212]?(C\$|[€$£p]|[A-Z]{3})", s)
        return SYM.get(m.group(1), m.group(1)) if m else ""


def cash_kind(label: str, amount: Decimal) -> str:
    n = label.lower()
    if re.search(r"empr[ée]stimo|lending|leihe", n):
        return "lending"
    if re.search(r"juro|interest|zins", n):
        return "interest"
    if re.search(r"^taxa|\bfee\b|gebühr|comiss", n):
        return "fee"
    if "cashback" in n:
        return "cashback"
    if re.search(r"cart[ãa]o|\bcard\b|karte", n):
        return "card"
    return "deposit" if amount >= 0 or re.search(r"reembolso|refund", n) else "withdrawal"


def read(text: str, norm, country_iso, summary_rx, warnings: list) -> dict | None:
    """Devolve None se o texto não seguir nenhum dos formatos conhecidos."""
    r = Reader(text)
    n = r.num
    out = dict(orders=[], cash=[], dividends=[], positions=[], closed=[], sections=[], cfd=dict(summary={}, closed=[], cash=[]), summary={})
    accounts, account, etf, missed, by_country = [], "invest", False, 0, False
    overview = True
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        low = norm(line)
        if not line:
            continue
        # secções
        if re.match(r"^(conta|account|konto)( de)? cfd\b|^cfd (account|konto)", low):
            account, overview = "cfd", False
        elif re.match(r"^(conta|account|konto) invest\b|^invest(-| )(account|konto)", low):
            account, overview = "invest", False
        if re.search(ISIN, line):
            pass                                             # há títulos com «Dividend» no nome
        elif re.search(r"distribui|distribution", low) and not re.search(r"dinheiro|cash", low):
            etf = True
        elif re.search(r"dividend", low):
            etf = False
        if re.search(r"^(dividendos|distribuicao|dividends|distributions?|dividenden) (por|by|nach) (pais|country|land)", low):
            out["sections"].append(dict(countries={}, rows=[]))
            by_country = True
            continue
        if re.search(r"^(dividendos|distribuicao|dividends|distributions?|dividenden) (por|by|nach) instrument", low):
            by_country = False
            continue
        # visão geral: uma ou duas contas lado a lado
        if overview:
            heads = re.findall(r"trading 212 (invest|cfd)", low)
            if heads and len(low) < 45:
                accounts = heads
                continue
            if accounts and len(line) < 160:
                for k, (label, amount) in enumerate(PAIR.findall(line)[:len(accounts)]):
                    target = out["summary"] if accounts[k] == "invest" else out["cfd"]["summary"]
                    key = next((key for key, rx in summary_rx if re.search(rx, norm(label))), None)
                    if key and key not in target:
                        target[key] = n(amount)
            continue
        if m := ORDER.match(line):
            ts, ticker, isin, oid, side, qty, price, value, fx, fee, gov, result, total = m.groups()
            buy = bool(BUY.match(side))
            fees = abs(n(fee)) + abs(n(gov))
            detail = {k: str(abs(n(v))) for k, v in (("Currency conversion fee", fee), ("Taxas governamentais", gov)) if n(v)}
            out["orders"].append(dict(
                kind="buy" if buy else "sell", action=side, ts=ts, isin=isin, ticker=ticker, name="", qty=n(qty), price=n(price),
                price_ccy=r.ccy(price), total=abs(n(total)), total_ccy=r.ccy(total) or "EUR", result=None if buy else n(result),
                wht=ZERO, fees=fees, fee_detail=detail, notes="", ext_id=oid))
        elif m := CLOSED.match(line):
            when, ticker, isin, typ, qty, _, _, _, proceeds, result = m.groups()
            out["closed"].append(dict(date=parse_dt(when).strftime("%Y-%m-%d %H:%M:%S"), ticker=ticker, isin=isin, type=norm(typ), qty=n(qty),
                                      proceeds=n(proceeds), result=n(result)))
        elif m := DIV_ANNUAL.match(line):
            name, isin, _, iso, qty, when, per, _, fx, gross, rate, wht, _ = m.groups()
            g, w = abs(n(gross)), abs(n(wht))
            half = Decimal("0.0051")                       # o extrato arredonda ao cêntimo: recupera a precisão
            exact = n(per) * n(qty) * n(fx)
            g = exact if abs(exact - g) <= half else g
            exact = g * n(rate.replace("%", "")) / 100
            w = exact if abs(exact - w) <= half else w
            d = dict(isin=isin, name=name, ticker="", qty=n(qty), country=iso, etf=etf, gross=g, wht=w, net=g - w,
                     date=parse_dt(when).strftime("%Y-%m-%d %H:%M:%S"))
            out["dividends"].append(d)
            if out["sections"]:
                out["sections"][-1]["rows"].append(d)
        elif m := DIV_ACTIVITY.match(line):
            ticker, isin, land, qty, when, _, total, _, wht, fx, net = m.groups()
            g, w = abs(n(total) * n(fx)), abs(n(wht) * n(fx))
            out["dividends"].append(dict(isin=isin, name="", ticker=ticker, qty=n(qty), country=country_iso(land), etf=None, gross=g, wht=w,
                                         net=g - w, date=parse_dt(when).strftime("%Y-%m-%d %H:%M:%S")))
        elif m := POSITION.match(line):
            name, isin, typ, qty, avg, price, _ = m.groups()
            out["positions"].append(dict(isin=isin, name=name, ticker="", type=norm(typ), qty=n(qty), price=n(price)))
        elif account == "invest" and (m := OPEN_ACTIVITY.match(line)):
            out["positions"].append(dict(isin=m[2], name="", ticker=m[1], type="", qty=n(m[3]), price=n(m[5])))
        elif by_country and (m := COUNTRY.match(line)) and country_iso(m[1]):
            out["sections"][-1]["countries"][country_iso(m[1])] = (abs(n(m[2])), abs(n(m[4])))
        elif m := CFD_CLOSED.match(line):
            out["cfd"]["closed"].append(dict(date=parse_dt(m[1]).strftime("%Y-%m-%d"), ticker=m[2], result=n(m[7])))
        elif m := CASH.match(line):
            ts, label, amount = m.groups()
            a = n(amount)
            row = dict(kind=cash_kind(label, a), action=label, ts=ts, isin="", ticker="", name="", qty=ZERO, price=ZERO, price_ccy="", total=a,
                       total_ccy=r.ccy(amount) or "EUR", result=None, wht=ZERO, fees=ZERO, fee_detail={}, notes="", ext_id="")
            if account == "invest":
                out["cash"].append(row)
            elif row["kind"] in ("interest", "lending"):      # dos CFD só os juros sobre o saldo são rendimento à parte
                row["notes"] = "Conta CFD"
                out["cfd"]["cash"].append(row)
        elif any(valid_isin(t) for t in re.findall(ISIN, line)) and re.search(r"\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4}", line):
            missed += 1
    if not (out["orders"] or out["dividends"] or out["closed"]):
        return None
    if missed:
        warnings.append(f"{missed} linha(s) com título e data não foram entendidas.")
    # «Resultado aberto» também existe na conta CFD, mas os dois resumos já vêm separados
    out["kind"] = "activity" if out["orders"] or re.search(r"extrato de atividade|activity statement|aktivit", norm(text[:3000])) else "annual"
    seen: Counter = Counter()
    for t in out["orders"] + out["cash"] + out["cfd"]["cash"]:
        key = "|".join([t["kind"], t["ts"], t["isin"], t["action"], str(t["qty"]), str(t["total"]), t["ext_id"], t["notes"]])
        seen[key] += 1
        t["uid"] = hashlib.sha256(f"pdf3|{key}|{seen[key]}".encode()).hexdigest()[:32]
    out["self_check"] = self_check(out)
    bad = [c["key"] for c in out["self_check"] if not c["ok"]]
    if bad:
        warnings.append("As linhas lidas não somam o total que o próprio extrato indica: " + ", ".join(bad) + ".")
    return out


def self_check(o: dict) -> list[dict]:
    s, total = o["summary"], lambda rows, k: sum((x[k] or ZERO for x in rows), ZERO)
    of = lambda *kinds: [t for t in o["cash"] if t["kind"] in kinds]
    calc = {}
    if o["orders"]:
        calc |= dict(result=total([t for t in o["orders"] if t["kind"] == "sell"], "result"), fx_fee=total(o["orders"], "fees"))
    elif o["closed"]:
        calc["result"] = total(o["closed"], "result")
    if o["dividends"]:
        calc |= dict(dividends_net=total(o["dividends"], "net"), dividends_gross=total(o["dividends"], "gross"), wht=total(o["dividends"], "wht"))
    if o["cash"]:
        calc |= dict(interest=total(of("interest"), "total"), lending=total(of("lending"), "total"))
        moved = total(of("deposit", "withdrawal"), "total")
        if "deposits" in s and "withdrawals" in s:
            calc["moved"] = moved
            s = s | dict(moved=s["deposits"] + s["withdrawals"])
    if o["cfd"]["closed"] and "result" in o["cfd"]["summary"]:
        calc["cfd_result"] = total(o["cfd"]["closed"], "result")
        s = s | dict(cfd_result=o["cfd"]["summary"]["result"])
    # cada linha está arredondada ao cêntimo, por isso a tolerância cresce com o número de linhas
    slack = {"dividends_gross": len(o["dividends"]), "wht": len(o["dividends"]), "dividends_net": len(o["dividends"]), "result": len(o["closed"])}
    return [dict(key=k, pdf=s[k], calc=v, ok=abs(abs(s[k]) - abs(v)) <= Decimal("0.05") + Decimal("0.001") * slack.get(k, 0))
            for k, v in calc.items() if k in s]
