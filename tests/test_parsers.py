from decimal import Decimal as D

import pytest
from conftest import buy, make_csv, make_pdf

from invest.parsers import t212_csv, t212_pdf
from invest.util import dec, valid_isin


@pytest.mark.parametrize("s,v", [("1,234.56", "1234.56"), ("1.234,56", "1234.56"), ("€-0.33", "-0.33"), ("(12.00)", "-12"), ("0,1234", "0.1234"),
                                 ("€12,005.74", "12005.74"), ("1,234", "1234"), ("0.1103210000", "0.110321"), ("−5.10", "-5.1")])
def test_dec(s, v):
    assert dec(s) == D(v)


def test_isin_checksum():
    assert valid_isin("US0378331005") and valid_isin("IE00B3XXRP09") and not valid_isin("US0378331006")


def div(**k):
    return {"Action": "Dividend (Dividend)", "Time (UTC)": "2025-05-15 08:00:00", "ISIN": "US0378331005", "Ticker": "AAPL", "No. of shares": "10",
            "Currency (Price / share)": "USD", "Currency (Total)": "EUR", "Currency (Withholding tax)": "USD"} | k


@pytest.mark.parametrize("fx", ["0.90", "1.11111111"])
def test_withholding_uses_row_rate_in_either_direction(fx):
    # 10 ações x 0,85 USD líquidos x 0,90 = 7,65 EUR; retenção 1,50 USD = 1,35 EUR
    p = t212_csv.parse(make_csv(div(**{"Price / share": "0.85", "Exchange rate": fx, "Total": "7.65", "Withholding tax": "1.50"})))
    assert round(p["txns"][0]["wht"], 2) == D("1.35")


def test_gross_price_does_not_distort_withholding():
    p = t212_csv.parse(make_csv(div(**{"Price / share": "1.00", "Exchange rate": "0.90", "Total": "7.65", "Withholding tax": "1.50"})))
    assert round(p["txns"][0]["wht"], 2) == D("1.35")


def test_pence_and_gbp_withholding():
    p = t212_csv.parse(make_csv(div(**{"Price / share": "20", "Currency (Price / share)": "GBX", "Exchange rate": "0.0115", "Total": "2.30",
                                       "Withholding tax": "0.40", "Currency (Withholding tax)": "GBP"})))
    assert round(p["txns"][0]["wht"], 2) == D("0.46")


def test_old_header_and_unknown_action_is_reported():
    data = ("Action,Time,ISIN,Ticker,Name,No. of shares,Price / share,Currency (Price / share),Exchange rate,Total (EUR)\n"
            "Market buy,2021-04-14 07:23:46,DE0002635299,EXSH,x,0.11,18.13,EUR,1,2.00\n"
            "Spin-off,2021-05-14 07:23:46,DE0002635299,EXSH,x,1,0,EUR,1,0\n").encode()
    p = t212_csv.parse(data, "from_2021-01-01_to_2021-12-31_x.csv")
    assert p["txns"][0]["total"] == D("2.00") and p["start"] == "2021-01-01" and p["exact_range"]
    assert any("Spin-off" in w for w in p["warnings"])


def test_wrong_csv():
    with pytest.raises(ValueError):
        t212_csv.parse(b"a,b\n1,2\n")


EN = [["Security", "ISIN", "Instrument currency", "Issuing country", "Holdings", "Pay date", "Amount per share", "Gross amount", "WHT rate", "WHT", "Net amount"],
      ["Apple Inc", "US0378331005", "EUR", "US", "10", "15.05.2025 08:00", "0.20", "2.00", "15%", "0.30", "1.70"],
      ["Coca-Cola", "US1912161007", "EUR", "US", "4", "01.07.2025 08:00", "0.50", "2.00", "15%", "0.30", "1.70"]]


@pytest.mark.parametrize("grid", [True, False])
def test_pdf_dividends_with_and_without_lines(grid):
    p = t212_pdf.parse(make_pdf(["Trading 212 Markets Ltd. Annual statement 01.01.2025 - 31.12.2025", "Interest on cash €12.34", EN], grid))
    assert [(d["isin"], d["gross"], d["wht"], d["net"], d["date"][:10]) for d in p["dividends"]] == [
        ("US0378331005", D("2.00"), D("0.30"), D("1.70"), "2025-05-15"), ("US1912161007", D("2.00"), D("0.30"), D("1.70"), "2025-07-01")]
    assert (p["year"], p["broker_country"], p["summary"]["interest"]) == (2025, "196", D("12.34"))


def test_pdf_german_foreign_currency():
    t = [["WERTPAPIER", "ISIN", "WÄHRUNG", "BESTÄNDE", "ZAHLUNGSDATUM", "GESAMTBETRAG", "QST-TARIFE", "WHT", "NETTO-DIVIDENDE", "DEVISENKURS (EUR)"],
         ["Apple", "US0378331005", "USD", "10", "15.05.2025 08:00", "10.00", "15%", "1.50", "8.50", "0.90"]]
    d = t212_pdf.parse(make_pdf(["FXFlat Bank GmbH 2025", t]))["dividends"][0]
    assert (d["gross"], d["wht"], d["net"]) == (D("9.000"), D("1.350"), D("7.650"))


def test_diagnostic_hides_personal_data():
    out = t212_pdf.redacted_layout(make_pdf(["Ricardo Exemplo IBAN PT50 1234", EN]))
    for secret in ("Ricardo", "Exemplo", "1234", "Apple", "US0378331005", "0.30"):
        assert secret not in out
    assert "ISIN" in out and "WHT" in out
