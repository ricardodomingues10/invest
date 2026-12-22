"""Extratos PDF da Trading 212 (anual, mensal, diário).

O extrato anual é um resumo: serve para conferir totais e, quando não há CSV para o
período, como fonte de dividendos e juros. A Trading 212 muda o desenho destes PDF, por
isso as tabelas são reconhecidas pelos cabeçalhos (PT/EN/DE) e não por posições fixas.
`redacted_layout` devolve a estrutura do documento sem valores nem nomes, para se poder
afinar o parser sem expor dados pessoais.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import unicodedata
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import logging

import pdfplumber

from . import t212_rows
from ..util import ISIN_RE, ZERO, dec, parse_dt, valid_isin

logging.getLogger("pdfminer").setLevel(logging.ERROR)      # avisos inofensivos sobre fontes

VERSION = 4          # sobe quando a leitura muda: os PDF lidos por versões antigas deixam de contar

def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


# ordem = prioridade; o primeiro que encaixar ganha
HEADERS: list[tuple[str, str]] = [
    ("isin", r"\bisin\b"),
    ("order_id", r"order id|auftrags-?id|id da ordem|execution (number|id)"),
    ("rate", r"(wht|tax|withholding).*(rate|%)|qst-?tarife|taxa (de )?(retencao|imposto|wht)|steuersatz"),
    ("wht", r"\bwht\b|withh|quellensteuer|\bqst\b|retenc|retid|tax amount|steuerbetrag|^tax(es)?\b|^imposto"),
    ("fee", r"\bfee|gebuhr|comiss|taxa de cambio cobrada"),
    ("fx", r"fx rate|exchange rate|devisenkurs|wechselkurs|cambio|taxa fx"),
    ("per_share", r"per share|pro aktie|por acao"),
    ("gross_eur", r"(gross|brutto|\bbruto|bruttobetrag).*\(eur\)"),
    ("net", r"\bnet\b|netto|liquid"),
    ("gross", r"gross|brutto|\bbruto|gesamtbetrag|total amount|total dividend"),
    ("unreal", r"nao realizad|unreali[sz]ed|nicht realisiert|offene[rs]? (ergebnis|rendite)"),
    ("result", r"result|p/?l\b|profit|\breturn|ergebnis|rendite|ganho|lucro"),
    ("country", r"country|ausgabeland|\bland\b|pais"),
    ("ccy", r"currency|wahrung|moeda|divisa"),
    ("date", r"date|\btime\b|datum|zeit|\bdata\b|\bhora"),
    ("side", r"instruction|direction|\bside\b|anweisung|richtung|sentido|operacao"),
    ("qty", r"quantity|shares|holdings|ativos eleg|eligible|bestande|menge|anzahl|quantidade|\bacoes\b|\bqtd"),
    ("price", r"price|preis|\bkurs\b|preco"),
    ("ticker", r"ticker|symbol"),
    ("type", r"^(instrument )?type\b|\btyp\b|instrumententyp|\btipo\b"),
    ("name", r"security|instrument|\bname\b|wertpapier|ativo|titulo|\bnome\b|company|empresa"),
    ("value", r"\bvalue\b|\bwert\b|\bvalor\b|amount|betrag|montante|total"),
]
SUMMARY: list[tuple[str, str]] = [
    ("dividends_net", r"(dividendos e distribuicoes|dividends and distributions|net dividend|dividends? \(?net|netto-?dividend|dividendos liquid)"),
    ("dividends_gross", r"(gross dividend|dividends? \(?gross|brutto-?dividend|dividendos brut)"),
    ("dividends", r"^(total )?(dividends?|dividenden|dividendos)\b"),
    ("wht", r"(withholding tax|\bwht\b|quellensteuer|retencao (na fonte|de imposto)|imposto retido)"),
    ("lending", r"(share lending|lending interest|emprestimo de acoes|aktienleihe)"),
    ("overnight", r"(juros a um dia|juros noturnos|overnight)"),
    ("interest", r"(interest on cash|^(total )?interest\b|zinsen|^juros (sobre|de) capital|^juros\b)"),
    ("unrealised", r"(unreali[sz]ed|open result|offene.*(ergebnis|rendite)|nao realizad|^(resultado|rendimento) aberto|^open (result|return))"),
    ("result", r"(p/l.*realizad|resultado fechado|retorno realizado|reali[sz]ed (profit|result|p/?l|return|gain)|closed result|realisiert|resultado realizado|mais-valias realizadas)"),
    ("deposits", r"^(total )?(deposits?|einzahlung|depositos)\b"),
    ("withdrawals", r"^(total )?(withdrawals?|auszahlung|levantamentos)\b"),
    ("fx_fee", r"(fx fee|currency conversion fee|devisengebuhr|fx gebuhr|taxa de conversao|^taxa fx)"),
    ("other", r"^(outros|others?|sonstige[s]?)$"),
    ("account_value", r"(account value|kontowert|valor da conta|total value|portfolio value)"),
]
# o rodapé enumera todas as empresas do grupo; o que decide é a entidade que diz ser supervisionada
ENTITIES = [
    ("196", "Chipre", r"Cyprus Securities and Exchange"),
    ("276", "Alemanha", r"BaFin|Bundesanstalt|FXFlat|Trading ?212 EU GmbH"),
    ("196", "Chipre", r"Trading ?212 Markets Ltd|CySEC|Cyprus"),
    ("826", "Reino Unido", r"Trading ?212 UK (Ltd|Limited)"),
    ("100", "Bulgária", r"Trading ?212 (Ltd|EOOD)|Bulgaria"),
]
# ordem de grandeza de 1 unidade em EUR: só para decidir o SENTIDO do câmbio, nunca para converter
COUNTRY = {norm(n): iso for iso, (_, n) in json.loads((Path(__file__).parent.parent / "tax_tables.json").read_text(encoding="utf-8"))
           ["countries"].items()} | {
    "estados unidos da america": "US", "taiwan": "TW", "republica checa": "CZ", "holanda": "NL", "united states": "US", "united kingdom": "GB", "ireland": "IE", "canada": "CA",
    "germany": "DE", "france": "FR", "netherlands": "NL", "spain": "ES", "italy": "IT", "switzerland": "CH", "belgium": "BE",
    "luxembourg": "LU", "sweden": "SE", "denmark": "DK", "norway": "NO", "finland": "FI", "japan": "JP", "israel": "IL"}
HALF_CENT = Decimal("0.0051")
MAGNITUDE = dict(USD=.9, GBP=1.17, GBX=.0117, CHF=1.05, CAD=.65, SEK=.088, DKK=.134, NOK=.086, PLN=.235,
                 JPY=.006, HKD=.115, AUD=.58, CZK=.04, SGD=.67)


def map_header(cells) -> dict[int, str]:
    out, used = {}, set()
    for i, c in enumerate(cells):
        t = norm(c)
        if not t or len(t) > 48 or ISIN_RE.search(str(c or "")):
            continue
        for field, rx in HEADERS:
            if field not in used and re.search(rx, t):
                out[i] = field
                used.add(field)
                break
    return out


def _is_header(cells) -> bool:
    m = map_header(cells)
    digits = sum(bool(re.search(r"\d{2,}", str(c or ""))) for c in cells)
    return len(m) >= 3 and digits <= 1


def _phrases(words):
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) < 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    out = []
    for ln in lines:
        ln.sort(key=lambda w: w["x0"])
        cells = []
        for w in ln:
            size = w["bottom"] - w["top"]
            if cells and w["x0"] - cells[-1]["x1"] < max(2.5, .62 * size):
                cells[-1]["text"] += " " + w["text"]
                cells[-1]["x1"] = w["x1"]
            else:
                cells.append(dict(text=w["text"], x0=w["x0"], x1=w["x1"], top=w["top"], size=size))
        out.append(cells)
    return out


def _header_cells(lines, i) -> list[dict]:
    """Junta à linha `i` as linhas imediatamente acima que são parte do mesmo cabeçalho."""
    cells = [dict(c) for c in lines[i]]
    top = min(c["top"] for c in cells)
    for prev in reversed(lines[max(0, i - 3):i]):
        size = max(c["size"] for c in prev)
        if top - max(c["top"] for c in prev) > 2 * size or size > 1.35 * max(c["size"] for c in cells):
            break
        hits = [[c for c in cells if c["x0"] < p["x1"] and p["x0"] < c["x1"]] for p in prev]
        if not all(hits):
            break
        for p, h in zip(prev, hits):
            mid = (p["x0"] + p["x1"]) / 2
            c = min(h, key=lambda c: abs((c["x0"] + c["x1"]) / 2 - mid))
            c.update(text=p["text"] + " " + c["text"], x0=min(c["x0"], p["x0"]), x1=max(c["x1"], p["x1"]))
        top = min(p["top"] for p in prev)
    return cells


def _text_tables(page, carry=None) -> tuple[list[list[list[str]]], list[dict] | None]:
    """Tabelas sem linhas desenhadas: colunas deduzidas da posição dos cabeçalhos.

    Devolve também o último cabeçalho, para as tabelas que continuam noutra página sem o repetir.
    """
    tables, cur, edges, started = [], None, [], False
    lines = _phrases(page.extract_words())
    for i, cells in enumerate(lines):
        texts = [c["text"] for c in cells]
        merged = _header_cells(lines, i)
        if _is_header([c["text"] for c in merged]) and not ISIN_RE.search(" ".join(texts)):
            if cur is not None and len(cur) == 1:
                tables.remove(cur)               # era só a primeira linha deste mesmo cabeçalho
            cur, edges, started = [[c["text"] for c in merged]], merged, True
            tables.append(cur)
            continue
        if cur is None and not started and carry and ISIN_RE.search(" ".join(texts)):
            cur, edges, started = [[c["text"] for c in carry]], carry, True
            tables.append(cur)
        if cur is not None:
            row = [""] * len(edges)
            for c in cells:
                mid = (c["x0"] + c["x1"]) / 2
                k = min(range(len(edges)), key=lambda k: min(abs(edges[k]["x0"] - c["x0"]),
                        abs(edges[k]["x1"] - c["x1"]), abs((edges[k]["x0"] + edges[k]["x1"]) / 2 - mid)))
                row[k] = (row[k] + " " + c["text"]).strip()
            if sum(bool(x) for x in row) >= 2:
                cur.append(row)
            else:
                cur = None
    return tables, (edges or carry)


def _score(tables) -> int:
    """Qualidade de uma leitura: linhas de dados x colunas reconhecidas."""
    total = 0
    for t in tables:
        for i, row in enumerate(t[:3]):
            if _is_header(row):
                total += len(map_header(row)) * (1 + sum(bool(ISIN_RE.search(" ".join(str(c or "") for c in r))) for r in t[i + 1:]))
                break
    return total


def country_iso(name) -> str:
    n = norm(name)
    if re.fullmatch(r"[a-z]{2}", n):
        return n.upper()
    return COUNTRY.get(n, "")


def _kind(fields: set[str], title: str) -> str | None:
    if "isin" not in fields and "name" not in fields:
        if "country" in fields and "gross" in fields:
            return "countries"
        return "cash" if {"date", "type"} <= fields else None
    if fields & {"wht", "rate", "gross", "per_share"} and "side" not in fields:
        return "dividends"
    if "side" in fields and "qty" in fields:
        return "orders"
    if "unreal" in fields:
        return "positions"
    if "isin" in fields and "result" in fields:
        return "closed"
    if re.search(r"dividend", title):
        return "dividends"
    if "qty" in fields and fields & {"price", "value"}:
        return "positions"
    return None


def _to_eur(amount: Decimal, ccy: str, fx: Decimal | None) -> Decimal | None:
    if not amount or ccy in ("", "EUR"):
        return amount
    if not fx or fx <= 0 or ccy not in MAGNITUDE:
        return None
    target = math.log(MAGNITUDE[ccy])
    f = float(fx)
    return amount * fx if abs(math.log(f) - target) <= abs(-math.log(f) - target) else amount / fx


def _dividend(r: dict, warnings: list) -> dict | None:
    isin = r["isin"]
    dt = parse_dt(r.get("date"))
    base = dict(isin=isin, name=re.sub(r"\s+", " ", r.get("name") or ""), ticker=r.get("ticker") or "", qty=dec(r.get("qty")),
                date=dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None, country=(r.get("country") or "").strip().upper()[:2])
    if r.get("gross_eur"):                       # o extrato já traz tudo em EUR, arredondado ao cêntimo
        gross, wht = dec(r["gross_eur"]), abs(dec(r.get("wht")))
        exact = dec(r.get("per_share")) * base["qty"] * dec(r.get("fx"))
        if abs(exact - gross) <= HALF_CENT:      # recupera a precisão perdida em dividendos de cêntimos
            gross = exact
        exact = gross * dec((r.get("rate") or "").replace("%", "")) / 100
        if abs(exact - wht) <= HALF_CENT:
            wht = exact
        return base | dict(gross=gross, wht=wht, net=gross - wht)
    gross, wht, net = dec(r.get("gross"), None), dec(r.get("wht"), None), dec(r.get("net"), None)
    if gross is None:
        gross = dec(r.get("value"), None)
    ccy = "EUR"
    m = re.search(r"\b(EUR|USD|GBP|GBX|CHF|CAD|SEK|DKK|NOK|PLN|JPY|HKD|AUD|CZK|SGD)\b", (r.get("ccy") or "").upper())
    if m:
        ccy = m.group(1)
    if any("€" in str(r.get(k) or "") for k in ("gross", "value", "wht")):
        ccy = "EUR"
    wht = abs(wht or ZERO)
    if gross is None and net is None:
        return None
    if gross is None:
        gross = net + wht
    if net is None:
        net = gross - wht
    if ccy != "EUR":
        fx = dec(r.get("fx"), None)
        after = gross - wht
        if abs(net - after) <= max(Decimal("0.02"), abs(after) * Decimal("0.005")):   # tudo na moeda do título
            g, w = _to_eur(gross, ccy, fx), _to_eur(wht, ccy, fx)
            if g is None or w is None:
                warnings.append(f"Dividendo de {isin} em {ccy} sem câmbio: não importado.")
                return None
            gross, wht, net = g, w, g - w
        elif after:                                                                  # líquido já em EUR
            k = net / after
            gross, wht = gross * k, wht * k
    return base | dict(gross=gross, wht=wht, net=net)


def _match_country_totals(section: dict, warnings: list) -> None:
    """Acerta as linhas pelo total oficial do país, que é o valor a declarar no quadro 8A.

    Só reparte diferenças de arredondamento; se a diferença for maior, avisa e não mexe.
    """
    for iso, (gross, wht) in section["countries"].items():
        rows = [d for d in section["rows"] if d["country"] == iso]
        for key, official in (("gross", gross), ("wht", wht)):
            total = sum((d[key] for d in rows), ZERO)
            if abs(total - official) > max(Decimal("0.05"), HALF_CENT * len(rows), official * Decimal("0.01")):
                warnings.append(f"Dividendos de {iso}: as linhas somam {total:.2f} € e o extrato indica {official:.2f} € "
                                f"({'bruto' if key == 'gross' else 'imposto'}).")
            elif total:
                for d in rows:
                    d[key] = d[key] * official / total
        for d in rows:
            d["net"] = d["gross"] - d["wht"]


def _order(r: dict, warnings: list) -> dict | None:
    dt = parse_dt(r.get("date"))
    side = norm(r.get("side"))
    kind = "buy" if re.search(r"buy|kauf(?<!verkauf)|compra", side) else "sell" if re.search(r"sell|verkauf|venda", side) else None
    total = dec(r.get("gross"), None) if r.get("gross") else dec(r.get("value"), None)
    if not dt or not kind or total is None:
        return None
    ccy = (r.get("ccy") or "EUR").upper()[:3]
    eur = _to_eur(abs(total), "EUR" if "€" in str(r.get("gross") or r.get("value")) else ccy, dec(r.get("fx"), None))
    if eur is None:
        warnings.append(f"Ordem de {r['isin']} em {ccy} sem câmbio: não importada.")
        return None
    fee = abs(dec(r.get("fee")))
    return dict(kind=kind, action=f"PDF {kind}", ts=dt.strftime("%Y-%m-%d %H:%M:%S"), isin=r["isin"],
                ticker=r.get("ticker") or "", name=re.sub(r"\s+", " ", r.get("name") or ""), qty=abs(dec(r.get("qty"))),
                price=dec(r.get("price")), price_ccy=ccy, total=eur + fee if kind == "buy" else eur - fee, total_ccy="EUR",
                result=dec(r.get("result"), None), wht=ZERO, fees=fee, fee_detail={}, notes="",
                ext_id=(r.get("order_id") or "").strip())


def _period(text: str, filename: str) -> tuple[str | None, str | None, int | None]:
    m = re.search(r"(?:Extrato Anual|Annual Statement|Jahres\w+)\W{1,5}(20\d\d)", text[:1500], re.I)
    if m:
        return f"{m[1]}-01-01", f"{m[1]}-12-31", int(m[1])
    m = re.search(r"(\d\d)\.(\d\d)\.(20\d\d) (\d\d):\d\d \(UTC\) \w+ (\d\d)\.(\d\d)\.(20\d\d)", text[:3000])
    if m:                                        # o dia começa à meia-noite local, 21:00 ou 22:00 UTC da véspera
        a = date(int(m[3]), int(m[2]), int(m[1])) + timedelta(days=int(m[4]) >= 20)
        b = date(int(m[7]), int(m[6]), int(m[5]))
        return a.isoformat(), b.isoformat(), a.year if a.year == b.year else None
    months = dict(jan=1, feb=2, fev=2, mar=3, mrz=3, apr=4, abr=4, may=5, mai=5, jun=6, jul=7, aug=8, ago=8, sep=9, set=9,
                  oct=10, okt=10, out=10, nov=11, dec=12, dez=12)
    found = []
    head = text[:3000]
    for m in re.finditer(r"\b(20\d\d)-(\d\d)-(\d\d)\b|\b(\d\d)[./](\d\d)[./](20\d\d)\b|"
                         r"\b(\d{1,2})\.? (?:de )?([A-Za-zçä]{3,9})\.? (?:de )?(20\d\d)\b", head):
        g = m.groups()
        try:
            if g[0]:
                found.append(f"{g[0]}-{g[1]}-{g[2]}")
            elif g[3]:
                found.append(f"{g[5]}-{g[4]}-{g[3]}")
            else:
                mm = months.get(norm(g[7])[:3])
                if mm:
                    found.append(f"{g[8]}-{mm:02d}-{int(g[6]):02d}")
        except (TypeError, ValueError):
            continue
    for a, b in zip(found, found[1:]):
        if a < b and a[:4] == b[:4]:
            return a, b, int(a[:4])
    for src in (filename, head):
        m = re.search(r"(?<!\d)(20[12]\d)(?!\d)", src)
        if m:
            y = int(m.group(1))
            return f"{y}-01-01", f"{y}-12-31", y
    return None, None, None


def parse(data: bytes, filename: str = "") -> dict:
    warnings: list[str] = []
    dividends, orders, positions, closed, unknown = [], [], [], [], []
    sections = [dict(countries={}, rows=[])]
    summary: dict[str, Decimal] = {}
    texts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        whole = "\n".join(page.extract_text() or "" for page in pdf.pages)
        known = t212_rows.read(whole, norm, country_iso, SUMMARY, warnings)
        if known:
            for sec in known.pop("sections"):
                _match_country_totals(sec, warnings)
            start, end, year = _period(whole, filename)
            if not start:
                warnings.append("Não consegui determinar o período do extrato.")
            land = next(((c, n) for c, n, rx in ENTITIES if re.search(rx, whole, re.I)), (None, None))
            return known | dict(start=start, end=end, year=year, broker_country=land[0], broker_country_name=land[1], unknown_headers=[], warnings=warnings)
        carry: tuple[int, dict[int, str], str] | None = None
        edges = None
        for page in pdf.pages:
            text = page.extract_text() or ""
            texts.append(text)
            tables = [t for t in page.extract_tables() if t and len(t[0]) >= 3]
            by_text, edges = _text_tables(page, edges)
            if _score(by_text) > _score(tables) or not tables:
                tables = by_text
            title = norm(text)
            for table in tables:
                mapping, start = None, 0
                for i, row in enumerate(table[:3]):
                    if _is_header(row):
                        mapping, start = map_header(row), i + 1
                        break
                if mapping is None and carry and carry[0] == len(table[0]):
                    mapping, kind = carry[1], carry[2]             # continuação da página anterior
                elif mapping is None:
                    continue
                else:
                    kind = _kind(set(mapping.values()), title)
                    if kind is None:
                        unknown.append([re.sub(r"\s+", " ", str(c or "")) for c in table[start - 1]])
                        carry = None
                        continue
                carry = (len(table[0]), mapping, kind)
                if kind == "countries":
                    sections.append(dict(countries={}, rows=[]))
                etf = kind == "dividends" and "distribui" in title and "dividendos por" not in title
                for row in table[start:]:
                    r = {f: str(row[i] or "").strip() for i, f in mapping.items() if i < len(row)}
                    if kind == "countries":
                        iso = country_iso(r.get("country"))
                        if iso:
                            sections[-1]["countries"][iso] = (dec(r.get("gross_eur") or r.get("gross")), abs(dec(r.get("wht"))))
                        continue
                    m = ISIN_RE.search(" ".join(str(c or "") for c in row).replace("\n", ""))
                    if not m or not valid_isin(m.group(0)):
                        continue                                    # totais, separadores
                    r["isin"] = m.group(0)
                    if kind == "dividends" and (d := _dividend(r, warnings)):
                        d["etf"] = etf
                        dividends.append(d)
                        sections[-1]["rows"].append(d)
                    elif kind == "orders" and (o := _order(r, warnings)):
                        orders.append(o)
                    elif kind == "closed":
                        closed.append(dict(isin=r["isin"], name=re.sub(r"\s+", " ", r.get("name") or ""), result=dec(r.get("result"))))
                    elif kind == "positions":
                        positions.append(dict(isin=r["isin"], type=norm(r.get("type")), name=re.sub(r"\s+", " ", r.get("name") or ""),
                                              qty=dec(r.get("qty")), price=dec(r.get("price")), value=dec(r.get("value"))))
    for sec in sections:
        _match_country_totals(sec, warnings)
    text = "\n".join(texts)
    if len(re.sub(r"\s", "", text)) < 40:
        raise ValueError("O PDF não tem texto (parece ser uma imagem). Descarrega-o de novo da Trading 212.")
    for line in text.splitlines():
        n = norm(line)
        if len(n) > 110 or ISIN_RE.search(line):
            continue
        nums = re.findall(r"[(\-\u2212]?\s?[€$£]?\s?-?\d[\d.,]*\d|\d", re.sub(r"\b\d+([.,]\d+)?\s?%", "", line))
        if not nums:
            continue
        for key, rx in SUMMARY:
            if re.search(rx, n):
                v = dec(nums[-1], None)
                if v is not None and key not in summary:
                    summary[key] = v
                break
    start, end, year = _period(text, filename)
    country = next(((c, n) for c, n, rx in ENTITIES if re.search(rx, text, re.I)), (None, None))
    seen: Counter = Counter()
    for o in orders:
        key = "|".join([o["kind"], o["ts"], o["isin"], str(o["qty"].normalize()), str(o["total"].normalize()), o["ext_id"]])
        seen[key] += 1
        o["uid"] = hashlib.sha256(f"pdf|{key}|{seen[key]}".encode()).hexdigest()[:32]
    if unknown:
        for h in sorted({" | ".join(h) for h in unknown}):
            warnings.append(f"Tabela não reconhecida, com as colunas: {h}")
    if not (dividends or orders or positions or summary):
        warnings.append("Nada foi reconhecido neste PDF. Gera o diagnóstico anonimizado para afinar o parser.")
    if not year:
        warnings.append("Não consegui determinar o ano do extrato.")
    return dict(kind="annual", cash=[], cfd=dict(summary={}, closed=[], cash=[]), self_check=[], dividends=dividends, orders=orders, positions=positions, closed=closed, summary=summary, start=start, end=end, year=year,
                broker_country=country[0], broker_country_name=country[1], unknown_headers=unknown, warnings=warnings)


SAFE_WORDS = set("""trading account statement annual monthly daily summary overview invest cfd isa cash total period from to
executed orders open positions transactions dividends dividend interest fee fees tax taxes and of the on at in for by per
extrato conta anual resumo ordens executadas posicoes abertas transacoes dividendos juros imposto taxa total periodo
kontoauszug zusammenfassung ubersicht eur usd gbp gbx chf cad buy sell market limit stop utc page pagina seite de do da
stock etf equity ireland united states germany kingdom deposit deposits withdrawal withdrawals lending share shares""".split())


def redacted_layout(data: bytes) -> str:
    """Estrutura do PDF com algarismos trocados por 9 e palavras fora do vocabulário por x."""
    vocab = [rx for _, rx in HEADERS + SUMMARY]

    def mask(word: str) -> str:
        n = norm(word).strip(".,:;()")
        if n in SAFE_WORDS or (n and not re.search(r"\d", n) and any(re.fullmatch(rx.replace("^", ""), n) for rx in vocab)):
            return word
        if len(n) > 3 and not re.search(r"\d", n) and any(re.search(rx, n) for rx in vocab):
            return word
        return re.sub(r"[^\W\d_]", "x", re.sub(r"\d", "9", word))

    out = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for i, page in enumerate(pdf.pages, 1):
            out.append(f"--- página {i} ({page.width:.0f}x{page.height:.0f}), {len(page.find_tables())} tabelas com linhas")
            for cells in _phrases(page.extract_words()):
                out.append(" | ".join(f"[{c['x0']:.0f}] " + " ".join(mask(w) for w in c["text"].split()) for c in cells))
    return "\n".join(out)
