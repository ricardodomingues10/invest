from conftest import buy, make_csv
from fastapi.testclient import TestClient

from invest.app import app

H = {"X-Invest": "1"}


def client(tmp_path, monkeypatch, base="http://localhost"):
    monkeypatch.setenv("INVEST_DATA", str(tmp_path))
    monkeypatch.delenv("INVEST_DEMO", raising=False)
    return TestClient(app, base_url=base)


def test_blocks_foreign_host_and_csrf(tmp_path, monkeypatch):
    assert client(tmp_path, monkeypatch, "http://mau.example").get("/api/state").status_code == 403
    c = client(tmp_path, monkeypatch)
    assert c.post("/api/import", files={"files": ("a.csv", b"x")}).status_code == 403
    assert "script-src 'self'" in c.get("/").headers["content-security-policy"]


def test_empty_state_and_full_flow(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    assert c.get("/api/state").json()["positions"] == []
    r = c.post("/api/import", headers=H, files=[("files", ("a.csv", make_csv(buy("2025-01-10 10:00:00", "1", "10", "10", name="=cmd()"))))
                                                 , ("files", ("b.csv", b"lixo")), ("files", ("c.pdf", b"%PDF-lixo"))]).json()
    assert [x["status"] for x in r] == ["importado", "erro", "erro"]
    assert c.get("/api/irs/2025").json()["j92"] == []
    assert c.patch("/api/instruments/US0378331005", headers=H, json={"source_country": "XX"}).status_code == 400
    assert c.patch("/api/instruments/US0378331005", headers=H, json={"source_country": "ie", "target": 50}).status_code == 200
    assert c.get("/api/state").json()["positions"][0]["source_country"] == "IE"
    assert c.put("/api/settings", headers=H, json={"etf_sale_code": "<script>"}).status_code == 400
    assert c.put("/api/settings", headers=H, json={"taxable_income": "24000"}).status_code == 200
    assert c.post("/api/simulate-sale", headers=H, json={"isin": "US0378331005", "qty": "0.5", "price": "12"}).json()["gain"] == 1
    assert c.delete("/api/documents/1", headers=H).status_code == 200
    assert c.get("/api/state").json()["positions"] == []


def test_csv_export_neutralises_formulas(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    c.post("/api/import", headers=H, files={"files": ("a.csv", make_csv(buy("2025-01-10 10:00:00", "1", "10", "10", name="=cmd()"),
                                                                         buy("2025-02-10 10:00:00", "1", "12", "12", name="=cmd()", action="Market sell")))})
    t = c.get("/api/irs/2025/csv").text
    assert "'=cmd()" in t and "2025;02;10;12,00;2025;01;10;10,00" in t
