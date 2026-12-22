"""Réplica do desenho do extrato anual português (valores e quantidades fictícios)."""
import io
from datetime import date
from decimal import Decimal as D

import pytest
from conftest import buy, make_csv

from invest import db, importer, portfolio, tax
from invest.parsers import t212_pdf

DIV = [("INSTRUMENTO", 20, "l"), ("ISIN", 178, "r"), ("MOEDA DO|INSTRUMENTO", 204, "c"), ("PAÍS EMISSOR", 243, "c"), ("ATIVOS ELEGÍVEIS", 296, "r"),
       ("DATA DE PAGAMENTO", 346, "r"), ("MONTANTE BRUTO|POR AÇÃO", 389, "r"), ("MONTANTE|BRUTO", 421, "r"), ("TAXA FX", 456, "r"),
       ("MONTANTE|BRUTO (EUR)", 494, "r"), ("TAXA DE WHT", 525, "r"), ("WHT|(EUR)", 552, "r"), ("VALOR LÍQUIDO|(EUR)", 590, "r")]
CTRY = [("PAÍS EMISSOR", 20, "l"), ("MONTANTE BRUTO", 143, "r"), ("TAXA DE WHT", 194, "r"), ("WHT", 245, "r"), ("VALOR LÍQUIDO", 304, "r")]
POS = [("INSTRUMENTO", 14, "l"), ("ISIN", 324, "r"), ("TIPO DE INSTRUMENTO", 352, "c"), ("MOEDA DO|INSTRUMENTO", 397, "c"), ("QUANTIDADE", 453, "r"),
       ("PREÇO MÉDIO", 499, "r"), ("PREÇO", 532, "r"), ("P/L NÃO REALIZADOS|(EUR)", 590, "r")]
FOOT = ("Trading 212 é a denominação comercial da Trading 212 UK Ltd., Trading 212 Markets Ltd., Trading 212 EU GmbH e Trading 212 Ltd.",
        "A Trading 212 Markets Ltd. está autorizada e é regulada pela Cyprus Securities and Exchange Commission.")


@pytest.fixture(scope="module")
def pdf():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 430))
    y = 0

    def text(s, x, how, size=5.2):
        c.setFont("Helvetica", size)
        dict(l=c.drawString, r=c.drawRightString, c=c.drawCentredString)[how](x, y, s)

    def header(cols):
        nonlocal y
        y -= 14
        for name, x, how in cols:
            for k, part in enumerate(reversed(name.split("|"))):
                y += 6 * k
                text(part, x, how, 4)
                y -= 6 * k
        c.line(cols[0][1], y - 4, cols[-1][1], y - 4)
        y -= 6

    def rows(cols, data):
        nonlocal y
        shade = [x for n, x, _ in cols if n.startswith("MOEDA")]
        for r in data:
            y -= 15
            if shade:
                c.setFillGray(.95)
                c.rect(shade[0] - 19, y - 5, 38, 15, stroke=0, fill=1)
                c.setFillGray(0)
            for (_, x, how), v in zip(cols, r):
                text(v, x, how)
            c.line(cols[0][1], y - 5, cols[-1][1], y - 5)

    def page(title, first=False):
        nonlocal y
        if not first:
            y = 12
            for f in FOOT:
                text(f, 14, "l", 4)
                y -= 5
            c.showPage()
        y = 400
        text("Pessoa Fictícia", 598, "r", 6)
        y = 370
        text(title, 300, "c", 12)

    page("Extrato Anual – 2023", True)
    y = 348
    text("Trading 212 Invest", 160, "l", 7)
    y = 338
    text("Valor da conta: €1,500.10", 160, "l", 6)
    for k, v in [("P/L (Lucros e Perdas) realizados", "€12.00"), ("Lucro", "€20.00"), ("Perda", "€-8.00"), ("Dividendos líquidos", "€3.43"),
                 ("Dividendos brutos", "€3.80"), ("Retenção de imposto", "€0.37"), ("P/L não realizados", "€50.00"), ("Juros sobre capital", "€0.42"),
                 ("Taxa FX", "€-1.10"), ("Impostos e taxas governamentais", "€0.00")]:
        y -= 14
        text(k, 165, "l")
        text(v, 370, "c")
        c.rect(160, y - 5, 137, 14)
        c.rect(297, y - 5, 142, 14)
    page("Conta Invest – outras transações")
    y = 350
    text("Uma lista de todas as posições abertas em ações individuais na sua conta Invest em 31.12.2023 às 22:00 (UTC).", 300, "c")
    header(POS)
    rows(POS, [("Apple", "US0378331005", "Ação", "USD", "1.5", "150.25", "190.1", "−0.07"), ("Amcor", "JE00BJ1F3079", "Ação", "USD", "2.51", "8.97", "9.64", "0.89")])
    page("Conta Invest – posições fechadas")
    y = 350
    text("Esta é uma lista de todos os dividendos recebidos na tua conta Invest entre 01.01.2023 e 31.12.2023.", 300, "c")
    y = 335
    text("Dividendos por País", 20, "l", 9)
    header(CTRY)
    rows(CTRY, [("Reino Unido", "0.40", "0%", "0", "0.40"), ("Estados Unidos", "2.50", "15%", "0.37", "2.13")])
    y -= 22
    text("Dividendos por instrumento", 20, "l", 9)
    header(DIV)
    rows(DIV, [("Apple", "US0378331005", "USD", "US", "1.234567", "09.10.2023 16:50", "0.12", "0.15", "0.95", "0.14", "15%", "0.02", "0.12"),
               ("Coca-Cola", "US1912161007", "USD", "US", "2.5", "10.10.2023 15:35", "1.00", "2.50", "0.94", "2.35", "15%", "0.35", "2.00")])
    page("")                                             # continua, com o cabeçalho repetido
    header(DIV)
    rows(DIV, [("Amcor", "JE00BJ1F3079", "USD", "GB", "4.00", "26.10.2023 16:05", "0.106", "0.42", "0.942", "0.40", "0%", "0", "0.40")])
    page("Conta Invest – Visão geral de distribuição")
    y = 335
    text("Distribuição por país", 20, "l", 9)
    header(CTRY)
    rows(CTRY, [("Irlanda", "0.90", "0%", "0", "0.90")])
    y -= 22
    text("Distribuição por instrumento", 20, "l", 9)
    header(DIV)
    rows(DIV, [("iShares Exemplo (Dist)", "IE000000CL13", "GBX", "IE", "14.78", "22.11.2023 14:35", "3.5163", "51.97", "0.011545", "0.60", "0%", "0", "0.60"),
               ("Vanguard Dividend (Di...", "IE000000HD18", "GBP", "IE", "0.95", "20.12.2023 14:05", "0.2750", "0.26", "1.1483", "0.30", "0%", "0", "0.30")])
    page("Conta Invest – juros sobre capital")
    header([("MOEDA", 240, "c"), ("MONTANTE", 370, "c")])
    rows([("", 240, "c"), ("", 370, "c")], [("EUR", "0.42")])
    c.save()
    return buf.getvalue()


def test_reads_every_table(pdf):
    p = t212_pdf.parse(pdf, "annual-statement-2023.pdf")
    assert p["warnings"] == [] and (p["year"], p["broker_country"]) == (2023, "196")
    assert {k: float(v) for k, v in p["summary"].items()} == dict(
        account_value=1500.10, result=12.0, dividends_net=3.43, dividends_gross=3.80, wht=.37, unrealised=50.0, interest=.42, fx_fee=-1.10)
    assert [(x["isin"], x["type"], x["qty"]) for x in p["positions"]] == [("US0378331005", "acao", D("1.5")), ("JE00BJ1F3079", "acao", D("2.51"))]
    assert [(d["isin"], d["country"], d["etf"], d["date"][:10]) for d in p["dividends"]] == [
        ("US0378331005", "US", False, "2023-10-09"), ("US1912161007", "US", False, "2023-10-10"), ("JE00BJ1F3079", "GB", False, "2023-10-26"),
        ("IE000000CL13", "IE", True, "2023-11-22"), ("IE000000HD18", "IE", True, "2023-12-20")]


def test_amounts_are_euros_and_match_official_country_totals(pdf):
    p = t212_pdf.parse(pdf, "annual-statement-2023.pdf")
    tot = {}
    for d in p["dividends"]:
        g, w = tot.get(d["country"], (D(0), D(0)))
        tot[d["country"]] = (g + d["gross"], w + d["wht"])
    assert {k: (round(g, 4), round(w, 4)) for k, (g, w) in tot.items()} == {"US": (D("2.5"), D("0.37")), "GB": (D("0.4"), 0), "IE": (D("0.9"), 0)}
    assert abs(p["dividends"][0]["wht"] - D("0.02")) < D("0.005")         # e não 15, que é a taxa


def test_irs_and_reconciliation(con, pdf):
    importer.import_file(con, "annual-statement-2023.pdf", pdf)
    c = portfolio.load(con, date(2026, 12, 22))
    r = tax.report(2023, c["txns"], c["book"], c["info"], c["settings"], date(2026, 12, 22), dict.fromkeys(("orders", "dividends", "interest"), True))
    assert [(x["code"], x["country"], x["gross"], x["foreign_tax"]) for x in r["j8a"]] == [
        ("E11", "840", D("2.50"), D("0.37")), ("E11", "372", D("0.90"), D("0.00")), ("E11", "826", D("0.40"), D("0.00")),
        ("E21", "196", D("0.42"), D("0.00"))]
    doc = portfolio.state(con, date(2026, 12, 22))["documents"][0]
    assert doc["check"] == [] and doc["held"] is None                          # nada com que comparar ainda
    d = lambda ts, isin, q, total, wht="0": {"Action": "Dividend (Dividend)", "Time (UTC)": ts, "ISIN": isin, "Ticker": isin, "No. of shares": q,
        "Total": total, "Currency (Total)": "EUR", "Currency (Price / share)": "EUR", "Withholding tax": wht, "Currency (Withholding tax)": "EUR"}
    importer.import_file(con, "from_2023-01-01_to_2023-12-31_x.csv", make_csv(
        buy("2023-02-01 10:00:00", "1.5", "100", "150"), d("2023-10-09 16:50:00", "US0378331005", "1", "2.13", "0.37"),
        d("2023-10-26 16:05:00", "JE00BJ1F3079", "4", "0.40"), d("2023-12-20 14:05:00", "IE000000HD18", "1", "0.90")))
    s = portfolio.state(con, date(2026, 12, 22))
    doc = next(x for x in s["documents"] if x["type"] == "pdf")
    assert {x["key"] for x in doc["check"] if x["ok"]} == {"dividends_gross", "dividends_net", "wht"}
    assert {x["key"] for x in doc["check"] if not x["ok"]} == {"result", "interest"}     # o CSV de teste não os traz
    assert [x["pdf"] for x in doc["held"]["diff"]] == [2.51]              # a Apple bate certo, falta a Amcor
    assert s["summary"]["dividends"] == pytest.approx(3.43)               # CSV e PDF não se somam


def test_old_reading_is_ignored_and_replaced(con, pdf):
    importer.import_file(con, "a.pdf", pdf)
    con.execute("UPDATE documents SET parser=1")
    s = portfolio.state(con, date(2026, 12, 22))
    assert s["summary"]["dividends"] == 0 and s["documents"][0]["stale"] and s["signals"][0]["level"] == "critical"
    assert importer.import_file(con, "a.pdf", pdf)["status"] == "relido"
    assert importer.import_file(con, "a.pdf", pdf)["status"] == "repetido"
    assert portfolio.state(con, date(2026, 12, 22))["summary"]["dividends"] == pytest.approx(3.43)
    assert con.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
