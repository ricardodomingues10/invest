"""Extratos de atividade e anual de 2024: formato português com vírgula decimal. Tudo fictício."""
from datetime import date
from decimal import Decimal as D

import pytest

from invest import db, importer, lots, portfolio, tax
from invest.parsers import t212_pdf, t212_rows

TODAY = date(2025, 6, 1)
NV, EX, CL = "US000000NV16", "US000000EX15", "IE000000CL13"
HEAD = "ID DE CLIENTE: NOME DO CLIENTE\n999 Pessoa Fictícia\n"
FOOT = "A Trading 212 Markets Ltd. é regulada pela Cyprus Securities and Exchange Commission.\n"

ACTIVITY = HEAD + """Extrato de atividade
Gerado por Trading 212 Markets Ltd. em 5 de janeiro de 2025, abrangendo o período de 31.12.2023 22:00 (UTC) a 31.12.2024 21:59 (UTC).
Visão geral
Trading 212 Invest Trading 212 CFD
ID da conta: 111 ID da conta: 222
Depósitos € 1.500,00 Depósitos € 200,00
Levantamentos -€ 200,00 Levantamentos -€ 100,00
Retorno realizado € 21,30 Resultado fechado -€ 50,00
Dividendos e distribuições € 2,67 Juros a um dia -€ 5,00
Juros sobre capital € 0,30 Juros sobre capital € 0,20
Juros de empréstimo de ações € 0,10 Resultado aberto € 0,00
Taxa FX -€ 0,80 Taxa FX -€ 1,00
Conta Invest - transações executadas
PRAZO DE EXECUÇÃO INSTRUMENTO ISIN ID DE ORDEM DIREÇÃO QUANTIDADE EXECUÇÃO VALOR TIPO DE ORDEM EXECUÇÃO SESSÃO TAXA FX TAXA FX GOVERNAMENTAIS VOLTAR VALOR
2024-01-10 15:00:00 SPLT US000000NV16 1 Comprar 0,2 $ 500 $ 100 Mercado OTC Horário normal 1,1 € 0,14 - - € 91,05
2024-01-10 15:00:01 EXCH US000000EX15 2 Comprar 1,535 $ 90 $ 138,15 Mercado OTC Horário normal 1,1 € 0,19 - - € 125,78
2024-01-11 08:00:00 CLEN IE000000CL13 3 Comprar 12,5 p 700 p 8.750 Mercado OTC Horário normal 87,5 € 0,15 - - € 100,15
2024-04-24 13:00:00 EXCH US000000EX15 4 Vender 1,535 $ 0 $ 0 Mercado OTC Horário normal 1 - - -€ 125,59 € 0
2024-07-23 13:35:00 EXCH US000000EX15 5 Vender 1,535 $ 100 $ 153,5 Mercado OTC Pré-mercado 1,1 € 0,21 - € 139,55 € 139,34
2024-08-14 13:35:00 SPLT US000000NV16 6 Vender 0,5 $ 116,8 $ 58,4 Mercado OTC Horário normal 1,1 € 0,08 € 0,03 € 7,34 € 52,99
Conta Invest - transações e dividendos
HORA TIPO MONTANTE
2024-01-05 10:00:00 Depósito bancário € 1.500,00
2024-08-08 10:00:00 Transferência entre contas -€ 200,00
2024-09-01 01:00:00 Juros sobre capital € 0,30
2024-09-01 02:00:00 Juros do empréstimo € 0,10
Dividendos
SPLT US000000NV16 Estados Unidos 2 19.06.2024 15:20 $ 1 $ 2 15% $ 0,3 0,93 € 1,58
CLEN IE000000CL13 Irlanda 12,5 21.11.2024 11:20 p 7,27 p 90,875 0% p 0 0,012 € 1,09
Conta CFD - transações, dividendos e taxa de retenção
2024-09-02 01:00:00 Juros sobre capital € 0,20
2024-09-02 02:00:00 Transferência entre contas € 200,00
Conta Invest - resumo das posições em aberto
""" + FOOT

ANNUAL = HEAD + """Extrato Anual - 2024
Visão geral
Trading 212 Invest
Resultado fechado € 21,30
Dividendos líquidos € 2,67
Dividendos brutos € 2,95
Retenção de Imposto € 0,28
Juros sobre capital € 0,30
Trading 212 CFD
Resultado fechado -€ 50,00
Juros sobre capital € 0,20
Juros a um dia -€ 5,00
Conta Invest – outras transações
Split Corp US000000NV16 Ação 1,5 $ 50 $ 130 € 33,33
iShares Exemplo (Dist) IE000000CL13 ETF 12,5 p 700 p 600 -€ 14,90
Conta Invest - transações de venda
24.04.2024 16:00 EXCH US000000EX15 Ação 1,535 $ 90 $ 0 - € 0 -€ 125,59
23.07.2024 16:30 EXCH US000000EX15 Ação 1,535 $ 0 $ 100 0,909 € 90,9 € 139,55
14.08.2024 16:35 SPLT US000000NV16 Ação 0,5 $ 50 $ 116,8 0,909 € 106,2 € 7,34
Conta Invest - posições fechadas
Dividendos por País
PAÍS EMISSOR MONTANTE BRUTO TAXA DE WHT WHT VALOR LÍQUIDO
Estados Unidos € 1,86 15% € 0,28 € 1,58
Dividendos por instrumento
Split Corp US000000NV16 US 2 19.06.2024 18:20 $ 1 $ 2 0,93 € 1,86 15% € 0,28 € 1,58
Conta Invest - Visão geral de distribuição
Distribuição por país
Irlanda € 1,09 - - € 1,09
Distribuição por instrumento
iShares Exemplo (Dist) IE000000CL13 IE 12,5 21.11.2024 13:20 p 7,27 p 90,88 0,012 € 1,09 - - € 1,09
Conta CFD - posições fechadas
20.05.2024 09:00 BTC 0,01 Comprar $ 50.000 $ 52.200 € 20
21.05.2024 09:00 BTC 0,02 Vender $ 50.000 $ 53.850 -€ 70
""" + FOOT


def fake_pdf(monkeypatch, texts):
    """O leitor recebe o texto; aqui interessa a gramática, não o PDF."""
    class Page:
        def __init__(self, t): self.t = t
        def extract_text(self): return self.t

    class Pdf:
        def __init__(self, t): self.pages = [Page(t)]
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(t212_pdf.pdfplumber, "open", lambda b: Pdf(texts[b.getvalue()]))


@pytest.fixture
def files(monkeypatch):
    fake_pdf(monkeypatch, {b"%PDF-act": ACTIVITY, b"%PDF-ann": ANNUAL})


def test_activity_reads_everything_and_checks_itself(files):
    p = t212_pdf.parse(b"%PDF-act")
    assert (p["kind"], p["start"], p["end"], p["broker_country"], p["warnings"]) == ("activity", "2024-01-01", "2024-12-31", "196", [])
    assert all(c["ok"] for c in p["self_check"]) and {c["key"] for c in p["self_check"]} == {"result", "fx_fee", "dividends_net", "interest", "lending", "moved"}
    o = p["orders"][1]
    assert (o["qty"], o["total"], o["fees"], o["price_ccy"]) == (D("1.535"), D("125.78"), D("0.19"), "USD")      # 1,535 não é mil e tal
    assert p["orders"][2]["price_ccy"] == "GBX" and p["orders"][5]["fees"] == D("0.11")
    assert [c["kind"] for c in p["cash"]] == ["deposit", "withdrawal", "interest", "lending"] and p["cfd"]["summary"]["result"] == D("-50.00")


def test_self_check_catches_a_lost_line(files, monkeypatch):
    fake_pdf(monkeypatch, {b"x": ACTIVITY.replace("2024-09-01 01:00:00 Juros sobre capital € 0,30\n", "")})
    p = t212_pdf.parse(b"x")
    assert "Juros: o extrato indica 0,30 € e as linhas somam 0,00 €." in p["warnings"]


def test_documents_combine_without_double_counting(con, files):
    for f in (b"%PDF-ann", b"%PDF-act"):
        assert importer.import_file(con, "x.pdf", f)["warnings"] == []
    s = portfolio.state(con, TODAY)
    pos = {p["ticker"]: p for p in s["positions"]}
    assert pos["SPLT"]["qty"] == pytest.approx(1.5) and pos["EXCH"]["qty"] == 0          # desdobramento 10:1 deduzido
    assert (pos["SPLT"]["name"], pos["CLEN"]["type"]) == ("Split Corp", "ETF")
    assert s["summary"]["dividends"] == pytest.approx(2.67, abs=.01) and s["summary"]["interest"] == pytest.approx(.6)
    annual = next(d for d in s["documents"] if d["kind"] == "annual")
    assert annual["held"]["diff"] == [] and all(c["ok"] for c in annual["check"])
    assert len(s["notes"]) == 2 and not s["warnings"]


def test_irs_keeps_original_purchase_and_nets_cfd(con, files):
    for f in (b"%PDF-ann", b"%PDF-act"):
        importer.import_file(con, "x.pdf", f)
    c = portfolio.load(con, TODAY)
    r = tax.report(2024, c["txns"], c["book"], c["info"], c["settings"], TODAY, portfolio.completeness(c, 2024, TODAY), c["docs"])
    k, n = r["j92"]
    assert (k["ticker"], k["bought"], k["proceeds"], k["cost"], k["fees"]) == ("EXCH", "2024-01-10", D("139.55"), D("125.59"), D("0.40"))
    assert (n["ticker"], n["bought"], n["cost"]) == ("SPLT", "2024-01-10", D("22.73"))   # 0,5 de 2 ações
    assert (r["cfd"]["code"], r["cfd"]["net"], r["cfd"]["country"]) == ("G30", D("-50.00"), "196")
    assert r["estimate"]["balance"] == k["gain"] + n["gain"] - 50 and r["estimate"]["tax_gains"] == 0
    assert [(x["code"], x["country"], x["gross"]) for x in r["j8a"]] == [("E11", "840", D("1.86")), ("E11", "372", D("1.09")), ("E21", "196", D("0.60"))]
    assert not any("confirmar que tens" in t for _, t in r["alerts"])


def test_activity_alone_asks_for_cfd_statement(con, files):
    importer.import_file(con, "x.pdf", b"%PDF-act")
    c = portfolio.load(con, TODAY)
    r = tax.report(2024, c["txns"], c["book"], c["info"], c["settings"], TODAY, portfolio.completeness(c, 2024, TODAY), c["docs"])
    assert r["cfd"] is None and any("extrato anual de 2024" in t for _, t in r["alerts"])


def ev(*rows):
    return [(d, "event", D(q)) for d, q in rows]


def test_split_inference_needs_an_exact_fit():
    events = ev(("2024-01-01", "0.4"), ("2024-02-01", "0.6"), ("2024-05-01", "0.3"))
    split, clash = lots.infer_splits(events, [("2024-06-01", "snapshot", {D("0.8")})])       # 1 por 2 antes da última compra
    assert clash is None and split[0][1] == D("0.5") and "2024-02-01" < split[0][0] <= "2024-05-01"
    split, clash = lots.infer_splits(events, [("2024-06-01", "snapshot", {D("0.777")})])     # não encaixa: não inventa
    assert split == [] and clash == ("2024-06-01", "snapshot")


def test_recent_purchase_is_not_mistaken_for_a_split():
    # o dividendo foi atribuído antes da segunda compra: 1 ação elegível, 2 em carteira
    assert lots.infer_splits(ev(("2024-01-01", "1"), ("2024-05-20", "1")), [("2024-06-01", "dividend", {D(1)})]) == ([], None)


def test_reader_understands_both_number_styles():
    assert t212_rows.Reader("€ 1.234,50").num("p 9.876,5432") == D("9876.5432")
    assert t212_rows.Reader("€1,234.50").num("€-6.78") == D("-6.78")


def test_unknown_cash_labels_are_settled_by_the_totals(files, monkeypatch):
    texts = {b"a": ACTIVITY.replace("Juros do empréstimo € 0,10", "Rendimento XPTO € 0,10")}
    fake_pdf(monkeypatch, texts)
    p = t212_pdf.parse(b"a")
    assert p["warnings"] == [] and next(c for c in p["cash"] if "XPTO" in c["action"])["kind"] == "lending"
    # duas explicações possíveis: não escolhe, e diz os números
    texts[b"b"] = texts[b"a"].replace("2024-09-01 02:00:00", "2024-09-01 01:30:00 Outro nome € 0,10\n2024-09-01 02:00:00")
    w = " ".join(t212_pdf.parse(b"b")["warnings"])
    assert "Empréstimo de ações: o extrato indica 0,10 € e as linhas somam 0,00 €" in w and "«Rendimento XPTO»" in w


def test_dividend_adjustment_explains_the_net_total(files, monkeypatch):
    fake_pdf(monkeypatch, {b"a": ANNUAL.replace("Dividendos líquidos € 2,67", "Dividendos líquidos € 5,67").replace(
        "Retenção de Imposto € 0,28\n", "Retenção de Imposto € 0,28\nAjuste € 3,00\n")})
    p = t212_pdf.parse(b"a")
    assert all(c["ok"] for c in p["self_check"]) and any("ajuste de 3,00 €" in w for w in p["warnings"])


def test_irs_warns_when_a_statement_does_not_add_up(con, files, monkeypatch):
    fake_pdf(monkeypatch, {b"%PDF-a": ACTIVITY.replace("Juros de empréstimo de ações € 0,10", "Juros de empréstimo de ações € 9,10")})
    importer.import_file(con, "x.pdf", b"%PDF-a")
    c = portfolio.load(con, TODAY)
    r = portfolio.irs(c, 2024, TODAY)
    assert r["alerts"][0] == ("critical", "Os totais de x.pdf não batem certo com os movimentos (Empréstimo de ações). Não entregues o IRS sem resolver isto.")


def test_stored_statements_are_reread_after_an_upgrade(con, files):
    importer.import_file(con, "x.pdf", b"%PDF-act")
    con.execute("UPDATE documents SET parser=1")
    assert importer.reread(con) == 1 and importer.reread(con) == 0
    assert not db.documents(con)[0]["stale"]
    importer.forget(con, db.documents(con)[0]["id"])
    assert not list((db.data_dir() / "originais").iterdir())


def csv_2024(drop=(), **change):
    """O mesmo ano dos extratos, tal como sai no CSV: hora com fuso, imposto arredondado, desdobramento explícito."""
    from conftest import buy, make_csv, sell
    nv, ex, cl = dict(isin=NV, t="SPLT", ccy="USD", fx="1.1"), dict(isin=EX, t="EXCH", ccy="USD", fx="1.1"), dict(isin=CL, t="CLEN", ccy="GBX", fx="87.5")
    d = lambda ts, isin, t, q, px, ccy, fx, total, wht, act="Dividend (Dividend)": {
        "Action": act, "Time (UTC)": ts, "ISIN": isin, "Ticker": t, "Name": t, "No. of shares": q, "Price / share": px, "Currency (Price / share)": ccy,
        "Exchange rate": fx, "Total": total, "Currency (Total)": "EUR", "Withholding tax": wht, "Currency (Withholding tax)": ccy}
    m = lambda ts, act, total: {"Action": act, "Time (UTC)": ts, "Total": total, "Currency (Total)": "EUR", "ID": ts}
    z = "+00:00"
    rows = dict(
        dep=m("2024-01-05 10:00:00" + z, "Deposit", "1500.00"), out=m("2024-08-08 10:00:00" + z, "Transfer between accounts", "-200.00"),
        b1=buy("2024-01-10 15:00:03" + z, "0.2", "500", "91.05", fee="0.14", **nv), b2=buy("2024-01-10 15:00:02" + z, "1.535", "90", "125.78", fee="0.19", **ex),
        b3=buy("2024-01-11 08:00:01" + z, "12.5", "700", "100.15", fee="0.15", **cl),
        x=sell("2024-04-24 13:00:00" + z, "1.535", "0", "0", Result="-125.59", **ex), s1=sell("2024-07-23 13:35:02" + z, "1.535", "100", "139.34", fee="0.21", Result="139.55", **ex),
        sc=buy("2024-06-10 08:00:00" + z, "0.2", "", "0", action="Stock split close", **nv), so=buy("2024-06-10 08:00:00" + z, "2", "", "0", action="Stock split open", **nv),
        s2=sell("2024-08-14 13:35:01" + z, "0.5", "116.8", "52.99", fee="0.11", Result="7.34", **nv),
        d1=d("2024-06-19 15:20:30" + z, NV, "SPLT", "2", "0.85", "USD", "0.93", "1.58", "0.30"), d2=d("2024-11-21 11:20:10" + z, CL, "CLEN", "12.5", "7.27", "GBX", "0.012", "1.09", "0.00"),
        i=m("2024-09-01 01:00:00" + z, "Interest on cash", "0.30"), l=m("2024-09-01 02:00:00" + z, "Lending interest", "0.10"))
    for k, v in change.items():
        rows[k] = rows[k] | v
    return make_csv(*[v for k, v in rows.items() if k not in drop])


def test_csv_timestamps_with_offset_are_utc():
    from invest.util import parse_dt
    assert str(parse_dt("2024-01-10 15:00:03+00:00")) == "2024-01-10 15:00:03"
    assert str(parse_dt("2024-07-10 01:30:00+02:00")) == "2024-07-09 23:30:00"


def test_three_sources_agree_and_complete_each_other(con, files):
    name = "from_2024-01-01_to_2024-12-31_x.csv"
    assert importer.import_file(con, name, csv_2024())["warnings"] == []
    for f in (b"%PDF-act", b"%PDF-ann"):
        importer.import_file(con, "x.pdf", f)
    s = portfolio.state(con, TODAY)
    assert s["cross"] == dict(orders=6, dividends=2, only_csv=[], only_pdf=[], differ=[])
    y = next(x for x in s["status"] if x["year"] == 2024)
    assert (y["csv"], y["activity"], y["annual"], y["level"], y["missing"]) == ("sim", "sim", True, "good", []) and y["ok"] == y["checks"] == 5
    pos = {p["ticker"]: p for p in s["positions"]}
    assert pos["SPLT"]["qty"] == pytest.approx(1.5) and pos["EXCH"]["qty"] == 0
    assert not any("desdobramento" in n for n in s["notes"])                 # veio explícito no CSV, não foi preciso deduzir
    r = portfolio.irs(portfolio.load(con, TODAY), 2024, TODAY)
    assert [(x["code"], x["country"], x["gross"], x["foreign_tax"]) for x in r["j8a"]] == [
        ("E11", "840", D("1.86"), D("0.28")), ("E11", "372", D("1.09"), D("0.00")), ("E21", "196", D("0.60"), D("0.00"))]   # 0,20 € são da conta CFD
    assert not any(l == "critical" for l, _ in r["alerts"])


def test_disagreement_between_sources_is_reported(con, files):
    importer.import_file(con, "from_2024-01-01_to_2024-12-31_x.csv", csv_2024(drop=("b3",), s2={"Total": "50.00"}))
    importer.import_file(con, "x.pdf", b"%PDF-act")
    s = portfolio.state(con, TODAY)
    assert [x["ticker"] for x in s["cross"]["only_pdf"]] == ["CLEN"] and [(x["total"], x["other"]) for x in s["cross"]["differ"]] == [(50.0, 52.99)]
    assert any("não estão no CSV" in w for w in s["warnings"])


def test_sale_without_purchase_is_not_reported_as_confirmed(con):
    from conftest import make_csv, sell
    importer.import_file(con, "from_2024-01-01_to_2024-12-31_x.csv", make_csv(sell("2024-05-02 10:00:00+00:00", "1", "10", "10")))
    y = next(x for x in portfolio.state(con, TODAY)["status"] if x["year"] == 2024)
    assert y["level"] == "critical" and any("custo de compra" in m for m in y["missing"])


def adjustment(total, **k):
    return {"Action": "Dividend adjustment", "Time (UTC)": "2024-09-03 10:00:00+00:00", "Total": total, "Currency (Total)": "EUR", "ID": "adj"} | k


@pytest.mark.parametrize("total", ["0.40", "-0.40", "0", ""])
def test_dividend_without_security_does_not_break_anything(con, total):
    from conftest import buy, make_csv
    importer.import_file(con, "from_2024-01-01_to_2024-12-31_x.csv", make_csv(buy("2024-05-02 10:00:00+00:00", "1", "10", "10"), adjustment(total)))
    s = portfolio.state(con, TODAY)
    assert s["summary"]["dividends"] == pytest.approx(float(total or 0)) and any("sem título identificado" in w for w in s["warnings"])
    r = portfolio.irs(portfolio.load(con, TODAY), 2024, TODAY)
    assert [x["country"] for x in r["j8a"]] == ["?"] and any("sem código de país" in m for _, m in r["alerts"])


def test_dividend_without_isin_is_matched_by_ticker(con):
    from conftest import buy, make_csv
    importer.import_file(con, "a.csv", make_csv(buy("2024-05-02 10:00:00+00:00", "1", "10", "10"), adjustment("0.40", Ticker="AAPL")))
    s = portfolio.state(con, TODAY)
    assert [e["isin"] for e in s["dividends"]["entries"]] == ["US0378331005"] and not s["warnings"]


ACTIONS = ["Market buy", "Market sell", "Dividend (Dividend)", "Dividend adjustment", "Result adjustment", "Interest on cash", "Lending interest", "Deposit",
           "Withdrawal", "Card debit", "Spending cashback", "Currency conversion", "Stock split open", "Stock split close", "Spin-off", "Merger", "Algo novo", ""]
BLANKS = [(), ("ISIN",), ("ISIN", "Ticker", "Name"), ("No. of shares",), ("Price / share",), ("Total",), ("Exchange rate",), ("Ticker",), ("Currency (Total)",),
          ("ISIN", "Ticker", "Name", "No. of shares", "Price / share", "Exchange rate", "Currency (Price / share)"), ("No. of shares", "Price / share", "Total")]


@pytest.mark.parametrize("action", ACTIONS)
def test_incomplete_rows_never_break_the_pages(tmp_path, monkeypatch, action):
    """Seja o que for que falte numa linha, a carteira e o IRS continuam a abrir."""
    from conftest import buy, make_csv
    from invest import db
    for n, blank in enumerate(BLANKS):
        monkeypatch.setenv("INVEST_DATA", str(tmp_path / str(n)))
        odd = buy("2024-06-02 10:00:00+00:00", "0.5", "12", "6", action=action, ccy="USD", fx="1.1", **{"Withholding tax": "0.1", "Currency (Withholding tax)": "USD"})
        with db.connect() as con:
            importer.import_file(con, "from_2024-01-01_to_2024-12-31_x.csv",
                                 make_csv(buy("2024-05-02 10:00:00+00:00", "1", "10", "10"), odd | {k: "" for k in blank}))
            portfolio.state(con, TODAY)
            portfolio.irs(portfolio.load(con, TODAY), 2024, TODAY)


def test_money_in_equals_cost_plus_cash(con):
    from conftest import buy, make_csv, sell
    cash = lambda a, v: {"Action": a, "Time (UTC)": "2024-01-02 10:00:00", "Total": v, "Currency (Total)": "EUR", "ID": a}
    importer.import_file(con, "from_2024-01-01_to_2024-12-31_x.csv", make_csv(
        cash("Deposit", "1000"), cash("Withdrawal", "-100"), cash("Interest on cash", "2"), buy("2024-02-01 10:00:00", "10", "50", "500"),
        sell("2024-03-01 10:00:00", "4", "60", "240"), sell("2024-03-02 10:00:00", "1", "7", "7", isin="US5949181045", t="MSFT")))
    s = portfolio.state(con, TODAY)["summary"]
    m = s["money"]
    assert (m["cost"], m["cash"], m["realised"], m["sold"], m["unknown"]) == pytest.approx((300, 649, 40, 247, 7))
    assert m["deposits"] + m["withdrawals"] + m["interest"] + m["realised"] + m["unknown"] == pytest.approx(m["cost"] + m["cash"])
    assert s["xirr"] is None and "0% do valor" in s["why"] and "AAPL" in s["why"]
