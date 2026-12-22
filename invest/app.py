"""API local. Só responde em localhost."""
from __future__ import annotations

import csv
import io
import os
import traceback
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, importer, portfolio, prices, tax
from .parsers import t212_pdf
from .util import dec

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Invest", docs_url=None, redoc_url=None, openapi_url=None)
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


@app.middleware("http")
async def guard(request: Request, call_next):
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    if host not in ("localhost", "127.0.0.1", "[::1]"):                 # DNS rebinding
        return PlainTextResponse("Host não permitido", 403)
    if request.method not in ("GET", "HEAD") and request.headers.get("x-invest") != "1":   # CSRF
        return PlainTextResponse("Pedido recusado", 403)
    r = await call_next(request)
    r.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                      "Cross-Origin-Resource-Policy": "same-origin", "Cache-Control": "no-store"})
    return r


def out(o):
    return JSONResponse(jsonable_encoder(o, custom_encoder={Decimal: float}))


@app.exception_handler(Exception)
def crashed(request: Request, e: Exception):
    """Diz onde falhou, sem valores da carteira; o detalhe completo fica na consola."""
    at = traceback.extract_tb(e.__traceback__)[-1]
    return JSONResponse({"detail": f"Erro interno: {type(e).__name__} em {Path(at.filename).name}, linha {at.lineno}. "
                                   "Os teus dados estão guardados. Envia esta linha para corrigir."}, 500)


@app.get("/api/state")
def get_state():
    with db.connect() as con:
        return out(portfolio.state(con) | dict(demo=bool(os.environ.get("INVEST_DEMO"))))


@app.post("/api/import")
async def post_import(files: list[UploadFile]):
    results = []
    for f in files:
        data = await f.read(importer.MAX_BYTES + 1)
        name = Path((f.filename or "ficheiro").replace("\\", "/")).name
        try:
            with db.connect() as con:
                results.append(importer.import_file(con, name, data))
        except ValueError as e:
            results.append(dict(filename=name, status="erro", error=str(e), warnings=[]))
        except Exception as e:
            results.append(dict(filename=name, status="erro", error=f"Não consegui ler o ficheiro ({type(e).__name__}).", warnings=[]))
    return results


@app.post("/api/diagnose")
async def diagnose(file: UploadFile):
    try:
        return PlainTextResponse(t212_pdf.redacted_layout(await file.read(importer.MAX_BYTES)))
    except Exception as e:
        raise HTTPException(400, f"PDF ilegível ({type(e).__name__}).")


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int):
    with db.connect() as con:
        importer.forget(con, doc_id)
    return {"ok": True}


class Instrument(BaseModel):
    type: str | None = None
    sector: str | None = None
    source_country: str | None = None
    yahoo: str | None = None
    target: float | None = None


@app.patch("/api/instruments/{isin}")
def patch_instrument(isin: str, body: Instrument):
    v = body.model_dump(exclude_unset=True)
    if v.get("type") not in (None, "ETF", "Ação"):
        raise HTTPException(400, "Tipo inválido.")
    if "source_country" in v:
        v["source_country"] = (v["source_country"] or isin[:2]).upper()
        if v["source_country"] not in tax.T["countries"]:
            raise HTTPException(400, "País desconhecido. Usa o código de duas letras, por exemplo US.")
    if v.get("target") is not None and not 0 <= v["target"] <= 100:
        raise HTTPException(400, "O peso-alvo tem de estar entre 0 e 100.")
    if "yahoo" in v:
        v["yahoo"] = (v["yahoo"] or "").strip().upper()
        v["yahoo_ok"] = int(bool(v["yahoo"]))       # escolhido à mão: aceita-se
    with db.connect() as con:
        con.execute("INSERT OR IGNORE INTO instruments(isin) VALUES(?)", (isin,))
        for k, val in v.items():                    # nomes vêm do modelo, não do pedido
            con.execute(f"UPDATE instruments SET {k}=? WHERE isin=?", (val, isin))
    return {"ok": True}


@app.put("/api/settings")
def put_settings(body: dict[str, str]):
    rules = dict(broker_country=r"\d{3}", broker_country_after=r"\d{3}", broker_change_date=r"(\d{4}-\d\d-\d\d)?",
                 etf_sale_code=r"G01|G20|G90", etf_income_code=r"E11|E22", lending_code=r"E21|E22", cfd_overnight=r"sim|nao", benchmark=r"[\w.^=-]{0,20}",
                 taxable_income=r"\d{0,9}(\.\d{1,2})?", dividend_goal=r"\d{1,7}(\.\d+)?", concentration_limit=r"\d{1,2}(\.\d+)?")
    for k, v in body.items():
        if k not in rules or not re.fullmatch(rules[k], v):
            raise HTTPException(400, f"Valor inválido em {k}.")
        if k == "broker_change_date" and v:
            try:
                date.fromisoformat(v)
            except ValueError:
                raise HTTPException(400, "Data inválida.")
    with db.connect() as con:
        con.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)", body.items())
    return {"ok": True}


@app.post("/api/prices/refresh")
def refresh_prices():
    if os.environ.get("INVEST_DEMO"):
        raise HTTPException(400, "No modo de demonstração as cotações são fictícias.")
    with db.connect() as con:
        return prices.refresh(con, portfolio.load(con, date.today()))


def _irs(year: int):
    with db.connect() as con:
        c = portfolio.load(con, date.today())
        return portfolio.irs(c, year)


@app.get("/api/irs/{year}")
def irs(year: int):
    return out(_irs(year))


@app.get("/api/irs/{year}/csv")
def irs_csv(year: int):
    r, buf = _irs(year), io.StringIO()
    w = csv.writer(buf, delimiter=";")
    n = lambda d: f"{d:.2f}".replace(".", ",")
    safe = lambda s: "'" + s if s[:1] in "=+-@" else s          # injeção de fórmulas
    w.writerow([f"Anexo J, quadro 8A, rendimentos de {year}"])
    w.writerow(["Código do rendimento", "País da fonte", "País", "Rendimento bruto", "Imposto pago no estrangeiro"])
    for x in r["j8a"]:
        w.writerow([x["code"], x["country"], x["country_name"], n(x["gross"]), n(x["foreign_tax"])])
    for title, rows in ((f"Anexo J, quadro 9.2A, vendas de {year}", r["j92"]), ("Vendas de empresas portuguesas (confirmar anexo)", r["annex_g"])):
        w.writerow([])
        w.writerow([title])
        w.writerow(["País da fonte", "Código", "Realização: ano", "mês", "dia", "valor", "Aquisição: ano", "mês", "dia", "valor",
                    "Despesas e encargos", "Imposto pago no estrangeiro", "País da contraparte", "Admitido à negociação", "Título", "Falta compra"])
        for x in rows:
            w.writerow([x["country"], x["code"], *x["sold"].split("-"), n(x["proceeds"]), *(x["bought"] or "--").split("-"), n(x["cost"]),
                        n(x["fees"]), n(x["foreign_tax"]), x["broker"], x["listed"], safe(x["name"] or x["ticker"]), "SIM" if x["missing"] else ""])
    if r["cfd"]:
        x = r["cfd"]
        w.writerow([])
        w.writerow([f"Anexo J, quadro 9.2B, derivados de {year}"])
        w.writerow(["País da fonte", "Código", "Rendimento líquido", "Imposto pago no estrangeiro", "País da contraparte"])
        w.writerow([x["country"], x["code"], n(x["net"]), n(x["foreign_tax"]), x["broker"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="irs-{year}-anexo-j.csv"'})


class Sale(BaseModel):
    isin: str
    qty: str
    price: str | None = None


@app.post("/api/simulate-sale")
def simulate(body: Sale):
    with db.connect() as con:
        c = portfolio.load(con, date.today())
        if body.isin not in c["info"]:
            raise HTTPException(404, "Título desconhecido.")
        price = dec(body.price, None) or Decimal(repr(c["pricer"].at(body.isin, date.today().isoformat())[0]))
        try:
            return out(tax.simulate(c["book"], body.isin, dec(body.qty), price, date.today(), c["info"], c["settings"]))
        except ValueError as e:
            raise HTTPException(400, str(e))


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
