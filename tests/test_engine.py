from datetime import date
from decimal import Decimal as D

import pytest
from conftest import buy, make_csv, make_pdf, sell
from test_parsers import EN

from invest import db, importer, portfolio, prices, tax

TODAY = date(2026, 12, 22)


def irs(con, year, complete=True):
    c = portfolio.load(con, TODAY)
    return tax.report(year, c["txns"], c["book"], c["info"], c["settings"], TODAY, dict.fromkeys(("orders", "dividends", "interest"), complete))


@pytest.mark.parametrize("bought,sold,ex", [
    ("2023-01-10", "2025-01-10", "0"), ("2023-01-10", "2025-01-11", "0.10"), ("2020-01-10", "2025-01-09", "0.10"), ("2020-01-10", "2025-01-10", "0.20"),
    ("2017-01-10", "2025-01-10", "0.30"), ("2020-01-10", "2024-06-28", "0"), ("2020-01-10", "2024-06-29", "0.10")])
def test_exclusion_boundaries(bought, sold, ex):
    assert tax.exclusion(date.fromisoformat(bought), date.fromisoformat(sold)) == D(ex)


def test_official_average_rates():
    # taxas médias publicadas no DL 212/2026 e na Lei 55-A/2025
    for year, income, avg in ((2026, 12587, "13.212"), (2026, 43090, "24.732"), (2026, 86634, "34.658"), (2025, 44987, "26.61"), (2025, 83696, "34.93")):
        got = tax.progressive(D(income), year) / income * 100
        assert abs(got - D(avg)) < D("0.006")


def test_fifo_splits_sale_and_separates_fees(con):
    importer.import_file(con, "a.csv", make_csv(
        buy("2022-01-10 10:00:00", "10", "10", "100.15", fee="0.15"), buy("2025-03-10 10:00:00", "10", "20", "200.30", fee="0.30"),
        sell("2025-06-10 10:00:00", "15", "30", "449.32", fee="0.68")))
    r = irs(con, 2025)
    a, b = r["j92"]
    assert (a["bought"], a["proceeds"], a["cost"], a["fees"], a["gain"]) == ("2022-01-10", D("300.00"), D("100.00"), D("0.60"), D("199.40"))
    assert (b["bought"], b["proceeds"], b["cost"], b["fees"], b["gain"]) == ("2025-03-10", D("150.00"), D("100.00"), D("0.38"), D("49.62"))
    assert (a["exclusion"], b["exclusion"], b["short"], a["code"], a["country"]) == (D("0.10"), D(0), True, "G01", "840")
    assert r["estimate"]["tax_gains"] == ((D("199.40") * D("0.9") + D("49.62")) * D("0.28")).quantize(D("0.01"))


def test_split_keeps_cost_and_quantity(con):
    importer.import_file(con, "a.csv", make_csv(
        buy("2024-01-10 10:00:00", "2", "100", "200"), buy("2024-06-10 08:00:00", "2", "", "0", action="Stock split close"),
        buy("2024-06-10 08:00:00", "20", "", "0", action="Stock split open"), sell("2024-07-10 10:00:00", "5", "12", "60")))
    r = irs(con, 2024)["j92"]
    assert len(r) == 1 and r[0]["cost"] == D("50.00") and r[0]["bought"] == "2024-01-10"
    assert next(p for p in portfolio.state(con, TODAY)["positions"])["qty"] == pytest.approx(15)


def test_missing_purchase_is_flagged(con):
    importer.import_file(con, "a.csv", make_csv(sell("2025-06-10 10:00:00", "1", "30", "30")))
    r = irs(con, 2025)
    assert r["j92"][0]["missing"] and r["alerts"][0][0] == "critical"


def test_overlapping_exports_do_not_duplicate_but_identical_rows_survive(con):
    a, b = buy("2025-01-10 10:00:00", "1", "10", "10", id="X1"), buy("2025-02-10 10:00:00", "1", "10", "10", id="X2")
    d = {"Action": "Dividend (Dividend)", "Time (UTC)": "2025-03-01 08:00:00", "ISIN": "US0378331005", "Ticker": "AAPL", "No. of shares": "1",
         "Total": "0.10", "Currency (Total)": "EUR"}
    assert importer.import_file(con, "1.csv", make_csv(a, b, d, d))["new"] == 4
    assert importer.import_file(con, "2.csv", make_csv(b, d, d, buy("2025-04-10 10:00:00", "1", "10", "10", id="X3")))["new"] == 1
    s = portfolio.state(con, TODAY)
    assert s["positions"][0]["qty"] == 3 and s["summary"]["dividends"] == pytest.approx(.2)
    con.execute("DELETE FROM documents WHERE filename='1.csv'")           # o que também está em 2.csv fica
    assert portfolio.state(con, TODAY)["positions"][0]["qty"] == 2


def test_pdf_fills_only_what_csv_lacks(con):
    pdf = make_pdf(["Trading 212 Markets Ltd 01.01.2025 - 31.12.2025", EN])
    importer.import_file(con, "Annual 2025.pdf", pdf)
    r = irs(con, 2025)
    assert [(x["code"], x["gross"], x["foreign_tax"]) for x in r["j8a"]] == [("E11", D("4.00"), D("0.60"))]
    row = {"Action": "Dividend (Dividend)", "Time (UTC)": "2025-05-15 08:00:00", "ISIN": "US0378331005", "Ticker": "AAPL", "No. of shares": "10",
           "Price / share": "0.17", "Currency (Price / share)": "EUR", "Exchange rate": "1", "Total": "1.70", "Currency (Total)": "EUR",
           "Withholding tax": "0.30", "Currency (Withholding tax)": "EUR"}
    importer.import_file(con, "from_2025-01-01_to_2025-06-30_x.csv", make_csv(row))
    assert irs(con, 2025)["j8a"][0]["gross"] == D("4.00")                 # maio do CSV + julho do PDF


def test_pdf_annual_totals_without_dates_add_only_the_difference(con):
    t = [["Instrument", "ISIN", "Gross dividend", "Withholding tax", "Net dividend"], ["Apple", "US0378331005", "€10.00", "€1.50", "€8.50"]]
    importer.import_file(con, "statement 2025.pdf", make_pdf(["Annual statement 2025", t]))
    row = {"Action": "Dividend (Dividend)", "Time (UTC)": "2025-12-15 08:00:00", "ISIN": "US0378331005", "Ticker": "AAPL", "No. of shares": "10",
           "Price / share": "0.17", "Currency (Price / share)": "EUR", "Exchange rate": "1", "Total": "1.70", "Currency (Total)": "EUR",
           "Withholding tax": "0.30", "Currency (Withholding tax)": "EUR"}
    importer.import_file(con, "from_2025-12-01_to_2026-11-06_x.csv", make_csv(row))
    x = irs(con, 2025)["j8a"]
    assert len(x) == 1 and (x[0]["gross"], x[0]["foreign_tax"]) == (D("10.00"), D("1.50"))


def test_foreign_tax_credit_is_capped_by_treaty(con):
    importer.import_file(con, "a.csv", make_csv({"Action": "Dividend (Dividend)", "Time (UTC)": "2025-06-15 08:00:00", "ISIN": "FR0000120578",
        "Ticker": "SAN", "No. of shares": "10", "Price / share": "7.5", "Currency (Price / share)": "EUR", "Exchange rate": "1", "Total": "75",
        "Currency (Total)": "EUR", "Withholding tax": "25", "Currency (Withholding tax)": "EUR"}))
    e = irs(con, 2025)["estimate"]
    assert (e["income_gross"], e["credit"], e["tax_income"]) == (D("100.00"), D("15.00"), D("13.00"))


def test_broker_country_changes_on_date(con):
    con.execute("INSERT INTO settings VALUES('broker_change_date','2026-09-01')")
    i = lambda ts: {"Action": "Interest on cash", "Time (UTC)": ts, "Total": "1.00", "Currency (Total)": "EUR", "ID": ts}
    importer.import_file(con, "a.csv", make_csv(i("2026-08-31 08:00:00"), i("2026-09-01 08:00:00")))
    assert [(x["code"], x["country"]) for x in irs(con, 2026)["j8a"]] == [("E21", "196"), ("E21", "276")]


def test_sale_simulation_changes_nothing(con):
    importer.import_file(con, "a.csv", make_csv(buy("2022-01-10 10:00:00", "10", "10", "100")))
    c = portfolio.load(con, TODAY)
    r = tax.simulate(c["book"], "US0378331005", D(4), D(20), TODAY, c["info"], c["settings"])
    assert (r["gain"], r["tax_delta"]) == (D("40.00"), D("10.08")) and c["book"].qty("US0378331005") == 10
    with pytest.raises(ValueError):
        tax.simulate(c["book"], "US0378331005", D(11), D(20), TODAY, c["info"], c["settings"])


def test_xirr_known_value():
    assert portfolio.xirr([(date(2024, 1, 1), -100), (date(2025, 1, 1), 110)]) == pytest.approx(.0998, abs=1e-3)


def test_price_refresh_rejects_wrong_symbol(con):
    importer.import_file(con, "a.csv", make_csv(buy("2025-01-10 10:00:00", "1", "100", "90", ccy="USD", fx="1.1111")))
    ctx = lambda: portfolio.load(con, TODAY)
    bad = prices.refresh(con, ctx(), history=lambda s, d: ("USD", [("2025-01-10", 5.0)]), fetch_ecb=lambda: b"x")
    assert any(f["ticker"] == "AAPL" for f in bad["failed"])
    good = prices.refresh(con, ctx(), history=lambda s, d: ("USD", [("2025-01-10", 101.0), ("2026-12-21", 200.0)]), fetch_ecb=_ecb)
    assert good["ok"] == [dict(ticker="AAPL", symbol="AAPL")]
    p = portfolio.state(con, TODAY)["positions"][0]
    assert p["live"] and p["value"] == pytest.approx(160)


def _ecb():
    import io, zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("eurofxref-hist.csv", "Date,USD,GBP,\n2026-12-21,1.25,0.88,\n2025-01-10,1.11,N/A,\n")
    return b.getvalue()


def test_demo_timeline_matches_positions(tmp_path, monkeypatch):
    monkeypatch.setenv("INVEST_DATA", str(tmp_path))
    from invest.demo import seed
    seed(TODAY)
    with db.connect() as c:
        s = portfolio.state(c, TODAY)
    last, m = s["timeline"][-1], s["summary"]
    assert last["value"] == pytest.approx(m["value"], abs=.02) and last["cost"] == pytest.approx(m["cost"], abs=.02)
    assert last["realised"] == pytest.approx(m["realised"], abs=.02)
    # a dividir a 10:1 a linha não pode dar um salto
    v = {t["d"]: t["value"] for t in s["timeline"]}
    assert abs(v["2024-06-10"] / v["2024-06-09"] - 1) < .08
