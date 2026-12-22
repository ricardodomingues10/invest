"""CSV do histórico Trading 212 (Menu > Histórico > Exportar).

As colunas variam de exportação para exportação: a Trading 212 só inclui as que têm
valores no período. Por isso tudo é lido pelo nome, nunca pela posição, e uma ação
desconhecida é guardada e assinalada em vez de ignorada.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import Counter
from decimal import Decimal

from ..util import ZERO, dec, parse_dt

NAME_RANGE = re.compile(r"from_(\d{4}-\d{2}-\d{2})_to_(\d{4}-\d{2}-\d{2})")
FEE_COLS = ("Currency conversion fee", "Stamp duty reserve tax", "Stamp duty", "French transaction tax",
            "Transaction fee", "Finra fee", "PTM levy", "Italian transaction tax")


class ParseError(ValueError):
    pass


def classify(action: str) -> str:
    a = action.lower()
    if "split open" in a:
        return "split_open"
    if "split close" in a:
        return "split_close"
    if a.startswith("dividend"):
        return "dividend"
    if "lending" in a:
        return "lending"
    if "interest" in a:
        return "interest"
    if re.search(r"\bbuy\b", a):
        return "buy"
    if re.search(r"\bsell\b", a):
        return "sell"
    if "deposit" in a:
        return "deposit"
    if "withdraw" in a:
        return "withdrawal"
    if "cashback" in a:
        return "cashback"
    if "card" in a:
        return "card"
    if "currency conversion" in a:
        return "fx"
    if "result adjustment" in a:
        return "adjust"
    if re.search(r"spin.?off|distribution|bonus share|free share|stock award", a):
        return "grant"
    if "fee" in a:
        return "fee"
    return "other"


def _money(row: dict, name: str) -> tuple[Decimal | None, str]:
    """Suporta 'Total' + 'Currency (Total)' (atual) e 'Total (EUR)' (antigo)."""
    if name in row:
        return dec(row[name], None), (row.get(f"Currency ({name})") or "").strip()
    for k, v in row.items():
        m = re.fullmatch(re.escape(name) + r" \(([A-Z]{3})\)", k or "")
        if m:
            return dec(v, None), m.group(1)
    return None, ""


def _to_account(amount: Decimal, amount_ccy: str, price_ccy: str, fx: Decimal | None, qty: Decimal,
                price: Decimal, total: Decimal, account_ccy: str) -> Decimal | None:
    """Converte um valor (p. ex. retenção) para a moeda da conta com o câmbio da própria linha.

    O sentido do câmbio não está documentado e já mudou entre exportações, por isso é
    deduzido: vê-se qual das leituras reproduz o Total a partir de quantidade x preço.
    """
    if not amount:
        return ZERO
    ccy = amount_ccy or price_ccy
    if ccy == account_ccy:
        return amount
    base = qty * price
    if base and total:
        rate = abs(total) / base              # câmbio efetivo da linha
        if fx:
            options = [fx, 1 / fx]
            best = min(options, key=lambda r: abs(r - rate))
            # tolerância larga: no dividendo o preço pode vir bruto e o Total líquido
            if abs(best - rate) / rate < Decimal("0.4"):
                rate = best
    elif fx:
        rate = 1 / fx if fx > 1 else fx
    else:
        return None
    if price_ccy in ("GBX", "GBp") and ccy == "GBP":
        rate *= 100
    elif ccy in ("GBX", "GBp") and price_ccy == "GBP":
        rate /= 100
    elif ccy != price_ccy:
        return None
    return amount * rate


def parse(data: bytes, filename: str = "") -> dict:
    text = data.decode("utf-8-sig", errors="replace")
    head = text[:4000].splitlines()[0] if text.strip() else ""
    delim = ";" if head.count(";") > head.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    cols = [c.strip() for c in (reader.fieldnames or [])]
    reader.fieldnames = cols
    if "Action" not in cols or not any(c.startswith("Time") for c in cols):
        raise ParseError("Este CSV não parece ser o histórico da Trading 212: faltam as colunas «Action» e «Time».")
    time_col = next(c for c in cols if c.startswith("Time"))
    known = {"Action", time_col, "ISIN", "Ticker", "Name", "No. of shares", "Notes", "ID", "Exchange rate"}

    txns, warnings, seen = [], [], Counter()
    for n, row in enumerate(reader, start=2):
        action = (row.get("Action") or "").strip()
        ts = parse_dt(row.get(time_col))
        if not action and not ts:
            continue
        if not ts:
            warnings.append(f"Linha {n}: data ilegível, linha ignorada ({action}).")
            continue
        kind = classify(action)
        qty = dec(row.get("No. of shares"))
        price, price_ccy = _money(row, "Price / share")
        price = price or ZERO
        total, total_ccy = _money(row, "Total")
        result, _ = _money(row, "Result")
        wht, wht_ccy = _money(row, "Withholding tax")
        fx = dec(row.get("Exchange rate"), None)
        total = total if total is not None else ZERO
        total_ccy = total_ccy or "EUR"

        fees, fee_detail = ZERO, {}
        if kind in ("buy", "sell"):
            for c in FEE_COLS:
                v, vccy = _money(row, c)
                if not v:
                    continue
                conv = _to_account(abs(v), vccy or total_ccy, price_ccy, fx, qty, price, total, total_ccy)
                if conv is None:
                    warnings.append(f"Linha {n}: «{c}» em {vccy} não foi convertida para {total_ccy}.")
                    continue
                fees += conv
                fee_detail[c] = str(conv)

        wht_acc = ZERO
        if kind == "dividend" and wht:
            conv = _to_account(wht, wht_ccy, price_ccy, fx, qty, price, total, total_ccy)
            if conv is None:
                warnings.append(f"Linha {n}: retenção em {wht_ccy} sem câmbio utilizável ({row.get('Ticker')}).")
            else:
                wht_acc = conv
        if kind == "other" and not (row.get("ISIN") or "").strip() and not qty:
            kind = "deposit" if total >= 0 else "withdrawal"      # movimento de dinheiro com nome novo
        if kind == "grant":
            kind = "buy" if qty > 0 else "other"
            if kind == "buy":
                warnings.append(f"Linha {n}: «{action}» de {row.get('Ticker')} tratada como aquisição por {abs(total)} {total_ccy}. "
                                "Confirma o custo fiscal.")
        if kind == "dividend" and fx and price and qty:
            exact = min((price * qty * fx, price * qty / fx), key=lambda v: abs(v - total))
            if abs(exact - total) <= Decimal("0.0051"):            # recupera a precisão dos dividendos de cêntimos
                total = exact
        if kind == "other":
            warnings.append(f"Linha {n}: ação «{action}» não reconhecida ({row.get('Ticker') or 'sem ticker'}). "
                            "Confirma se altera a quantidade de ações.")
        if kind == "withdrawal":
            total = -abs(total)

        ext = (row.get("ID") or "").strip()
        key = "|".join([action, ts.strftime("%Y-%m-%d %H:%M:%S"), row.get("ISIN") or "", str(qty.normalize()),
                        str(price.normalize()), str(total.normalize()), ext])
        seen[key] += 1                        # linhas idênticas legítimas no mesmo ficheiro
        uid = hashlib.sha256(f"{key}|{seen[key]}".encode()).hexdigest()[:32]
        txns.append(dict(
            uid=uid, kind=kind, action=action, ts=ts.strftime("%Y-%m-%d %H:%M:%S"),
            isin=(row.get("ISIN") or "").strip(), ticker=(row.get("Ticker") or "").strip(),
            name=(row.get("Name") or "").strip(), qty=qty, price=price, price_ccy=price_ccy,
            total=total, total_ccy=total_ccy, result=result, wht=wht_acc, fees=fees,
            fee_detail=fee_detail, notes=(row.get("Notes") or "").strip(), ext_id=ext))
    if not txns:
        raise ParseError("O CSV não tem movimentos.")

    money = re.compile(r"(Currency \()?(Price / share|Total|Result|Withholding tax|Charge amount|Deposit fee|"
                       + "|".join(map(re.escape, FEE_COLS)) + r")\)?( \([A-Z]{3}\))?|Merchant.*")
    extra = [c for c in cols if c and c not in known and not money.fullmatch(c)]
    if extra:
        warnings.append("Colunas não usadas: " + ", ".join(extra))
    m = NAME_RANGE.search(filename)
    days = sorted(t["ts"][:10] for t in txns)
    start, end = (m.group(1), m.group(2)) if m else (days[0], days[-1])
    return dict(txns=txns, warnings=warnings, start=min(start, days[0]), end=max(end, days[-1]),
                exact_range=bool(m), kinds=sorted({t["kind"] for t in txns}))
