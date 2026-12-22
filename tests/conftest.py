import io

import pytest

from invest import db


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setenv("INVEST_DATA", str(tmp_path))
    monkeypatch.delenv("INVEST_DEMO", raising=False)
    with db.connect() as c:
        yield c


COLS = ["Action", "Time (UTC)", "ISIN", "Ticker", "Name", "ID", "No. of shares", "Price / share", "Currency (Price / share)", "Exchange rate",
        "Result", "Currency (Result)", "Total", "Currency (Total)", "Withholding tax", "Currency (Withholding tax)",
        "Currency conversion fee", "Currency (Currency conversion fee)"]


def make_csv(*rows, cols=COLS) -> bytes:
    import csv
    b = io.StringIO()
    w = csv.DictWriter(b, cols)
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in cols})
    return b.getvalue().encode()


def buy(ts, qty, price, total, isin="US0378331005", t="AAPL", ccy="EUR", fx="1", fee="", action="Market buy", id="", **k):
    return {"Action": action, "Time (UTC)": ts, "ISIN": isin, "Ticker": t, "Name": k.pop("name", t), "ID": id or ts, "No. of shares": qty,
            "Price / share": price, "Currency (Price / share)": ccy, "Exchange rate": fx, "Total": total, "Currency (Total)": "EUR",
            "Currency conversion fee": fee, "Currency (Currency conversion fee)": "EUR" if fee else ""} | k


def sell(*a, **k):
    return buy(*a, action="Market sell", **k)


def make_pdf(blocks, grid=True) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    b, st = io.BytesIO(), getSampleStyleSheet()["Normal"]
    fl = []
    for x in blocks:
        if isinstance(x, str):
            fl += [Paragraph(x, st), Spacer(1, 6)]
        else:
            t = Table(x, repeatRows=0)
            t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7)] + ([("GRID", (0, 0), (-1, -1), .5, "black")] if grid else [])))
            fl.append(t)
    SimpleDocTemplate(b, pagesize=landscape(A4)).build(fl)
    return b.getvalue()
